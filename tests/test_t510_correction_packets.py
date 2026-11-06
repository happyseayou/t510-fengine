import struct
import unittest
from python.packet import T510PacketHeader, STREAM_SPEC


class CorrectionPacketTests(unittest.TestCase):
    def test_v4_axis_extension_and_truncation(self):
        words = [0] * 20
        words[0] = (0x54353130 << 32) | (4 << 16) | 160
        words[1] = (1 << 48) | (STREAM_SPEC << 32)
        words[16:20] = [2**64-2, 2**64-1, 8192, (0x12345678 << 32) | 1]
        header = T510PacketHeader.from_axis_words(words)
        self.assertEqual(header.correction_id, 2**64-2)
        self.assertEqual(header.correction_model_tag, 2**64-1)
        self.assertEqual(header.correction_crc32, 0x12345678)
        self.assertEqual(header.correction_flags, 1)
        with self.assertRaises(ValueError):
            T510PacketHeader.from_axis_words(words[:16])
        words[1] |= 1 << 32
        with self.assertRaises(ValueError):
            T510PacketHeader.from_axis_words(words)

    def test_packed_header_roundtrip_and_legacy_defaults(self):
        header = T510PacketHeader(version=4, header_bytes=160, stream_type=STREAM_SPEC,
            correction_id=7, correction_model_tag=33, correction_effective_sample0=4096,
            correction_crc32=0xabcdef12, correction_flags=2)
        raw = header.to_bytes()
        self.assertEqual(len(raw), 160)
        parsed = T510PacketHeader.from_bytes(raw)
        self.assertEqual(parsed, header)
        with self.assertRaises(ValueError):
            T510PacketHeader.from_bytes(raw[:159])
        for version in (2, 3):
            legacy = T510PacketHeader(version=version)
            result = T510PacketHeader.from_bytes(legacy.to_bytes())
            self.assertEqual(result.correction_id, 0)
            self.assertEqual(result.correction_flags, 1)


if __name__ == '__main__':
    unittest.main()
