"""Tone-only independent fixed/analytic reference. No source envelope resampler.

Peak ADU is the legacy DAC amplitude code (8192 at 100%, 2048 at 25%).
The source preserves T510_TRACKING_V1 advance Q48 / centre-phase u64 semantics.
"""
from __future__ import annotations
import argparse,hashlib,json,math
from pathlib import Path
FS=320_000_000
FREQUENCIES=(20_000_000,-20_000_000,40_000_000)
PEAK_ADU=2048
RMS_ADU=PEAK_ADU # compatibility: complex tone RMS equals complex peak
OUTPUT_PIPELINE_TICKS=40
SOURCE_FORMAT='T510_TONE_SOURCE_V1'
WAVEFORM_ID=0x544f4e31
MARKER_ID='PRBS15-x15-x14-1-seed32767-chip8-v1'
MASK64=(1<<64)-1

def round_away(value): return math.floor(value+.5) if value>=0 else -math.floor(-value+.5)
def rounded_shift(value,bits):
    mag=(abs(int(value))+(1<<(bits-1)))>>bits if bits else abs(int(value))
    return -mag if value<0 else mag
def saturate_i16(value): return min(32767,max(-32768,int(value))),not -32768<=value<=32767

def design_coefficients(): return [round_away(math.sin(math.pi*n/2048)*65536) for n in range(1024)]
def write_coefficients(directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    raw=''.join(f'{n&0x3ffff:05x}\n' for n in design_coefficients())
    name='science_source_tone_quarter.mem';(directory/name).write_text(raw)
    record=dict(format=SOURCE_FORMAT,waveform_id=WAVEFORM_ID,quarter_intervals=1024,
        coefficient_fraction_bits=16,interpolation_fraction_bits=16,peak_adu_25_percent=PEAK_ADU,
        baseband_frequencies_hz=FREQUENCIES,marker_id=MARKER_ID,output_pipeline_ticks=40,
        sha256={name:hashlib.sha256(raw.encode()).hexdigest()})
    (directory/'science_source_coefficients.json').write_text(json.dumps(record,indent=2)+'\n')
    return record

def sine_fixed(phase,table=None):
    table=design_coefficients() if table is None else table
    p=phase&MASK64;index=(p>>52)&1023;fraction=(p>>36)&65535
    a=1024-index if (p>>62)&1 else index
    b=1023-index if (p>>62)&1 else index+1
    va=65536 if a==1024 else table[a];vb=65536 if b==1024 else table[b]
    value=va+rounded_shift((vb-va)*fraction,16)
    return -value if p>>63 else value

def source_phase(sample0,delay_q48,centre_phase_u64,frequency_hz=20_000_000):
    if frequency_hz not in FREQUENCIES: raise ValueError('unsupported tone frequency')
    # All supported frequencies are exact dyadic fractions of the raw clock.
    mul={20_000_000:1,-20_000_000:-1,40_000_000:2}[frequency_hz]
    return ((int(sample0)<<60)*mul+(int(delay_q48)<<12)*mul+int(centre_phase_u64))&MASK64

def model_at(sample0,reference_sample0,delay_q48,delay_rate_q48,phase_u64,phase_rate_i64):
    dt=sample0-reference_sample0
    return delay_q48+dt*delay_rate_q48,(phase_u64+dt*phase_rate_i64)&MASK64

def tone_fixed(phase,peak_adu=PEAK_ADU,table=None):
    values=[rounded_shift(sine_fixed(phase+(1<<62),table)*peak_adu,16),
            rounded_shift(sine_fixed(phase,table)*peak_adu,16)]
    clipped=[saturate_i16(v) for v in values]
    return clipped[0][0],clipped[1][0],sum(v[1] for v in clipped)

def floating_tone(sample0,advance_samples,centre_phase_turns,peak_adu=PEAK_ADU,frequency_hz=20_000_000):
    import numpy as np
    return peak_adu*np.exp(2j*np.pi*((np.asarray(sample0)+np.asarray(advance_samples))*frequency_hz/FS+np.asarray(centre_phase_turns)))

def prbs15(count,seed=32767):
    if not 0<seed<32768 or count<0:raise ValueError('PRBS15 nonzero seed required')
    bits=[];state=seed
    for _ in range(count):
        bits.append((state>>14)&1);state=((state<<1)&32767)|(((state>>14)^(state>>13))&1)
    return bits,state

def source_error_budget():
    # Includes ROM coefficient rounding, interpolation rounding, phase fraction
    # truncation and final IQ16 rounding; rigorous component-wise envelope.
    h=math.pi/2048
    component=h*h/8+.5/65536+.5/65536+h/65536+.5/PEAK_ADU
    bound=math.degrees(math.asin(math.sqrt(2)*component))
    return dict(format=SOURCE_FORMAT,phase_bound_deg=bound,baseline_phase_bound_deg=2*bound,
        peak_adu=PEAK_ADU,phase_limit_deg=.025,pass_gate=bound<=.025)

def tone_quantization_gate(length=65536):
    import numpy as np
    table=design_coefficients();rng=np.random.default_rng(39)
    phases=rng.integers(0,1<<64,length,dtype=np.uint64)
    fixed=np.array([complex(*tone_fixed(int(p),PEAK_ADU,table)[:2]) for p in phases])
    ideal=PEAK_ADU*np.exp(2j*np.pi*phases.astype(float)/2**64)
    error=np.angle(fixed/ideal,deg=True)
    peak=float(np.max(np.abs(error)));gain=float(np.max(np.abs(20*np.log10(np.abs(fixed/ideal)))))
    return dict(samples=length,phase_max_deg=peak,gain_max_db=gain,pass_gate=peak<=.025 and gain<=.01)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--generate',type=Path);a=p.parse_args()
    if a.generate:print(json.dumps(write_coefficients(a.generate),indent=2))
if __name__=='__main__':main()
