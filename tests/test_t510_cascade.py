"""Physical cascade guards must reject unsafe mappings without waivers."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

class FifoMemoryTests(unittest.TestCase):
    def run_gate(self,scenario):
        with tempfile.TemporaryDirectory() as directory:
            script='set scenario {'+scenario+'}\n'+r'''
set cells {core/u_spec_feng_input_cdc/data_fifo/gnuram_async_fifo/ram36 core/u_spec_feng_output_cdc/data_fifo/gnuram_async_fifo/ram18}
if {$scenario eq "missing_input"} {set cells [lrange $cells 1 end]}
if {$scenario eq "missing_output"} {set cells [lrange $cells 0 0]}
if {$scenario eq "missing_all"} {set cells {}}
proc get_cells args {return $::cells}
proc get_property {key cell} {
    switch $key {
        NAME {return $cell}
        REF_NAME {if {[string match *ram18 $cell]} {return RAMB18E2};return RAMB36E2}
        CASCADE_ORDER_A {
            if {$::scenario eq "cascade_a"} {return FIRST}
            return NONE
        }
        CASCADE_ORDER_B {
            if {$::scenario eq "cascade_b18" && [string match *ram18 $cell]} {return LAST}
            if {$::scenario eq "cascade_b36" && [string match *ram36 $cell]} {return FIRST}
            if {$::scenario eq "missing_property"} {return {}}
            return NONE
        }
        default {error "unexpected property: $key"}
    }
}
'''
            script+='source {'+str(ROOT/'scripts/t510_fifo_memory_check.tcl')+'}\n'
            script+='if {[catch {t510_fifo_memory_check mapping.rpt} detail]} {puts $detail;exit 1}\n'
            r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=directory)
            return r,(Path(directory)/'mapping.rpt').read_text()

    def test_both_required_fifo_domains_and_ram_types(self):
        r,report=self.run_gate('valid')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('status PASS cells 2 input_cells 1 output_cells 1',report)

    def test_dedicated_cascades_and_missing_properties_fail(self):
        for scenario in ('cascade_a','cascade_b18','cascade_b36','missing_property'):
            with self.subTest(scenario=scenario):
                r,report=self.run_gate(scenario)
                self.assertNotEqual(r.returncode,0)
                self.assertIn('cascades',report)

    def test_empty_or_partial_hierarchy_cannot_pass(self):
        for scenario in ('missing_input','missing_output','missing_all'):
            with self.subTest(scenario=scenario):
                r,report=self.run_gate(scenario)
                self.assertNotEqual(r.returncode,0)
                self.assertIn('FIFO RAM missing',report)


class CascadeDrcTests(unittest.TestCase):
    def run_check(self,scenario,hook=False):
        with tempfile.TemporaryDirectory() as directory:
            script='set scenario {'+scenario+'}\n'+r'''
proc get_drc_checks args {
    if {$::scenario eq "missing"} {return {}}
    if {$::scenario eq "ambiguous"} {return {CASC-31 CASC-31}}
    return CASC-31
}
proc get_property {key object} {
    if {$key eq "IS_ENABLED"} {return [expr {$::scenario ne "disabled"}]}
    if {$key eq "SEVERITY"} {if {$::scenario eq "downgraded"} {return Warning};return Error}
    error "unexpected property $key"
}
proc report_drc args {
    if {[lsearch -exact $args -no_waivers]<0} {error {waivers were not disabled}}
    if {$::scenario eq "tool_error"} {error {tool DRC failure}}
    if {$::scenario eq "missing_report"} {return}
    set f [open [lindex $args end] w];puts $f {Report DRC CASC-31};close $f
}
proc get_drc_violations args {
    if {$::scenario eq "violation"} {return {CASC-31#1 CASC-31#2}}
    return {}
}
proc report_route_status args {
    set f [open [lindex $args end] w];puts $f {# of nets with routing errors : 0 :};close $f
}
proc write_checkpoint args {
    set f [open [lindex $args end] w];puts $f {preserved failed physical state};close $f
}
'''
            if hook:
                script+='if {[catch {source {'+str(ROOT/'scripts/t510_post_route_gate.tcl')+'}} detail]} {puts $detail;exit 1}\n'
                status='current_route_gate.txt'
            else:
                script+='source {'+str(ROOT/'scripts/t510_cascade_drc_check.tcl')+'}\n'
                script+='if {[catch {t510_cascade_drc_check cascade.rpt} detail]} {puts $detail;exit 1}\n'
                status='cascade.status'
            r=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=directory)
            return r,(Path(directory)/status).read_text(),(Path(directory)/'current_route_cascade_error.dcp').exists()

    def test_positive_control_runs_unwaived_rule(self):
        r,status,_=self.run_check('valid')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('PASS CASC-31 violations 0 waivers_disabled 1',status)

    def test_violations_stop_even_when_route_and_timing_are_legal(self):
        r,status,_=self.run_check('violation')
        self.assertNotEqual(r.returncode,0)
        self.assertIn('CASC-31#1',status)

    def test_rule_cannot_be_disabled_downgraded_or_skipped(self):
        for scenario in ('missing','ambiguous','disabled','downgraded','missing_report','tool_error'):
            with self.subTest(scenario=scenario):
                r,status,_=self.run_check(scenario)
                self.assertNotEqual(r.returncode,0)
                self.assertTrue(status.startswith('FAIL'))

    def test_route_hook_preserves_failure_before_post_route_optimization(self):
        r,status,preserved=self.run_check('violation',hook=True)
        self.assertNotEqual(r.returncode,0)
        self.assertIn('dedicated cascade DRC failed',status)
        self.assertTrue(preserved)

if __name__=='__main__':unittest.main()
