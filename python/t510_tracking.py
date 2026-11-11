"""Continuous science model reference and guarded board queue driver.

Only integer data time enters model evaluation. Source propagation and F
correction have separate channel banks; the queue never synthesizes either by
negating the other. No PYNQ import is needed for the independent numeric gates.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import struct
import time
import zlib

from .t510_science_wire import FORMAT, SEGMENT_TICKS, encode_segment, uint, sint
from .t510_correction import split_delay

CORE_VERSION = 0x00010039
MASK64 = (1 << 64) - 1
Q48 = 1 << 48
CAPACITY = 32
VALID, TRANSITION, HISTORY_SHORT, SATURATED, FAULT, MODEL_EXPIRED, TIME_INVALID = (1, 2, 4, 8, 16, 32, 64)
BASE = 0xE600
STATUS, COMMAND, DATA, LOADED, ACTUAL_CRC, EXPECTED_CRC = (BASE + i for i in (0, 4, 8, 12, 16, 20))
PUBLISHED, F_CONSUMED, SOURCE_CONSUMED, ERRORS = (BASE + i for i in (24, 28, 32, 36))
ORIGIN, ACTIVE_ID, OUTPUT_ID, QUEUED_UNTIL, PLAN_TAG = (BASE + i for i in (40, 48, 56, 64, 72))
REGISTER_FORMAT = BASE + 80


def round_shift(value: int, bits: int) -> int:
    """Nearest integer, exact half away from zero (including negative input)."""
    return ((value + (1 << (bits - 1))) >> bits) if value >= 0 else -((-value + (1 << (bits - 1))) >> bits)


def evaluate(channel: dict, elapsed_raw_ticks: int) -> tuple[int, int]:
    if not 0 <= elapsed_raw_ticks < SEGMENT_TICKS:
        raise ValueError('evaluation outside model interval')
    delay = sint(channel['delay_q48']) + sint(channel['delay_rate_q48']) * elapsed_raw_ticks
    if abs(delay) > 4095 * Q48:
        raise ValueError('executed delay outside ring range')
    phase = (uint(channel['phase_u64']) + sint(channel['phase_rate_i64']) * elapsed_raw_ticks) & MASK64
    return delay, phase


def applied(channel: dict, elapsed_raw_ticks: int) -> dict:
    delay, phase = evaluate(channel, elapsed_raw_ticks)
    code = round_shift(delay, 32)
    coarse, fine = split_delay(code)
    return dict(delay_q48=delay, delay_code=code, coarse_samples=coarse,
                fine_code=fine, phase_u64=phase)


ATAN_TURNS32 = tuple(round(math.atan(2.0 ** -i) / (2 * math.pi) * (1 << 32)) for i in range(24))
CORDIC_GAIN_Q30 = round(math.prod(1 / math.sqrt(1 + 2.0 ** (-2 * i)) for i in range(24)) * (1 << 30))


def cordic(phase_u64: int) -> tuple[int, int]:
    """Bit-exact 24-step pipelined RTL oracle, signed Q2.16 coefficients."""
    phase = (phase_u64 & MASK64) >> 32
    # Exact cardinal rotations also guarantee the historical zero bypass.
    cardinals = {0: (65536, 0), 1 << 30: (0, 65536), 1 << 31: (-65536, 0), 3 << 30: (0, -65536)}
    if phase in cardinals:
        return cardinals[phase]
    flip = (phase >> 30) in (1, 2)
    z = ((phase - (0x80000000 if flip else 0) + 0x80000000) & 0xffffffff) - 0x80000000
    x, y = (-CORDIC_GAIN_Q30 if flip else CORDIC_GAIN_Q30), 0
    for i, angle in enumerate(ATAN_TURNS32):
        if z >= 0:
            x, y, z = x - (y >> i), y + (x >> i), z - angle
        else:
            x, y, z = x + (y >> i), y - (x >> i), z + angle
    return round_shift(x, 14), round_shift(y, 14)


def coefficient(channel: dict, elapsed_raw_ticks: int, raw_bin: int) -> tuple[int, int]:
    if type(raw_bin) is not int or not 0 <= raw_bin < 4096:
        raise ValueError('raw FFT bin outside 0..4095')
    setting = applied(channel, elapsed_raw_ticks)
    k = raw_bin if raw_bin < 2048 else raw_bin - 4096
    angle = (setting['phase_u64'] - (setting['fine_code'] * k << 36)) & MASK64
    return cordic(angle)


@dataclass(frozen=True)
class ModelResult:
    segment_id: int
    reference_sample0: int
    valid_until_sample0: int
    source_epoch: int
    source_model_id: int
    flags: int
    channels: tuple


class ModelQueue:
    """Data-time queue oracle. Expiration is latched; later refill cannot revive it."""
    def __init__(self, plan_tag: str, configuration_crc32: int, sample_rate_msps: int):
        self.plan_tag, self.crc, self.rate = plan_tag, configuration_crc32, sample_rate_msps
        self.pending = deque()
        self.origin = None
        self.state = 'EMPTY'
        self.last_segment = None
        self.last_sample0 = None
        self.active = None

    def load(self, segments):
        if self.state in ('EXPIRED', 'TIME_INVALID', 'CANCELLED'):
            raise RuntimeError('terminal observation: explicit new observation required')
        if not 1 <= len(segments) <= CAPACITY - len(self.pending):
            raise ValueError('queue capacity exceeded')
        previous = self.last_segment
        for segment in segments:
            encode_segment(segment, self.plan_tag, self.crc, self.rate)
            if previous:
                if uint(segment['segment_id']) <= uint(previous['segment_id']) or segment['model_reference_sample0'] != previous['valid_until_sample0']:
                    raise ValueError('nonconsecutive or duplicate model')
                if segment['source_epoch'] != previous['source_epoch']:
                    raise ValueError('source reset requires a new observation')
            elif uint(segment['model_reference_sample0']) != 0:
                raise ValueError('initial model must begin at offset zero')
            previous = segment
        # Validation precedes any mutation, including the last-segment cursor.
        self.pending.extend(segments)
        self.last_segment = previous
        if self.state == 'EMPTY': self.state = 'LOADED'

    def arm(self, origin_sample0: int):
        if self.state != 'LOADED' or len(self.pending) != CAPACITY or not 0 <= origin_sample0 <= MASK64 - CAPACITY * SEGMENT_TICKS:
            raise RuntimeError('arm requires all 32 initial models and valid origin')
        self.origin = origin_sample0
        self.state = 'ARMED'

    def cancel(self):
        self.state = 'CANCELLED'

    def frame(self, sample0: int, *, time_valid: bool = True):
        if self.origin is None:
            raise RuntimeError('not armed')
        if not time_valid or sample0 < self.origin or (self.last_sample0 is not None and sample0 < self.last_sample0):
            self.state = 'TIME_INVALID'
        if self.state in ('EXPIRED', 'TIME_INVALID', 'CANCELLED'):
            flag = {'EXPIRED': MODEL_EXPIRED, 'TIME_INVALID': TIME_INVALID, 'CANCELLED': FAULT}[self.state]
            return ModelResult(0, 0, 0, 0, 0, flag, ())
        self.last_sample0 = sample0
        offset = sample0 - self.origin
        while self.pending and uint(self.pending[0]['model_reference_sample0']) <= offset:
            self.active = self.pending.popleft()
        if self.active is None or offset >= uint(self.active['valid_until_sample0']):
            self.state = 'EXPIRED'
            return ModelResult(0, 0, 0, 0, 0, MODEL_EXPIRED, ())
        s = self.active
        self.state = 'ACTIVE'
        elapsed = offset - uint(s['model_reference_sample0'])
        return ModelResult(uint(s['segment_id']), self.origin + uint(s['model_reference_sample0']),
                           self.origin + uint(s['valid_until_sample0']), uint(s['source_epoch']),
                           uint(s['source_model_id']), VALID, tuple(applied(c, elapsed) for c in s['channels']))


def capability(core_version: int):
    return dict(supported=core_version == CORE_VERSION, format=FORMAT, queue_capacity=CAPACITY,
                segment_ticks=str(SEGMENT_TICKS), raw_sample_rate_hz=320000000,
                phase_budget_deg=0.1, requires_time_mapping=True, source_kinds=['tone'], source_rf_hz=[180000000,220000000,240000000], marker_calibration=True)


def read_u64(ctrl, address):
    for _ in range(4):
        hi = int(ctrl.read(address + 4)); lo = int(ctrl.read(address))
        if int(ctrl.read(address + 4)) == hi: return (hi << 32) | lo
    raise RuntimeError('unstable tracking register snapshot')


def status(core):
    version = int(core.ctrl.read(0))
    cap = capability(version)
    if not cap['supported']: return dict(capabilities=cap, state='UNSUPPORTED', core_version=hex(version))
    if int(core.ctrl.read(REGISTER_FORMAT)) != 0x53434d31:
        raise RuntimeError('tracking aperture identity mismatch')
    deadline=time.monotonic()+1
    while int(core.ctrl.read(STATUS))&64:
        if time.monotonic()>deadline: raise RuntimeError('previous tracking time snapshot still busy')
        time.sleep(.001)
    previous_snapshot=int(core.ctrl.read(BASE+0x7c))
    core.ctrl.write(COMMAND,32)
    while int(core.ctrl.read(STATUS))&64 or int(core.ctrl.read(BASE+0x7c))==previous_snapshot:
        if time.monotonic()>deadline: raise RuntimeError('tracking time snapshot did not acknowledge')
        time.sleep(.001)
    flags = int(core.ctrl.read(STATUS))
    if not flags&128: raise RuntimeError('tracking time snapshot is not valid')
    return dict(capabilities=cap, state=('CANCELLED' if flags & 32 else 'TIME_INVALID' if flags & 16 else 'EXPIRED' if flags & 8 else
                'ACTIVE' if flags & 4 else 'QUEUED' if flags & 2 else 'LOADED' if flags & 1 else 'EMPTY'),
                model_expired=bool(flags & 8), time_valid=not bool(flags & 16),
                origin_sample0=str(read_u64(core.ctrl, ORIGIN)), active_segment_id=str(read_u64(core.ctrl, ACTIVE_ID)),
                output_segment_id=str(read_u64(core.ctrl, OUTPUT_ID)), plan_tag=str(read_u64(core.ctrl, PLAN_TAG)),
                queued_until_offset=str(read_u64(core.ctrl, QUEUED_UNTIL)),
                snapshot_sequence=int(core.ctrl.read(BASE+0x7c)),
                snapshot_f_state=int(core.ctrl.read(BASE+0x78)),publishing=bool(flags&256),
                published=int(core.ctrl.read(PUBLISHED)), f_consumed=int(core.ctrl.read(F_CONSUMED)),
                source_consumed=int(core.ctrl.read(SOURCE_CONSUMED)), errors=int(core.ctrl.read(ERRORS)))
