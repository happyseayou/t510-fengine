import unittest
from types import SimpleNamespace
from python import t510_integrity as integrity


class Registers:
    def __init__(self):
        self.values = {integrity.BASE: 2, integrity.BASE+8: 0,
                       integrity.BASE+12: 0, integrity.BASE+16: integrity.MAGIC,
                       integrity.BASE+20: 1, integrity.BASE+24: 6,
                       integrity.BASE+28: 64, integrity.BASE+32: 7}
        self.writes = []
        self.acknowledge = True

    def read(self, address):
        return self.values.get(address, 0)

    def write(self, address, value):
        self.writes.append((address, value))
        self.values[integrity.BASE+8] += 1
        self.values[integrity.BASE] = 2 if self.acknowledge else 1


class IntegrityTests(unittest.TestCase):
    def test_first_fault_has_exact_uint64_identity_and_no_science_approval(self):
        c = Registers()
        value = 2**63+12345
        words = [1 | (1 << 8) | (3 << 16), 17, 4, 0,
                 value & 0xffffffff, value >> 32,
                 (value+40960) & 0xffffffff, (value+40960) >> 32,
                 3, 0x89abcdef, 0x12345678, 9, 0, 15, 0, 0]
        for w, word in enumerate(words):
            c.values[integrity.RECORD_BASE+3*64+w*4] = word
        result = integrity.snapshot(SimpleNamespace(ctrl=c))
        self.assertEqual(result["state"], "FAULT")
        self.assertFalse(result["science_qualified"])
        self.assertEqual(result["schema"], "t510.integrity.v1")
        self.assertFalse(result["spec_fifo_probes"])
        self.assertEqual(len(result["records"]), 6)
        record = result["records"][3]
        self.assertEqual(record["expected_sample0"], str(value))
        self.assertEqual(record["actual_sample0"], str(value+40960))
        self.assertEqual(record["model_id"], str(0x1234567889abcdef))
        self.assertEqual(c.writes, [(integrity.BASE+4, 1)])

    def test_fifo_snapshot_preserves_slot_identity_and_packet_position(self):
        c = Registers()
        c.values.update({integrity.BASE+20: 2, integrity.BASE+24: 8, integrity.BASE+32: 15})
        for slot in (2, 6, 7):
            base = integrity.RECORD_BASE + slot*64
            if slot == 6:
                continue
            c.values[base] = 1 | 1 << 8 | slot << 16
            c.values[base+16] = 123
            c.values[base+20] = 1 << 31
            c.values[base+24] = 123 + 44988
            c.values[base+28] = 1 << 31
            c.values[base+32] = (3840 << 16) | (13 if slot == 2 else 973)
        result = integrity.snapshot(SimpleNamespace(ctrl=c))
        self.assertEqual(result["schema"], "t510.integrity.v2")
        self.assertTrue(result["spec_fifo_probes"])
        self.assertEqual(result["state"], "FAULT")
        self.assertEqual(len(result["records"]), 8)
        write, read = result["records"][6:]
        self.assertEqual(write["stage"], "spec_fifo_write")
        self.assertFalse(write["fault"])
        self.assertTrue(write["monitor_only"])
        self.assertEqual(read["stage"], "spec_fifo_read")
        self.assertTrue(read["monitor_only"])
        self.assertEqual(read["frame_beat"], 973)
        self.assertEqual(read["expected_chan0"], 3840)
        for r in (read, result["records"][2]):
            self.assertEqual((r["chan0"], r["packet_beat"]), (3840, 13))
            self.assertEqual(r["actual_sample0"], str(2**63+123+44988))
        self.assertEqual(c.writes, [(integrity.BASE+4, 1)])

    def test_fifo_malformed_channel_and_invalid_cause(self):
        words = [1 | 7 << 8 | 6 << 16] + [0]*15
        words[8] = 0x401
        self.assertIsNone(integrity.decode_record(words, 6)["chan0"])
        words[0] = 1 | 6 << 8 | 6 << 16
        with self.assertRaises(ValueError):
            integrity.decode_record(words, 6)

    def test_mixed_v1_and_v2_geometry_never_issues_request(self):
        for slots, bits in ((6, 7), (6, 15), (8, 7)):
            c = Registers()
            c.values.update({integrity.BASE+20: 2, integrity.BASE+24: slots, integrity.BASE+32: bits})
            with self.assertRaisesRegex(RuntimeError, "contract mismatch"):
                integrity.snapshot(SimpleNamespace(ctrl=c))
            self.assertEqual(c.writes, [])

    def test_unsupported_firmware_does_not_write(self):
        c = Registers(); c.values[integrity.BASE+16] = 0
        result = integrity.snapshot(SimpleNamespace(ctrl=c))
        self.assertEqual(result["state"], "UNSUPPORTED")
        self.assertEqual(c.writes, [])

    def test_wrong_version_or_geometry_rejected_before_request(self):
        for offset in (20, 24, 28, 32):
            c = Registers(); c.values[integrity.BASE+offset] = 99
            with self.assertRaisesRegex(RuntimeError, "contract mismatch"):
                integrity.snapshot(SimpleNamespace(ctrl=c))
            self.assertEqual(c.writes, [])

    def test_timeout_retains_request_and_next_read_does_not_resubmit(self):
        c = Registers(); c.acknowledge = False
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "request retained"):
                integrity.snapshot(SimpleNamespace(ctrl=c), timeout=0)
        self.assertEqual(c.writes, [(integrity.BASE+4, 1)])
        c.values[integrity.BASE] = 1
        original_read = c.read
        polls = 0

        def completing_read(address):
            nonlocal polls
            if address == integrity.BASE:
                polls += 1
                if polls >= 2:
                    c.values[integrity.BASE] = 2
            return original_read(address)

        c.read = completing_read
        result = integrity.snapshot(SimpleNamespace(ctrl=c))
        self.assertTrue(result["reconciled_pending_request"])
        self.assertEqual(result["snapshot_sequence"], "1")
        self.assertEqual(c.writes, [(integrity.BASE+4, 1)])

    def test_unknown_cause_stage_and_overflow_are_rejected(self):
        for status in (1 | (99 << 8), 1 | (1 << 8) | (5 << 16)):
            with self.assertRaises(ValueError):
                integrity.decode_record([status]+[0]*15, 0)
        c = Registers(); c.values[integrity.BASE+8] = 0xffffffff
        with self.assertRaisesRegex(RuntimeError, "sequence exhausted"):
            integrity.snapshot(SimpleNamespace(ctrl=c))
        self.assertEqual(c.writes, [])


if __name__ == "__main__":
    unittest.main()
