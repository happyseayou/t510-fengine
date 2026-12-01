import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import t510_science_start_probe as probe


class ProbeTests(unittest.TestCase):
    def config(self):
        return dict(collector_id='c', agent_node_id='x', wiring_id='w',
            signal_condition=dict(adc_dsa_db=6,time_gain=1,spec_gain=1),
            board_configurations={'320':dict(update_mode='clock_preserving',receiver_stream_accepting=False)},
            science_configuration=dict(array=dict(antennas=[dict(enu_m=[1,2,3])]),metadata={}))

    def execute_probe(self, fail=None, wrong_channels=False):
        writes=[]
        class Client:
            def call(self,path,body=None):
                if path=='/api/v1/collectors':return dict(items=[dict(id='c',claimed_by=None)])
                if path=='/api/v1/science/observations':return dict(id='obs')
                if body is None:return dict(state='STOPPED')
                action=path.rsplit('/',1)[1];writes.append(action)
                if action==fail:raise TimeoutError('unknown '+action+' outcome')
                state='WARMING';result={}
                if action=='read':
                    result=dict(hardware=dict(source=dict(core_version='0x00010039',channelizer=dict(overflow_count=1)),source_identity=dict(saturation_counts=[0]*8),correction=dict(sample_rate_msps=320,channels=[dict(delay_code=0,phase_code=0)]*8,saturation_by_adc=[0]*8)),xengine=dict(state='faulted',error='SPEC overflow'))
                if action=='start':result=dict(board=dict(snapshot=dict(channelizer=dict(overflow_count=1))))
                if action=='timing_capture':
                    result=dict(capture_id='capture',kind='tone',source=dict(marker_active=False),channels=[dict(adc=i,adc_iq=[[0,0]]*4096,dac_iq=[[0,0]]*4096) for i in ([0] if wrong_channels else body['channels'])])
                if action=='stop':state='STOPPED';result=dict(xengine=dict(state='idle'))
                return dict(state=state,result=result)
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);config=root/'config.json';config.write_text(json.dumps(self.config()))
            with patch.object(probe,'HubClient',return_value=Client()):
                try:
                    result=probe.run(config,root/'evidence',list(range(8)))
                except Exception:
                    result=None
                files={p.name:json.loads(p.read_text()) for p in (root/'evidence').glob('*.json')}
        return writes,result,files

    def test_records_real_fault_and_stops_without_claiming_qualification(self):
        calls,result,files=self.execute_probe()
        self.assertEqual(calls.count('stop'),1)
        self.assertEqual(calls.count('timing_capture'),2)
        self.assertNotIn('tracking_commit',calls)
        self.assertNotIn('timing_marker',calls)
        self.assertEqual(result['receiver']['error'],'SPEC overflow')
        self.assertFalse(result['scientific_qualification'])
        self.assertIn('manifest.json',files)

    def test_unknown_writes_are_not_repeated_and_stop_attempts_are_bounded(self):
        for failure in ('timing_capture','stop'):
            calls,result,files=self.execute_probe(fail=failure)
            self.assertIsNone(result)
            self.assertEqual(calls.count(failure),1)
            self.assertEqual(calls.count('stop'),1)
            self.assertIn('error.json',files)
            self.assertNotIn('result.json',files)

    def test_old_hub_ignoring_channel_selection_is_detected(self):
        calls,result,files=self.execute_probe(wrong_channels=True)
        self.assertIsNone(result)
        self.assertEqual(calls.count('stop'),1)
        self.assertIn('requested ADC',files['error.json']['error'])


if __name__=='__main__':unittest.main()
