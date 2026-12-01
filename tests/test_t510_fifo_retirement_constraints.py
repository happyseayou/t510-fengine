"""Fail closed on missing/wrong Gray CDC bindings; exercise the real Tcl hook."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RetirementBindingTests(unittest.TestCase):
    def run_hook(self, scenario):
        with tempfile.TemporaryDirectory() as directory:
            script = 'set scenario {' + scenario + '}\n' + r'''
proc get_cells args {
    if {[lsearch -exact $args -hierarchical]>=0} {
        if {$::scenario eq "missing"} {return {}}
        return {fifo/retired_meta_reg[0] fifo/retired_meta_reg[1]}
    }
    set pin [lindex $args end]
    return [string range $pin 0 end-2]
}
proc get_property {property object} {
    switch $property {
        ASYNC_REG {return [expr {$::scenario ne "async_missing"}]}
        REF_NAME {if {$::scenario eq "combinational"} {return LUT2};return FDCE}
        PERIOD {if {$::scenario eq "bad_period"} {return 0};if {$object eq "read_clock"} {return 12.5};return 3.103}
    }
    error "unexpected property: $property"
}
proc get_pins args {
    if {[lsearch -exact $args -leaf]>=0} {return [lindex $args end-2]}
    set cell [lindex $args end-2]
    if {[lindex $args end] eq "REF_PIN_NAME == C"} {return $cell/C}
    return $cell/D
}
proc get_nets args {
    set pin [lindex $args end]
    if {[string first {[0]} $pin]>=0} {return {fifo/retired_gray_reg[0]/Q}}
    # Synthesis may merge the Gray MSB with the binary counter register.
    return {fifo/retired_reg[1]/Q}
}
proc get_clocks args {
    if {$::scenario eq "clock_missing"} {return {}}
    if {[string first retired_meta [lindex $args end]]>=0 ||
        [string first write_clock [lindex $args end]]>=0} {return write_clock}
    return read_clock
}
proc set_bus_skew args {set ::bound $args}
'''
            script += 'if {[catch {source {' + str(ROOT/'scripts/t510_fifo_retirement_constraints.tcl') + '}} detail]} {puts $detail;exit 1}\nputs $::bound\n'
            result = subprocess.run(['tclsh'], input=script, text=True,
                                    capture_output=True, cwd=directory)
            proof = Path(directory)/'current_fifo_retirement_binding.rpt'
            return result, proof.read_text() if proof.exists() else None

    def test_binds_real_drivers_including_merged_gray_msb(self):
        result, proof = self.run_hook('valid')
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn('PASS bits 2 source_registers 2 requirement_ns 3.103', proof)
        self.assertIn('retired_reg[1]', proof)
        self.assertIn('3.103 -from', result.stdout)

    def test_incomplete_or_unsafe_bindings_stop_before_optimization(self):
        for scenario in ('missing', 'combinational', 'async_missing', 'clock_missing', 'bad_period'):
            with self.subTest(scenario=scenario):
                result, proof = self.run_hook(scenario)
                self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertIsNone(proof)

    def test_xdc_has_no_unsupported_control_flow(self):
        # Vivado read_xdc supports a subset of Tcl, unlike a normal Tcl hook.
        mocks = '\n'.join('proc '+command+' args {return mock}' for command in
                          ('get_ports','get_cells','get_pins','get_clocks',
                           'set_false_path','set_clock_groups'))+'\n'
        script = r'''
rename proc define_proc
foreach command {if for while foreach} {
    rename $command _original_$command
    define_proc $command args {error "control flow is unsupported in XDC"}
}
'''
        for extra, expected in (('', 0), ('\nif {1} {set silently_skipped 1}', 1)):
            with self.subTest(extra=extra):
                body = 'source {'+str(ROOT/'xdc/cdc_exceptions.xdc')+'}'+extra
                commands = script+'set result [catch {'+body+'} detail]\nputs $detail\nexit $result\n'
                result = subprocess.run(['tclsh'], input=mocks+commands, text=True, capture_output=True)
                self.assertEqual(result.returncode, expected, result.stdout+result.stderr)
