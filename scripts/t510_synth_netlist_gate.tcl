# Post-synthesis hook of the run launched by the attached GUI. The synthesis
# process already has the netlist open. Do not open it again in the GUI: its
# I/O constraint view can crash while loading the linked production design.
set current_synth_gate_root [file normalize [file join [file dirname [info script]] ..]]
set current_synth_gate_output [file normalize current-synth-gates]
file mkdir $current_synth_gate_output
set current_synth_gate_receipt [file join $current_synth_gate_output complete.txt]
file delete -force $current_synth_gate_receipt

source [file join $current_synth_gate_root scripts t510_correction_memory_check.tcl]
t510_correction_memory_check [file join $current_synth_gate_output correction-memory-mapping.rpt]
source [file join $current_synth_gate_root scripts t510_fifo_memory_check.tcl]
t510_fifo_memory_check [file join $current_synth_gate_output fifo-memory-mapping.rpt]
source [file join $current_synth_gate_root scripts t510_source_prewarm_netlist_check.tcl]
t510_source_prewarm_netlist_check $current_synth_gate_root [file join $current_synth_gate_output source-prewarm-netlist]
source [file join $current_synth_gate_root scripts t510_source_phase_netlist_check.tcl]
t510_source_phase_netlist_check $current_synth_gate_root [file join $current_synth_gate_output source-phase-netlist]

set current_synth_gate_file [open $current_synth_gate_receipt w]
puts $current_synth_gate_file {PASS correction_memory fifo_memory source_prewarm source_phase}
close $current_synth_gate_file
puts T510_SYNTH_NETLIST_GATES_PASS
