"""Coefficient RAM mapping must retain both banks without dedicated cascades."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]

class CorrectionMemoryTests(unittest.TestCase):
    def gate(self,primitive='RAMB36E2',missing=False,cascade='NONE',mixed=False,
             read_width=None,write_width=None,extra=False):
        count=5 if mixed else 4 if primitive=='RAMB36E2' else 8
        width=18 if read_width is None else read_width
        cells=[f'core/u_correction_rotate/lane[{lane}].{component}_table_reg_bram_{bank}'
               for lane in range(8) for component in ('real','imag') for bank in range(count)]
        if missing:cells.pop()
        if extra:cells.append('core/u_correction_rotate/lane[0].real_table_reg_bram_extra')
        with tempfile.TemporaryDirectory() as temporary:
            report=Path(temporary)/'mapping.rpt'
            script='set cells {'+' '.join(cells)+'}\n'
            script+='set reference '+primitive+'\nset cascade '+cascade+'\n'
            script+=f'set mixed {int(mixed)}\nset width {width}\n'
            script+=f'set write_width {width if write_width is None else write_width}\n'
            script+="""
proc get_cells args {return $::cells}
proc get_property {property cell} {
    switch -- $property {
        NAME {return $cell}
        REF_NAME {
            if {$::mixed && [string match *_4 $cell]} {return RAMB18E2}
            return $::reference
        }
        READ_WIDTH_B - WRITE_WIDTH_A {
            if {$::mixed} {
                if {[string match *_4 $cell]} {return 2}
                return 4
            }
            if {$property eq "WRITE_WIDTH_A"} {return $::write_width}
            return $::width
        }
        CASCADE_ORDER_A {return NONE}
        CASCADE_ORDER_B {
            if {$cell eq [lindex $::cells 0]} {return $::cascade}
            return NONE
        }
        default {error "unexpected property"}
    }
}
"""
            script+='source {'+str(ROOT/'scripts/t510_correction_memory_check.tcl')+'}\n'
            script+='if {[catch {t510_correction_memory_check {'+str(report)+'}} detail]} {puts $detail;exit 1}\n'
            result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True)
            return result,report.read_text() if report.exists() else ''

    def test_all_sixteen_tables_accept_noncascaded_block_ram(self):
        for primitive in ('RAMB36E2','RAMB18E2'):
            with self.subTest(primitive=primitive):
                result,report=self.gate(primitive=primitive)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertTrue(report.startswith('status PASS tables 16'))

    def test_partial_table_cannot_pass(self):
        result,report=self.gate(missing=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('147456 usable bits',report)
        self.assertTrue(report.startswith('status FAIL'))

    def test_dedicated_cascade_is_rejected_before_implementation(self):
        for primitive in ('RAMB36E2','RAMB18E2'):
            for cascade in ('FIRST','MIDDLE','LAST',''):
                with self.subTest(primitive=primitive,cascade=cascade):
                    result,report=self.gate(primitive=primitive,cascade='{'+cascade+'}')
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn('cascades',report)
                    self.assertTrue(report.startswith('status FAIL'))

    def test_actual_width_sliced_mapping_preserves_both_banks(self):
        result,report=self.gate(mixed=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('tiles 72.0',report)
        self.assertIn('depth 8192 usable_bits 32768',report)
        self.assertIn('depth 8192 usable_bits 16384',report)
        result,report=self.gate(mixed=True,missing=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('147456 usable bits',report)

    def test_nominal_tiles_do_not_substitute_for_usable_capacity(self):
        result,report=self.gate(read_width=4)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('147456 usable bits',report)
        for options in ({'write_width':9},{'read_width':0},{'extra':True}):
            with self.subTest(options=options):
                result,report=self.gate(**options)
                self.assertNotEqual(result.returncode,0)

if __name__=='__main__':unittest.main()
