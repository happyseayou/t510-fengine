"""Offline owner fencing of old and science Board Agent helper commands."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from python import t510_hw as hw

class ScienceBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'correction.json'
        self.patch=patch.object(hw,'CORRECTION_STATE_PATH',self.path);self.patch.start()
        self.calls=[]
        self.commands=patch.dict(hw.COMMANDS,{'set-dac':lambda r:self.calls.append(r) or {'changed':True},'status':lambda r:{'read':True},'independent-receiver-load':lambda r:{'dynamic':True}});self.commands.start()
        self.context={'owner_id':'hub:a','owner_generation':'1','observation_id':'a','operation_id':'op-a'}
    def tearDown(self):
        self.commands.stop();self.patch.stop();self.tmp.cleanup()
    def request(self):return {'request':{'channels':[]},'science_context':self.context}
    def test_owner_fences_old_writes_and_allows_reads(self):
        hw._science_dispatch('set-dac',self.request())
        with self.assertRaises(hw.HelperError):hw._science_dispatch('set-dac',{'request':{}})
        self.assertEqual(hw._science_dispatch('status',{}),{'read':True})
    def test_legacy_operation_is_not_reexecuted(self):
        a=hw._science_dispatch('set-dac',self.request());b=hw._science_dispatch('set-dac',self.request())
        self.assertEqual(a,b);self.assertEqual(len(self.calls),1)
        r=self.request();r['request']={'channels':[1]}
        with self.assertRaises(hw.HelperError):hw._science_dispatch('set-dac',r)
    def test_unknown_state_blocks_new_mutation(self):
        hw._science_dispatch('set-dac',self.request())
        path=self.path.parent/'science.json';v=json.loads(path.read_text());v['state']='UNKNOWN';path.write_text(json.dumps(v))
        self.context['operation_id']='new'
        with self.assertRaises(hw.HelperError):hw._science_dispatch('set-dac',self.request())
    def test_dynamic_http_and_body_owner_must_match(self):
        r={'request':{**self.context,'operation_id':'different'},'science_context':self.context}
        with self.assertRaises(hw.HelperError):hw._science_dispatch('independent-receiver-load',r)
    def test_damaged_completed_evidence_never_reexecutes_hardware(self):
        from python import t510_science_control as science
        result=hw._science_dispatch('set-dac',self.request())
        path=self.path.parent/'science.json';state=science.load(path)
        record=state['legacy_operations'][self.context['operation_id']]
        self.assertEqual(science.operation_result(path,record),result)
        science._record_path(path,record['record_ref']['sha256']).unlink()
        with self.assertRaises(FileNotFoundError):hw._science_dispatch('set-dac',self.request())
        self.assertEqual(len(self.calls),1)

class ScienceBatchStatusTests(unittest.TestCase):
    def test_core38_bundle_reuses_one_controller_and_is_read_only(self):
        from types import SimpleNamespace
        core=SimpleNamespace(ctrl=SimpleNamespace(read=lambda address:0x00010038))
        controller=SimpleNamespace(require_core=lambda:core)
        status={'core_version':'0x00010038','correction':{'correction_id':'7'}}
        with patch.object(hw,'_controller',return_value=controller) as construct,patch.object(hw,'_status_snapshot',return_value=status):
            result=hw._science_operation({},'science-status')
        construct.assert_called_once()
        self.assertEqual(result['source'],status)
        self.assertEqual(result['correction']['correction_id'],'7')
        self.assertFalse(result['source_identity']['supported'])
        self.assertFalse(result['tracking']['capabilities']['supported'])

if __name__=='__main__':unittest.main()
