"""Independent tone, interpolation, marker and emitted-sample numerical gates."""
import math,random,unittest
from pathlib import Path
import numpy as np
from python import t510_science_source as src

class ScienceSourceNumerics(unittest.TestCase):
    def test_table_identity_and_cardinals(self):
        table=src.design_coefficients()
        actual=[int(x,16) for x in (Path(__file__).resolve().parents[1]/'rtl/science_source_tone_quarter.mem').read_text().split()]
        self.assertEqual(table,actual)
        for angle,want in [(0,0),(1<<62,65536),(1<<63,0),(3<<62,-65536)]:self.assertEqual(src.sine_fixed(angle),want)
    def test_all_quarter_intervals_fraction_and_signed_rounding(self):
        maximum=0
        for q in range(4):
            for n in range(1024):
                for frac in (0,1,32768,65535):
                    p=(q<<62)|(n<<52)|(frac<<36)
                    maximum=max(maximum,abs(src.sine_fixed(p)-math.sin(2*math.pi*p/2**64)*65536))
        self.assertLess(maximum,1.1)
        self.assertEqual(src.rounded_shift(-3,1),-2)
        self.assertEqual(src.saturate_i16(-32768),(-32768,False))
        self.assertEqual(src.saturate_i16(32768),(32767,True))
    def test_tone_phase_positive_negative_frequencies_and_full_range(self):
        for f in src.FREQUENCIES:
            for d in (-4095,-4.25,-.5,0,.5,3.25,4095):
                dq=src.round_away(d*2**48)
                for p in (0,1<<62,1<<63,2**64-1):
                    for n in range(16):
                        i,q,clip=src.tone_fixed(src.source_phase(n,dq,p,f))
                        want=src.floating_tone(n,d,p/2**64,frequency_hz=f)
                        self.assertLess(abs(complex(i,q)-want),.8);self.assertEqual(clip,0)
    def test_budget_includes_final_iq16_rounding(self):
        self.assertTrue(src.source_error_budget()['pass_gate'])
        self.assertTrue(src.tone_quantization_gate(8192)['pass_gate'])
    def test_marker_period_and_unique_capture_peak(self):
        bits,state=src.prbs15(32767);self.assertEqual(state,32767)
        self.assertNotEqual(src.prbs15(32766)[1],32767)
        n=np.arange(4096);code=2*np.asarray(bits)[(n//8)]-1
        x=code*np.exp(2j*np.pi*n/16)
        sidelobes=[abs(np.vdot(x[:-k],x[k:]))/(len(x)-k) for k in range(9,513)]
        self.assertGreater(1/max(sidelobes),2)
        with self.assertRaises(ValueError):src.prbs15(1,0)

def compare_rtl(path,wide=False,iq_mode=0,rate=False,endpoints=False,frequency=0,marker=False,zero=False):
    if wide:raise AssertionError('wideband not supported')
    rows=[(int(t),int(e),int(h,16)) for t,e,h in (line.split() for line in Path(path).read_text().splitlines())]
    if not rows:raise AssertionError('no valid tone emitted')
    table=src.design_coefficients();bits,_=src.prbs15(rows[-1][0]//8+4)
    def expected(n,ch):
        d0=(ch-4)*0x0001400000000000;dr=(ch-3)*0x100000000
        if endpoints:d0=int((-4095,-4094.75,-4.25,-.25,.25,3.75,4094.75,4095)[ch]*2**48);dr=0
        p0=ch*0x1000000000000000;pr=(ch-2)*0x10000000000
        if zero:d0=dr=p0=pr=0
        d,p=src.model_at(n,0,d0,dr,p0,pr)
        phase=src.source_phase(n,d,p,src.FREQUENCIES[frequency])
        if marker and bits[n//8]:phase+=1<<63
        return src.tone_fixed(phase,512,table)[:2]
    count=0
    for tick,epoch,data in rows:
        if epoch!=1:raise AssertionError('wrong epoch')
        for ch in range(8):
            for k in range(4):
                code=(data>>(ch*128+k*32))&0xffffffff
                actual=((code&65535)^32768)-32768,((code>>16)^32768)-32768
                i,q=expected(tick+k,ch)
                if iq_mode==2:q=-expected(tick+k+1,ch)[1]
                if iq_mode==3:q=-expected(tick+k-1,ch)[1]
                q=max(-32768,min(32767,q))
                if actual!=(i,q):raise AssertionError(f'tick {tick+k} CH{ch}: {actual} != {(i,q)}')
                count+=1
    return dict(complex_samples=count,rows=len(rows),mismatches=0)
if __name__=='__main__':unittest.main()
