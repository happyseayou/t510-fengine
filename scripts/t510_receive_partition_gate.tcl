# Executed inside the attached GUI-owned implementation run.
set receive_clock_proof [open current_receive_partition.rpt w]
set receive_urams [get_cells -quiet -hierarchical -filter {NAME =~ *u_correction_delay/* && REF_NAME == URAM288}]
# ABSOLUTE_TIME makes origin_sample0 constant zero. Check the implemented
# model state instead of an RTL register name that optimization must remove.
set receive_model_state [get_cells -quiet -hierarchical -filter {NAME =~ *u_science_model/* && (REF_NAME =~ FD* || REF_NAME =~ LD*)}]
set receive_input36 [llength [get_cells -quiet -hierarchical -filter {NAME =~ *u_spec_feng_input_cdc/* && REF_NAME == RAMB36E2}]]
set receive_input18 [llength [get_cells -quiet -hierarchical -filter {NAME =~ *u_spec_feng_input_cdc/* && REF_NAME == RAMB18E2}]]
set receive_tiles [expr {$receive_input36+0.5*$receive_input18}]
set receive_errors {}
puts $receive_clock_proof [list coarse_URAM [llength $receive_urams] model_state_registers [llength $receive_model_state] input_BRAM_tiles $receive_tiles]
if {[llength $receive_urams]!=32} {lappend receive_errors {coarse delay requires 32 URAMs}}
if {[llength $receive_model_state]<64} {lappend receive_errors {64-bit model state missing}}
set receive_coarse_clocks {};set receive_model_clocks {}
foreach cell [concat $receive_urams $receive_model_state] {
    set pins [get_pins -quiet -of_objects $cell -filter {REF_PIN_NAME == CLK || REF_PIN_NAME == C || REF_PIN_NAME == G}]
    set clocks [get_clocks -quiet -of_objects $pins]
    if {![llength $clocks]} {lappend receive_errors "no clock on $cell"}
    foreach clock $clocks {
        set period [get_property PERIOD $clock]
        if {[lsearch -exact $receive_urams $cell]>=0} {
            lappend receive_coarse_clocks $clock
        } else {lappend receive_model_clocks $clock}
        puts $receive_clock_proof [list $cell $clock period $period]
        if {![string is double -strict $period] || abs($period-12.5)>0.001} {lappend receive_errors "$cell is not in 80MHz domain"}
    }
}
set receive_coarse_clocks [lsort -unique $receive_coarse_clocks]
set receive_model_clocks [lsort -unique $receive_model_clocks]
puts $receive_clock_proof [list coarse_clocks $receive_coarse_clocks model_clocks $receive_model_clocks]
if {[llength $receive_coarse_clocks]!=1 || $receive_model_clocks ne $receive_coarse_clocks} {
    lappend receive_errors {coarse delay and model state must share one 80MHz clock}
}
if {$receive_tiles<=0 || $receive_tiles>136} {lappend receive_errors "input FIFO uses $receive_tiles BRAM tiles, expected 1..136"}
puts $receive_clock_proof [list failures $receive_errors]
close $receive_clock_proof
if {[llength $receive_errors]} {
    write_checkpoint -force current_placed_resource_error.dcp
    error "T510_RECEIVE_PARTITION_FAIL: $receive_errors"
}
puts T510_RECEIVE_PARTITION_PASS
