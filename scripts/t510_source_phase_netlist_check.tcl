proc t510_source_phase_netlist_check {root output} {
    set targets [dict create]
    for {set channel 0} {$channel<8} {incr channel} {
        for {set sample 0} {$sample<4} {incr sample} {
            for {set bit 60} {$bit<64} {incr bit} {
                dict set targets "$channel/$sample/$bit" [format {u_science_source_controller/producer/INPUT_LANE[%d].SUBSAMPLE[%d].carrier_reg[%d]/D} $channel $sample $bit]
            }
        }
    }
    set count [t510_export_source_cone $targets $output]
    exec /usr/bin/env -u PYTHONHOME -u PYTHONPATH -u LD_LIBRARY_PATH /usr/bin/python3 \
        [file join $root scripts t510_source_phase_netlist_check.py] --directory $output
    puts "T510_SOURCE_PHASE_PRODUCTION_NETLIST_PASS cells=$count"
}
