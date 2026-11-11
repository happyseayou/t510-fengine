"""Independent floating-point and fixed-point oracle for the science DAC source.

The source emits analytic complex voltages, not calibrated sky flux. ``rms_adu``
means sqrt(E[I**2+Q**2]); the default is 8192/16 = 512. Positive delay is a source
advance, in 320 MHz samples. The caller supplies only the RF-centre phase; this
module also applies the 20 MHz envelope/carrier advance.

Coefficient generation requires numpy/scipy; the PRBS/rounding helpers are pure
Python. Generated files are committed inputs to synthesis, never runtime downloads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

FS = 320_000_000
CARRIER_HZ = 20_000_000
RMS_ADU = 512
PRBS_BITS = 63
PRBS_MASK = (1 << PRBS_BITS) - 1
SEED_I = 0x4A639D2E19B75C31
SEED_Q = 0x719E05BDA2463C57
FIR_TAPS = 256
FIR_Q = 16
FRACTION_TAPS = 16
FRACTION_PHASES = 4096
FRACTION_Q = 16
FRACTION_CENTRE = 7
SINE_BITS = 14
SINE_Q = 16
COMMON_WAIT = 4100
DELAY_RATE_LIMIT_Q48 = 1 << 34
OUTPUT_PIPELINE_TICKS = 40
COMMON_FIR_PIPELINE_TICKS = 32
SOURCE_FORMAT = "T510_SCIENCE_SOURCE_V1"


def round_away(value: float) -> int:
    return math.floor(value + 0.5) if value >= 0 else -math.floor(-value + 0.5)


def rounded_shift(value: int, bits: int) -> int:
    """Signed, symmetric half-away rounding; no negative arithmetic-shift bias."""
    if bits == 0:
        return int(value)
    magnitude = (abs(int(value)) + (1 << (bits - 1))) >> bits
    return -magnitude if value < 0 else magnitude


def saturate_i16(value: int) -> tuple[int, bool]:
    return min(32767, max(-32768, int(value))), not -32768 <= value <= 32767


def prbs63(seed: int, count: int) -> tuple[list[int], int]:
    """x^63+x^62+1, output bit62 then left-shift with bit62 XOR bit61.

    Separate fixed nonzero I/Q seeds give separate deterministic streams. They
    are not advertised as cryptographically independent random generators.
    """
    if not 0 < seed <= PRBS_MASK or count < 0:
        raise ValueError("PRBS63 requires a nonzero 63-bit seed and count >= 0")
    state = seed
    output = []
    for _ in range(count):
        output.append(1 if (state >> 62) & 1 else -1)
        feedback = ((state >> 62) ^ (state >> 61)) & 1
        state = ((state << 1) & PRBS_MASK) | feedback
    return output, state


def design_coefficients():
    import numpy as np
    from scipy.signal import firwin
    # 80 MHz two-sided complex bandwidth, -6 dB edges at +/-40 MHz.
    # 36 MHz is the qualified passband; >=44 MHz is the stopband.
    h = firwin(FIR_TAPS, 40e6, window=("kaiser", 8.6), fs=FS, scale=True)
    # Each independent component has RMS 512/sqrt(2) for unit-variance signs.
    h *= RMS_ADU / math.sqrt(2.0 * float(np.dot(h, h)))
    fir = np.asarray([round_away(x * (1 << FIR_Q)) for x in h], dtype=np.int64)
    frac = []
    window = np.kaiser(FRACTION_TAPS, 5.6)
    for phase in range(FRACTION_PHASES):
        a = phase / FRACTION_PHASES
        taps = np.sinc(np.arange(FRACTION_TAPS) - FRACTION_CENTRE + a) * window
        taps /= taps.sum()
        codes = np.asarray([round_away(x * (1 << FRACTION_Q)) for x in taps], dtype=np.int64)
        # Exact DC gain; adjustment is at most a few Q16 LSBs.
        codes[FRACTION_CENTRE] += (1 << FRACTION_Q) - int(codes.sum())
        frac.append(codes)
    sine = np.asarray([round_away(math.sin(2 * math.pi * n / (1 << SINE_BITS)) *
                                (1 << SINE_Q)) for n in range(1 << SINE_BITS)], dtype=np.int64)
    return fir, np.asarray(frac), sine


def write_coefficients(directory: Path) -> dict:
    fir, frac, sine = design_coefficients()
    directory.mkdir(parents=True, exist_ok=True)
    arrays = [("science_source_fir.mem", fir, 32),
              ("science_source_fraction.mem", frac.ravel(), 18),
              ("science_source_sine.mem", sine, 18),
              ("science_source_sine_quarter.mem", sine[:4096], 18)]
    hashes = {}
    for name, values, width in arrays:
        text = "".join(f"{int(v) & ((1 << width) - 1):0{(width + 3)//4}x}\n" for v in values)
        (directory / name).write_text(text)
        hashes[name] = hashlib.sha256(text.encode()).hexdigest()
    # Storage-only transposition: tap k remains exactly bits [18*k +: 18].
    # The reference model continues to use the original independently indexed
    # table, so a packing or RTL indexing error cannot cancel in the oracle.
    packed = [sum((int(v) & ((1 << 18)-1)) << (18*k) for k,v in enumerate(row))
              for row in frac]
    packed_text = ''.join(f'{word:072x}\n' for word in packed)
    packed_name = 'science_source_fraction_wide.mem'
    (directory / packed_name).write_text(packed_text)
    hashes[packed_name] = hashlib.sha256(packed_text.encode()).hexdigest()
    manifest = dict(format=SOURCE_FORMAT, sample_rate_hz=FS, carrier_hz=CARRIER_HZ,
                    rms_complex_adu=RMS_ADU, fir_taps=FIR_TAPS,
                    fir_group_delay_samples=127.5, fraction_taps=FRACTION_TAPS,
                    fraction_phases=FRACTION_PHASES, fraction_group_delay_samples=7,
                    common_wait_samples=COMMON_WAIT, prbs_i_seed=str(SEED_I),
                    output_pipeline_ticks=OUTPUT_PIPELINE_TICKS,
                    common_fir_pipeline_ticks=COMMON_FIR_PIPELINE_TICKS,
                    fraction_phase_shared_samples=4,
                    delay_rate_limit_q48_per_tick=str(DELAY_RATE_LIMIT_Q48),
                    prbs_q_seed=str(SEED_Q), sha256=hashes,
                    bandwidth_definition="80 MHz two-sided, -6 dB at +/-40 MHz; pass |f|<=36 MHz; stop |f|>=44 MHz")
    (directory / "science_source_coefficients.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def filter_fixed(signs, fir):
    """Bit-exact 256-tap sign FIR with zero-valued startup history."""
    output = []
    for n in range(len(signs)):
        acc = sum(int(signs[n-k]) * int(fir[k]) for k in range(min(n+1, len(fir))))
        output.append(rounded_shift(acc, FIR_Q))
    return output


def interpolate_fixed(samples, index: int, delay_q48: int, frac) -> int:
    """Interpolation after common coarse wait, including the fixed 7-sample FIR delay."""
    coarse = delay_q48 >> 48
    phase = (delay_q48 & ((1 << 48) - 1)) >> 36
    anchor = index - COMMON_WAIT + coarse
    acc = 0
    for k in range(FRACTION_TAPS):
        pos = anchor - k
        if 0 <= pos < len(samples):
            acc += int(samples[pos]) * int(frac[phase, k])
    return rounded_shift(acc, FRACTION_Q)


def phase_sincos_fixed(phase: int, sine):
    # Round nearest table phase, modulo one turn (not truncate).
    p = ((phase & ((1 << 64)-1)) + (1 << (63-SINE_BITS))) >> (64-SINE_BITS)
    p &= (1 << SINE_BITS)-1
    return int(sine[(p + (1 << (SINE_BITS-2))) & ((1 << SINE_BITS)-1)]), int(sine[p])


def rotate_fixed(i: int, q: int, phase: int, sine, rms_adu: int = RMS_ADU):
    cs, sn = phase_sincos_fixed(phase, sine)
    # RTL retains the full multiply-add and amplitude scaling before rounding.
    real = rounded_shift((i*cs-q*sn)*rms_adu, SINE_Q+9)
    imag = rounded_shift((i*sn+q*cs)*rms_adu, SINE_Q+9)
    ri, ci = saturate_i16(real)
    rq, cq = saturate_i16(imag)
    return ri, rq, int(ci)+int(cq)


def source_phase(sample0: int, delay_q48: int, centre_phase_u64: int) -> int:
    # 20 MHz / 320 MHz = 1/16. delay Q48 -> phase Q64 therefore <<12.
    return ((sample0 << 60) + (delay_q48 << 12) + centre_phase_u64) & ((1 << 64)-1)


def model_at(sample0: int, reference_sample0: int, delay_q48: int,
             delay_rate_q48: int, phase_u64: int, phase_rate_i64: int):
    elapsed = sample0-reference_sample0
    return delay_q48+elapsed*delay_rate_q48, (phase_u64+elapsed*phase_rate_i64) & ((1<<64)-1)


def floating_tone(sample0, advance_samples, centre_phase_turns, rms_adu=RMS_ADU):
    """Independent analytic oracle, no fixed coefficient or LUT reuse."""
    import numpy as np
    phase = 2*np.pi*((np.asarray(sample0)+np.asarray(advance_samples))/16.0 +
                     np.asarray(centre_phase_turns))
    return rms_adu*np.exp(1j*phase)


def source_error_budget():
    """Deterministic transfer bound over the complete shifted 80-MHz band.

    Envelope delay operates at -40..40 MHz. The separately evaluated carrier
    shifts those frequencies to -20..60 MHz without sharing its sample phase.
    Final ADU rounding is noise, evaluated by ``multitone_quantization_gate``.
    """
    import numpy as np
    _, fraction, sine = design_coefficients()
    # Covers every raw FFT bin in both 320/160 modes across the source band.
    envelope = np.linspace(-40e6, 40e6, 2049)
    interpolation=0.0;amplitude=0.0
    for begin in range(0,len(envelope),128):
        frequencies=envelope[begin:begin+128]
        actual=np.exp(-2j*np.pi*frequencies[:,None]*np.arange(16)/FS) @ (fraction.T/65536)
        ideal=np.exp(-2j*np.pi*frequencies[:,None]*(7-np.arange(4096)[None,:]/4096)/FS)
        error=actual/ideal
        interpolation=max(interpolation,float(np.max(np.abs(np.angle(error,deg=True)))))
        amplitude=max(amplitude,float(np.max(np.abs(20*np.log10(np.abs(error))))))
    lut = sine[(np.arange(16384)+4096)%16384]+1j*sine
    lut_error = lut/65536/np.exp(2j*np.pi*np.arange(16384)/16384)
    components = dict(interpolation_deg=interpolation,
                      fraction_grid_deg=360*40e6/FS/FRACTION_PHASES,
                      four_sample_sharing_deg=360*40e6/FS*3*DELAY_RATE_LIMIT_Q48/(1<<48),
                      phase_lut_grid_deg=180/(1<<SINE_BITS),
                      sine_coefficient_deg=float(np.max(np.abs(np.angle(lut_error,deg=True)))))
    phase_total = sum(components.values())
    amplitude += float(np.max(np.abs(20*np.log10(np.abs(lut_error)))))
    return dict(envelope_hz=[-40_000_000,40_000_000], output_baseband_hz=[-20_000_000,60_000_000],
                frequencies_checked=len(envelope),fraction_phases_checked=4096,
                phase_components=components, phase_bound_deg=phase_total,
                amplitude_bound_db=amplitude, phase_limit_deg=.05, amplitude_limit_db=.01,
                pass_gate=phase_total<=.05 and amplitude<=.01,
                adu_rounding="excluded from deterministic bound; measured as quantization noise")


def multitone_quantization_gate(length=65536):
    """Frequency-domain independent analytic delay oracle, including ADU noise.

    Eight deterministic tones cover the entire shifted -20..60 MHz band. The
    fixed branch rounds input/filter/output ADU, uses the production Q16 FIR
    and phase LUT; the oracle applies exact complex delays in Fourier space.
    This is an offline arithmetic gate, not an analogue RF qualification.
    """
    import numpy as np
    if length<16384 or length%256:
        raise ValueError("length must be >=16384 and divisible by 256")
    _, fraction, sine = design_coefficients()
    n=np.arange(length,dtype=np.int64)
    f=np.array([-40,-31.25,-20,-7.5,3.75,15,28.75,40])*1e6
    signed_bins=np.rint(f*length/FS).astype(int)
    signed_bins[1]+=1  # odd bin prevents a short repeated 256-sample waveform
    f=signed_bins.astype(float)*FS/length
    bins=signed_bins%length
    phases=np.array([.2,1.1,2.7,.6,5.2,3.4,4.1,2.0])
    spectrum=np.zeros(length,dtype=complex)
    spectrum[bins]=length*RMS_ADU/np.sqrt(len(f))*np.exp(1j*phases)
    signal=np.fft.ifft(spectrum)
    def rshift(values,bits):
        values=np.asarray(values,dtype=np.int64)
        return np.sign(values)*((np.abs(values)+(1<<(bits-1)))>>bits)
    def rad(values):
        return (np.sign(values)*np.floor(np.abs(values)+.5)).astype(np.int64)
    qi,qj=rad(signal.real),rad(signal.imag)
    carrier_bin=int(CARRIER_HZ*length/FS)
    output_bins=(bins+carrier_bin)%length
    records=[]
    for advance in (-17.314159,.314159,4094.314159):
        dq=round_away(advance*(1<<48));advance=dq/(1<<48)
        coarse=dq>>48;frac_index=(dq&((1<<48)-1))>>36
        ci=np.zeros(length,dtype=np.int64);cq=np.zeros(length,dtype=np.int64)
        for k,coefficient in enumerate(fraction[frac_index]):
            ci+=np.roll(qi,COMMON_WAIT-coarse+k)*coefficient
            cq+=np.roll(qj,COMMON_WAIT-coarse+k)*coefficient
        ci=rshift(ci,16);cq=rshift(cq,16)
        # Includes a source RF-centre phase independent of envelope delay.
        centre_turns=(200e6/FS*advance+.12345)%1
        centre=round_away(centre_turns*(1<<64))&((1<<64)-1)
        p=np.array([source_phase(int(t),dq,centre) for t in n],dtype=np.uint64)
        indices=((p+np.uint64(1<<(63-SINE_BITS)))>>np.uint64(64-SINE_BITS))&np.uint64(16383)
        sn=sine[indices.astype(int)];cs=sine[((indices+4096)%16384).astype(int)]
        ri=rshift(ci*cs-cq*sn,16);rq=rshift(ci*sn+cq*cs,16)
        if max(np.max(np.abs(ri)),np.max(np.abs(rq)))>32767:
            raise AssertionError("unexpected multitone saturation")
        fixed=ri+1j*rq
        delayed=np.fft.ifft(spectrum*np.exp(-2j*np.pi*np.fft.fftfreq(length,1/FS)*(COMMON_WAIT+7-advance)/FS))
        ideal=delayed*np.exp(2j*np.pi*((n.astype(float)+advance)/16+centre/(1<<64)))
        actual_fft=np.fft.fft(fixed);ideal_fft=np.fft.fft(ideal)
        response=actual_fft[output_bins]/ideal_fft[output_bins]
        phase_error=np.angle(response,deg=True);gain_error=20*np.log10(np.abs(response))
        signal_energy=float(np.sum(np.abs(actual_fft[output_bins])**2))
        residual=actual_fft.copy();residual[output_bins]=0
        noise_energy=float(np.sum(np.abs(residual)**2))
        snr_db=10*math.log10(signal_energy/noise_energy)
        records.append(dict(advance_samples=advance,output_baseband_hz=(f+CARRIER_HZ).astype(int).tolist(),
                            phase_error_deg=phase_error.tolist(),gain_error_db=gain_error.tolist(),
                            quantization_snr_db=snr_db,
                            pass_gate=bool(np.max(np.abs(phase_error))<=.05 and np.max(np.abs(gain_error))<=.01 and snr_db>=50)))
    return dict(length=length,complex_rms_adu=RMS_ADU,records=records,
                pass_gate=all(row["pass_gate"] for row in records))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", type=Path)
    args = parser.parse_args()
    if args.generate:
        print(json.dumps(write_coefficients(args.generate), indent=2))


if __name__ == "__main__":
    main()
