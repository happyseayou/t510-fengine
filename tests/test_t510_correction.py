import math
import unittest

from python import t510_correction as c


class CorrectionReferenceTests(unittest.TestCase):
    def test_split_and_physical_units(self):
        for fs in (160, 320):
            for samples in (-4095, -4, -3, -1, -.5, 0, .5, 1, 3, 4, 4095):
                row = c.channel(0, samples * 1000 / fs, sample_rate_msps=fs)
                self.assertEqual(row['coarse_samples'] * c.ONE + row['fine_code'], row['delay_code'])
                self.assertLessEqual(abs(row['fine_code']), c.ONE // 2)
                self.assertEqual(row['coarse_samples'], c.nearest(samples))
        row = c.channel(1, 101)
        self.assertEqual(row['coarse_samples'], 32)
        self.assertAlmostEqual(row['fine_ns'], 1, places=4)

    def test_signed_frequency_and_independent_phase(self):
        row = c.channel(1, 1)
        for k in (0, 256, 2048, 3840):
            re, im = c.coefficient(row, k)
            signed = k if k < 2048 else k - 4096
            actual = math.atan2(im, re)
            expected = -2 * math.pi * signed * row['fine_code'] / (4096 * c.ONE)
            self.assertLess(abs(actual - expected), 2e-5)
        self.assertAlmostEqual(c.theoretical_phase(3.125, 0, 20e6), -22.5)
        self.assertAlmostEqual(c.theoretical_phase(1, 0, 20e6), -7.2)

    def test_identity_quadrants_rounding_and_saturation(self):
        for i, q in ((0, 0), (-32768, 32767), (123, -321), (32767, 32767)):
            self.assertEqual(c.rotate(i, q, c.ONE, 0), ((i, q), 0))
        self.assertEqual(c.rotate(123, -321, 0, c.ONE), ((321, 123), 0))
        self.assertEqual(c.rotate(-32768, 32767, 0, -c.ONE), ((32767, 32767), 1))
        self.assertEqual(c.rotate(1, -1, c.ONE // 2, 0), ((1, -1), 0))

    def test_merge_rejects_ambiguous_requests(self):
        original = [c.channel(i, sample_rate_msps=160) for i in range(8)]
        changed = c.merge_channels(original, [{'adc': 1, 'delay_ns': 6.25}], sample_rate_msps=160)
        self.assertEqual(changed[1]['coarse_samples'], 1)
        self.assertEqual(changed[0], original[0])
        for bad in ([], [{'adc': 8, 'phase_deg': 0}], [{'adc': 0}],
                    [{'adc': 0, 'delay_ns': float('nan')}],
                    [{'adc': 0, 'delay_ns': True}],
                    [{'adc': 0, 'phase_deg': 181}],
                    [{'adc': 0, 'delay_ns': 1, 'rate': 0}],
                    [{'adc': 0, 'phase_deg': 0}] * 2):
            with self.assertRaises(ValueError):
                c.merge_channels(original, bad, sample_rate_msps=160)
        with self.assertRaises(ValueError):
            c.channel(0, 4096 * 3.125)

    def test_table_order_and_crc(self):
        rows = [c.channel(i) for i in range(8)]
        words = list(c.table_words(rows))
        self.assertEqual(len(words), c.COEFFICIENT_WORDS)
        self.assertEqual(words, [c.ONE, 0] * (8 * 4096))
        crc = c.table_crc(words)
        words[-1] ^= 1
        self.assertNotEqual(crc, c.table_crc(words))
        other = c.merge_channels(rows, [{'adc': 7, 'phase_deg': 90}], sample_rate_msps=320)
        self.assertNotEqual(c.configuration_crc(rows, 320), c.configuration_crc(other, 320))


if __name__ == '__main__':
    unittest.main()
