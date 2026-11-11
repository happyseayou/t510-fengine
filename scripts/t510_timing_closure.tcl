# Apply only through the existing attached GUI, before a fresh full build.
# Compact carry chains/LUTs after the science FIR adders are moved into DSPs.
# CLB occupancy, rather than the headline LUT count, limits routing here.
# Clock periods and timing exceptions remain unchanged.
set current_script_dir [file normalize [file dirname [info script]]]
set current_impl [get_runs impl_1]
set current_synth [get_runs synth_1]
if {[regexp -nocase {running|queued} [get_property STATUS $current_synth]]} {
    error "cannot change synthesis settings while a run is active"
}
set_property STEPS.SYNTH_DESIGN.ARGS.DIRECTIVE LogicCompaction $current_synth
if {[regexp -nocase {running|queued} [get_property STATUS $current_impl]]} {
    error "cannot change implementation settings while a run is active"
}
set current_gate [file join $current_script_dir t510_pre_bitstream_gate.tcl]
set current_route_gate [file join $current_script_dir t510_post_route_gate.tcl]
set current_route_hook [get_property STEPS.ROUTE_DESIGN.TCL.POST $current_impl]
if {$current_route_hook ne "" && [file normalize $current_route_hook] ne $current_route_gate} {
    error "existing post-route hook requires explicit integration: $current_route_hook"
}
set current_old_hook [get_property STEPS.WRITE_BITSTREAM.TCL.PRE $current_impl]
if {$current_old_hook ne "" && [file normalize $current_old_hook] ne $current_gate} {
    error "existing pre-bitstream hook requires explicit integration: $current_old_hook"
}
set_property strategy Performance_WLBlockPlacementFanoutOpt $current_impl
set_property -dict [list \
    STEPS.PLACE_DESIGN.TCL.POST [file join $current_script_dir t510_placed_resource_gate.tcl] \
    STEPS.PHYS_OPT_DESIGN.IS_ENABLED true \
    STEPS.PHYS_OPT_DESIGN.ARGS.DIRECTIVE AggressiveFanoutOpt \
    STEPS.ROUTE_DESIGN.ARGS.DIRECTIVE AggressiveExplore \
    {STEPS.ROUTE_DESIGN.ARGS.MORE OPTIONS} {-tns_cleanup} \
    STEPS.ROUTE_DESIGN.TCL.POST $current_route_gate \
    STEPS.POST_ROUTE_PHYS_OPT_DESIGN.IS_ENABLED true \
    STEPS.POST_ROUTE_PHYS_OPT_DESIGN.ARGS.DIRECTIVE AggressiveExplore \
    STEPS.WRITE_BITSTREAM.TCL.PRE $current_gate] $current_impl
puts "T510_TIMING_CLOSURE_PROFILE_APPLIED fanout_opt/post_route_opt/pre_bitstream_gate"
