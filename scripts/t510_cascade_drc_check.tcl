# Called in the GUI-owned placed/routed/pre-bitstream run hooks. Timing alone
# cannot qualify a design with an illegal dedicated BRAM cascade.
proc t510_cascade_drc_check {report_path} {
    set status_path "[file rootname $report_path].status"
    if {[catch {
        set check [get_drc_checks -quiet CASC-31]
        if {[llength $check]!=1} {error {CASC-31 check missing or ambiguous}}
        if {![get_property IS_ENABLED $check] || [get_property SEVERITY $check] ne "Error"} {
            error {CASC-31 must remain enabled at Error severity}
        }
        report_drc -checks $check -no_waivers -file $report_path
        if {![file exists $report_path] || [file size $report_path]==0} {error {CASC-31 report missing or empty}}
        set violations [get_drc_violations -quiet CASC-31*]
        if {[llength $violations]} {error "CASC-31 violations: $violations"}
    } detail options]} {
        set f [open $status_path w];puts $f "FAIL $detail";close $f
        return -options $options $detail
    }
    set f [open $status_path w];puts $f {PASS CASC-31 violations 0 waivers_disabled 1};close $f
    puts {T510_CASCADE_DRC_PASS CASC-31 violations=0}
}
