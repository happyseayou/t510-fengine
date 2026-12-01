import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import t510_xengine_control_repair_queue as repair

class RepairQueueTests(unittest.TestCase):
 def test_preflight_does_not_take_over_a_faulted_or_running_observation(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder);(p/'observation.json').write_text(json.dumps({'id':'old','state':'FAULT','error':'operation ledger full'}))
   q=repair.Queue.__new__(repair.Queue);q.a=SimpleNamespace(failed_evidence=p);q.cfg={};q.event=Mock();q.remote=Mock()
   c=Mock();c.call.return_value={'state':'FAULT'}
   with patch.object(repair,'HubClient',return_value=c),self.assertRaisesRegex(RuntimeError,'stopped and drained'):
    q.preflight()
   q.remote.assert_not_called()
   self.assertTrue(all(call.args[0].startswith('/api/v1/science/observations/') for call in c.call.call_args_list))
 def test_failed_install_never_releases_maintenance_or_starts_observation(self):
  q=repair.Queue.__new__(repair.Queue);q.a=SimpleNamespace(seconds=65);q.save=Mock();q.command=Mock()
  q.preflight=Mock();q.reserve=Mock();q.stage=Mock();q.build=Mock();q.install=Mock(side_effect=RuntimeError('install rejected'))
  q.action=Mock();q.ledger_gate=Mock();q.submit_startup=Mock();seen=[]
  def step(name,fn):seen.append(name);return fn()
  q.step=step
  with self.assertRaisesRegex(RuntimeError,'install rejected'):q.run()
  self.assertEqual(seen[-1],'install_engine');q.action.assert_not_called();q.ledger_gate.assert_not_called();q.submit_startup.assert_not_called()
  self.assertEqual(q.save.call_args.kwargs['state'],'FAIL')

if __name__=='__main__':unittest.main()
