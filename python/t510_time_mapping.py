"""Independent phase-coded tone DAC/ADC time-map estimator.

This calibrates the time of the slow astronomical model. It is not an RF
instrument phase calibration and never transfers a visibility baseline.
"""
import hashlib
import json
import math

MAPPING_FORMAT = 'T510_TIME_MAPPING_V4'
CORRELATION_BASIS = 'dac_post_formatter_adc_axis_iq16_frequency_translation_v2'


def estimate(row, *, iq_mode=2, frequency_shift_hz=0.):
    import numpy as np
    dac = np.asarray(row['dac_iq'],dtype=np.float64)
    adc = np.asarray(row['adc_iq'],dtype=np.float64)
    if dac.shape != adc.shape or dac.ndim!=2 or dac.shape[1]!=2 or len(dac)<1024:
        raise ValueError('mapping requires at least 1024 simultaneous complex samples per side')
    if iq_mode not in (0,2): raise ValueError('unqualified DAC IQ formatting')
    # The capture taps the POST-formatter DAC AXIS words and raw ADC AXIS
    # words (I in low 16 bits, Q in high 16 bits). Correlate that shared wire
    # basis directly. Undoing only the DAC mode2 formatter conjugated/shifted
    # one side while leaving the ADC side in its captured basis. The RF/bin
    # phase convention is separate from this slow-model time calibration.
    x=dac[:,0]+1j*dac[:,1]; dac0=int(row['dac_sample0'])
    y=adc[:,0]+1j*adc[:,1]; adc0=int(row['adc_sample0'])
    if not math.isfinite(frequency_shift_hz): raise ValueError('finite RF mixer translation required')
    # Remove the measured DAC-to-ADC mixer translation before correlating.
    # A local sample index avoids converting absolute uint64 epochs to float;
    # the unknown constant RF phase cancels in the normalized magnitude.
    if frequency_shift_hz:
        y = y * np.exp(-2j * np.pi * frequency_shift_hz * np.arange(len(y)) / 320_000_000)
    x=x-x.mean();y=y-y.mean()
    # Bounded direct lags avoid periodic FFT wraparound and use only overlap.
    lags=np.arange(-512,513); scores=[]
    for lag in lags:
        start=max(0,-int(lag)); end=min(len(x),len(y)-int(lag))
        a=x[start:end];b=y[start+lag:end+lag]
        denominator=float(np.vdot(a,a).real*np.vdot(b,b).real)
        scores.append(abs(np.vdot(a,b))/math.sqrt(denominator) if denominator>0 else 0)
    peak=int(np.argmax(scores));lag=int(lags[peak]);gamma=float(scores[peak])
    distant=[v for i,v in enumerate(scores) if abs(i-peak)>8]
    ambiguity=gamma/max(distant,default=1)
    if peak in (0,len(scores)-1) or gamma<.90 or ambiguity<2:
        raise ValueError(f'time mapping conditions not met: weak or ambiguous phase-coded tone peak (peak={gamma:.6f}, ratio={ambiguity:.6f}, lag={lag})')
    a,b,c=scores[peak-1:peak+2]
    fraction=.5*(a-c)/(a-2*b+c) if a-2*b+c else 0
    raw_offset=adc0-dac0+lag+fraction
    # Models activate on four-sample DAC beats. Save quantization explicitly;
    # its effect is on the slow geometry rate, not RF carrier phase.
    quantized=round(raw_offset/4)*4
    uncertainty=math.ceil(abs(raw_offset-quantized)+1)
    if uncertainty>4: raise ValueError('time mapping uncertainty exceeds four raw ticks')
    return dict(raw_offset_ticks=raw_offset,source_to_adc_ticks=str(quantized),
                uncertainty_ticks=uncertainty,normalized_peak=gamma,ambiguity_ratio=ambiguity,
                integer_lag=lag,fractional_lag=fraction,overlap_samples=min(len(x),len(y))-abs(lag))


def qualify(captures, chain_identity):
    if len(captures)!=2 or captures[0]['capture_id']==captures[1]['capture_id']:
        raise ValueError('two independent capture identities required')
    if any(c['kind']!='phase_coded_tone' or c.get('marker_id')!='PRBS15-x15-x14-1-seed32767-chip8-v1' or c['chain_identity']!=chain_identity for c in captures):
        raise ValueError('mapping captures must share the current physical signal chain')
    if captures[0]['source_epoch']!=captures[1]['source_epoch']:
        raise ValueError('source epoch changed during time calibration')
    if (not captures[0]['channels'] or not captures[1]['channels'] or
            any(captures[0]['channels'][0][key]==captures[1]['channels'][0][key]
                for key in ('dac_sample0','adc_sample0'))):
        raise ValueError('two captures must use distinct DAC and ADC data-time windows')
    if any(any(len(row['dac_iq'])!=4096 or len(row['adc_iq'])!=4096 for row in c['channels']) for c in captures):
        raise ValueError('time mapping qualification requires 4096 samples per side')
    from .t510_rf_workpoints import centers
    rf = centers(chain_identity.get('mixer_frequencies', {}))
    if any(rf[k]['center_hz'] is None for k in ('source', 'receiver')):
        raise ValueError('complete ADC and DAC mixer readback required for timing correlation')
    frequency_shift_hz = rf['source']['center_hz'] - rf['receiver']['center_hz']
    estimates=[]
    for capture in captures:
        if not capture['channels']: raise ValueError('empty capture')
        estimates.append([estimate(row,iq_mode=capture['iq_mode'],frequency_shift_hz=frequency_shift_hz) for row in capture['channels']])
    first=estimates[0][0]
    # Cable differences are instrument terms, not clock offsets. The initial
    # time map is qualified on one declared reference input, never averaged
    # over independently cabled channels.
    if captures[0]['channels'][0]['adc']!=captures[1]['channels'][0]['adc']:
        raise ValueError('time mapping reference input changed')
    if captures[0]['channels'][0].get('dac',captures[0]['channels'][0]['adc'])!=captures[1]['channels'][0].get('dac',captures[1]['channels'][0]['adc']):
        raise ValueError('time mapping reference DAC changed')
    second=estimates[1][0]
    if abs(first['raw_offset_ticks']-second['raw_offset_ticks'])>.25:
        raise ValueError('time mapping did not repeat within a quarter raw sample')
    code=round((first['raw_offset_ticks']+second['raw_offset_ticks'])/8)*4
    uncertainty=max(math.ceil(abs(v['raw_offset_ticks']-code)+1) for v in (first,second))
    if uncertainty>4: raise ValueError('combined mapping uncertainty exceeds four ticks')
    record=dict(format=MAPPING_FORMAT,correlation_basis=CORRELATION_BASIS,frequency_shift_hz=frequency_shift_hz,marker_id='PRBS15-x15-x14-1-seed32767-chip8-v1',capture_ids=[c['capture_id'] for c in captures],
                source_epoch=captures[0]['source_epoch'],chain_identity=chain_identity,
                reference_adc=captures[0]['channels'][0]['adc'],reference_dac=captures[0]['channels'][0].get('dac',captures[0]['channels'][0]['adc']),source_to_adc_ticks=str(code),
                uncertainty_ticks=uncertainty,estimates=estimates,
                scope='slow_model_time_only',visibility_baseline_transferred=False)
    digest=hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return dict(record,time_mapping_id=str(int(digest[:16],16) or 1),sha256=digest)
