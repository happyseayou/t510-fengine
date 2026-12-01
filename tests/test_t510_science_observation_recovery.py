"""A maintenance continuation must not adopt live or uncertain installation work."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from t510_science_observation_queue import PLAN, queue_plan, recovery_state


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.previous = dict(state='FAIL', phase='worker_gate', completed=PLAN[:6],
                             finished_at=1, maintenance_observation='da072c31-4650-4386-9e18-75f8fc61c81a')

    def test_terminal_gate_reuses_only_confirmed_maintenance(self):
        self.assertEqual(recovery_state(self.previous, {'dump_ms': 500}, {'dump_ms': 500}),
                         self.previous['maintenance_observation'])
        plan = queue_plan(True)
        self.assertEqual(plan[0], 'recover_maintenance')
        self.assertEqual(plan[-1], 'submit_complete_observation')
        self.assertNotIn('reserve_maintenance', plan)
        self.assertNotIn('install_agent', plan)
        self.assertLess(plan.index('worker_gate'), plan.index('install_hub'))
        self.assertLess(plan.index('agent_ready'), plan.index('maintenance_end'))

    def test_live_unfinished_or_unconfirmed_install_is_rejected(self):
        for changed in ({'state': 'RUNNING'}, {'finished_at': None},
                        {'phase': 'install_agent'}, {'completed': PLAN[:5]}):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                recovery_state(dict(self.previous, **changed), {}, {})

    def test_changed_contract_or_invalid_identity_is_rejected(self):
        with self.assertRaises(RuntimeError):
            recovery_state(self.previous, {'dump_ms': 500}, {'dump_ms': 100})
        wrong = copy.deepcopy(self.previous)
        wrong['maintenance_observation'] = 'not-an-observation'
        with self.assertRaises(ValueError):
            recovery_state(wrong, {}, {})

    def test_hub_startup_repair_arms_deployment_and_regression_without_agent_build(self):
        plan=queue_plan(startup=True)
        self.assertEqual(plan[-1],'submit_startup_check')
        self.assertLess(plan.index('reserve_maintenance'),plan.index('install_hub'))
        self.assertLess(plan.index('maintenance_end'),plan.index('submit_startup_check'))
        self.assertNotIn('build_agent',plan)
        self.assertNotIn('worker_gate',plan)


if __name__ == '__main__':
    unittest.main()
