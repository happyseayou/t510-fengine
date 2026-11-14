# Executed inside the attached GUI-owned implementation run.
set receive_clock_proof [open current_receive_partition.rpt w]
set receive_urams [get_cells -quiet -hierarchical -filter {NAME =~ *u_correction_delay/* && REF_NAME == URAM288}]
set receive_origins [get_cells -quiet -hierarchical -filter {NAME =~ *u_science_model/origin_sample0_reg*}]
set receive_input36 [llength [get_cells -quiet -hierarchical -filter {NAME =~ *u_spec_feng_input_cdc/* && REF_NAME == RAMB36E2}]]
set receive_input18 [llength [get_cells -quiet -hierarchical -filter {NAME =~ *u_spec_feng_input_cdc/* && REF_NAME == RAMB18E2}]]
set receive_tiles [expr {$receive_input36+0.5*$receive_input18}]
set receive_errors {}
puts $receive_clock_proof [list coarse_URAM [llength $receive_urams] model_origin_registers [llength $receive_origins] input_BRAM_tiles $receive_tiles]
if {[llength $receive_urams]!=32 || ![llength $receive_origins]} {lappend receive_errors {coarse/model mapping missing}}
foreach cell [concat $receive_urams $receive_origins] {
    set pins [get_pins -quiet -of_objects $cell -filter {REF_PIN_NAME == CLK || REF_PIN_NAME == C}]
    set clocks [get_clocks -quiet -of_objects $pins]
    if {![llength $clocks]} {lappend receive_errors "no clock on $cell"}
    foreach clock $clocks {
        set period [get_property PERIOD $clock]
        puts $receive_clock_proof [list $cell $clock period $period]
        if {![string is double -strict $period] || abs($period-12.5)>0.001} {lappend receive_errors "$cell is not in 80MHz domain"}
    }
}
if {$receive_tiles<=0 || $receive_tiles>136} {lappend receive_errors "input FIFO uses $receive_tiles BRAM tiles, expected 1..136"}
puts $receive_clock_proof [list failures $receive_errors]
close $receive_clock_proof
if {[llength $receive_errors]} {
    write_checkpoint -force current_placed_resource_error.dcp
    error "T510_RECEIVE_PARTITION_FAIL: $receive_errors"
}
puts T510_RECEIVE_PARTITION_PASS
