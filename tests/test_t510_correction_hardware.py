import struct
import types
import unittest
import zlib
from python import t510_correction as c


class Registers:
    def __init__(self, pending=False):
        self.words = {0: c.CORE_VERSION, 4: 1, 8: 320_000_000,
                      c.STATUS: 8, c.TABLE_CRC: 0, c.ERRORS: 0}
        self.writes = []
        self.pending = pending
        self.bad_crc = False
        self.crc = 0

    def read(self, address):
        value = self.words.get(address, 0)
        return value ^ 1 if address == c.TABLE_CRC and self.bad_crc else value

    def write(self, address, value):
        self.writes.append((address, value))
        if address == c.COMMAND and value == 1:
            self.words[c.LOADED] = 0
            self.words[c.STATUS] = 10
            self.words[c.TABLE_CRC] = 0
            self.crc = 0
        elif address == c.DATA:
            self.words[c.LOADED] += 1
            self.crc = zlib.crc32(struct.pack('<I', value), self.crc)
            self.words[c.TABLE_CRC] = self.crc
        elif address == c.COMMAND and value == 2:
            assert self.words[c.LOADED] == c.COEFFICIENT_WORDS
            assert self.words[c.TABLE_CRC] == self.words[c.EXPECTED_CRC]
            self.words[c.ID_LO] = self.words.get(c.ID_LO, 0) + 1
            self.words[c.STATUS] = 1 if self.pending else 8
            for adc in range(8):
                self.words[c.ACTIVE_DELAY + adc * 4] = self.words[c.SHADOW_DELAY + adc * 4]
                self.words[c.ACTIVE_PHASE + adc * 4] = self.words[c.SHADOW_PHASE + adc * 4]
            self.words[c.ACTIVE_CONFIG_CRC] = self.words[c.CONFIG_CRC]
            self.words[c.ACTIVE_TAG_LO] = self.words[c.TAG_LO]
            self.words[c.ACTIVE_TAG_HI] = self.words[c.TAG_HI]
        elif address == c.COMMAND and value == 4:
            self.words[c.STATUS] = 8
        elif address == c.SNAPSHOT:
            pass
        else:
            self.words[address] = value


def core(pending=False):
    return types.SimpleNamespace(ctrl=Registers(pending),
        regs=types.SimpleNamespace(CORE_VERSION=0, BOARD_ID=4, SCIENCE_SAMPLE_RATE_HZ=8),
        read_status=lambda: {'streaming': False})


class HardwareProtocolTests(unittest.TestCase):
    def test_actual_registers_and_transaction(self):
        device = core()
        called = []
        result = c.apply_hardware(device, dict(expected_board_id=1,
            expected_correction_id='0', model_tag=str(2**64-1),
            channels=[dict(adc=1, delay_ns=101, phase_deg=90)]),
            before_mutation=lambda: called.append(True))
        self.assertEqual(called, [True])
        self.assertTrue(result['output_applied'])
        self.assertEqual(result['correction_id'], '1')
        self.assertEqual(result['model_tag'], str(2**64-1))
        self.assertEqual(result['channels'][1]['coarse_samples'], 32)
        self.assertAlmostEqual(result['channels'][1]['fine_ns'], 1, places=4)
        self.assertEqual(result['channels'][0]['delay_code'], 0)
        self.assertEqual(result['loaded_words'], 65536)
        self.assertEqual(device.ctrl.writes[-1], (c.SNAPSHOT, 1))

    def test_stale_target_and_bad_schema_never_begin_mutation(self):
        for change in ({'expected_board_id': 2}, {'expected_correction_id': '1'},
                       {'expected_correction_id': 0.0}, {'delay_rate': 0},
                       {'channels': [{'adc': 1, 'delay_ns': 13000}]}):
            device = core()
            body = dict(expected_board_id=1, expected_correction_id='0', channels=[{'adc':1,'phase_deg':90}])
            body.update(change)
            with self.assertRaises((ValueError, RuntimeError)):
                c.apply_hardware(device, body, before_mutation=lambda: self.fail('invalid request mutated hardware'))
            self.assertFalse(any(a == c.COMMAND for a, _ in device.ctrl.writes))

    def test_bad_loaded_crc_aborts_without_commit(self):
        device = core()
        device.ctrl.bad_crc = True
        with self.assertRaisesRegex(RuntimeError, 'CRC'):
            c.apply_hardware(device, dict(expected_board_id=1, expected_correction_id=0,
                channels=[dict(adc=1, phase_deg=90)]))
        self.assertEqual(device.ctrl.writes[-1], (c.COMMAND, 4))
        self.assertEqual(device.ctrl.read(c.ID_LO), 0)

    def test_stopped_configuration_reports_pending_and_drift_is_fault(self):
        device = core(pending=True)
        actual = c.apply_hardware(device, dict(expected_board_id=1, expected_correction_id=0,
            channels=[dict(adc=1, delay_ns=-3.125)]))
        self.assertEqual(actual['state'], 'PENDING')
        self.assertTrue(actual['committed'])
        self.assertFalse(actual['output_applied'])
        device.ctrl.words[c.ACTIVE_DELAY + 4] ^= 1
        self.assertEqual(c.read_hardware(device)['state'], 'FAULT')


if __name__ == '__main__':
    unittest.main()
