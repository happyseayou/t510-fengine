"""Current gain contract and exact arithmetic; independent of PYNQ."""
from __future__ import annotations

import hashlib
import json
import math

from .t510_core_contract import CURRENT_CORE_VERSION as CORE_VERSION
GAIN_ONE = 4096
GAIN_MIN = 256
GAIN_MAX = 65536
GAIN_BASELINE = 'current-default-qmc16383of8192-pfb16-fft0556'


def gain_code(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('gain must be a finite number')
    if not 1/16 <= value <= 16:
        raise ValueError('gain must be in [1/16, 16]')
    return math.floor(value * GAIN_ONE + 0.5)


def validate_channels(channels):
    if not isinstance(channels, list) or not 1 <= len(channels) <= 8:
        raise ValueError('channels must contain 1..8 updates')
    seen = set()
    for row in channels:
        if not isinstance(row, dict) or set(row) - {'adc', 'time_gain', 'spec_gain', 'dsa_db'}:
            raise ValueError('unknown channel field')
        adc = row.get('adc')
        if type(adc) is not int or not 0 <= adc < 8 or adc in seen:
            raise ValueError('ADC must be unique and in 0..7')
        seen.add(adc)
        if not set(row) & {'time_gain', 'spec_gain', 'dsa_db'}:
            raise ValueError('empty channel update')
        for field in ('time_gain', 'spec_gain'):
            if field in row:
                gain_code(row[field])
        if 'dsa_db' in row:
            db = row['dsa_db']
            if isinstance(db, bool) or not isinstance(db, (int, float)) or not math.isfinite(db) or not 0 <= db <= 27 or db != int(db):
                raise ValueError('dsa_db must be an integer in 0..27')
    return channels


def updated_settings(before, channels):
    """Compute the exact hardware target without mutating the verified snapshot."""
    rows = [dict(row, dsa=dict(row['dsa'])) for row in before['channels']]
    for update in validate_channels(channels):
        row = rows[update['adc']]
        for field in ('time', 'spec'):
            if field+'_gain' in update:
                row[field+'_code'] = gain_code(update[field+'_gain'])
        if 'dsa_db' in update:
            row['dsa'].update(Attenuation=float(update['dsa_db']), DisableRTS=1)
    return dict(valid=True, channels=rows)


def round_saturate(value, code, fractional_bits=0):
    """Signed full-precision model; return IQ16 and actual clipping indicator."""
    product = value * code
    shift = 12 + fractional_bits
    magnitude = (abs(product) + (1 << (shift-1))) >> shift
    rounded = -magnitude if product < 0 else magnitude
    return max(-32768, min(32767, rounded)), not -32768 <= rounded <= 32767


def settings_identity(channels):
    """Exclude counters, requested floats and timestamps from configuration identity."""
    return [{key: row[key] for key in ('adc', 'time_code', 'spec_code', 'dsa')} for row in channels]


def configuration_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def adu_reference():
    return dict(baseline=GAIN_BASELINE, kind='historical_reference_not_live_measurement',
                statistic='I and Q component standard deviations; SPEC uses per-component full-band median',
                target_adu=10, acceptance_adu=[8, 12],
                time_std_adu=[8.211, 9.195], spec_median_std_adu=[8.005, 8.720],
                conditions=dict(input='eight independent 50 ohm loads', sample_rate_msps=320,
                                center_mhz=200, clock_reference='onboard_tcxo', dac_enabled=False),
                prediction='sigma_new approximately sigma_measured * gain_new / gain_measured; same DSA and configuration, no clipping',
                recommendation='gain_new = gain_measured * 10 / sigma_measured; verify I and Q separately')
