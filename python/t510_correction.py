"""Fixed single-board correction contract and bit-exact host reference.

This module does not import PYNQ. Delay is relative to the shared logical
timebase; the hardware's common lookahead latency is not a user delay.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import zlib

from .t510_core_contract import CURRENT_CORE_VERSION as CORE_VERSION, CORRECTION_CORE_VERSIONS
NINPUT = 8
NCHAN = 4096
FRACTION_BITS = 16
ONE = 1 << FRACTION_BITS
MAX_DELAY_SAMPLES = 4095
COMMON_WAIT_SAMPLES = 4100
RING_SAMPLES = 16384
COEFFICIENT_WORDS = NINPUT * NCHAN * 2
VALID = 1
TRANSITION = 2
HISTORY_SHORT = 4
SATURATED = 8
FAULT = 16

# One indirect aperture, shared with the AXI-Lite register decoder.
BASE = 0xE500
STATUS = BASE
COMMAND = BASE + 4
INDEX = BASE + 8
DATA = BASE + 12
LOADED = BASE + 16
TABLE_CRC = BASE + 20
EXPECTED_CRC = BASE + 24
CONFIG_CRC = BASE + 28
TAG_LO = BASE + 32
TAG_HI = BASE + 36
ID_LO = BASE + 40
ID_HI = BASE + 44
EFFECTIVE_LO = BASE + 48
EFFECTIVE_HI = BASE + 52
ERRORS = BASE + 56
SHADOW_DELAY = BASE + 64
ACTIVE_DELAY = BASE + 96
SHADOW_PHASE = BASE + 128
ACTIVE_PHASE = BASE + 160
CLIPS = BASE + 192
ACTIVE_CONFIG_CRC = BASE + 224
ACTIVE_TAG_LO = BASE + 228
ACTIVE_TAG_HI = BASE + 232
EXPECTED_ID_LO = BASE + 236
EXPECTED_ID_HI = BASE + 240
FORMAT = BASE + 244
SNAPSHOT = BASE + 248


def nearest(value: float) -> int:
    return math.floor(value + 0.5) if value >= 0 else -math.floor(-value + 0.5)


def finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{name} must be a finite number')
    return float(value)


def sample_rate(value):
    if type(value) is not int or value not in (160, 320):
        raise ValueError('sample_rate_msps must be 160 or 320')
    return value * 1_000_000


def split_delay(code: int) -> tuple[int, int]:
    if type(code) is not int or abs(code) > MAX_DELAY_SAMPLES * ONE:
        raise ValueError('delay outside +/-4095 samples')
    coarse = (abs(code) + ONE // 2) // ONE
    if code < 0:
        coarse = -coarse
    return coarse, code - coarse * ONE


def channel(adc: int, delay_ns=0.0, phase_deg=0.0, *, sample_rate_msps=320):
    if type(adc) is not int or not 0 <= adc < NINPUT:
        raise ValueError('adc must be in 0..7')
    fs = sample_rate(sample_rate_msps)
    delay = finite(delay_ns, 'delay_ns')
    phase = finite(phase_deg, 'phase_deg')
    if abs(delay * fs / 1e9) > MAX_DELAY_SAMPLES:
        raise ValueError('delay outside +/-4095 samples')
    if not -180 <= phase <= 180:
        raise ValueError('phase_deg must be in [-180,180]')
    code = nearest(delay * fs / 1e9 * ONE)
    coarse, residual = split_delay(code)
    phase_code = nearest(phase / 360 * (1 << 32)) & 0xffffffff
    signed_phase = phase_code if phase_code < (1 << 31) else phase_code - (1 << 32)
    return dict(adc=adc, delay_code=code, phase_code=phase_code,
                delay_ns=code / ONE / fs * 1e9,
                phase_deg=signed_phase / (1 << 32) * 360,
                coarse_samples=coarse, coarse_ns=coarse / fs * 1e9,
                fine_code=residual, fine_ns=residual / ONE / fs * 1e9)


def from_codes(adc, delay_code, phase_code, *, sample_rate_msps):
    coarse, residual = split_delay(delay_code)
    fs = sample_rate(sample_rate_msps)
    phase_code &= 0xffffffff
    phase = phase_code if phase_code < 0x80000000 else phase_code - (1 << 32)
    return dict(adc=adc, delay_code=delay_code, phase_code=phase_code,
                delay_ns=delay_code / ONE / fs * 1e9, phase_deg=phase / (1 << 32) * 360,
                coarse_samples=coarse, coarse_ns=coarse / fs * 1e9,
                fine_code=residual, fine_ns=residual / ONE / fs * 1e9)


def merge_channels(current, updates, *, sample_rate_msps):
    if not isinstance(updates, list) or not 1 <= len(updates) <= 8:
        raise ValueError('channels must contain 1..8 updates')
    if len(current) != 8 or [x['adc'] for x in current] != list(range(8)):
        raise ValueError('expected eight ordered actual channels')
    result = [dict(x) for x in current]
    seen = set()
    for row in updates:
        if not isinstance(row, dict) or set(row) - {'adc', 'delay_ns', 'phase_deg'}:
            raise ValueError('unknown correction channel field')
        adc = row.get('adc')
        if type(adc) is not int or not 0 <= adc < 8 or adc in seen:
            raise ValueError('adc must be unique and in 0..7')
        if not set(row) & {'delay_ns', 'phase_deg'}:
            raise ValueError('empty channel update')
        seen.add(adc)
        previous = result[adc]
        result[adc] = channel(adc, row.get('delay_ns', previous['delay_ns']),
                              row.get('phase_deg', previous['phase_deg']),
                              sample_rate_msps=sample_rate_msps)
    return result


def coefficient(row, bin_index):
    if not 0 <= bin_index < NCHAN:
        raise ValueError('bin outside 0..4095')
    k = bin_index if bin_index < NCHAN // 2 else bin_index - NCHAN
    angle = 2 * math.pi * (row['phase_code'] / (1 << 32)
                          - k * row['fine_code'] / (NCHAN * ONE))
    return nearest(math.cos(angle) * ONE), nearest(math.sin(angle) * ONE)


def table_words(channels):
    # Address order: ADC-major, bin-major, real then imaginary, each signed
    # coefficient carried in the low 18 bits of a 32-bit word.
    for row in channels:
        for k in range(NCHAN):
            for value in coefficient(row, k):
                yield value & 0x3ffff


def table_crc(words):
    crc = 0
    for value in words:
        crc = zlib.crc32(struct.pack('<I', value & 0x3ffff), crc)
    return crc & 0xffffffff


def configuration_crc(channels, sample_rate_msps):
    raw = struct.pack('<I', sample_rate(sample_rate_msps))
    raw += b''.join(struct.pack('<iI', x['delay_code'], x['phase_code']) for x in channels)
    return zlib.crc32(raw) & 0xffffffff


def identity(channels, sample_rate_msps):
    payload = dict(format='T510_FIXED_CORRECTION_V1', sample_rate_msps=sample_rate_msps,
                   channels=[{k: x[k] for k in ('adc', 'delay_code', 'phase_code')} for x in channels])
    raw = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
    return dict(payload, configuration_crc32=configuration_crc(channels, sample_rate_msps),
                configuration_sha256=hashlib.sha256(raw).hexdigest())


def rotate(i, q, re, im):
    def rounded(value):
        result = (abs(value) + ONE // 2) >> FRACTION_BITS
        return -result if value < 0 else result
    raw = (rounded(i * re - q * im), rounded(i * im + q * re))
    return tuple(max(-32768, min(32767, x)) for x in raw), sum(not -32768 <= x <= 32767 for x in raw)


def theoretical_phase(delay_ns, phase_deg, baseband_hz):
    return (phase_deg - 360 * baseband_hz * delay_ns / 1e9 + 180) % 360 - 180


def capabilities(sample_rate_msps):
    fs = sample_rate(sample_rate_msps)
    return dict(format='T510_FIXED_CORRECTION_V1', inputs=8, channels=4096,
                delay_samples_min=-MAX_DELAY_SAMPLES, delay_samples_max=MAX_DELAY_SAMPLES,
                delay_ns_min=-MAX_DELAY_SAMPLES / fs * 1e9,
                delay_ns_max=MAX_DELAY_SAMPLES / fs * 1e9,
                delay_step_ns=1e9 / fs / ONE, coefficient_fraction_bits=16,
                common_wait_samples=COMMON_WAIT_SAMPLES, ring_samples=RING_SAMPLES,
                live_apply=True, time_varying=False, scheduled_apply=False,
                multiboard_verified=False, phase_reference='rf_center_baseband_dc',
                positive_phase='target_relative_to_reference',
                sample0_rate_hz=320_000_000)


def read_hardware(core):
    """Read actual registers; never substitute requested parameters for them."""
    if int(core.ctrl.read(core.regs.CORE_VERSION)) not in CORRECTION_CORE_VERSIONS:
        raise RuntimeError('fixed correction requires a supported current-contract core')
    rate = int(core.ctrl.read(core.regs.SCIENCE_SAMPLE_RATE_HZ)) // 1_000_000
    sample_rate(rate)
    def u64(address):
        for _ in range(4):
            high = int(core.ctrl.read(address + 4))
            low = int(core.ctrl.read(address))
            if high == int(core.ctrl.read(address + 4)):
                return (high << 32) | low
        raise RuntimeError('unstable 64-bit correction register')
    for _ in range(4):
        identifier = u64(ID_LO)
        status = int(core.ctrl.read(STATUS))
        rows = []
        for adc in range(8):
            delay = int(core.ctrl.read(ACTIVE_DELAY + adc * 4))
            if delay & 0x80000000:
                delay -= 1 << 32
            rows.append(from_codes(adc, delay, int(core.ctrl.read(ACTIVE_PHASE + adc * 4)), sample_rate_msps=rate))
        actual_crc = int(core.ctrl.read(ACTIVE_CONFIG_CRC))
        tag = u64(ACTIVE_TAG_LO)
        effective = u64(EFFECTIVE_LO)
        if identifier == u64(ID_LO):
            break
    else:
        raise RuntimeError('correction changed during register snapshot')
    checked = actual_crc == configuration_crc(rows, rate)
    # Reset model 0 is implemented by exact unity rather than initialized RAM.
    if identifier == 0 and actual_crc == 0 and all(x['delay_code'] == x['phase_code'] == 0 for x in rows):
        checked = True
    busy = bool(status & 1)
    if not busy and not (status & 4):
        core.ctrl.write(SNAPSHOT, 1)
        import time
        deadline = time.monotonic() + 0.2
        while int(core.ctrl.read(STATUS)) & 16:
            if time.monotonic() >= deadline:
                raise RuntimeError('correction counter snapshot did not acknowledge')
            time.sleep(0.001)
    return dict(board_id=int(core.ctrl.read(core.regs.BOARD_ID)), correction_id=str(identifier),
                model_tag=str(tag), effective_sample0=str(effective),
                state='FAULT' if status & 4 or not checked else 'PENDING' if busy else 'APPLIED',
                committed=checked and not bool(status & 4), output_applied=checked and not busy,
                sample_rate_msps=rate, channels=rows, configuration_crc32=actual_crc,
                identity=identity(rows, rate), capabilities=capabilities(rate),
                table_crc32=int(core.ctrl.read(TABLE_CRC)),
                loaded_words=int(core.ctrl.read(LOADED)), errors=int(core.ctrl.read(ERRORS)),
                saturation_by_adc=[int(core.ctrl.read(CLIPS+a*4)) for a in range(8)])


def apply_hardware(core, request, before_mutation=None):
    import time
    required = {'expected_board_id', 'expected_correction_id', 'channels'}
    if not isinstance(request, dict) or set(request) - required - {'model_tag'} or not required <= set(request):
        raise ValueError('correction requires board, expected correction id and channels; optional model_tag')
    before = read_hardware(core)
    if type(request['expected_board_id']) is not int or request['expected_board_id'] != before['board_id']:
        raise ValueError('correction target board mismatch')
    def identifier(value):
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError('64-bit identifiers must be integers or decimal strings')
        if isinstance(value, str) and (not value.isascii() or not value.isdecimal()):
            raise ValueError('identifier must be an unsigned decimal integer')
        number = int(value)
        if not 0 <= number < 1 << 64:
            raise ValueError('identifier outside uint64')
        return number
    expected = identifier(request['expected_correction_id'])
    tag = identifier(request.get('model_tag', 0))
    if expected != int(before['correction_id']) or before['state'] != 'APPLIED':
        raise RuntimeError('correction busy, faulted or expected id is stale')
    rows = merge_channels(before['channels'], request['channels'], sample_rate_msps=before['sample_rate_msps'])
    words = list(table_words(rows))
    crc = table_crc(words)
    start_errors = before['errors']
    if before_mutation is not None:
        before_mutation()
    core.ctrl.write(COMMAND, 1)
    for adc, row in enumerate(rows):
        core.ctrl.write(SHADOW_DELAY+adc*4, row['delay_code'] & 0xffffffff)
        core.ctrl.write(SHADOW_PHASE+adc*4, row['phase_code'])
    for word in words:
        core.ctrl.write(DATA, word)
    if int(core.ctrl.read(LOADED)) != COEFFICIENT_WORDS or int(core.ctrl.read(TABLE_CRC)) != crc:
        core.ctrl.write(COMMAND, 4)
        raise RuntimeError('correction coefficient count/CRC mismatch; not committed')
    for addr, value in ((EXPECTED_CRC, crc), (CONFIG_CRC, configuration_crc(rows, before['sample_rate_msps'])),
                        (TAG_LO, tag & 0xffffffff), (TAG_HI, tag >> 32),
                        (EXPECTED_ID_LO, expected & 0xffffffff), (EXPECTED_ID_HI, expected >> 32)):
        core.ctrl.write(addr, value)
    core.ctrl.write(COMMAND, 2)
    after = read_hardware(core)
    if int(after['correction_id']) != expected + 1 or after['errors'] != start_errors:
        raise RuntimeError('correction commit was rejected')
    # A stopped board has no FFT output ACK until START; return PENDING honestly.
    deadline = time.monotonic() + (1.0 if core.read_status().get('streaming') else 0.0)
    while not after['output_applied'] and time.monotonic() < deadline:
        time.sleep(0.01)
        after = read_hardware(core)
    return dict(after, requested=request)
