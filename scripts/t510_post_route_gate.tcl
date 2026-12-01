# ROUTE_DESIGN post-hook in the GUI-owned complete build chain. Vivado can
# return "completed successfully" with unresolved routing conflicts. Stop here
# rather than running hours of post-route optimization on an illegal route.
set route_file [file normalize current_route_gate_status.rpt]
set state_file [file normalize current_route_gate.txt]
if {[catch {
    report_route_status -file $route_file
    set f [open $route_file r];set report [read $f];close $f
    if {![regexp {nets with routing errors[^:]*:\s*([0-9]+)} $report -> errors]} {
        error "missing routing error count"
    }
    if {$errors!=0} {
        # Capture diagnostics while the failed design is already in memory.
        # These are explicitly from an ILLEGAL route, never final sign-off.
        set diagnostics [open current_failed_route_diagnostics.txt w]
        puts $diagnostics "ILLEGAL_ROUTE_DIAGNOSTICS_ONLY routing_errors=$errors; no qualified timing or bitstream"
        foreach command {
            {report_utilization -hierarchical -hierarchical_depth 4 -file current_failed_route_utilization.rpt}
            {report_timing -max_paths 30 -file current_failed_route_timing.rpt}
            {report_design_analysis -congestion -file current_failed_route_congestion.rpt}
        } {
            if {[catch {eval $command} detail]} {puts $diagnostics "$command: $detail"}
        }
        close $diagnostics
        error "$errors nets have routing errors; post-route optimization not started"
    }
    source [file join [file dirname [info script]] t510_cascade_drc_check.tcl]
    if {[catch {t510_cascade_drc_check [file normalize current_route_cascade_drc.rpt]} cascade_error]} {
        write_checkpoint -force current_route_cascade_error.dcp
        error "dedicated cascade DRC failed before post-route optimization: $cascade_error"
    }
} detail]} {
    set f [open $state_file w];puts $f "FAIL $detail";close $f
    error "T510_POST_ROUTE_GATE_FAIL: $detail"
}
set f [open $state_file w];puts $f {PASS routing_errors 0};close $f
puts {T510_POST_ROUTE_GATE_PASS routing_errors=0}
