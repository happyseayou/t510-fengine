# Source only through the attached Vivado GUI MCP. One nonblocking queue owns
# both real-IP gates and synth -> impl(opt/place/phys_opt/route) -> bitstream.
namespace eval ::t510_correction_build {
    variable root [file normalize [file join [file dirname [info script]] ..]]
    if {![info exists armed]} {variable armed 0}
    variable poll_ms 10000
    if {![info exists phase]} {variable phase idle}
    if {![info exists plan]} {variable plan {not submitted}}
    if {![info exists verification_profile]} {variable verification_profile iteration}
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
proc ::t510_correction_build::prepare_project {} {
    variable root
    source [file join $root scripts setup_project.tcl]
    if {[llength [get_ips -quiet t510_fengine_xfft_4096_lane]] != 1} {error "production lane XFFT IP missing"}
    generate_target simulation [get_ips t510_fengine_xfft_4096_lane]
    source [file join $root scripts t510_timing_closure.tcl]
    if {[llength [get_property verilog_define [get_filesets sources_1]]]} {error "production source set has simulation defines"}
}
proc ::t510_correction_build::begin_synth {} {
    variable jobs; variable out
    unchanged
    set digital_result [file join $out real-ip digital results.json]
    if {[file exists $digital_result]} {file copy $digital_result [file join $out digital-results.json]}
    # Preserve the previous runs until the new real-IP gates have passed.
    reset_run impl_1
    reset_run synth_1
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
proc ::t510_correction_build::poll {} {
    variable armed; variable phase; variable out; variable jobs; variable poll_ms; variable worker_pids; variable verification_profile
    if {!$armed} {return}
    if {[catch {
        unchanged
        switch -- $phase {
            real_ip {
                set status [worker_state]
                switch -- $status {
                    PASS {begin_synth}
                    FAIL {error "real-XFFT/model gate failed; see real-ip/queue-state.json and real-ip-driver.log"}
                    RUNNING {}
                    default {error "unexpected real-IP worker state: $status"}
                }
            }
            synth {
                set status [get_property STATUS [get_runs synth_1]]
                if {[failed_status $status]} {error "synth_1 failed: $status"}
                if {[string match "synth_design Complete*" $status]} {
                    unchanged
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
        state FAILED "$detail\n[dict get $options -errorinfo]"
    }
    if {$armed} {after $poll_ms [namespace code poll]}
}
proc ::t510_correction_build::prepare_and_launch {} {
    variable root; variable out; variable armed; variable phase; variable worker_pids
    variable helper_options; variable jobs; variable plan
    if {!$armed || $phase ne "prepare"} {return}
    if {[catch {
        unchanged
        prepare_project
        unchanged
        set worker_pids [exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH \
            /usr/bin/python3 -u [file join $root scripts t510_correction_real_ip_check.py] \
            {*}$helper_options --output [file join $out real-ip] \
            >[file join $out real-ip-driver.log] 2>@1 &]
        state real_ip "full continuation armed; validation worker=$worker_pids; jobs=$jobs; $plan"
        after 1000 [namespace code poll]
    } detail options]} {
        set armed 0
        state FAILED "$detail\n[dict get $options -errorinfo]"
    }
}
proc ::t510_correction_build::start {output proof_dir vivado_dir {jobs_arg 8} {run_digital 0} {profile iteration} {reset_clock paused}} {
    variable root; variable out; variable armed; variable jobs; variable worker_pids
    variable fingerprint; variable plan; variable helper_options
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
    set worker_pids {}
    set armed 1
    set plan {real-XFFT-mixed-gain/zero-to-phase-switch -> official-model -> synth_1 -> impl_1(opt/place/phys_opt/route) -> write_bitstream}
    if {$profile eq "qualification"} {set plan "real-XFFT-unity -> official-model -> $plan"}
    if {$run_digital} {set plan "complete-digital-RTL-gates -> $plan"}
    state prepare "GUI source preparation queued; complete continuation armed; $plan"
    after 1000 [namespace code prepare_and_launch]
}
