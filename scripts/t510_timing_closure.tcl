# Apply only through the existing attached GUI, before a fresh full build.
# Compact carry chains/LUTs after the science FIR adders are moved into DSPs.
# Integrated placement with global LUT combining occupied 47,116 CLBs versus
# 45,772 without it for the same RTL. Leave combining disabled for the new
# source datapath and measure area on the linked design after placement.
# Clock periods and timing exceptions remain unchanged.
set current_script_dir [file normalize [file dirname [info script]]]
set current_impl [get_runs impl_1]
set current_synth [get_runs synth_1]
if {[regexp -nocase {running|queued} [get_property STATUS $current_synth]]} {
    error "cannot change synthesis settings while a run is active"
}
# Flow_PerfOptimized_high keeps every equivalent register by default.
# Allow synthesis to merge unprotected copies. Explicit DONT_TOUCH banks
# remain local, and physical fanout optimization can replicate by location.
set_property -dict [list \
    STEPS.SYNTH_DESIGN.ARGS.DIRECTIVE LogicCompaction \
    STEPS.SYNTH_DESIGN.ARGS.KEEP_EQUIVALENT_REGISTERS false \
    STEPS.SYNTH_DESIGN.ARGS.NO_LC true] $current_synth
set current_synth_gate [file join $current_script_dir t510_synth_netlist_gate.tcl]
set current_synth_hook [get_property STEPS.SYNTH_DESIGN.TCL.POST $current_synth]
if {$current_synth_hook ne "" && [file normalize $current_synth_hook] ne $current_synth_gate} {
    error "existing post-synthesis hook requires explicit integration: $current_synth_hook"
}
set_property STEPS.SYNTH_DESIGN.TCL.POST $current_synth_gate $current_synth
if {[regexp -nocase {running|queued} [get_property STATUS $current_impl]]} {
    error "cannot change implementation settings while a run is active"
}
set current_gate [file join $current_script_dir t510_pre_bitstream_gate.tcl]
set current_retirement_hook [file join $current_script_dir t510_fifo_retirement_constraints.tcl]
set current_opt_hook [get_property STEPS.OPT_DESIGN.TCL.PRE $current_impl]
if {$current_opt_hook ne "" && [file normalize $current_opt_hook] ne $current_retirement_hook} {
    error "existing pre-opt hook requires explicit integration: $current_opt_hook"
}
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
# Override the strategy's WLDrivenBlockPlacement after selecting it. Explore
# spends more effort on detailed placement before the existing 85% CLB gate.
set_property -dict [list \
    STEPS.OPT_DESIGN.ARGS.DIRECTIVE ExploreArea \
    STEPS.OPT_DESIGN.TCL.PRE $current_retirement_hook \
    STEPS.PLACE_DESIGN.ARGS.DIRECTIVE Explore \
    STEPS.PLACE_DESIGN.TCL.POST [file join $current_script_dir t510_placed_resource_gate.tcl] \
    STEPS.PHYS_OPT_DESIGN.IS_ENABLED true \
    STEPS.PHYS_OPT_DESIGN.ARGS.DIRECTIVE AggressiveFanoutOpt \
    STEPS.ROUTE_DESIGN.ARGS.DIRECTIVE AggressiveExplore \
    {STEPS.ROUTE_DESIGN.ARGS.MORE OPTIONS} {-tns_cleanup} \
    STEPS.ROUTE_DESIGN.TCL.POST $current_route_gate \
    STEPS.POST_ROUTE_PHYS_OPT_DESIGN.IS_ENABLED true \
    STEPS.POST_ROUTE_PHYS_OPT_DESIGN.ARGS.DIRECTIVE AggressiveExplore \
    STEPS.WRITE_BITSTREAM.TCL.PRE $current_gate] $current_impl
puts "T510_TIMING_CLOSURE_PROFILE_APPLIED no_lc/merge_equivalent/area_resynthesis/place_explore/fanout_opt/post_route_opt/pre_bitstream_gate"
