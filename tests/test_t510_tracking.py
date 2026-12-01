import math
import random
import unittest

from python.t510_tracking import (MASK64, Q48, applied,
    coefficient, cordic, round_shift)


def channel(delay=0, rate=0, phase=0, phase_rate=0, adc=0):
    return dict(adc=adc, delay_q48=str(delay), delay_rate_q48=str(rate),
                phase_u64=str(phase), phase_rate_i64=str(phase_rate))


class TrackingTests(unittest.TestCase):
    def test_signed_round_and_split(self):
        for half, coarse in [(Q48//2, 1), (-Q48//2, -1), (3*Q48//2, 2), (-3*Q48//2, -2)]:
            actual = applied(channel(half), 0)
            self.assertEqual(actual['coarse_samples'], coarse)
        for n in (-7, -3, -1, 1, 3, 7):
            self.assertEqual(round_shift(n, 1), int(math.copysign(math.ceil(abs(n)/2), n)))
        for delay in (-4095*Q48, 4095*Q48):
            self.assertEqual(applied(channel(delay), 0)['coarse_samples'], delay//Q48)

    def test_cordic_independent_float(self):
        rng = random.Random(39)
        for phase in [0, 1<<62, 1<<63, 3<<62, MASK64] + [rng.getrandbits(64) for _ in range(10000)]:
            re, im = cordic(phase)
            angle = phase / (1<<64) * 2*math.pi
            self.assertLessEqual(abs(re - 65536*math.cos(angle)), 0.52)
            self.assertLessEqual(abs(im - 65536*math.sin(angle)), 0.52)
            error = math.remainder(math.atan2(im, re) - angle, 2*math.pi)
            self.assertLess(abs(math.degrees(error)), 0.001)

    def test_signed_bins_and_center_phase(self):
        row = channel(Q48//4, phase=1<<62)
        for k in (0, 256, 2047, 2048, 3840, 4095):
            re, im = coefficient(row, 0, k)
            signed_k = k if k < 2048 else k - 4096
            angle = math.pi/2 - 2*math.pi*signed_k/4096*.25
            self.assertLess(abs(math.remainder(math.atan2(im,re)-angle,2*math.pi)), math.radians(.001))
        self.assertEqual(coefficient(channel(), 0, 2048), (65536, 0))


if __name__ == '__main__': unittest.main()
