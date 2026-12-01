"""Offline continuous-model reference; no hardware queue driver.

Only integer data time enters model evaluation. Source propagation and F
correction have separate channel banks; neither is synthesized by
negating the other. No PYNQ import is needed for the independent numeric gates.
"""
from __future__ import annotations

import math

from .t510_science_wire import SEGMENT_TICKS, uint, sint
from .t510_correction import split_delay

MASK64 = (1 << 64) - 1
Q48 = 1 << 48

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
