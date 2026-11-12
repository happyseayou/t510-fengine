# Runs in the attached GUI-owned implementation run, even if route later fails.
report_utilization -hierarchical -hierarchical_depth 5 -file current_placed_hierarchy.rpt
report_design_analysis -congestion -file current_placed_congestion.rpt
report_timing -max_paths 30 -file current_placed_timing.rpt
set old_source_cells [get_cells -quiet -hierarchical -filter {NAME =~ *u_science_source_controller/producer/FILTER_COMPONENT* || NAME =~ *u_science_source_controller/producer/*INTERPOLATE* || NAME =~ *u_science_source_controller/producer/*storage*}]
if {[llength $old_source_cells]} {error "T510_PLACED_RESOURCE_FAIL: obsolete broadband source instances remain"}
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
