"""Transaction replay and failure durability under a long observation history."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from python import t510_science_control as science


class ScienceJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'science.json'

    def record(self, n=0, kind='action'):
        return {'sha256': hashlib.sha256(str(n).encode()).hexdigest(), 'state': 'DONE',
                kind: 'configure' if kind == 'command' else 'tracking-load',
                'request': {'n': n, 'words': list(range(1000))},
                'result': {'n': n, 'sample0': '18446744073709551615',
                           'snapshot': list(range(2000)), 'nested': {'ok': True}}}

    def test_large_legacy_history_migrates_without_losing_exact_replay(self):
        original = {'state': 'VERIFIED', 'owner': {'observation_id': 'obs'},
                    'operations': {str(i): self.record(i) for i in range(100)},
                    'legacy_operations': {str(i): self.record(i, 'command') for i in range(100)}}
        self.path.write_text(science.canonical(original))
        old_bytes = self.path.stat().st_size
        self.assertEqual(science.load(self.path), original)
        self.assertFalse(self.path.with_name('science.json.records').exists(), 'reads must not migrate')
        science.save(self.path, original)
        index = science.load(self.path)
        self.assertLess(self.path.stat().st_size, old_bytes / 10)
        for table in ('operations', 'legacy_operations'):
            for key, record in original[table].items():
                self.assertNotIn('result', index[table][key])
                self.assertNotIn('request', index[table][key])
                self.assertEqual(science.operation_result(self.path, index[table][key]), record['result'])
        self.assertIn('result', original['operations']['0'], 'caller records must not be mutated')
        # A later model update must not reserialize all completed snapshots.
        with patch.object(science, 'canonical', wraps=science.canonical) as encode:
            science.save(self.path, index)
        self.assertEqual(encode.call_count, 1)

    def test_unknown_and_in_progress_requests_remain_explicit(self):
        records = {state: {**self.record(), 'state': state} for state in ('MUTATING', 'UNKNOWN')}
        science.save(self.path, {'operations': records})
        self.assertEqual(science.load(self.path), {'operations': records})

    def test_missing_or_corrupt_evidence_is_rejected(self):
        science.save(self.path, {'operations': {'op': self.record()}})
        stub = science.load(self.path)['operations']['op']
        evidence = science._record_path(self.path, stub['record_ref']['sha256'])
        raw = evidence.read_bytes()
        evidence.write_bytes(raw + b' ')
        with self.assertRaisesRegex(RuntimeError, 'checksum'):
            science.operation_result(self.path, stub)
        evidence.unlink()
        with self.assertRaises(FileNotFoundError):
            science.operation_result(self.path, stub)

    def test_content_address_and_transaction_identity_are_both_checked(self):
        science.save(self.path, {'operations': {'op': self.record()}})
        stub = science.load(self.path)['operations']['op']
        stub['sha256'] = 'f' * 64
        with self.assertRaisesRegex(RuntimeError, 'identity'):
            science.operation_result(self.path, stub)
        stub['record_ref']['sha256'] = '../escape'
        with self.assertRaisesRegex(RuntimeError, 'digest'):
            science.operation_result(self.path, stub)

    def test_interrupted_index_publish_preserves_previous_replay(self):
        first = {'operations': {'op': self.record()}}
        science.save(self.path, first)
        before = self.path.read_bytes()
        atomic_save = science._atomic_save

        def interrupt(path, raw):
            if Path(path) == self.path:
                raise OSError('injected index publish failure')
            atomic_save(path, raw)

        with patch.object(science, '_atomic_save', side_effect=interrupt):
            with self.assertRaises(OSError):
                science.save(self.path, {'operations': {'op': self.record(), 'next': self.record(1)}})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(science.operation_result(self.path, science.load(self.path)['operations']['op']), first['operations']['op']['result'])

    def test_inline_completed_records_remain_readable(self):
        record = self.record()
        self.assertEqual(science.operation_result(self.path, record), record['result'])


if __name__ == '__main__':
    unittest.main()
