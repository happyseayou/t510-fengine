import contextlib,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from python import t510_hw as hw
from python import t510_science_worker as worker

class WorkerTests(unittest.TestCase):
 def test_sync_extra_snapshot_is_opt_out(self):
  with patch.object(hw,'_status_snapshot',return_value={'ok':True}) as read:
   for phase in ('prepare','arm'):
    self.assertEqual(hw._sync_snapshot({'compact_reply':True},None,phase),{})
    self.assertEqual(hw._sync_snapshot({},None,phase),{'snapshot':{'ok':True}})
   self.assertEqual(read.call_count,2)

 def test_sync_progress_reads_live_registers_without_snapshot(self):
  self.assertIn('sync-progress',worker.COMMANDS)
  with patch.object(hw,'_controller') as ctrl,patch.object(hw,'_status_snapshot') as snapshot:
   ctrl.return_value.require_core.return_value.read_scheduled_sync_status.side_effect=[{'generation':7},{'generation':8}]
   for gen in (7,8):
    self.assertEqual(hw._sync_progress({}),{'sync':{'generation':gen}})
   snapshot.assert_not_called()

 def test_resident_gain_and_scheduled_sync_keep_the_owner_fence(self):
  for name in ('gain-apply','dsa-apply','sync-prepare','sync-arm','sync-abort'):
   self.assertIn(name,worker.COMMANDS)
   self.assertIn(name,hw.COMMANDS)
   self.assertNotIn(name,hw._SCIENCE_READS)
   self.assertNotIn(name,hw._SCIENCE_WRITES)
  self.assertNotIn('configure',worker.COMMANDS)

 def tearDown(self):hw._CONTROLLER_CACHE_ENABLED=False;hw._CACHED_CONTROLLER=None
 def test_reuses_controller_but_verifies_actual_identity_on_every_read(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'current.bit';path.write_bytes(b'bit')
   ctrl=Mock();ctrl.require_core().read_status.return_value={'core_version':0x1003b};factory=Mock(return_value=ctrl);verify=Mock()
   with patch.object(hw,'_bitstream',lambda r:r['bitstream']),patch.object(hw,'_verify_bitstream',return_value=path),patch.object(hw,'_require_active_bitstream',verify),patch.object(hw,'_load_control'),patch.object(hw,'FEngineController',factory):
    hw._CONTROLLER_CACHE_ENABLED=True
    request={'bitstream':{'path':str(path),'sha256':'a','core_version':'0x0001003b'}}
    self.assertIs(hw._controller(request),hw._controller(request));self.assertEqual(factory.call_count,1);self.assertEqual(verify.call_count,2)
    request['bitstream']['sha256']='b';hw._controller(request);self.assertEqual(factory.call_count,2)
    ctrl.require_core().read_status.return_value={'core_version':0x10038}
    with self.assertRaises(hw.HelperError):hw._controller(request)
    self.assertIsNone(hw._CACHED_CONTROLLER)
 def test_protocol_preserves_envelopes_and_rejects_configuration(self):
  frames=[{'protocol':worker.PROTOCOL,'sequence':str(i),'command':cmd,'envelope':{'request':{'owner_id':'owner','operation_id':str(i)}}} for i,cmd in enumerate(('tracking-status','independent-receiver-load','configure'))]
  seen=[]
  def main(args):
   seen.append((args,hw._read_request()));print(json.dumps({'ok':True,'result':{'actual':True}}));return 0
  sink=io.StringIO()
  with patch.object(hw,'main',main):self.assertEqual(worker.serve(io.StringIO(''.join(json.dumps(r)+'\n' for r in frames)),sink),0)
  replies=[json.loads(s) for s in sink.getvalue().splitlines()];self.assertEqual([r['sequence'] for r in replies],['0','1','2']);self.assertEqual(len(seen),2);self.assertEqual(seen[1][1],frames[1]['envelope']);self.assertEqual(replies[-1]['exit_code'],2);self.assertIsNone(hw._CACHED_CONTROLLER)
 def test_truncated_frame_is_not_executed(self):
  with patch.object(hw,'main') as main:self.assertEqual(worker.serve(io.StringIO('{"command":"independent-receiver-load"}'),io.StringIO()),2);main.assert_not_called()

 def test_stream_gates_share_worker_but_keep_legacy_fence_and_exact_receipts(self):
  import uuid,hashlib
  from python import t510_science_control as journal
  with tempfile.TemporaryDirectory() as d:
   operation=str(uuid.uuid4());context={'owner_id':'hub:env','owner_generation':'1','observation_id':'env','operation_id':operation}
   request={'request':{'expected_board_id':1},'science_context':context}
   start=Mock(return_value={'started':True});stop=Mock(return_value={'stopped':True})
   with patch.object(hw,'CORRECTION_STATE_PATH',Path(d)/'correction.json'),patch.dict(hw.COMMANDS,{'start':start,'stop':stop}):
    self.assertIn('start',worker.COMMANDS);self.assertIn('stop',worker.COMMANDS)
    self.assertNotIn('start',hw._SCIENCE_WRITES)
    self.assertEqual(hw._science_operation_status({'request':{'operation_id':operation}})['state'],'NOT_FOUND')
    hw._science_dispatch('start',request);hw._science_dispatch('start',request);start.assert_called_once()
    receipt=hw._science_operation_status({'request':{'operation_id':operation}})
    expected={'command':'start','body':request['request'],'owner':{k:v for k,v in context.items() if k!='operation_id'}}
    self.assertEqual(receipt['request_sha256'],hashlib.sha256(journal.canonical(expected).encode()).hexdigest())
    self.assertEqual(receipt['result'],{'started':True});self.assertEqual(receipt['state'],'DONE')
    with self.assertRaises(hw.HelperError):hw._science_dispatch('start',{'request':{'expected_board_id':2},'science_context':context})
    with self.assertRaises(hw.HelperError):hw._science_dispatch('start',{'request':{},'science_context':{**context,'owner_id':'intruder'}})
    state=journal.load(hw._science_path());state['legacy_operations'][operation]={'state':'UNKNOWN','command':'start','sha256':'a'};journal.save(hw._science_path(),state)
    self.assertEqual(hw._science_operation_status({'request':{'operation_id':operation}})['state'],'UNKNOWN')
