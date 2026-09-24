# Source only through the attached Vivado GUI MCP. Two real-IP numeric gates
# automatically lead to the complete synth -> implementation -> bitstream chain.
namespace eval ::t510_gain_build {
    variable root [file normalize [file join [file dirname [info script]] ..]]
    variable active 0
}
proc ::t510_gain_build::state {phase {detail ""}} {
    variable out
    set f [open [file join $out state.tmp] w]
    puts $f [list timestamp [clock format [clock seconds] -format {%Y-%m-%dT%H:%M:%S%z}] phase $phase detail $detail]
    close $f
    file rename -force [file join $out state.tmp] [file join $out state.txt]
    puts "T510_GAIN_BUILD $phase $detail"
    flush stdout
}
proc ::t510_gain_build::identity {} {
    variable root
    set files {}
    foreach dir {rtl sim xdc} {
        foreach f [glob -nocomplain [file join $root $dir *]] {
            if {[file isfile $f]} {lappend files $f}
        }
    }
    foreach name {setup_project.tcl t510_gain_verified_build.tcl t510_gain_rtl_check.py t510_xfft_gain_verify.py t510_arm_current_project_build_chain.tcl t510_timing_closure.tcl t510_pre_bitstream_gate.tcl t510_timing_gate_common.tcl} {
        lappend files [file join $root scripts $name]
    }
    return [exec sha256sum {*}[lsort $files]]
}
proc ::t510_gain_build::unchanged {} {
    variable fingerprint
    if {[identity] ne $fingerprint} {error "sources changed after submission; refusing build"}
}
proc ::t510_gain_build::execute {} {
    variable root
    variable out
    variable vendor
    variable active
    variable tag
    if {[catch {
        unchanged
        state rtl_regression {default compatibility and delayed-XFFT-ready gain 1/mixed tests}
        set result [exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH /usr/bin/python3 [file join $root scripts t510_gain_rtl_check.py] --output [file join $out rtl]]
        set f [open [file join $out rtl-summary.log] w]; puts $f $result; close $f
        unchanged
        state preparing_real_xfft
        catch {close_sim -force}
        source [file join $root scripts setup_project.tcl]
        set ip [get_ips -quiet t510_fengine_xfft_4096_lane]
        if {[llength $ip] != 1} {error "production lane XFFT IP missing"}
        generate_target simulation $ip
        foreach case {1 2} {
            unchanged
            set fs gain_real_${tag}_${case}
            create_fileset -simset $fs
            current_fileset -simset [get_filesets $fs]
            set_property SOURCE_SET sources_1 [get_filesets $fs]
            set_property verilog_define {} [get_filesets $fs]
            set_property include_dirs [list [file join $root sim]] [get_filesets $fs]
            add_files -fileset $fs -norecurse [file join $root sim tb_pfb_channelizer.sv]
            set_property top tb_pfb_channelizer [get_filesets $fs]
            set_property xsim.simulate.runtime 0ns [get_filesets $fs]
            set prefix [file join $out case${case}]
            set_property -dict [list xsim.simulate.xsim.more_options [list -testplusarg GAIN_CASE=$case -testplusarg DUMP=$prefix]] [get_filesets $fs]
            update_compile_order -fileset $fs
            state real_xfft_launch "case=$case simset=$fs"
            launch_simulation -simset $fs -mode behavioral
            state real_xfft_running "case=$case simset=$fs"
            run all
            set simdir [file join $root demo-ant.sim $fs behav xsim]
            foreach name {simulate.log xvlog.log xelab.log tb_pfb_channelizer.pass} {
                set f [file join $simdir $name]
                if {[file exists $f]} {file copy $f [file join $out case${case}-$name]}
            }
            if {![file exists [file join $simdir tb_pfb_channelizer.pass]]} {error "real XFFT case $case did not reach PASS"}
            close_sim -force
            state real_xfft_model_check "case=$case"
            set result [exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH /usr/bin/python3 [file join $root scripts t510_xfft_gain_verify.py] --prefix $prefix --vendor $vendor --ip [file join $root demo-ant.gen sources_1 ip t510_fengine_xfft_4096_lane sim t510_fengine_xfft_4096_lane.vhd]]
            set f [open [file join $out case${case}-model.log] w]; puts $f $result; close $f
        }
        unchanged
        current_fileset -simset [get_filesets sim_1]
        source [file join $root scripts t510_timing_closure.tcl]
        source [file join $root scripts t510_arm_current_project_build_chain.tcl]
        ::t510_build_chain::start 8
        if {!$::t510_build_chain::armed} {error "synth continuation was not armed"}
        state build_chain_armed {synth_1 -> impl_1 (opt/place/phys_opt/route) -> write_bitstream; final run evidence requires verification}
    } detail options]} {
        state FAILED "$detail\n[dict get $options -errorinfo]"
    }
    set active 0
}
proc ::t510_gain_build::start {output vendor_path} {
    variable root
    variable out
    variable vendor
    variable tag
    variable active
    variable fingerprint
    if {$active} {error "gain verification/build queue already active"}
    if {[get_property NAME [current_project]] ne "demo-ant" || [file normalize [get_property DIRECTORY [current_project]]] ne $root} {error "wrong GUI project"}
    if {[info exists ::t510_build_chain::armed] && $::t510_build_chain::armed} {error "another build chain is armed"}
    foreach r {synth_1 impl_1} {
        if {[regexp -nocase {running|queued} [get_property STATUS [get_runs $r]]]} {error "run $r already active"}
    }
    exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH /usr/bin/python3 -c {import json,sys; d=json.load(open(sys.argv[1])); assert len(d)==5 and all(v=='PASS' for v in d.values()), d} [file join $root build gain-rtl results.json]
    set vendor [file normalize $vendor_path]
    foreach name {libgmp.so.11 libIp_xfft_v9_1_bitacc_cmodel.so} {
        if {![file exists [file join $vendor $name]]} {error "missing vendor model $name"}
    }
    set out [file normalize $output]
    if {[file exists $out]} {error "output already exists; preserve original queue evidence"}
    file mkdir $out
    set tag [clock seconds]
    set fingerprint [identity]
    set f [open [file join $out sources.sha256] w]; puts $f $fingerprint; close $f
    file copy [file join $root build gain-rtl results.json] [file join $out rtl-results.json]
    set active 1
    state queue_armed {seven local RTL regressions -> real XFFT gain 1 -> mixed gains -> vendor bit-exact checks -> synth -> impl -> bitstream; fail-stop}
    after 1000 [namespace code execute]
}
