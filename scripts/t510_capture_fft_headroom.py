#!/usr/bin/env python3
"""Diagnose IQ16 headroom from raw ADC captures using the official FFT model.

This is a counterfactual numerical replay, not a captured internal FFT trace:
the 4096 ADC samples are repeated for all eight PFB taps (unity Q17 sum),
and rotated through 24 phases. Gain=1 / PFB shift16 / FFT0556 are required.
It cannot replace the full-path RTL or scientific hardware qualification.
"""
from __future__ import annotations
import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
import numpy as np
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.t510_xfft_gain_verify import GENERICS, Generics, Inputs, Outputs


def input_metrics(samples):
    a = np.asarray(samples, dtype=np.float64)
    if a.shape != (4096, 2) or not np.isfinite(a).all() or (np.abs(a) > 32768).any():
        raise ValueError('expected 4096 finite IQ16 samples')
    z = a[:, 0] + 1j * a[:, 1]
    spectrum = np.fft.fft(z) / 4096
    bin_id = int(np.argmax(abs(spectrum)))
    amplitude = float(abs(spectrum[bin_id]))
    return z, dict(raw_wire_peak_bin=bin_id, adc_tone_peak_adu=amplitude,
                   adc_complex_rms_adu=float(np.sqrt(np.mean(abs(z)**2))),
                   expected_unclipped_fft_complex_amplitude=amplitude * 64,
                   iq16_positive_component_limit=32767,
                   all_phase_headroom_db=float(20*np.log10(32767/(amplitude*64))) if amplitude else None)


def analyze(capture, vendor):
    if capture['kind'] != 'tone' or capture['source']['marker_active']:
        raise ValueError('headroom probe requires a pure unmarked tone')
    C.CDLL(str(vendor / 'libgmp.so.11'), mode=C.RTLD_GLOBAL)
    library = vendor / 'libIp_xfft_v9_1_bitacc_cmodel.so'
    lib = C.CDLL(str(library))
    create = lib.xilinx_ip_xfft_v9_1_create_state
    create.argtypes = [Generics]; create.restype = C.c_void_p
    simulate = lib.xilinx_ip_xfft_v9_1_bitacc_simulate
    simulate.argtypes = [C.c_void_p, Inputs, C.POINTER(Outputs)]; simulate.restype = C.c_int
    destroy = lib.xilinx_ip_xfft_v9_1_destroy_state; destroy.argtypes = [C.c_void_p]
    arrays = C.c_double * 4096
    schedule = (C.c_int * 6)(2, 1, 1, 1, 1, 1)
    rows = []
    for channel in capture['channels']:
        samples, metrics = input_metrics(channel['adc_iq'])
        sweeps = []
        for degrees in range(0, 360, 15):
            # Exact PFB factor2 for the counterfactual repeated input frame.
            # Rotated samples are quantized before the integer FFT replay.
            rotated = samples * np.exp(1j*np.deg2rad(degrees)) * 2
            re, im = np.rint(rotated.real), np.rint(rotated.imag)
            if max(np.max(abs(re)), np.max(abs(im))) >= 32768:
                raise ValueError('PFB input clipping requires a separate saturation diagnosis')
            state = create(Generics(*GENERICS.values()))
            if not state:
                raise RuntimeError('official FFT model initialization failed')
            try:
                inp = Inputs(12, arrays(*(re/32768)), 4096, arrays(*(im/32768)), 4096, schedule, 6, 1)
                out = Outputs(arrays(), 4096, arrays(), 4096, 0, 0)
                if simulate(state, inp, C.byref(out)):
                    raise RuntimeError('official FFT model simulation failed')
                sweeps.append(dict(degrees=degrees, fft_overflow=bool(out.overflow)))
            finally:
                destroy(state)
        rows.append(dict(adc=channel['adc'], **metrics, replay=sweeps))
    return dict(scope='numerical_headroom_diagnosis_not_hardware_qualification',
                input_basis='raw_ADC_axis_IQ16', capture_id=capture['capture_id'],
                counterfactual='periodically_repeated_4096_sample_capture_rotated_in_15_degree_steps',
                scaling=dict(pfb_voltage_gain=2, fft_schedule='0x0556', fft_normalization=128, spec_gain=1),
                model_sha256=hashlib.sha256(library.read_bytes()).hexdigest(), channels=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', required=True, type=Path)
    parser.add_argument('--vendor', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    data = json.loads(args.capture.read_text())
    if 'result' in data:
        data = data['result']
    result = analyze(data, args.vendor.resolve())
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps([{k:r[k] for k in ('adc','adc_tone_peak_adu','expected_unclipped_fft_complex_amplitude','all_phase_headroom_db')} for r in result['channels']]))
