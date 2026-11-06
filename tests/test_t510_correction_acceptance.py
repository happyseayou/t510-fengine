import argparse
import contextlib
import copy
import csv
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
from python import t510_correction as correction
from scripts.t510_correction_verify import Campaign, ERROR_COUNTERS, PROOF_CHECKS, assess, bucket_limits, summarize, steps
from scripts.t510_correction_qualification import Queue


class FakeCampaign(Campaign):
    """Exercise the complete queue against deterministic API-shaped responses."""
    def __init__(self,args,failure=None):
        super().__init__(args)
        self.failure=failure
        self.calls=[]
        self.serial=0
        self.bucket=0
        self.model=0
        self.clips=[0]*8

    def readback(self):
        rows=self.channels
        crc=correction.configuration_crc(rows,self.rate) if self.model else 0
        return dict(valid=True,state='APPLIED',output_applied=True,board_id=1,
            correction_id=str(self.model),model_tag=str(self.model),effective_sample0=str(self.effective),
            configuration_crc32=crc,identity=correction.identity(rows,self.rate),
            channels=copy.deepcopy(rows),sample_rate_msps=self.rate,saturation_by_adc=self.clips.copy())

    def board(self,method,path,body=None):
        self.calls.append((method,path,copy.deepcopy(body)))
        if path=='configure':
            if body.get('update_mode')!='clock_preserving' or body.get('receiver_stream_accepting') is not False:
                raise RuntimeError('tone setup must preserve the qualified clock')
            self.rate=body['profile']['sample_rate_msps']
            self.profile=body['profile']
            self.model=0;self.effective=0
            self.channels=[correction.from_codes(a,0,0,sample_rate_msps=self.rate) for a in range(8)]
        elif path=='dac':
            self.dac=dict(enable_mask=3,dac_phase_epoch=7,channels=copy.deepcopy(body['channels']))
        elif path=='status':
            return dict(core_version='0x00010038',profile=self.profile,dac=self.dac)
        elif path=='start':
            # Actual hardware establishes the model-0 effective time only
            # after the first valid output, not during stopped CONFIGURE.
            self.effective=14_659_108_184+self.rate
        return {}

    def rx(self,method,path,body=None):
        self.calls.append((method,path,copy.deepcopy(body)))
        if path=='/api/config':
            if body['output_mode']!='spec_only':
                raise RuntimeError('output_mode must be time_only, spec_only, or time_spec')
            return dict(ok=True,config=body)
        if path=='/api/correction':
            if method=='POST':
                assert body['expected_correction_id']==str(self.model)
                assert body['expected_board_id']==1
                self.model+=1
                self.effective=self.bucket*32_000_000
                for row in body['channels']:
                    self.channels[row['adc']]=correction.channel(row['adc'],row['delay_ns'],row['phase_deg'],sample_rate_msps=self.rate)
            return self.readback()
        if path.startswith('/api/correction/data?'):
            hw=self.readback();rows=[]
            step=8192 if self.rate==160 else 4096
            angle=20+correction.theoretical_phase(self.channels[1]['delay_ns'],self.channels[1]['phase_deg'],20e6)
            if self.failure=='phase' and self.model:angle+=2
            for _ in range(20):
                phase=3416 if self.rate==320 else 6312
                boundary=self.bucket*32_000_000
                start=boundary+(phase-boundary)%step
                end=boundary+32_000_000-1-(boundary+32_000_000-1-phase)%step
                self.bucket+=1;self.serial+=1
                row=dict(sequence=self.serial,board_id=1,correction_id=hw['correction_id'],
                    model_tag=hw['model_tag'],configuration_crc32=hw['configuration_crc32'],
                    effective_sample0=hw['effective_sample0'],sample_rate_hz=self.rate*1_000_000,
                    sample0_start=str(start),sample0_end=str(end),reference=0,target=1,bin=self.bin_index,
                    n_valid=(end-start)//step+1,n_invalid=0,gaps=0,phase_deg=angle,
                    cross_re=100*math.cos(math.radians(angle)),cross_im=100*math.sin(math.radians(angle)),
                    power_reference=100,power_target=100,snr_db=40)
                if self.failure=='crc':row['configuration_crc32']^=1
                if self.failure=='selection':row['target']=2
                if self.failure=='low_snr':row['snr_db']=29
                if self.failure=='grid' and len(rows)==1:
                    row['sample0_start']=str(start+4);row['sample0_end']=str(end+4)
                rows.append(row)
            if self.failure=='external' and self.model:self.model+=1
            if self.failure=='saturation' and self.model:self.clips[1]=1
            return dict(rows=rows,log_errors=0)
        if path=='/api/state':
            return dict(stats={k:int(self.failure=='drop' and self.model>0) for k in ERROR_COUNTERS})
        if path=='/api/correction/export.json':return dict(rows=[],log_errors=int(self.failure=='journal'))
        return {}


class AcceptanceTests(unittest.TestCase):
    def test_bucket_bounds_preserve_observed_nonzero_sample_time_grid(self):
        # First full bucket captured from current hardware; its grid phase is
        # 3416, rather than an FFT grid anchored at global sample0 zero.
        self.assertEqual(bucket_limits(14_688_001_368,4096),(14_688_001_368,14_719_999_320))
        self.assertEqual((14_719_999_320-14_688_001_368)//4096+1,7813)
        self.assertNotEqual(bucket_limits(14_659_108_184,4096)[0],14_659_108_184)
        for step,phase in ((4096,3416),(8192,6312)):
            for t in (14_688_001_368,2**63+123456):
                sample=(t//step)*step+phase
                first,last=bucket_limits(sample,step)
                self.assertEqual(first%step,phase)
                self.assertEqual(last%step,phase)
                self.assertEqual(first//32_000_000,sample//32_000_000)
                self.assertEqual(last//32_000_000,sample//32_000_000)

    def test_qualification_continues_automatically_and_stops_on_either_failure(self):
        for failure in (None,'qualification','tone'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as folder:
                root=Path(folder)
                args=argparse.Namespace(evidence=root/'queue',package=root/'package',digital_results=root/'proof',
                    queue_id='unit-test',board_ssh='board',receiver_ssh='receiver',agent_url='http://board',receiver_url='http://receiver')
                queue=Queue(args);calls=[]
                def phase(name):
                    calls.append(name)
                    if failure==name:raise RuntimeError(name)
                with patch.object(queue,'plan',return_value={}),patch.object(queue.qualification,'run',side_effect=lambda:phase('qualification')),patch.object(queue.campaign,'run',side_effect=lambda:phase('tone')),patch.object(queue.qualification,'safe_failure',return_value=[]) as cleanup:
                    if failure:
                        with self.assertRaisesRegex(RuntimeError,failure):queue.run()
                    else:queue.run()
                self.assertEqual(calls,['qualification'] if failure=='qualification' else ['qualification','tone'])
                cleanup.assert_called_once() if failure=='tone' else cleanup.assert_not_called()
                state=json.loads((root/'queue/queue-state.json').read_text())
                self.assertEqual(state['status'],'FAIL' if failure else 'PASS')
                self.assertFalse(state['automatic_continuation_armed'])
                self.assertEqual(state['manual_panel'],'pending')
                # Existing evidence can never be overwritten by re-submission.
                with patch.object(queue,'plan',return_value={}),self.assertRaises(FileExistsError):queue.run()

    def campaign(self,root,failure=None):
        proof=root/'proof.json';proof.write_text(json.dumps(dict.fromkeys(PROOF_CHECKS,'PASS')))
        args=argparse.Namespace(output=root/'result',digital_results=proof,
            configure=Path(__file__).resolve().parents[1]/'config/t510/qualification-template.json',board_id=1)
        return FakeCampaign(args,failure)

    def test_full_queue_both_rates_all_steps_and_export(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);campaign=self.campaign(root)
            with patch('scripts.t510_correction_verify.time.sleep'),contextlib.redirect_stdout(io.StringIO()):campaign.run()
            state=json.loads((root/'result/queue-state.json').read_text())
            self.assertEqual(state['status'],'PASS')
            self.assertEqual(state['completed'],[320,160])
            self.assertEqual(len(state['results']),36)
            self.assertEqual(state['references']['external_10mhz'],'pending')
            with (root/'result/results.csv').open() as f:rows=list(csv.DictReader(f))
            self.assertEqual(len(rows),36)
            self.assertEqual(json.loads(rows[0]['hardware'])['correction_id'],'1')
            self.assertEqual(json.loads(rows[0]['measurement'])['n_valid'],156250)
            self.assertEqual(json.loads(rows[18]['measurement'])['n_valid'],78125)
            for rate in (320,160):
                baseline=json.loads((root/f'result/{rate}_baseline.json').read_text())
                self.assertEqual(baseline['hardware']['configuration_crc32'],0)
                self.assertNotEqual(baseline['hardware']['identity']['configuration_crc32'],0)
                self.assertEqual(baseline['hardware']['effective_sample0'],str(14_659_108_184+rate))
            self.assertEqual(sum(path=='configure' for _,path,_ in campaign.calls),2)
            self.assertEqual(sum(path=='dac' for _,path,_ in campaign.calls),2)
            self.assertEqual([body['output_mode'] for _,path,body in campaign.calls if path=='/api/config'],['spec_only','spec_only'])

    def test_queue_fails_closed_and_stops_for_signal_identity_and_counter_errors(self):
        for failure in ('phase','crc','selection','low_snr','external','saturation','drop','journal','grid'):
            with self.subTest(failure=failure),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);campaign=self.campaign(root,failure)
                with patch('scripts.t510_correction_verify.time.sleep'),contextlib.redirect_stdout(io.StringIO()),self.assertRaises(RuntimeError):campaign.run()
                state=json.loads((root/'result/queue-state.json').read_text())
                self.assertEqual(state['status'],'FAIL')
                self.assertEqual(state['completed'],[])
                self.assertEqual(campaign.calls[-2][1],'stop')
                self.assertEqual(campaign.calls[-1][1],'dac')
                self.assertTrue(all(not r['enabled'] for r in campaign.calls[-1][2]['channels']))
                self.assertTrue((root/'result/results.csv').is_file())

    def test_failed_http_response_body_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            campaign=self.campaign(Path(folder));campaign.output.mkdir()
            error=urllib.error.HTTPError('http://receiver/api/config',400,'Bad Request',{},
                io.BytesIO(b'{"error":"output_mode must be time_only, spec_only, or time_spec"}'))
            with patch('scripts.t510_correction_verify.urllib.request.urlopen',side_effect=error):
                with self.assertRaisesRegex(RuntimeError,'HTTP 400.*output_mode'):
                    campaign.http('http://receiver','POST','/api/config',{'output_mode':'SPEC_ONLY'})
            row=json.loads((campaign.output/'api.jsonl').read_text())
            self.assertEqual(row['http_status'],400)
            self.assertEqual(row['request']['output_mode'],'SPEC_ONLY')
            self.assertIn('output_mode',row['response_body'])

    def test_every_digital_gate_is_required_before_configure(self):
        for missing in PROOF_CHECKS:
            with self.subTest(missing=missing),tempfile.TemporaryDirectory() as folder:
                root=Path(folder);campaign=self.campaign(root)
                proof=json.loads(campaign.args.digital_results.read_text());del proof[missing]
                campaign.args.digital_results.write_text(json.dumps(proof))
                with contextlib.redirect_stdout(io.StringIO()),self.assertRaisesRegex(RuntimeError,'digital'):campaign.run()
                self.assertFalse(any(path=='configure' for _,path,_ in campaign.calls))

    def test_board_package_includes_correction_runtime(self):
        root=Path(__file__).resolve().parents[1]
        self.assertIn('"${ROOT}/python/t510_correction.py" "${STAGE}/python/t510_correction.py"',
                      (root/'scripts/t510_publish_board.sh').read_text())
        self.assertIn('test -f "${SOURCE}/python/t510_correction.py"',
                      (root/'deploy/t510/install-on-board.sh').read_text())

    def test_circular_delta_does_not_report_wrap_as_a_failure(self):
        baseline = dict(phase_deg=179, power_reference=100,power_target=100)
        actual = dict(phase_deg=-91,power_reference=100,power_target=100,snr_db=40,
                      phase_span_deg=0.1,power_span_db=0.01,gaps=0,n_invalid=0)
        result=assess(actual,baseline,90)
        self.assertEqual(result['status'],'PASS')
        self.assertEqual(result['phase_error_deg'],0)
        for key,value in [('snr_db',29),('phase_deg',-89),('power_target',106),('gaps',1),('n_invalid',1)]:
            bad=dict(actual,**{key:value})
            self.assertEqual(assess(bad,baseline,90)['status'],'FAIL',key)

    def test_aggregate_uses_complex_samples_and_sample_weights(self):
        rows=[dict(n_valid=n,cross_re=0,cross_im=100,power_reference=100,power_target=100,
                   phase_deg=90,snr_db=40,gaps=0,n_invalid=0) for n in (7812,7813)]
        result=summarize(rows)
        self.assertEqual(result['phase_deg'],90)
        self.assertEqual(result['n_valid'],15625)
        self.assertEqual(result['coherence_amplitude'],1)
        self.assertEqual(steps(320)[2][1],3.125)
        self.assertEqual(steps(160)[2][1],6.25)

if __name__=='__main__':unittest.main()
