from pathlib import Path
import json
import pytest
from scripts import t510_console_delivery as queue


def test_preflight_failure_does_not_run_deploy_or_hardware_steps(tmp_path,monkeypatch):
    monkeypatch.setattr(queue,'ROOT',tmp_path)
    monkeypatch.setattr(queue,'frozen_sources',lambda:{})
    def reject(self):raise RuntimeError('not quiescent')
    monkeypatch.setattr(queue.Delivery,'preflight',reject)
    monkeypatch.setattr(queue.Delivery,'remote',lambda *a,**kw:pytest.fail('no deployment after rejected preflight'))
    out=tmp_path/'build/delivery';job=queue.Delivery(out,tmp_path/'previous')
    with pytest.raises(RuntimeError,match='not quiescent'):job.run()
    result=json.loads((out/'result.json').read_text())
    assert result['status']=='FAIL' and result['steps']==[] and result['failed_step']=='preflight'
    assert [p['id'] for p in json.loads((out/'task.json').read_text())['plan']]==[p[0] for p in queue.PLAN]


def test_lost_post_queries_original_operation_without_reexecution(tmp_path):
    job=queue.Delivery.__new__(queue.Delivery);events=[];job.event=events.append
    calls=[]
    def call(path,body=None):
        calls.append((path,body))
        if body is not None:raise OSError('accepted but response lost')
        return {'state':'DONE','result':{'applied':True}}
    job.call=call
    assert job.action('session','start')=={'applied':True}
    assert len([c for c in calls if c[1] is not None])==1
    operation=calls[0][1]['operation_id']
    assert calls[1][0].endswith('/operations/'+operation)
    assert events[0]['intent']['operation_id']==operation


def test_timing_route_recovery_requires_exact_failure_and_known_history(tmp_path, monkeypatch):
    previous=tmp_path/'prior';previous.mkdir()
    result={'status':'FAIL','failed_step':'live160',
            'error':'timing_auto UNKNOWN: diagnostics/timing/capture NOT_FOUND',
            'steps':[{'name':k,'returncode':0} for k,_ in queue.PLAN[:19]]}
    (previous/'result.json').write_text(json.dumps(result))
    assert queue.recovery_target(previous)=='hub_timing'
    (previous/'task.json').write_text(json.dumps({'process':{'pid':123}}))
    monkeypatch.setattr(queue,'process_identity',lambda _:None)
    (previous/'sources.json').write_text('{}')
    actions=['prepare_instrument','start','stop','prepare_instrument','source_configure','timing_auto','stop']
    rows=[{'intent':{'action':action,'session_id':('external' if i<3 else 'receiver' if i==3 else 'source'),'operation_id':str(i)}} for i,action in enumerate(actions)]
    path=previous/'events.jsonl';path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    assert len(queue.recovery_session(previous,{},'hub_timing'))==7
    rows[-1]['intent']['action']='start'
    path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    with pytest.raises(RuntimeError,match='history'):
        queue.recovery_session(previous,{},'hub_timing')


def test_failure_cleanup_releases_instrument_prepared_draft():
    assert queue.needs_failure_stop({'state':'DRAFT','runtime':{'instrument':{'core_version':'0x0001003a'}}})
    assert not queue.needs_failure_stop({'state':'DRAFT','runtime':{}})
    assert not queue.needs_failure_stop({'state':'STOPPED','runtime':{'instrument':{'core_version':'0x0001003a'}}})
    assert queue.needs_failure_stop({'state':'RECONCILE_REQUIRED'})
