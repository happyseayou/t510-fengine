# Source only through the attached Vivado GUI MCP. One nonblocking queue owns
# both real-IP gates and synth -> impl(opt/place/phys_opt/route) -> bitstream.
namespace eval ::t510_correction_build {
    variable root [file normalize [file join [file dirname [info script]] ..]]
    if {![info exists armed]} {variable armed 0}
    variable poll_ms 10000
    if {![info exists phase]} {variable phase idle}
    if {![info exists plan]} {variable plan {not submitted}}
    if {![info exists verification_profile]} {variable verification_profile iteration}
    if {![info exists memory_run]} {variable memory_run {}}
}
proc ::t510_correction_build::state {new_phase detail} {
    variable phase; variable out; variable armed; variable worker_pids; variable plan
    set phase $new_phase
    set f [open [file join $out state.tmp] w]
    puts $f [list timestamp [clock format [clock seconds] -format {%Y-%m-%dT%H:%M:%S%z}] \
        phase $phase armed $armed worker_pids $worker_pids plan $plan detail $detail]
    close $f
    file rename -force [file join $out state.tmp] [file join $out state.txt]
    puts "T510_CORRECTION_BUILD $phase $detail"
    flush stdout
}
proc ::t510_correction_build::python {args} {
    variable root
    return [exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH \
        /usr/bin/python3 [file join $root scripts t510_correction_real_ip_check.py] {*}$args]
}
proc ::t510_correction_build::unchanged {} {
    variable fingerprint
    if {[python --fingerprint] ne $fingerprint} {error "sources changed after submission; queue stopped"}
}
proc ::t510_correction_build::failed_status {status} {
    return [regexp -nocase {error|fail|cancel} $status]
}
proc ::t510_correction_build::check_synth_resources {} {
    variable out
    set report [file join [get_property DIRECTORY [get_runs synth_1]] t510_fengine_board_top_utilization_synth.rpt]
    set f [open $report r]; set contents [read $f]; close $f
    set required {{CLB LUTs} {CLB Registers} {Block RAM Tile} URAM DSPs}
    set seen {}
    set failures {}
    set rows {}
    foreach line [split $contents \n] {
        set columns [split $line |]
        if {[llength $columns]<7} {continue}
        set name [string trim [lindex $columns 1] { *}]
        if {$name ni $required} {continue}
        set used [string trim [lindex $columns 2]]
        set prohibited [string trim [lindex $columns 4]]
        set available [string trim [lindex $columns 5]]
        foreach number [list $used $prohibited $available] {
            if {![regexp {^[0-9]+(\.[0-9]+)?$} $number]} {error "invalid synthesis resource row: $line"}
        }
        dict set seen $name 1
        lappend rows [list $name used $used available [expr {$available-$prohibited}]]
        if {$used>$available-$prohibited} {lappend failures "$name requires $used, available [expr {$available-$prohibited}]"}
    }
    foreach name $required {
        if {![dict exists $seen $name]} {lappend failures "missing resource row: $name"}
    }
    set f [open [file join $out synth-resource-gate.txt] w]
    puts $f [list report $report resources $rows failures $failures]
    close $f
    if {[llength $failures]} {error "synthesis resource gate failed: [join $failures {; }]"}
}
proc ::t510_correction_build::prepare_project {} {
    variable root; variable out; variable jobs; variable memory_run
    source [file join $root scripts setup_project.tcl]
    if {[llength [get_ips -quiet t510_fengine_xfft_4096_lane]] != 1} {error "production lane XFFT IP missing"}
    generate_target simulation [get_ips t510_fengine_xfft_4096_lane]
    source [file join $root scripts t510_timing_closure.tcl]
    if {[llength [get_property verilog_define [get_filesets sources_1]]]} {error "production source set has simulation defines"}
    if {[file exists [file join $root config t510 current_build.json]]} {
        # Prove the production tone lookup and anti-alias DSP mapping before the lengthy
        # numerical gates and full-device synthesis. Existing runs stay intact.
        set source_set "science_ring_[file tail $out]"
        set memory_run "${source_set}_synth_1"
        create_fileset -srcset $source_set
        add_files -norecurse -fileset $source_set [list [file join $root rtl science_dac_source.sv] [file join $root rtl science_decim2_halfband_aa.sv]]
        set_property top science_source_memory_probe [get_filesets $source_set]
        create_fileset -constrset "${source_set}_constraints"
        create_run $memory_run -flow [get_property FLOW [get_runs synth_1]] \
            -strategy {Vivado Synthesis Defaults} \
            -constrset "${source_set}_constraints" -part [get_property PART [current_project]]
        set_property SRCSET $source_set [get_runs $memory_run]
        set_property -dict [list {STEPS.SYNTH_DESIGN.ARGS.MORE OPTIONS} {-mode out_of_context}] [get_runs $memory_run]
        set_property STEPS.SYNTH_DESIGN.TCL.PRE [file join $root scripts vivado_msg_policy.tcl] [get_runs $memory_run]
        set_property STEPS.SYNTH_DESIGN.TCL.POST [file join $root scripts t510_science_memory_check.tcl] [get_runs $memory_run]
        set init_dir [file join $out memory-synth $memory_run rtl]
        file mkdir $init_dir
        foreach table [glob -directory [file join $root rtl] science_source_*.mem] {
            file copy -force $table [file join $init_dir [file tail $table]]
        }
        launch_runs $memory_run -jobs $jobs -dir [file join $out memory-synth]
    }
}
proc ::t510_correction_build::begin_synth {} {
    variable jobs; variable out
    unchanged
    set digital_result [file join $out real-ip digital results.json]
    if {[file exists $digital_result]} {file copy $digital_result [file join $out digital-results.json]}
    # Preserve the previous runs until the new real-IP gates have passed.
    reset_run impl_1
    reset_run synth_1
    # Source ROMs are tracked inputs, copied after reset_run and before launch.
    set init_dir [file join [get_property DIRECTORY [get_runs synth_1]] rtl]
    file mkdir $init_dir
    foreach table [glob -directory [file join $::t510_correction_build::root rtl] science_source_*.mem] {
        file copy -force $table [file join $init_dir [file tail $table]]
    }
    launch_runs synth_1 -jobs $jobs
    state synth {real-IP gates PASS; automatic impl_1 through write_bitstream is armed}
}
proc ::t510_correction_build::worker_state {} {
    variable out; variable worker_pids; variable verification_profile
    set directory [file join $out real-ip]
    set status_path [file join $directory queue-state.json]
    set status RUNNING
    if {[file exists $status_path]} {set status [string trim [python --status $directory --profile $verification_profile]]}
    if {$status in {PASS FAIL}} {return $status}
    foreach worker $worker_pids {
        if {[catch {exec kill -0 $worker}]} {
            # Re-read after observing process exit: it may have published PASS
            # between the first status read and the liveness check.
            if {[file exists $status_path]} {
                set status [string trim [python --status $directory --profile $verification_profile]]
                if {$status in {PASS FAIL}} {return $status}
            }
            error "real-IP worker exited without a terminal PASS/FAIL state"
        }
    }
    return $status
}
proc ::t510_correction_build::preserve_failure {} {
    variable root; variable out; variable queue_started
    if {![info exists queue_started]} {return}
    set directory [file join $out failure-artifacts]
    file mkdir $directory
    set entries {}
    foreach run {synth_1 impl_1} {
        set origin [file join $root demo-ant.runs $run]
        set target [file join $directory $run]
        file mkdir $target
        foreach file [glob -nocomplain -directory $origin *.rpt *.log *error*.dcp] {
            if {[file mtime $file]<$queue_started} {continue}
            set copy [file join $target [file tail $file]]
            if {![file exists $copy]} {
                # A later run may truncate a same-named report in place.
                # Evidence must not share its inode with mutable run output.
                file copy $file $copy
            }
            lappend entries [list path $copy bytes [file size $copy] mtime [file mtime $copy]]
        }
    }
    set f [open [file join $directory manifest.txt] w];puts $f $entries;close $f
}
proc ::t510_correction_build::poll {} {
    variable armed; variable phase; variable out; variable jobs; variable poll_ms; variable worker_pids; variable verification_profile; variable memory_run
    if {!$armed} {return}
    if {[catch {
        unchanged
        switch -- $phase {
            memory_synth {
                set status [get_property STATUS [get_runs $memory_run]]
                if {[failed_status $status]} {error "source RAM inference gate failed: $status"}
                if {[string match "synth_design Complete*" $status]} {
                    set proof [file join [get_property DIRECTORY [get_runs $memory_run]] science_source_ring.pass]
                    set f [open $proof r]; set result [string trim [read $f]]; close $f
                    if {![string match {PASS URAM288 0 * DSP 109 preadd 52 add 56} $result]} {error "invalid tone/anti-alias mapping proof: $result"}
                    start_validation_worker
                }
            }
            real_ip {
                set status [worker_state]
                switch -- $status {
                    PASS {begin_synth}
                    FAIL {error "validation worker failed; see real-ip/queue-state.json for the failing phase and real-ip-driver.log"}
                    RUNNING {}
                    default {error "unexpected real-IP worker state: $status"}
                }
            }
            synth {
                set status [get_property STATUS [get_runs synth_1]]
                if {[failed_status $status]} {error "synth_1 failed: $status"}
                if {[string match "synth_design Complete*" $status]} {
                    unchanged
                    check_synth_resources
                    reset_run impl_1
                    launch_runs impl_1 -to_step write_bitstream -jobs $jobs
                    state impl {synthesis PASS; opt/place/phys_opt/route/write_bitstream running automatically}
                }
            }
            impl {
                set status [get_property STATUS [get_runs impl_1]]
                if {[failed_status $status]} {error "impl_1 failed: $status"}
                if {[string match "write_bitstream Complete*" $status]} {
                    set armed 0
                    state BUILT_PENDING_REVIEW "new write_bitstream complete; verification=$verification_profile; final review and qualification proof required before release"
                }
            }
            default {error "invalid queue phase: $phase"}
        }
    } detail options]} {
        set armed 0
        catch {preserve_failure}
        state FAILED "$detail\n[dict get $options -errorinfo]"
    }
    if {$armed} {after $poll_ms [namespace code poll]}
}
proc ::t510_correction_build::start_validation_worker {} {
    variable root; variable out; variable worker_pids; variable helper_options; variable jobs; variable plan
    unchanged
    set worker_pids [exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH \
        /usr/bin/python3 -u [file join $root scripts t510_correction_real_ip_check.py] \
        {*}$helper_options --output [file join $out real-ip] \
        >[file join $out real-ip-driver.log] 2>@1 &]
    state real_ip "full continuation armed; validation worker=$worker_pids; jobs=$jobs; $plan"
}
proc ::t510_correction_build::prepare_and_launch {} {
    variable root; variable out; variable armed; variable phase; variable worker_pids
    variable helper_options; variable jobs; variable plan; variable memory_run
    if {!$armed || $phase ne "prepare"} {return}
    if {[catch {
        unchanged
        prepare_project
        unchanged
        if {$memory_run ne ""} {
            state memory_synth "production tone lookup and anti-alias inference running; complete continuation armed; $plan"
        } else {
            start_validation_worker
        }
        after 1000 [namespace code poll]
    } detail options]} {
        set armed 0
        catch {preserve_failure}
        state FAILED "$detail\n[dict get $options -errorinfo]"
    }
}
proc ::t510_correction_build::start {output proof_dir vivado_dir {jobs_arg 8} {run_digital 0} {profile iteration} {reset_clock paused}} {
    variable root; variable out; variable armed; variable jobs; variable worker_pids
    variable fingerprint; variable plan; variable helper_options; variable memory_run
    variable verification_profile
    if {$armed} {error "correction queue already armed; inspect the original task"}
    if {[get_property NAME [current_project]] ne "demo-ant" ||
        [file normalize [get_property DIRECTORY [current_project]]] ne $root} {error "wrong GUI project"}
    foreach r {synth_1 impl_1} {
        if {[regexp -nocase {running|queued} [get_property STATUS [get_runs $r]]]} {error "$r is already active"}
    }
    foreach owner {::t510_build_chain::armed ::t510_gain_build::active} {
        if {[info exists $owner] && [set $owner]} {error "another GUI build queue is active: $owner"}
    }
    if {![string is integer -strict $jobs_arg] || $jobs_arg<1} {error "jobs must be positive"}
    if {![string is boolean -strict $run_digital]} {error "run_digital must be boolean"}
    if {$profile ni {iteration qualification}} {error "profile must be iteration or qualification"}
    if {$reset_clock ni {paused continuous}} {error "reset_clock must be paused or continuous"}
    set out [file normalize $output]
    if {[file exists $out]} {error "output exists; preserve the original queue evidence"}
    set proof_dir [file normalize $proof_dir]
    set vivado_dir [file normalize $vivado_dir]
    set verification_profile $profile
    set helper_options [list --vivado $vivado_dir --profile $profile --reset-clock $reset_clock]
    if {$run_digital} {lappend helper_options --run-digital} else {lappend helper_options --proof $proof_dir}
    set ready [python --preflight {*}$helper_options]
    set fingerprint [python --fingerprint]
    file mkdir $out
    set f [open [file join $out sources.json] w]; puts $f $fingerprint; close $f
    set f [open [file join $out preflight.json] w]; puts $f $ready; close $f
    if {!$run_digital} {file copy [file join $proof_dir results.json] [file join $out digital-results.json]}
    set jobs $jobs_arg
    variable queue_started
    set queue_started [clock seconds]
    set memory_run {}
    set worker_pids {}
    set armed 1
    set plan {real-XFFT-mixed-gain/zero-to-phase-switch -> official-model -> synth_1 -> impl_1(opt/place/phys_opt/route) -> write_bitstream}
    if {$profile eq "qualification"} {set plan "real-XFFT-unity -> official-model -> $plan"}
    if {$run_digital} {set plan "complete-digital-RTL-gates -> $plan"}
    if {[file exists [file join $root config t510 current_build.json]]} {set plan "source-memory-inference -> three-component-science-and-complete-source-gates -> $plan"}
    state prepare "GUI source preparation queued; complete continuation armed; $plan"
    after 1000 [namespace code prepare_and_launch]
}
