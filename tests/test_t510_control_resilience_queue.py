import shlex
import pytest
from scripts.t510_control_resilience_queue import PLAN,pause_command

def test_real_outage_has_remote_unconditional_resume_and_bounded_duration():
 args=shlex.split(pause_command('control-link-probe-test'))
 assert args[:4]==['sudo','-n','systemd-run','--quiet']
 script=args[-1]
 assert "trap 'kill -CONT" in script and 'sleep 12' in script
 assert script.index('trap ')<script.index('kill -STOP')
 assert 'xengine.service' not in script
 assert 'kill -KILL' not in script
 with pytest.raises(ValueError):pause_command('x; rm -rf /')

def test_qualification_cannot_precede_contracts_backup_and_publication():
 assert PLAN.index('offline')<PLAN.index('board_install')<PLAN.index('hub_install')<PLAN.index('short_fault_recording')


def resume_fixture(tmp_path):
 import json
 from scripts.t510_control_resilience_queue import PLAN,HUB
 p=tmp_path/'previous';(p/'short').mkdir(parents=True)
 def write(path,value):path.write_text(json.dumps(value))
 write(p/'result.json',{'status':'FAIL','failed_step':'short_fault_recording','steps':[{'name':x,'returncode':0} for x in PLAN[:PLAN.index('short_fault_recording')]]})
 write(p/'ready.json',{'status':'PASS'})
 for d in [p,p/'short']:write(d/'task.json',{'process':None})
 for kind in ['source','receiver']:write(p/'short'/('prepared-'+kind+'.json'),{'id':kind})
 write(p/'short/result.json',{'failed_step':'prepare_rate','error':'receiver target/mode overrides cannot modify an independent source'})
 files={str(HUB/'crates/center-hub/src/interferometer_runtime.rs'):'old','unchanged-board':'board'}
 write(p/'sources.json',files);files=dict(files);files[str(HUB/'crates/center-hub/src/interferometer_runtime.rs')]='new'
 return p,files


def test_resume_reuses_only_completed_deployment_and_exact_failed_session(tmp_path):
 from scripts.t510_control_resilience_queue import verify_hub_resume,HUB_REPAIR_PLAN
 p,files=resume_fixture(tmp_path)
 result=verify_hub_resume(p,files,'source','receiver')
 assert result['reused_steps'][-1]=='ready'
 assert 'board_install' not in HUB_REPAIR_PLAN and 'processor_install' not in HUB_REPAIR_PLAN
 with pytest.raises(RuntimeError,match='identity'):verify_hub_resume(p,files,'wrong','receiver')
 files['unchanged-board']='modified'
 with pytest.raises(RuntimeError,match='outside'):verify_hub_resume(p,files,'source','receiver')


def test_resume_refuses_incomplete_deployment_or_original_running_task(tmp_path,monkeypatch):
 import json
 import scripts.t510_control_resilience_queue as q
 p,files=resume_fixture(tmp_path)
 (p/'task.json').write_text(json.dumps({'process':{'pid':123}}))
 monkeypatch.setattr(q,'process_identity',lambda _: {'pid':123})
 with pytest.raises(RuntimeError,match='still running'):q.verify_hub_resume(p,files,'source','receiver')
 (p/'task.json').write_text(json.dumps({'process':None}))
 v=json.loads((p/'result.json').read_text());v['steps'].pop();(p/'result.json').write_text(json.dumps(v))
 with pytest.raises(RuntimeError,match='completed deployment'):q.verify_hub_resume(p,files,'source','receiver')


def test_quiesce_accepts_only_own_prepared_receiver_never_active_observation():
 from scripts.t510_control_resilience_queue import require_quiesceable_x
 own={'state':'prepared','running':True,'managed':{'prepared':True},'observation_id':'ours','recording':{'writer_active':False}}
 require_quiesceable_x(own,'ours')
 with pytest.raises(RuntimeError):require_quiesceable_x(own,'other')
 with pytest.raises(RuntimeError):require_quiesceable_x({**own,'state':'running'},'ours')
 with pytest.raises(RuntimeError):require_quiesceable_x({**own,'recording':{'writer_active':True}},'ours')
 require_quiesceable_x({'state':'idle','running':False,'managed':{'prepared':False}},'ours')


def test_readiness_connection_refused_is_retried_before_cold_request(monkeypatch):
 import urllib.error
 import scripts.t510_control_resilience_queue as q
 calls=[];now=[0.]
 def get(url,timeout):
  calls.append(url)
  if len(calls)<3:raise urllib.error.URLError(ConnectionRefusedError('not listening yet'))
  return {'device_uid':'board'}
 monkeypatch.setattr(q,'http_json',get)
 monkeypatch.setattr(q.time,'monotonic',lambda:now[0])
 # Use fake time in resilient_read, whose default callable is otherwise bound.
 original=q.resilient_read
 monkeypatch.setattr(q,'resilient_read',lambda read,deadline,event:original(read,deadline,event,clock=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n)))
 assert q.read_product('info',seconds=30)=={'device_uid':'board'}
 assert len(calls)==3


def test_cold_probe_proves_accepted_read_survives_and_reuses_worker():
 import scripts.t510_control_resilience_queue as q
 calls=[];workers=iter([{'spawns':0,'requests':0,'worker_pid':None},{'spawns':1,'requests':1,'worker_pid':12},{'spawns':1,'requests':2,'worker_pid':12}])
 def read(url,**kw):
  calls.append(url)
  return next(workers) if url.endswith('/worker') else {'device_uid':'board'}
 def disconnect(url,**kw):
  assert calls[-2].endswith('/info') and calls[-1].endswith('/worker')
  calls.append('disconnect');raise TimeoutError('response timeout')
 proof=q.cold_read_probe(lambda:calls.append('restart'),read=read,request=disconnect)
 assert proof['status']=='PASS' and calls[0]=='restart'
 assert proof['warm']['worker_pid']==proof['after_disconnect']['worker_pid']


def test_connection_refusal_is_never_counted_as_successful_disconnect_injection():
 import urllib.error
 import scripts.t510_control_resilience_queue as q
 assert not q.read_timed_out(urllib.error.URLError(ConnectionRefusedError('refused')))
 assert q.read_timed_out(urllib.error.URLError(TimeoutError('timed out')))
 def read(url,**kw):return {'device_uid':'board'} if url.endswith('/info') else {'spawns':0,'requests':0,'worker_pid':None}
 def refused(*args,**kw):raise urllib.error.URLError(ConnectionRefusedError('refused'))
 with pytest.raises(RuntimeError,match='response-timeout'):q.cold_read_probe(lambda:None,read=read,request=refused)


def test_ready_resume_preserves_deployment_but_rejects_code_or_session_changes(tmp_path):
 import json
 import scripts.t510_control_resilience_queue as q
 p=tmp_path/'previous';p.mkdir()
 (p/'result.json').write_text(json.dumps({'status':'FAIL','failed_step':'ready','steps':[{'name':x,'returncode':0} for x in q.PLAN[:q.PLAN.index('ready')]]}))
 (p/'task.json').write_text(json.dumps({'process':None}))
 (p/'previous-state.json').write_text(json.dumps({'source':{'id':'s'},'receiver':{'id':'r'}}))
 files={str(q.Path(q.__file__).resolve()):'old','runtime':'same'}
 (p/'sources.json').write_text(json.dumps(files));files[str(q.Path(q.__file__).resolve())]='fixed'
 assert q.verify_ready_resume(p,files,'s','r')['reused_steps'][-1]=='hub_install'
 with pytest.raises(RuntimeError,match='identity'):q.verify_ready_resume(p,files,'s','wrong')
 files['runtime']='changed'
 with pytest.raises(RuntimeError,match='deployed software'):q.verify_ready_resume(p,files,'s','r')


def test_maintenance_repair_follows_terminal_chain_and_rejects_unrelated_changes(tmp_path,monkeypatch):
 import json
 import scripts.t510_control_resilience_queue as q
 monkeypatch.setattr(q,'ROOT',tmp_path)
 base=tmp_path/'build'/'deployed';base.mkdir(parents=True)
 previous=tmp_path/'build'/'ready-retry';previous.mkdir()
 def put(d,n,v):(d/n).write_text(json.dumps(v))
 put(base,'result.json',{'status':'FAIL','failed_step':'ready','steps':[{'name':x,'returncode':0} for x in q.PLAN[:q.PLAN.index('ready')]]})
 put(previous,'result.json',{'status':'FAIL','failed_step':'ready','steps':[{'name':'preflight','returncode':0}]})
 for p in [base,previous]:put(p,'task.json',{'process':None})
 put(previous,'resume.json',{'previous':str(base)})
 put(base,'previous-state.json',{'source':{'id':'s'},'receiver':{'id':'r'}})
 runner=str(q.Path(q.__file__).resolve());put(base,'sources.json',{runner:'old','rtl':'same'})
 frozen={runner:'new','rtl':'same'}
 found,proof=q.maintenance_baseline(previous,frozen,'s','r')
 assert found==base and proof['verified_terminal_chain']==[str(previous),str(base)]
 frozen['rtl']='changed'
 with pytest.raises(RuntimeError,match='scope'):q.maintenance_baseline(previous,frozen,'s','r')
