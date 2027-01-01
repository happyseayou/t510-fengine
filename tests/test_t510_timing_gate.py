"""Exercise the exact Tcl pre-bitstream report parser without running Vivado."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
HEADER='WNS(ns) TNS(ns) TNS Failing Endpoints TNS Total Endpoints WHS(ns) THS(ns) THS Failing Endpoints THS Total Endpoints WPWS(ns) TPWS(ns) TPWS Failing Endpoints TPWS Total Endpoints'
CASCADE_CLEAR=r'''
proc get_drc_checks args {return CASC-31}
proc get_drc_violations args {return {}}
proc report_drc args {set f [open [lindex $args end] w];puts $f {DRC completed};close $f}
if {[llength [info commands get_property]]} {rename get_property timing_test_property}
proc get_property {key object} {
    if {$object eq "CASC-31"} {
        if {$key eq "IS_ENABLED"} {return 1}
        if {$key eq "SEVERITY"} {return Error}
        error "unexpected DRC property $key"
    }
    return [timing_test_property $key $object]
}
'''
class TimingGateTests(unittest.TestCase):
    def test_packing_profile_overrides_performance_defaults_and_keeps_gates(self):
        script = r'''
proc get_runs {run} {return $run}
proc get_property {key run} {return {}}
proc set_property {key value run} {
    global props
    if {$key eq "strategy"} {
        set props($run,STEPS.PLACE_DESIGN.ARGS.DIRECTIVE) WLDrivenBlockPlacement
    } elseif {$key eq "-dict"} {
        foreach {k v} $value {set props($run,$k) $v}
    } else {set props($run,$key) $value}
}
set props(synth_1,STEPS.SYNTH_DESIGN.ARGS.KEEP_EQUIVALENT_REGISTERS) true
if {[catch {
    source scripts/t510_timing_closure.tcl
    foreach {key expected} {
        synth_1,STEPS.SYNTH_DESIGN.ARGS.KEEP_EQUIVALENT_REGISTERS false
        synth_1,STEPS.SYNTH_DESIGN.ARGS.NO_LC true
        impl_1,STEPS.OPT_DESIGN.ARGS.DIRECTIVE ExploreArea
        impl_1,STEPS.PLACE_DESIGN.ARGS.DIRECTIVE Explore
        impl_1,STEPS.PLACE_DESIGN.TCL.POST t510_placed_resource_gate.tcl
        impl_1,STEPS.PHYS_OPT_DESIGN.ARGS.DIRECTIVE AggressiveFanoutOpt
        impl_1,STEPS.ROUTE_DESIGN.TCL.POST t510_post_route_gate.tcl
        impl_1,STEPS.WRITE_BITSTREAM.TCL.PRE t510_pre_bitstream_gate.tcl
    } {
        if {[file tail $props($key)] ne $expected} {error "unexpected $key = $props($key)"}
    }
} reason]} {puts stderr $reason; exit 1}
'''
        result = subprocess.run(['tclsh'], cwd=ROOT, input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_absolute_model_partition_uses_real_state_and_rejects_bad_clocks(self):
        cases=[(64,32,'adc',12.5),(0,32,'adc',12.5),(63,32,'adc',12.5),
               (64,31,'adc',12.5),(64,32,'other',12.5),(64,32,'other',3.103),
               (64,32,'',12.5)]
        for count,urams,clock,period in cases:
            with self.subTest(count=count,urams=urams,clock=clock,period=period),tempfile.TemporaryDirectory() as temp:
                script=f'set count {count};set urams {urams};set model_clock {{{clock}}};set period {period}\n'+r'''
proc get_cells args {
 if {[string first URAM288 $args]>=0} {return [lrepeat $::urams uram]}
 if {[string first origin_sample0_reg $args]>=0} {return {}}
 if {[string first u_science_model $args]>=0} {return [lrepeat $::count model_state]}
 if {[string first RAMB36E2 $args]>=0} {return [lrepeat 128 ram]}
 return {}
}
proc get_pins args {return [lindex $args [expr {[lsearch -exact $args -of_objects]+1}]]}
proc get_clocks args {
 if {[lindex $args end] eq "model_state"} {return $::model_clock}
 return adc
}
proc get_property {key object} {if {$object eq "adc"} {return 12.5};return $::period}
proc write_checkpoint args {set f [open [lindex $args end] w];puts $f evidence;close $f}
'''
                script+='if {[catch {source {'+str(ROOT/'scripts/t510_receive_partition_gate.tcl')+'}} detail]} {puts $detail;exit 1}\n'
                result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
                failed=count<64 or urams!=32 or clock!='adc' or period!=12.5
                self.assertEqual(result.returncode!=0,failed,result.stdout+result.stderr)
                self.assertEqual((Path(temp)/'current_placed_resource_error.dcp').exists(),failed)
                if not failed:
                    report=(Path(temp)/'current_receive_partition.rpt').read_text()
                    self.assertIn('model_state_registers 64',report)
                    self.assertIn('coarse_clocks adc model_clocks adc',report)

    def test_placed_budget_preserves_failed_placement_without_relaxing_limit(self):
        for used in (44966,45186,45187,45920):
            with self.subTest(used=used), tempfile.TemporaryDirectory() as temp:
                script='''
proc report_utilization args {return {| CLB | USED | 0 | 0 | 53160 | 0 |}}
proc report_design_analysis args {}
proc report_timing args {}
proc get_pins args {return pins}
proc get_clocks args {return receive_clock}
proc get_cells args {
    if {[string first u_correction_delay $args]>=0} {return [lrepeat 32 uram]}
    if {[string first u_science_model $args]>=0} {return [lrepeat 64 model_state]}
    if {[string first u_spec_feng_input_cdc $args]>=0} {
        if {[string first RAMB36E2 $args]>=0} {return [lrepeat 128 ram]}
        return {}
    }
    if {[string first u_spec_feng_output_cdc $args]>=0} {
        if {[string first RAMB36E2 $args]>=0} {return [lrepeat 132 ram]}
        return {}
    }
    if {[string first RAMB36E2 $args]>=0} {return [lrepeat 4 ram]}
    return {}
}
proc get_property {key cell} {if {$key eq "PERIOD"} {return 12.5}; return [expr {$key eq "DOB_REG"}]}
proc write_checkpoint args {
    set f [open [lindex $args end] w];puts $f {placed evidence};close $f
}
'''.replace('USED',str(used))
                script+=CASCADE_CLEAR
                script+='if {[catch {source {'+str(ROOT/'scripts/t510_placed_resource_gate.tcl')+'}} detail]} {puts $detail; exit 1}\n'
                r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
                failed=used>45186
                self.assertEqual(r.returncode!=0,failed,r.stdout+r.stderr)
                self.assertEqual((Path(temp)/'current_placed_resource_error.dcp').exists(),failed)
                self.assertIn(str(used),(Path(temp)/'current_placed_utilization.rpt').read_text())
                if failed:self.assertIn('85% placement budget',r.stdout)

    def test_placed_model_ram_requires_registered_banks(self):
        for count,registered in ((4,1),(3,1),(4,0)):
            with self.subTest(count=count,registered=registered), tempfile.TemporaryDirectory() as temp:
                script=f'set banks {count};set registered {registered}\n'+'''
proc report_utilization args {return {| CLB | 43000 | 0 | 0 | 53160 | 0 |}}
proc report_design_analysis args {}
proc report_timing args {}
proc get_pins args {return pins}
proc get_clocks args {return receive_clock}
proc get_cells args {
    if {[string first u_correction_delay $args]>=0} {return [lrepeat 32 uram]}
    if {[string first u_science_model $args]>=0} {return [lrepeat 64 model_state]}
    if {[string first u_spec_feng_input_cdc $args]>=0} {
        if {[string first RAMB36E2 $args]>=0} {return [lrepeat 128 ram]}
        return {}
    }
    if {[string first u_spec_feng_output_cdc $args]>=0} {
        if {[string first RAMB36E2 $args]>=0} {return [lrepeat 132 ram]}
        return {}
    }
    if {[string first RAMB36E2 $args]>=0} {return [lrepeat $::banks ram]}
    return {}
}
proc get_property {key cell} {if {$key eq "PERIOD"} {return 12.5}; return [expr {$key eq "DOB_REG" && $::registered}]}
proc write_checkpoint args {set f [open [lindex $args end] w];puts $f evidence;close $f}
'''
                script+=CASCADE_CLEAR
                script+='if {[catch {source {'+str(ROOT/'scripts/t510_placed_resource_gate.tcl')+'}} detail]} {puts $detail; exit 1}\n'
                r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
                failed=count!=4 or not registered
                self.assertEqual(r.returncode!=0,failed,r.stdout+r.stderr)
                self.assertEqual((Path(temp)/'current_placed_resource_error.dcp').exists(),failed)
                self.assertEqual(len((Path(temp)/'current_model_memory_mapping.rpt').read_text().splitlines()),count*(1 if failed else 2))
                if failed:self.assertIn('4 registered BRAM banks',r.stdout)

    def test_output_descriptor_mapping_requires_real_memory_reduction(self):
        for tiles in (0,132,144,145,192):
            with self.subTest(tiles=tiles), tempfile.TemporaryDirectory() as temp:
                script=f'set output_tiles {tiles}\n'+'''
proc report_utilization args {return {| CLB | 43000 | 0 | 0 | 53160 | 0 |}}
proc report_design_analysis args {}
proc report_timing args {}
proc get_pins args {return pins}
proc get_clocks args {return receive_clock}
proc get_cells args {
    if {[string first u_correction_delay $args]>=0} {return [lrepeat 32 uram]}
    if {[string first u_science_model $args]>=0} {return [lrepeat 64 model_state]}
    if {[string first u_spec_feng_input_cdc $args]>=0} {
        if {[string first RAMB36E2 $args]>=0} {return [lrepeat 128 ram]}
        return {}
    }
    if {[string first RAMB36E2 $args]<0} {return {}}
    if {[string first u_spec_feng_output_cdc $args]>=0} {return [lrepeat $::output_tiles ram]}
    return [lrepeat 4 ram]
}
proc get_property {key cell} {if {$key eq "PERIOD"} {return 12.5}; return [expr {$key eq "DOB_REG"}]}
proc write_checkpoint args {set f [open [lindex $args end] w];puts $f evidence;close $f}
'''
                script+=CASCADE_CLEAR
                script+='if {[catch {source {'+str(ROOT/'scripts/t510_placed_resource_gate.tcl')+'}} detail]} {puts $detail; exit 1}\n'
                r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
                failed=tiles==0 or tiles>144
                self.assertEqual(r.returncode!=0,failed,r.stdout+r.stderr)
                self.assertEqual((Path(temp)/'current_placed_resource_error.dcp').exists(),failed)
                if failed:self.assertIn('split output descriptor FIFO',r.stdout)

    def test_receive_partition_rejects_wrong_domain_or_wide_fifo(self):
        for period,tiles in ((12.5,128),(3.103,128),(12.5,272),(12.5,0)):
            with self.subTest(period=period,tiles=tiles), tempfile.TemporaryDirectory() as temp:
                script=f"set period {period};set tiles {tiles}\n"+'''
proc get_cells args {
 if {[string first URAM288 $args]>=0} {return [lrepeat 32 uram]}
 if {[string first u_science_model $args]>=0} {return [lrepeat 64 model_state]}
 if {[string first RAMB36E2 $args]>=0} {return [lrepeat $::tiles ram]}
 return {}
}
proc get_pins args {return pins}
proc get_clocks args {return clock}
proc get_property args {return $::period}
proc write_checkpoint args {set f [open [lindex $args end] w];puts $f evidence;close $f}
'''
                script+='if {[catch {source {'+str(ROOT/'scripts/t510_receive_partition_gate.tcl')+'}} detail]} {puts $detail;exit 1}\n'
                r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
                failed=period!=12.5 or tiles==0 or tiles>136
                self.assertEqual(r.returncode!=0,failed,r.stdout+r.stderr)
                self.assertEqual((Path(temp)/'current_placed_resource_error.dcp').exists(),failed)

    def post_route_hook(self, count):
        with tempfile.TemporaryDirectory() as temp:
            text='incomplete report' if count is None else '# of nets with routing errors.......... : '+str(count)+' :'
            script='proc report_route_status args {set f [open [lindex $args end] w]; puts $f {'+text+'}; close $f}\n'
            script+=CASCADE_CLEAR
            script+='if {[catch {source {'+str(ROOT/'scripts/t510_post_route_gate.tcl')+'}} detail]} {puts $detail; exit 1}\n'
            r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
            return r,(Path(temp)/'current_route_gate.txt').read_text()
    def test_post_route_gate_accepts_only_legal_routing(self):
        r,status=self.post_route_hook(0)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertTrue(status.startswith('PASS'))
    def test_post_route_gate_stops_the_observed_conflict_count(self):
        r,status=self.post_route_hook(32159)
        self.assertNotEqual(r.returncode,0);self.assertIn('32159',status)
    def test_post_route_gate_rejects_missing_report_count(self):
        r,status=self.post_route_hook(None)
        self.assertNotEqual(r.returncode,0);self.assertIn('missing',status)
    def hook(self, exact_bad=False, route_errors=0, skew_violation=False):
        with tempfile.TemporaryDirectory() as temp:
            script='set report {'+HEADER+'\n0.010 0.000 0 100 0.010 0.000 0 100 0.010 0.000 0 100\n}\n'
            script+='proc report_timing_summary args {set f [open [lindex $args end] w]; puts $f $::report; close $f}\n'
            script+='proc report_route_status args {set f [open [lindex $args end] w]; puts $f {# of nets with routing errors.......... : '+str(route_errors)+' :}; close $f}\n'
            skew='retired_gray_reg retired_meta_reg\nSlack ('+('VIOLATED' if skew_violation else 'MET')+') : '+('-0.000' if skew_violation else '0.500')+'ns'
            script+='proc report_bus_skew args {set f [open [lindex $args end] w];puts $f {'+skew+'};close $f}\n'
            script+='proc get_timing_paths args {return {'+('bad_path' if exact_bad else '')+'}}\n'
            script+='proc get_property args {return -0.000001}\n'
            script+=CASCADE_CLEAR
            script+='if {[catch {source {'+str(ROOT/'scripts/t510_pre_bitstream_gate.tcl')+'}} detail]} {puts $detail; exit 1}\n'
            r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
            return r,(Path(temp)/'current_pre_bitstream_gate.txt').read_text()
    def test_full_hook_positive_control(self):
        r,status=self.hook();self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertTrue(status.startswith('PASS'))
    def test_full_hook_exact_sub_precision_failure(self):
        r,status=self.hook(exact_bad=True);self.assertNotEqual(r.returncode,0);self.assertIn('negative exact',status)
    def test_full_hook_route_error(self):
        r,status=self.hook(route_errors=1);self.assertNotEqual(r.returncode,0);self.assertIn('routing errors',status)
    def test_full_hook_rejects_bus_skew_violation(self):
        r,status=self.hook(skew_violation=True)
        self.assertNotEqual(r.returncode,0);self.assertIn('bus skew violation',status)
    def test_bus_skew_evidence_cannot_be_omitted(self):
        for report in ('', 'Slack (MET) : 0.500ns',
                       'retired_gray_reg retired_meta_reg Slack (VIOLATED) : -0.000ns'):
            with self.subTest(report=report):
                script='source {'+str(ROOT/'scripts/t510_timing_gate_common.tcl')+'}\n'
                script+='if {[catch {::t510_timing_gate::parse_bus_skew {'+report+'}} detail]} {puts $detail;exit 1}\n'
                result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True)
                self.assertNotEqual(result.returncode,0)
    def parse(self,row):
        script='source {'+str(ROOT/'scripts/t510_timing_gate_common.tcl')+'}\n'
        script+='if {[catch {::t510_timing_gate::parse_summary {'+HEADER+'\n------- -------\n'+row+'\n}} detail]} {puts "FAIL $detail"; exit 1}\nputs "PASS $detail"\n'
        return subprocess.run(['tclsh'],input=script,text=True,capture_output=True)
    def test_positive_timing_passes(self):
        r=self.parse('0.050 0.000 0 453719 0.009 0.000 0 453719 0.052 0.000 0 196993');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_actual_negative_slack_failure_rejected(self):
        r=self.parse('-0.195 -27.846 603 453719 0.009 0.000 0 453719 0.052 0.000 0 196993');self.assertNotEqual(r.returncode,0);self.assertIn('WNS=-0.195',r.stdout)
    def test_rounded_zero_setup_failure_rejected(self):
        self.assertNotEqual(self.parse('-0.000 -0.000 1 100 0.010 0.000 0 100 0.010 0.000 0 100').returncode,0)
    def test_hold_failure_rejected(self):
        self.assertNotEqual(self.parse('0.010 0.000 0 100 -0.005 -0.005 1 100 0.010 0.000 0 100').returncode,0)
    def test_pulse_width_failure_rejected(self):
        self.assertNotEqual(self.parse('0.010 0.000 0 100 0.010 0.000 0 100 -0.005 -0.005 1 100').returncode,0)
    def test_missing_or_malformed_summary_rejected(self):
        for row in ('','NA 0 0 100 0 0 0 100 0 0 0 100','0 0 0'):
            with self.subTest(row=row):self.assertNotEqual(self.parse(row).returncode,0)
class ScienceResourceGateTests(unittest.TestCase):
    def resource_hook(self,dsp,pread=52,add=56,external_registers=4,guard_count=1,guard_failure=False):
        with tempfile.TemporaryDirectory() as temp:
            vendor=Path(temp)/'vivado'
            (vendor/'data/verilog/src/unisims').mkdir(parents=True)
            script='set ::test_vivado {'+str(vendor/'bin/vivado')+'}\n'
            script+='set ::guard_count '+str(guard_count)+'\nset ::guard_failure '+str(int(guard_failure))+'\nset ::guard_checked 0\n'
            script+='set ::dsp_count '+str(dsp)+'\nset ::pread_count '+str(pread)+'\nset ::add_count '+str(add)+'\nset ::external_count '+str(external_registers)+'\n'+r'''
proc get_cells {args} {
    set filter [lindex $args end]
    if {[string first science_source_delay_guard $filter]>=0} {return [lrepeat $::guard_count guard]}
    foreach {name count} {URAM288 0 RAMB36E2 0 RAMB18E2 1} {
        if {[string first $name $filter]>=0} {return [lrepeat $count $name]}
    }
    if {[string first DSP48E2 $filter]>=0} {set cells {};for {set i 0} {$i<$::dsp_count} {incr i} {lappend cells $i};return $cells}
    return {}
}
proc get_property {key cell} {
    if {$key eq "AMULTSEL"} {return [expr {$cell<$::pread_count ? "AD" : "A"}]}
    if {$key eq "USE_MULT"} {return [expr {$cell>=$::pread_count && $cell<$::pread_count+$::add_count ? "NONE" : "MULTIPLY"}]}
    if {$key eq "PREG" && $cell>=$::pread_count && $cell<$::pread_count+$::external_count} {return 0}
    return 1
}
proc report_utilization {args} {}
proc write_verilog {args} {
    set f [open [lindex $args end] w];puts $f {// mapped witness fixture};close $f
}
rename info test_info
proc info {command args} {
    if {$command eq "nameofexecutable"} {return $::test_vivado}
    tailcall test_info $command {*}$args
}
proc exec {args} {
    set checker [lsearch -glob $args */t510_source_guard_check.py]
    if {$checker<0 || [lsearch -exact $args --netlist]<0 || [lsearch -exact $args --vivado]<0} {
        error "unexpected mapped guard invocation: $args"
    }
    set ::guard_checked 1
    if {$::guard_failure} {error "mapped guard vector mismatch"}
}
'''
            script+='if {[catch {source {'+str(ROOT/'scripts/t510_science_memory_check.tcl')+'}} detail]} {puts $detail; exit 1}\n'
            script+='if {!$::guard_checked} {puts {mapped guard check skipped};exit 1}\n'
            result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=temp)
            proof=Path(temp)/'science_source_ring.pass'
            return result,proof.read_text() if proof.exists() else None
    def test_production_dsp_mapping_is_required(self):
        result,proof=self.resource_hook(109)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('DSP 109 preadd 52 add 56',proof)
        self.assertIn('T510_SOURCE_DELAY_GUARD_MAPPED_PASS',result.stdout)

    def test_missing_or_ambiguous_guard_cannot_publish_memory_proof(self):
        for count in (0,2):
            with self.subTest(count=count):
                result,proof=self.resource_hook(109,guard_count=count)
                self.assertNotEqual(result.returncode,0)
                self.assertIn('source delay guard mapping witness missing',result.stdout)
                self.assertIsNone(proof)

    def test_mapped_guard_failure_cannot_publish_memory_proof(self):
        result,proof=self.resource_hook(109,guard_failure=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('mapped guard vector mismatch',result.stdout)
        self.assertIsNone(proof)

    def test_adder_classification_does_not_depend_on_register_packing(self):
        for external in (0,4,56):
            with self.subTest(external_registers=external):
                result,proof=self.resource_hook(109,external_registers=external)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn('add 56',proof)
    def test_fabric_fallback_cannot_pass_resource_gate(self):
        result,proof=self.resource_hook(0)
        self.assertNotEqual(result.returncode,0)
        self.assertIsNone(proof)
    def test_dsp_count_alone_does_not_prove_internal_preadders(self):
        result,proof=self.resource_hook(109,pread=0)
        self.assertNotEqual(result.returncode,0)
        self.assertIsNone(proof)

    def test_product_dsps_alone_do_not_prove_adder_tree_offload(self):
        result,proof=self.resource_hook(109,add=0)
        self.assertNotEqual(result.returncode,0)
        self.assertIsNone(proof)


if __name__=='__main__':unittest.main()
