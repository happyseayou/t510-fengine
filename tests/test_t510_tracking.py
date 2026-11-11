import copy
import math
import random
import unittest

from python.t510_tracking import (ModelQueue, SEGMENT_TICKS, MASK64, Q48, applied,
    coefficient, cordic, round_shift, VALID, MODEL_EXPIRED, TIME_INVALID)
from python.t510_science_wire import encode_segment


def channel(delay=0, rate=0, phase=0, phase_rate=0, adc=0):
    return dict(adc=adc, delay_q48=str(delay), delay_rate_q48=str(rate),
                phase_u64=str(phase), phase_rate_i64=str(phase_rate))


def segment(index):
    return dict(segment_id=str(index + 1), model_reference_sample0=str(index * SEGMENT_TICKS),
                valid_until_sample0=str((index + 1) * SEGMENT_TICKS), source_epoch='23',
                source_model_id=str(100 + index), channels=[channel(adc=i) for i in range(8)],
                source_channels=[channel(adc=i) for i in range(8)])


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

    def test_raw_tick_rate_and_expiration_fail_closed(self):
        for fs in (160, 320):
            queue = ModelQueue('39', 0x12345678, fs)
            models = [segment(i) for i in range(32)]
            models[0]['channels'][1] = channel(0, 25, phase_rate=-17, adc=1)
            queue.load(models)
            queue.arm(123)  # nonzero and not frame-period divisible
            result = queue.frame(123+4096*(320//fs))
            self.assertEqual(result.channels[1]['delay_q48'], 25*4096*(320//fs))
            self.assertEqual(result.flags, VALID)
            self.assertEqual(queue.frame(123+SEGMENT_TICKS).segment_id, 2)
            self.assertEqual(queue.frame(123+32*SEGMENT_TICKS).flags, MODEL_EXPIRED)
            with self.assertRaises(RuntimeError): queue.load([segment(32)])
            self.assertEqual(queue.frame(123+32*SEGMENT_TICKS+1).flags, MODEL_EXPIRED)

    def test_batch_atomic_refill_identity_and_clock(self):
        q = ModelQueue('1', 2, 320)
        bad = [segment(i) for i in range(32)]
        bad[-1]['channels'][0]['delay_q48'] = str(4096*Q48)
        with self.assertRaises(ValueError): q.load(bad)
        self.assertEqual(len(q.pending), 0)
        q.load([segment(i) for i in range(32)]); q.arm(999)
        q.frame(999+16*SEGMENT_TICKS)
        q.load([segment(i) for i in range(32,48)])
        self.assertEqual(q.frame(999+32*SEGMENT_TICKS).segment_id,33)
        self.assertEqual(q.frame(998).flags,TIME_INVALID)
        self.assertEqual(q.frame(999+33*SEGMENT_TICKS).flags,TIME_INVALID)

    def test_wire_all_signed_endpoints_crc(self):
        row = segment(0)
        row['channels'][0]['phase_rate_i64'] = str(-(1<<63))
        row['source_channels'][7]['phase_u64'] = str(MASK64)
        encoded = encode_segment(row, str(MASK64), 0xffffffff, 320)
        self.assertEqual(encoded['word_count'], 144)
        self.assertEqual(encoded['words'][2:4], [0xffffffff, 0xffffffff])
        self.assertEqual(encoded['words'][140:142], [0xffffffff, 0xffffffff])
        duplicate = copy.deepcopy(row); duplicate['channels'][2]['adc'] = 1
        with self.assertRaises(ValueError): encode_segment(duplicate, '1', 0, 320)


if __name__ == '__main__': unittest.main()
