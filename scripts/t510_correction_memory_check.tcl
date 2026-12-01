proc t510_correction_memory_check {report_path} {
    set memories [dict create]
    set total_tiles 0.0
    set rows {}
    set violations {}
    set cells [get_cells -quiet -hierarchical -filter {REF_NAME =~ RAMB* && NAME =~ *u_correction_rotate/*table*}]
    foreach cell $cells {
        set name [get_property NAME $cell]
        if {![regexp {/lane\[([0-7])\]\.(real|imag)_table} $name -> lane component]} {
            error "unrecognized correction coefficient RAM: $name"
        }
        set reference [get_property REF_NAME $cell]
        switch -- $reference {
            RAMB36E2 {
                set tiles 1.0
                set depths [dict create 1 32768 2 16384 4 8192 9 4096 18 2048]
            }
            RAMB18E2 {
                set tiles 0.5
                set depths [dict create 1 16384 2 8192 4 4096 9 2048 18 1024]
            }
            default {error "unexpected correction coefficient primitive: $reference"}
        }
        set cascade_a [get_property CASCADE_ORDER_A $cell]
        set cascade_b [get_property CASCADE_ORDER_B $cell]
        if {$cascade_a ne "NONE" || $cascade_b ne "NONE"} {
            lappend violations "$name cascades $cascade_a/$cascade_b"
        }
        # Configuration writes port A; spectrum reads port B. Count usable
        # bits at the actual port widths, not nominal 36/18 Kbit capacity:
        # x4/x2 modes cannot use parity bits (AMD UG573 Block RAM Summary).
        set read_width [get_property READ_WIDTH_B $cell]
        set write_width [get_property WRITE_WIDTH_A $cell]
        set bits 0
        set depth 0
        if {![dict exists $depths $read_width] || $write_width ne $read_width} {
            lappend violations "$name unsupported read/write widths $read_width/$write_width"
        } else {
            set depth [dict get $depths $read_width]
            if {$depth>8192} {lappend violations "$name depth $depth exceeds the coefficient table"}
            set bits [expr {$depth*$read_width}]
        }
        set key "$lane/$component"
        if {![dict exists $memories $key]} {dict set memories $key 0}
        dict incr memories $key $bits
        set total_tiles [expr {$total_tiles+$tiles}]
        lappend rows [list cell $name primitive $reference tiles $tiles read_width $read_width write_width $write_width depth $depth usable_bits $bits cascade_a $cascade_a cascade_b $cascade_b]
    }
    for {set lane 0} {$lane<8} {incr lane} {
        foreach component {real imag} {
            set key "$lane/$component"
            if {![dict exists $memories $key] || [dict get $memories $key]!=8192*18} {
                lappend violations "expected 147456 usable bits (8192x18) for correction table $key"
            }
        }
    }
    set handle [open $report_path w]
    puts $handle [list status [expr {[llength $violations] ? "FAIL" : "PASS"}] tables [dict size $memories] tiles $total_tiles usable_bits $memories violations $violations]
    foreach row $rows {puts $handle $row}
    close $handle
    if {[llength $violations]} {
        error "correction coefficient RAM mapping failed: [join $violations {; }]"
    }
    puts "T510_CORRECTION_MEMORY_MAPPING_PASS tables=[dict size $memories] noncascaded=true"
}
