# Ordinary Tcl hook, not an XDC: XDC's command subset cannot execute if/foreach.
# Source clocks and existing exceptions are already linked before OPT_DESIGN.
set retire_destinations [get_cells -quiet -hierarchical -filter {NAME =~ *retired_meta_reg*}]
if {![llength $retire_destinations]} {error "FIFO retirement synchronizer destinations missing"}
set retire_sources {}
set retire_rows {}
set retire_clocks {}
foreach destination $retire_destinations {
    if {![get_property ASYNC_REG $destination]} {error "retirement destination lacks ASYNC_REG: $destination"}
    set data_pins [get_pins -quiet -of_objects $destination -filter {REF_PIN_NAME == D}]
    set nets [get_nets -quiet -segments -of_objects $data_pins]
    set drivers [get_pins -quiet -leaf -of_objects $nets -filter {DIRECTION == OUT}]
    set source [get_cells -quiet -of_objects $drivers]
    # The Gray MSB may share its binary-counter flip-flop after equivalent
    # register merging. Trace every actual D driver instead of omitting it.
    if {[llength $source]!=1 || ![string match FD* [get_property REF_NAME $source]] ||
        ![string match {*retired*reg*} $source]} {
        error "retirement Gray input is not a registered counter bit: $destination -> $source"
    }
    set source_clocks [get_clocks -quiet -of_objects [get_pins -quiet -of_objects $source -filter {REF_PIN_NAME == C}]]
    set destination_clocks [get_clocks -quiet -of_objects [get_pins -quiet -of_objects $destination -filter {REF_PIN_NAME == C}]]
    if {[llength $source_clocks]!=1 || [llength $destination_clocks]!=1} {
        error "retirement source/destination clock missing or ambiguous: $source -> $destination"
    }
    lappend retire_sources $source
    lappend retire_clocks {*}$source_clocks {*}$destination_clocks
    lappend retire_rows [list $source $destination source_clock $source_clocks destination_clock $destination_clocks]
}
set retire_sources [lsort -unique $retire_sources]
set retire_period 1.0e30
foreach clock [lsort -unique $retire_clocks] {
    # Sorting a collection produces Tcl names, not native Vivado objects.
    # Resolve by exact NAME so clocks containing brackets remain literal.
    set clock_object [get_clocks -quiet -filter [format {NAME == "%s"} $clock]]
    if {[llength $clock_object]!=1} {error "retirement clock could not be resolved: $clock"}
    set period [get_property PERIOD $clock_object]
    if {![string is double -strict $period] || $period<=0} {error "invalid retirement clock period: $clock"}
    set retire_period [expr {min($retire_period,$period)}]
}
# Both domains bound skew, consistent with the vendor's Gray CDC constraints.
set_bus_skew $retire_period -from $retire_sources -to $retire_destinations
set retire_proof [open current_fifo_retirement_binding.rpt w]
puts $retire_proof [list PASS bits [llength $retire_destinations] source_registers [llength $retire_sources] requirement_ns $retire_period]
foreach row $retire_rows {puts $retire_proof $row}
close $retire_proof
puts "T510_FIFO_RETIREMENT_BINDING_PASS bits=[llength $retire_destinations] requirement_ns=$retire_period"
