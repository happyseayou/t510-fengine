# Runs in the attached GUI-owned implementation run, even if route later fails.
report_utilization -hierarchical -hierarchical_depth 5 -file current_placed_hierarchy.rpt
report_design_analysis -congestion -file current_placed_congestion.rpt
report_timing -max_paths 30 -file current_placed_timing.rpt
set old_source_cells [get_cells -quiet -hierarchical -filter {NAME =~ *u_science_source_controller/producer/FILTER_COMPONENT* || NAME =~ *u_science_source_controller/producer/*INTERPOLATE* || NAME =~ *u_science_source_controller/producer/*storage*}]
if {[llength $old_source_cells]} {error "T510_PLACED_RESOURCE_FAIL: obsolete broadband source instances remain"}
# The model read pipeline must actually land in registered 1K BRAM banks.
# RTL simulation alone cannot prove that synthesis removed the deep cascade.
set model_proof [open current_model_memory_mapping.rpt w]
foreach queue {receiver_queue source_queue} {
    set pattern "*u_independent_control_plane/${queue}/*"
    set model_bram [get_cells -quiet -hierarchical -filter "NAME =~ $pattern && REF_NAME == RAMB36E2"]
    set registered_model_bram 0
    foreach cell $model_bram {
        set a [get_property DOA_REG $cell]
        set b [get_property DOB_REG $cell]
        puts $model_proof [list $queue $cell DOA_REG $a DOB_REG $b]
        if {$a==1 || $b==1} {incr registered_model_bram}
    }
    if {[llength $model_bram]!=4 || $registered_model_bram!=4} {
        close $model_proof
        write_checkpoint -force current_placed_resource_error.dcp
        error "T510_PLACED_RESOURCE_FAIL: $queue requires 4 registered BRAM banks, found [llength $model_bram]/$registered_model_bram"
    }
}
close $model_proof
# The descriptor/data split must reduce the formerly 192-BRAM36 output FIFO.
# Count the complete hierarchy, including any unexpectedly inferred descriptor
# BRAM. Keep the original 4096 data-beat capacity; do not pass by shrinking it.
set output_bram36 [llength [get_cells -quiet -hierarchical -filter {NAME =~ *u_spec_feng_output_cdc/* && REF_NAME == RAMB36E2}]]
set output_bram18 [llength [get_cells -quiet -hierarchical -filter {NAME =~ *u_spec_feng_output_cdc/* && REF_NAME == RAMB18E2}]]
set output_tiles [expr {$output_bram36+0.5*$output_bram18}]
set output_proof [open current_output_descriptor_mapping.rpt w]
puts $output_proof [list BRAM36 $output_bram36 BRAM18 $output_bram18 tiles $output_tiles budget 144 original_tiles 192]
close $output_proof
if {$output_tiles<=0 || $output_tiles>144} {
    write_checkpoint -force current_placed_resource_error.dcp
    error "T510_PLACED_RESOURCE_FAIL: split output descriptor FIFO uses $output_tiles BRAM tiles, expected 1..144"
}
set utilization [report_utilization -return_string]
set utilization_file [open current_placed_utilization.rpt w]
puts $utilization_file $utilization
close $utilization_file
set found 0
foreach row [split $utilization \n] {
    set columns [split $row |]
    if {[llength $columns]<7 || [string trim [lindex $columns 1]] ne "CLB"} {continue}
    set used [string trim [lindex $columns 2]]
    set total [string trim [lindex $columns 5]]
    if {![string is integer -strict $used] || ![string is integer -strict $total] || $total<=0} {error "malformed CLB resource report"}
    set found 1
    if {double($used)/$total>0.85} {
        # The post-place hook runs before Vivado writes its normal placed
        # checkpoint. Preserve the actual placement that failed the budget.
        write_checkpoint -force current_placed_resource_error.dcp
        error "T510_PLACED_RESOURCE_FAIL: CLB $used/$total exceeds tone-candidate 85% placement budget"
    }
}
if {!$found} {error "CLB occupancy absent from placed report"}
puts T510_PLACED_RESOURCE_PASS

source [file join [file dirname [info script]] t510_receive_partition_gate.tcl]

source [file join [file dirname [info script]] t510_cascade_drc_check.tcl]
if {[catch {t510_cascade_drc_check [file normalize current_placed_cascade_drc.rpt]} detail]} {
    write_checkpoint -force current_placed_cascade_error.dcp
    error "T510_PLACED_CASCADE_FAIL: $detail"
}
