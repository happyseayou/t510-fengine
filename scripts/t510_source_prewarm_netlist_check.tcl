# Called by the attached GUI after production synthesis, before implementation.
proc t510_prewarm_json {s} {
    return "\"[string map [list \\ \\\\ \" \\\" \n \\n \r \\r \t \\t] $s]\""
}
proc t510_export_source_cone {targets output} {
    file mkdir $output
    set cells {}
    set outputs {}
    set driver_fields {}
    dict for {name path} $targets {
        set target [get_pins -quiet $path]
        if {[llength $target]!=1} {error "source register missing: $path"}
        set drivers [get_pins -quiet -leaf -of_objects [get_nets -segments -of_objects $target] -filter {DIRECTION == OUT}]
        if {[llength $drivers]!=1} {error "source register driver is not unique: $path"}
        dict set outputs $name $drivers
        lappend driver_fields "[t510_prewarm_json $name]:[t510_prewarm_json $drivers]"
        set cells [concat $cells [all_fanin -flat -only_cells -to $target]]
    }
    set cells [lsort -unique $cells]
    set f [open [file join $output target.json] w]
    set fault_field ""
    if {[dict exists $outputs fault]} {set fault_field "\"driver\":[t510_prewarm_json [dict get $outputs fault]],"}
    puts $f "\{$fault_field\"drivers\":\{[join $driver_fields ,]\}\}"
    close $f
    set cache [dict create]
    set f [open [file join $output cone.jsonl] w]
    foreach c $cells {
        set ref [get_property REF_NAME $c]
        set seq [get_property IS_SEQUENTIAL $c]
        set init ""
        if {$seq || [string match LUT* $ref]} {set init [get_property INIT $c]}
        set kind ""
        if {$ref eq "CARRY8"} {set kind [get_property CARRY_TYPE $c]}
        set inputs {}
        if {!$seq} {
            foreach p [get_pins -of_objects $c -filter {DIRECTION == IN}] {
                set local_net [get_nets -quiet -of_objects $p]
                if {![dict exists $cache $local_net]} {
                    set d [get_pins -quiet -leaf -of_objects [get_nets -quiet -segments -of_objects $p] -filter {DIRECTION == OUT}]
                    if {[llength $d]>1} {close $f;error "multiple drivers for $p"}
                    dict set cache $local_net $d
                }
                lappend inputs "[t510_prewarm_json [get_property REF_PIN_NAME $p]]:[t510_prewarm_json [dict get $cache $local_net]]"
            }
        }
        puts $f "\{\"name\":[t510_prewarm_json $c],\"ref\":[t510_prewarm_json $ref],\"sequential\":$seq,\"init\":[t510_prewarm_json $init],\"carry_type\":[t510_prewarm_json $kind],\"inputs\":\{[join $inputs ,]\}\}"
    }
    close $f
    return [llength $cells]
}
proc t510_source_prewarm_netlist_check {root output} {
    set count [t510_export_source_cone [dict create fault u_science_source_controller/producer/fault_reg/D] $output]
    exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH /usr/bin/python3 \
        [file join $root scripts t510_source_prewarm_netlist_check.py] --directory $output
    puts "T510_SOURCE_PREWARM_PRODUCTION_NETLIST_PASS cells=$count"
}
