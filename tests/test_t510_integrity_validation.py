"""The original queue stops on failed or incomplete evidence, even with exit 0."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import t510_integrity_validation as queue


class Process:
    def __init__(self, code):
        self.returncode = code

    def poll(self):
        return self.returncode


class ValidationQueueTests(unittest.TestCase):
    def run_queue(self, codes, proof_error=None, final_status="PASS", changing_sources=False):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)/"evidence"
            values = [{"frozen": "hash"}]*3 + [{"changed": "hash"}] if changing_sources else None
            with patch.object(queue, "preflight", return_value={"cases": ["unity", "mixed-gain-phase-switch"]}), \
                    patch.object(queue, "sources", side_effect=values) if values else patch.object(queue, "sources", return_value={"frozen": "hash"}), \
                    patch.object(queue, "register"), \
                    patch.object(queue.resource, "setrlimit"), \
                    patch.object(queue.subprocess, "Popen", side_effect=[Process(c) for c in codes]) as processes, \
                    patch.object(queue, "check_proof", side_effect=proof_error), \
                    patch.object(queue, "read_status", return_value=final_status), \
                    patch.object(queue.sys, "argv", ["queue", "--output", str(out)]):
                code = queue.main()
                return code, json.loads((out/"result.json").read_text()), processes.call_count

    def test_failure_stops_before_real_ip(self):
        code, result, calls = self.run_queue([2])
        self.assertEqual((code, result["status"], calls), (1, "FAIL", 1))
        self.assertEqual(result["steps"], [{"name": "digital-rtl", "returncode": 2}])

    def test_zero_exit_cannot_replace_complete_proof(self):
        code, result, calls = self.run_queue([0], proof_error=ValueError("incomplete digital proof"))
        self.assertEqual((code, result["status"], calls), (1, "FAIL", 1))
        self.assertIn("incomplete digital proof", result["error"])

    def test_unqualified_real_ip_result_is_not_pass(self):
        code, result, calls = self.run_queue([0, 0], final_status="RUNNING")
        self.assertEqual((code, result["status"], calls), (1, "FAIL", 2))

    def test_success_remains_numeric_only(self):
        code, result, calls = self.run_queue([0, 0])
        self.assertEqual((code, result["status"], calls), (0, "PASS", 2))
        self.assertFalse(result["hardware"])
        self.assertFalse(result["science_qualified"])
        self.assertEqual(len(result["steps"]), 2)

    def test_changed_sources_stop_before_next_stage(self):
        code, result, calls = self.run_queue([0], changing_sources=True)
        self.assertEqual((code, result["status"], calls), (1, "FAIL", 1))
        self.assertIn("source changed", result["error"])


if __name__ == "__main__":
    unittest.main()
