# Synthesis gate for every owned XPM asynchronous FIFO, including packet FIFOs.
# Capacity/latency stay in RTL and its digital gates; physical budgets remain
# in the placed-resource gate. No assumption about a fixed BRAM packing count.
proc t510_fifo_memory_check {report_path} {
    set rows {};set violations {};set input_count 0;set output_count 0
    set cells [get_cells -quiet -hierarchical -filter {REF_NAME =~ RAMB* && NAME =~ *gnuram_async_fifo*}]
    foreach cell $cells {
        set name [get_property NAME $cell]
        set primitive [get_property REF_NAME $cell]
        if {$primitive ni {RAMB36E2 RAMB18E2}} {error "unexpected FIFO RAM primitive: $primitive"}
        set a [get_property CASCADE_ORDER_A $cell]
        set b [get_property CASCADE_ORDER_B $cell]
        if {$a ne "NONE" || $b ne "NONE"} {lappend violations "$name cascades $a/$b"}
        if {[string match *u_spec_feng_input_cdc/data_fifo/* $name]} {incr input_count}
        if {[string match *u_spec_feng_output_cdc/data_fifo/* $name]} {incr output_count}
        lappend rows [list cell $name primitive $primitive cascade_a $a cascade_b $b]
    }
    if {$input_count==0 || $output_count==0} {lappend violations "required SPEC input/output FIFO RAM missing: $input_count/$output_count"}
    set f [open $report_path w]
    puts $f [list status [expr {[llength $violations] ? "FAIL" : "PASS"}] cells [llength $cells] input_cells $input_count output_cells $output_count violations $violations]
    foreach row $rows {puts $f $row};close $f
    if {[llength $violations]} {error "FIFO RAM mapping failed: [join $violations {; }]"}
    puts "T510_FIFO_MEMORY_MAPPING_PASS cells=[llength $cells] noncascaded=true"
}
