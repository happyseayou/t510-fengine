"""Numerical gates for the deterministic DAC source; no hardware access."""
import math
from pathlib import Path
import unittest

import numpy as np
from scipy.signal import freqz
from python import t510_science_source as src


class ScienceSourceNumerics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fir, cls.frac, cls.sine = src.design_coefficients()

    def test_prbs_chunk_continuity_and_seed_contract(self):
        whole, final = src.prbs63(src.SEED_I, 10000)
        first, state = src.prbs63(src.SEED_I, 4000)
        tail, split_final = src.prbs63(state, 6000)
        self.assertEqual(whole, first+tail)
        self.assertEqual(final, split_final)
        other, _ = src.prbs63(src.SEED_Q, 10000)
        self.assertLess(abs(float(np.mean(np.array(whole)*other))), .05)
        with self.assertRaises(ValueError):
            src.prbs63(0, 4)

    def test_quantized_fir_response_and_rms(self):
        self.assertTrue(np.array_equal(self.fir, self.fir[::-1]))
        h = self.fir/(1 << src.FIR_Q)
        self.assertAlmostEqual(math.sqrt(2*float(np.dot(h,h))), 512, delta=.001)
        f, response = freqz(h, worN=32768, fs=src.FS)
        db = 20*np.log10(np.maximum(np.abs(response)/np.abs(response[0]), 1e-20))
        self.assertLess(np.ptp(db[f<=36e6]), .01)
        self.assertLess(float(db[f>=44e6].max()), -75)
        # This bound proves narrowing the shared filtered samples to i16 is safe.
        self.assertLess(float(np.abs(h).sum())+.5, 32767)

    def test_fraction_table_dc_and_band_error(self):
        self.assertTrue(np.all(self.frac.sum(axis=1)==65536))
        frequencies = np.linspace(-40e6, 40e6, 65)
        k = np.arange(16)
        for phase in range(0,4096,73):
            actual = np.exp(-2j*np.pi*frequencies[:,None]*k/src.FS) @ (self.frac[phase]/65536)
            ideal = np.exp(-2j*np.pi*frequencies*(7-phase/4096)/src.FS)
            error = actual/ideal
            self.assertLess(np.max(np.abs(np.angle(error,deg=True))), .1)
            self.assertLess(np.max(np.abs(20*np.log10(np.abs(error)))), .02)

    def test_packed_rom_preserves_every_legacy_quantized_coefficient(self):
        root=Path(__file__).resolve().parents[1]/'rtl'
        legacy=[int(line,16) for line in (root/'science_source_fraction.mem').read_text().splitlines()]
        words=[int(line,16) for line in (root/'science_source_fraction_wide.mem').read_text().splitlines()]
        self.assertEqual(len(legacy),4096*16)
        self.assertEqual(len(words),4096)
        expected=(self.frac.ravel() & ((1<<18)-1)).tolist()
        self.assertEqual(legacy,expected)
        unpacked=[(word>>(18*tap)) & ((1<<18)-1) for word in words for tap in range(16)]
        self.assertEqual(unpacked,legacy)

    def test_tone_phase_matches_independent_float(self):
        for d in [-4095,-4.25,-.5001,0,.4999,3.25,4095]:
            dq=src.round_away(d*(1<<48))
            for phase in [0,1<<62,1<<63,(1<<64)-1]:
                for n in range(16):
                    fixed=src.rotate_fixed(512,0,src.source_phase(n,dq,phase),self.sine)
                    floating=src.floating_tone(n,dq/(1<<48),phase/(1<<64))
                    self.assertLess(abs(complex(*fixed[:2])-floating),1.0)
                    self.assertEqual(fixed[2],0)

    def test_quarter_sine_is_exact_for_all_lut_addresses(self):
        for phase in range(16384):
            quadrant,index=divmod(phase,4096)
            folded=4096-index if quadrant%2 else index
            magnitude=65536 if folded==4096 else int(self.sine[folded])
            self.assertEqual(int(self.sine[phase]),-magnitude if quadrant>=2 else magnitude)

    def test_round_and_saturation_endpoints(self):
        self.assertEqual(src.rounded_shift(-3,1),-2)
        self.assertEqual(src.rounded_shift(3,1),2)
        self.assertEqual(src.saturate_i16(-32768),(-32768,False))
        self.assertEqual(src.saturate_i16(32768),(32767,True))
        self.assertEqual(src.saturate_i16(-32769),(-32768,True))

    def test_full_shifted_band_deterministic_error_budget(self):
        budget=src.source_error_budget()
        self.assertEqual(budget["output_baseband_hz"],[-20_000_000,60_000_000])
        self.assertTrue(budget["pass_gate"],budget)


def compare_rtl(path: Path, wide=False, iq_mode=0, rate=False, endpoints=False):
    """Every emitted sample versus a separate sequential, integer Python model."""
    fir,frac,sine=src.design_coefficients()
    rows=[]
    for line in path.read_text().splitlines():
        tick,epoch,hexdata=line.split()
        rows.append((int(tick),int(epoch),int(hexdata,16)))
    if not rows:
        raise AssertionError("RTL did not emit a valid waveform")
    end=rows[-1][0]+8
    if wide:
        si,_=src.prbs63(src.SEED_I,end)
        sq,_=src.prbs63(src.SEED_Q,end)
        ni=src.filter_fixed(si,fir)
        nq=src.filter_fixed(sq,fir)
    compared=0
    def expected(n,ch):
        d0=(ch-4)*0x0001400000000000
        dr=0 if wide else (ch-3)*0x0000000100000000
        if wide and rate:dr=(ch-3)*0x0000000100000000
        if endpoints:
            d0=int([-4095,-4094.75,-4.25,-.25,.25,3.75,4094.75,4095][ch]*(1<<48))
            dr=0
        p0=ch*0x1000000000000000
        pr=(ch-2)*0x0000010000000000
        d,p=src.model_at(n,0,d0,dr,p0,pr)
        if wide:
            # Shared FIR has eight register stages before a ring write. The
            # independent ring read at capture tick n sees write index n-32.
            # Hardware shares each beat's coarse and fractional selection. It
            # explicitly invalidates beats spanning an integer change.
            interp_d=d0+(n-n%4)*dr
            i=src.interpolate_fixed(ni,n-32,interp_d,frac)
            q=src.interpolate_fixed(nq,n-32,interp_d,frac)
        else:i,q=512,0
        return src.rotate_fixed(i,q,src.source_phase(n,d,p),sine)[:2]
    for tick,epoch,bits in rows:
        if epoch!=1:raise AssertionError("wrong epoch")
        for ch in range(8):
            for sub in range(4):
                code=(bits>>(ch*128+sub*32))&0xffffffff
                actual=(np.int16(code&65535).item() if code&65535<32768 else (code&65535)-65536,
                        (code>>16) if code>>16<32768 else (code>>16)-65536)
                i,q=expected(tick+sub,ch)
                if iq_mode==2:q=-expected(tick+sub+1,ch)[1]
                if iq_mode==3:q=-expected(tick+sub-1,ch)[1]
                q=max(-32768,min(32767,q))
                if actual!=(i,q):raise AssertionError(f"tick {tick+sub} lane {ch}: actual {actual} expected {(i,q)}")
                compared+=1
    return dict(complex_samples=compared, rows=len(rows), mismatches=0)


if __name__=="__main__":unittest.main()
