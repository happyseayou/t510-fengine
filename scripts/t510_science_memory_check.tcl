# SYNTH_DESIGN post-hook for the production tone lookup and anti-alias DSP lane.
# Invoked only by a run launched from the attached GUI's complete build queue.
set uram_count [llength [get_cells -hierarchical -filter {REF_NAME == URAM288}]]
set ff_count [llength [get_cells -hierarchical -filter {REF_NAME =~ FD*}]]
set lut_count [llength [get_cells -hierarchical -filter {REF_NAME =~ LUT*}]]
set bram36_count [llength [get_cells -hierarchical -filter {REF_NAME == RAMB36E2}]]
set bram18_count [llength [get_cells -hierarchical -filter {REF_NAME == RAMB18E2}]]
set bram_tiles [expr {$bram36_count + 0.5*$bram18_count}]
set dsp_count [llength [get_cells -hierarchical -filter {REF_NAME == DSP48E2}]]
set preadder_count 0
set adder_count 0
set adder_preg0_count 0
foreach dsp [get_cells -hierarchical -filter {REF_NAME == DSP48E2}] {
    if {[get_property AMULTSEL $dsp] eq "AD" && [get_property ADREG $dsp]==1 &&
        [get_property MREG $dsp]==1 && [get_property PREG $dsp]==1} {incr preadder_count}
    # USE_MULT identifies the ALU implementation. Vivado can keep a tree
    # stage's CE register outside this DSP (PREG=0); that does not turn its
    # ALU into a fabric adder. Numeric gates check the unchanged stage latency.
    if {[get_property USE_MULT $dsp] eq "NONE"} {
        incr adder_count
        if {[get_property PREG $dsp]==0} {incr adder_preg0_count}
    }
}
report_utilization -file science_source_ring_utilization.rpt
if {$uram_count != 0 || $ff_count > 6000 || $lut_count > 2000 || $bram_tiles < 0.5 || $bram_tiles > 2 || $dsp_count!=109 || $preadder_count!=52 || $adder_count!=56} {
    error "source/anti-alias resource mapping failed: URAM288=$uram_count FF=$ff_count LUT=$lut_count BRAM_tiles=$bram_tiles DSP=$dsp_count preadd=$preadder_count add=$adder_count"
}
set memory_proof [open science_source_ring.pass w]
puts $memory_proof [list PASS URAM288 $uram_count FF $ff_count LUT $lut_count BRAM_tiles $bram_tiles DSP $dsp_count preadd $preadder_count add $adder_count]
close $memory_proof
puts "T510_SOURCE_MEMORY_GATE_PASS URAM288=$uram_count FF=$ff_count LUT=$lut_count BRAM_tiles=$bram_tiles DSP=$dsp_count preadd=$preadder_count add=$adder_count"
puts "T510_SOURCE_ADDER_REGISTERS internal=[expr {$adder_count-$adder_preg0_count}] external=$adder_preg0_count"
