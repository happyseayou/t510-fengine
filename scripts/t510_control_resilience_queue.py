#!/usr/bin/env python3
"""Fail-stop control-link qualification, current software deployment, and recording.
No FPGA download; unknown writes are queried by their original operation IDs.
"""
import argparse, hashlib, json, os, shlex, shutil, subprocess, sys, time, uuid
import urllib.error, urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];HUB=ROOT.parent/'Center-HUB'
sys.path.insert(0,str(ROOT))
from python.t510_task_status import register,atomic_json,process_identity
from scripts.t510_science_hardware_queue import HubClient
from scripts.t510_console_delivery import frozen_sources,fetch,ssh,sha
from scripts.t510_independent_tracking_experiment import resilient_read,transport_failure,wait_operation,CONTROL_WAIT_SECONDS
H='root@192.168.99.119';S='astrolab@192.168.100.162';B='xilinx@192.168.100.117'
PLAN=['preflight','offline','board_build','stage','quiesce','maintenance','processor_build','board_install','processor_install','hub_install','ready','short_fault_recording']

HUB_REPAIR_PLAN=['preflight','offline','stage','quiesce','maintenance','hub_install','ready','short_fault_recording']
READY_REPAIR_PLAN=['preflight','ready','short_fault_recording']
MAINTENANCE_REPAIR_PLAN=['preflight','offline','board_build','stage','board_install','hub_install','ready','short_fault_recording']

def http_json(url,timeout=8):
 try:
  with urllib.request.urlopen(url,timeout=timeout) as response:
   v=json.load(response);return v.get('result',v)
 except urllib.error.HTTPError as exc:
  if exc.code==409:
   try:body=json.loads(exc.read())
   except (ValueError,OSError):raise exc
   if body.get('code')=='HARDWARE_BUSY':raise ConnectionError('read rejected before execution: HARDWARE_BUSY') from exc
  raise

def read_product(url,seconds=CONTROL_WAIT_SECONDS,event=lambda _:None):
 deadline=time.monotonic()+seconds
 return resilient_read(lambda:http_json(url,timeout=max(.01,min(8,deadline-time.monotonic()))),deadline,event)

def read_timed_out(exc):
 # A refused connection proves nothing about cancellation of accepted work.
 return isinstance(exc,TimeoutError) or (isinstance(exc,urllib.error.URLError) and isinstance(exc.reason,TimeoutError))

def cold_read_probe(restart,read=read_product,request=urllib.request.urlopen,event=lambda _:None):
 base='http://192.168.100.117:8010'
 restart()
 # systemd Type=simple returning is not HTTP readiness. This is a non-hardware
 # endpoint, so checking readiness does not warm the control worker.
 info=read(base+'/api/v2/info',seconds=CONTROL_WAIT_SECONDS,event=event)
 before=read(base+'/api/v2/tracking/worker',event=event)
 if before['spawns']!=0 or before['requests']!=0 or before['worker_pid'] is not None:
  raise RuntimeError('cold probe requires a new Agent with no hardware request')
 try:
  with request(base+'/api/v2/time/pps',timeout=.02) as response:response.read()
 except Exception as exc:
  if not read_timed_out(exc):raise RuntimeError('cold read did not reach the response-timeout test') from exc
  event({'state':'cold_read_response_timeout','error':str(exc)})
 else:raise RuntimeError('cold read completed before disconnect; fault injection not exercised')
 worker=read(base+'/api/v2/tracking/worker',event=event)
 if worker['spawns']!=1 or worker['requests']!=1 or not worker['worker_pid']:
  raise RuntimeError('accepted cold read did not finish in one surviving worker')
 read(base+'/api/v2/time/pps',event=event)
 warm=read(base+'/api/v2/tracking/worker',event=event)
 if warm['worker_pid']!=worker['worker_pid'] or warm['spawns']!=1 or warm['requests']!=2:
  raise RuntimeError('next read did not reuse the surviving worker')
 return {'status':'PASS','device_uid':info['device_uid'],'before':before,'after_disconnect':worker,'warm':warm}

def verify_ready_resume(previous,frozen,source,receiver):
 """Continue after a failed readiness probe, with deployed software unchanged."""
 previous=Path(previous).resolve();r=json.loads((previous/'result.json').read_text())
 expected=PLAN[:PLAN.index('ready')]
 if r.get('status')!='FAIL' or r.get('failed_step')!='ready' or r.get('steps')!=[{'name':x,'returncode':0} for x in expected]:
  raise RuntimeError('readiness resume requires a complete deployment prefix')
 identity=json.loads((previous/'task.json').read_text()).get('process')
 if identity and process_identity(identity['pid'])==identity:raise RuntimeError('original task still running')
 if (previous/'short').exists():raise RuntimeError('recording test already started; reconcile separately')
 before=json.loads((previous/'sources.json').read_text())
 changed=[p for p in before.keys()|frozen.keys() if before.get(p)!=frozen.get(p)]
 if changed!=[str(Path(__file__).resolve())]:raise RuntimeError('readiness resume cannot change deployed software: '+str(changed))
 old=json.loads((previous/'previous-state.json').read_text())
 if old['source']['id']!=source or old['receiver']['id']!=receiver:raise RuntimeError('readiness resume session identity differs')
 return {'previous':str(previous),'reused_steps':expected,'changed_sources':changed}

def maintenance_baseline(previous,frozen,source,receiver):
 """Follow terminated readiness attempts to the actually deployed manifest."""
 previous=Path(previous).resolve();seen=[];current=previous
 while True:
  if str(current) in seen or not current.is_relative_to(ROOT/'build'):raise RuntimeError('invalid deployment evidence chain')
  seen.append(str(current));r=json.loads((current/'result.json').read_text())
  identity=json.loads((current/'task.json').read_text()).get('process')
  if identity and process_identity(identity['pid'])==identity:raise RuntimeError('original task still running')
  if r.get('status')!='FAIL' or r.get('failed_step')!='ready' or (current/'short').exists():raise RuntimeError('maintenance recovery requires a failed readiness probe before recording')
  if r['steps']==[{'name':x,'returncode':0} for x in PLAN[:PLAN.index('ready')]]:break
  if r['steps']!=[{'name':'preflight','returncode':0}]:raise RuntimeError('incomplete deployment evidence')
  current=Path(json.loads((current/'resume.json').read_text())['previous']).resolve()
 old=json.loads((current/'previous-state.json').read_text())
 if old['source']['id']!=source or old['receiver']['id']!=receiver:raise RuntimeError('maintenance session identity differs')
 before=json.loads((current/'sources.json').read_text())
 allowed={str(p) for p in [Path(__file__).resolve(),ROOT/'scripts/t510_independent_tracking_experiment.py',ROOT/'scripts/t510_science_hardware_queue.py',ROOT/'deploy/t510/install-agent-software.sh',ROOT/'rust/t510_board_agent/src/lib.rs',HUB/'crates/center-hub/src/interferometer_runtime.rs',HUB/'crates/center-hub/src/interferometer_runtime_tests.rs',HUB/'web/src/Interferometer.tsx']}
 changed=[p for p in before.keys()|frozen.keys() if before.get(p)!=frozen.get(p)]
 if any(p not in allowed for p in changed):raise RuntimeError('maintenance repair exceeds reviewed scope: '+str(changed))
 return current,{'previous':str(previous),'deployment_baseline':str(current),'verified_terminal_chain':seen,'changed_sources':changed}

def verify_previous_failure(previous,source,receiver):
 """Inspect a terminal queue before a fresh full deployment; no step is reused."""
 previous=Path(previous).resolve()
 r=json.loads((previous/'result.json').read_text())
 if r.get('status')!='FAIL':raise RuntimeError('previous queue is not a terminal failure')
 for directory in (previous,previous/'short'):
  identity=json.loads((directory/'task.json').read_text()).get('process')
  if identity and process_identity(identity['pid'])==identity:raise RuntimeError('original task still running')
 for kind,sid in [('source',source),('receiver',receiver)]:
  if json.loads((previous/'short'/('prepared-'+kind+'.json')).read_text())['id']!=sid:raise RuntimeError('previous session identity differs')
 return {'previous':str(previous),'result':r,'reused_steps':[]}

def require_quiesceable_x(x,receiver):
 if x.get('recording',{}).get('writer_active'):raise RuntimeError('a recording is still active; refuse maintenance')
 if x.get('running') or x.get('managed',{}).get('prepared'):
  if x.get('observation_id')!=receiver or x.get('state')!='prepared':raise RuntimeError('X is active or belongs to another session')

def verify_hub_resume(previous,frozen,source,receiver):
 """Reuse deployment only after terminal evidence and exact source comparison."""
 previous=Path(previous).resolve()
 result=json.loads((previous/'result.json').read_text())
 expected=PLAN[:PLAN.index('short_fault_recording')]
 if result.get('status')!='FAIL' or result.get('failed_step')!='short_fault_recording' or result.get('steps')!=[{'name':x,'returncode':0} for x in expected]:raise RuntimeError('resume requires completed deployment and a failed short test')
 for directory in [previous,previous/'short']:
  identity=json.loads((directory/'task.json').read_text()).get('process')
  if identity and process_identity(identity['pid'])==identity:raise RuntimeError('original task still running; cannot resume')
 if json.loads((previous/'ready.json').read_text()).get('status')!='PASS':raise RuntimeError('previous deployment not verified ready')
 for kind,sid in [('source',source),('receiver',receiver)]:
  if json.loads((previous/'short'/('prepared-'+kind+'.json')).read_text())['id']!=sid:raise RuntimeError('resume session identity differs')
 failure=json.loads((previous/'short/result.json').read_text())
 if failure.get('failed_step')!='prepare_rate' or 'receiver target/mode overrides cannot modify an independent source' not in failure.get('error',''):raise RuntimeError('unexpected short-test failure; investigate before resume')
 before=json.loads((previous/'sources.json').read_text())
 allowed={str(HUB/'crates/center-hub/src/interferometer_runtime.rs'),str(HUB/'crates/center-hub/src/interferometer_runtime_tests.rs'),str(Path(__file__).resolve())}
 changed=[name for name in before.keys()|frozen.keys() if before.get(name)!=frozen.get(name)]
 if not changed or any(name not in allowed for name in changed):raise RuntimeError('resume changes outside Hub source-refill repair: '+str(changed))
 return {'previous':str(previous),'reused_steps':expected,'changed_sources':changed,'source':source,'receiver':receiver}

def pause_command(unit):
 if not unit.startswith('control-link-probe-') or not unit.replace('-','').isalnum():raise ValueError('invalid unit')
 # The remote supervisor owns the unconditional resume, independent of SSH.
 script="set -eu\npid=$(systemctl show processor-agent.service -p MainPID --value)\ntest \"$pid\" -gt 1\ntrap 'kill -CONT \"$pid\"' EXIT HUP INT TERM\nkill -STOP \"$pid\"\nsleep 12\nkill -CONT \"$pid\"\ntrap - EXIT HUP INT TERM"
 return shlex.join(['sudo','-n','systemd-run','--quiet','--wait','--collect','--unit='+unit,'/bin/bash','-c',script])

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--source',required=True);p.add_argument('--receiver',required=True);p.add_argument('--eight-hours',action='store_true');p.add_argument('--resume-from',type=Path);p.add_argument('--resume-ready-from',type=Path);p.add_argument('--repair-maintenance-from',type=Path);p.add_argument('--previous-failure',type=Path);p.add_argument('--plan',action='store_true');a=p.parse_args()
 if sum(bool(x) for x in (a.resume_from,a.resume_ready_from,a.repair_maintenance_from,a.previous_failure))>1:p.error('choose one recovery mode')
 plan=(MAINTENANCE_REPAIR_PLAN if a.repair_maintenance_from else READY_REPAIR_PLAN if a.resume_ready_from else HUB_REPAIR_PLAN if a.resume_from else PLAN)+(['eight_hours'] if a.eight_hours else [])
 if a.plan:print(json.dumps(plan));return
 out=a.output.resolve();out.mkdir(parents=True,exist_ok=False);task=out.name
 register(ROOT,out,'控制链抗断联修复 → 实机故障注入 → 长观测','控制与观测',[{'id':v,'label':v,'role':'test' if v in ('offline','ready','short_fault_recording','eight_hours') else 'deploy'} for v in plan],
  '不改固件；数据库备份、current发布；120秒录制中暂停控制代理12秒，验证无停流和完整复读后才进入8小时。失败保留，不自动回退。',pid=os.getpid())
 frozen=frozen_sources()
 for path in [Path(__file__),ROOT/'scripts/t510_independent_tracking_experiment.py',ROOT/'scripts/t510_science_hardware_queue.py',*list((ROOT/'python').glob('*.py')),*list((ROOT/'rust/t510_board_agent/src').glob('*.rs')),*list((ROOT/'rust/t510_board_agent/assets').glob('*'))]:frozen[str(path)]=sha(path)
 atomic_json(out/'sources.json',frozen);done=[];phase=plan[0];c=None;maintenance_id='464cd47d-548f-46c1-ae82-643ebc616d27'
 hc='/var/cache/center-hub-candidate/'+task;sc='/home/astrolab/.cache/processor-agent-current-source';bc='/home/xilinx/.cache/t510/'+task
 def save(**kw):atomic_json(out/'progress.json',dict(state='RUNNING',step=phase,pid=os.getpid(),completed_steps=[{'name':v,'returncode':0} for v in done],**kw))
 def unchanged():
  if any(sha(Path(path))!=digest for path,digest in frozen.items()):raise RuntimeError('candidate changed after submission')
 def run(args,label=None,cwd=ROOT,env=None,input=None):
  unchanged()
  with (out/((label or phase)+'.log')).open('a') as log:
   child=subprocess.Popen(list(map(str,args)),cwd=cwd,env={**os.environ,**(env or {})},stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,text=True)
   save(healthy=True,child_pid=child.pid);child.communicate(input)
   if child.returncode:raise RuntimeError((label or phase)+' failed; inspect log')
 def remote(host,cmd,label=None,**kw):run(ssh(host,cmd),label,**kw)
 def event(v):
  compact=v if v.get('state')=='rejected' else {k:x for k,x in v.items() if k!='result'}
  with (out/'events.jsonl').open('a') as f:f.write(json.dumps(compact)+'\n')
 def client():return HubClient(json.loads((HUB/'science/qualification.example.json').read_text()),event)
 def get(path):return resilient_read(lambda:c.call(path,timeout=8),time.monotonic()+CONTROL_WAIT_SECONDS,event)
 def fetch(url):return read_product(url,event=event)
 def action(sid,name):
  op=str(uuid.uuid4());base='/api/v2/interferometer/sessions/'+sid
  atomic_json(out/(name+'-'+sid+'.json'),{'session':sid,'action':name,'operation':op})
  return wait_operation(lambda:c.call(base+'/actions/'+name,{'operation_id':op},timeout=15),lambda:c.call(base+'/operations/'+op,timeout=8),op,event)
 def quiet():
  x=fetch('http://192.168.100.162:8080/api/status');b=fetch('http://192.168.100.117:8010/api/v2/status')
  assert not x['running'] and not x['managed']['prepared'] and not x['recording'].get('writer_active')
  assert b['streaming'] is False and b['dac']['enable_mask']==0
  return {'x_state':x['state'],'recording':x['recording'],'board_core':b['core_version'],'streaming':b['streaming']}
 def recording(directory,seconds,source,receiver,inject=False):
  args=[sys.executable,ROOT/'scripts/t510_independent_tracking_experiment.py','--output',directory,'--source',source,'--receiver',receiver,'--prepare-rate','320','--continuous-seconds',str(seconds),'--single-file']
  if not inject:run(args);return
  with (out/(phase+'.log')).open('w') as log:
   proc=subprocess.Popen(list(map(str,args)),stdout=log,stderr=subprocess.STDOUT)
   save(healthy=True,child_pid=proc.pid);end=time.monotonic()+600;injected=False
   while proc.poll() is None and time.monotonic()<end:
    if (directory/'recording.json').exists() and (directory/'prepared-receiver.json').exists():
     sid=json.loads((directory/'prepared-receiver.json').read_text())['id']
     before=get('/api/v2/interferometer/sessions/'+sid+'/live?reference=0&target=1&bins=256')
     now=int(fetch('http://192.168.100.117:8010/api/v2/time/pps')['adc_sample0'])
     queues={k:fetch('http://192.168.100.117:8010/api/v2/'+k+'/models/status') for k in ('source','receiver')}
     remaining={k:(int(v['queued_until_sample0'])-now)/320000000 for k,v in queues.items()}
     if before['valid_data'] and before['runtime']['recording'].get('writer_active') and min(remaining.values())>=24:
      atomic_json(out/'fault-before.json',{'live':before,'queues':queues,'remaining_s':remaining})
      remote(S,pause_command('control-link-probe-'+uuid.uuid4().hex),'control-link-pause')
      # Reconnection must preserve science identity and the ongoing recording.
      until=time.monotonic()+CONTROL_WAIT_SECONDS
      while True:
       after=get('/api/v2/interferometer/sessions/'+sid+'/live?reference=0&target=1&bins=256')
       if after['valid_data']:break
       if time.monotonic()>until:raise RuntimeError('control link did not recover valid output')
       time.sleep(1)
      for k in ('source_epoch','model_tag'):
       assert after['runtime']['model'][k]==before['runtime']['model'][k],k
      assert after['runtime']['recording']['id']==before['runtime']['recording']['id']
      assert after['runtime']['running'] is True
      atomic_json(out/'fault-after.json',{'status':'PASS','control_pause_seconds':12,'live':after})
      injected=True;break
    time.sleep(1)
   rc=proc.wait()
   if rc:
    child=json.loads((directory/'result.json').read_text()) if (directory/'result.json').exists() else {}
    raise RuntimeError('short recording: '+str(child.get('failed_step','process'))+': '+str(child.get('error','abnormal exit')))
   if not injected:raise RuntimeError('short recording ended without a qualified control outage injection')
  assert json.loads((directory/'result.json').read_text())['status']=='PASS'
 try:
  for phase in plan:
   save();unchanged()
   if phase=='preflight':
    previous=a.resume_ready_from or a.resume_from
    if a.repair_maintenance_from:
     previous,proof=maintenance_baseline(a.repair_maintenance_from,frozen,a.source,a.receiver)
    if previous:
     if not a.repair_maintenance_from:proof=(verify_ready_resume if a.resume_ready_from else verify_hub_resume)(previous,frozen,a.source,a.receiver)
     atomic_json(out/'resume.json',proof)
     old_manifest=json.loads((previous/'board-software/software-manifest.json').read_text())
     board_check="import hashlib,json,pathlib; p=pathlib.Path('/opt/t510-agent/current'); expected="+repr(old_manifest)+"; assert all(hashlib.sha256((p/k).read_bytes()).hexdigest()==v for k,v in expected.items()); print('unchanged Board software verified')"
     remote(B,shlex.join(['python3','-c',board_check]),'reuse-board')
     agent_check="import hashlib,pathlib; paths=['/usr/local/bin/processor-agent','"+sc+"/target/release/processor-agent']; hashes=[hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest() for p in paths]; assert hashes[0]==hashes[1]; print('unchanged Processor Agent verified',hashes[0])"
     remote(S,shlex.join(['python3','-c',agent_check]),'reuse-agent')
     hub_check="import hashlib,pathlib; expected="+repr({name.removeprefix(str(HUB)+'/'):digest for name,digest in json.loads((previous/'sources.json').read_text()).items() if name.startswith(str(HUB/'crates')+'/')})+"; p=pathlib.Path('/opt/center-hub/current'); assert all(hashlib.sha256((p/k).read_bytes()).hexdigest()==v for k,v in expected.items()); print('deployed Hub matches failed candidate')"
     remote(H,shlex.join(['python3','-c',hub_check]),'reuse-hub')
    elif a.previous_failure:
     atomic_json(out/'previous-failure.json',verify_previous_failure(a.previous_failure,a.source,a.receiver))
    else:
     prior=json.loads((ROOT/'build/current-agent-heartbeat-isolation-20261130-01/result.json').read_text());assert prior['status']=='FAIL'
    c=client()
    if a.resume_ready_from or a.repair_maintenance_from:
     maintenance=get('/api/v1/science/observations/'+maintenance_id)
     assert maintenance['state']=='MAINTENANCE','readiness recovery requires existing maintenance ownership'
     for sid in (a.source,a.receiver):assert get('/api/v2/interferometer/sessions/'+sid)['state']=='STOPPED'
     remote(S,"test \"$(systemctl is-active xengine.service)\" = inactive",'x-remains-stopped')
     b=fetch('http://192.168.100.117:8010/api/v2/status')
     assert b['streaming'] is False and b['dac']['enable_mask']==0
     atomic_json(out/'maintenance-resume.json',{'state':maintenance['state'],'streaming':b['streaming'],'dac_enable_mask':b['dac']['enable_mask']})
     bit=json.loads((ROOT/'config/t510/current_release.json').read_text())['bitstream_sha256']
     done.append(phase)
     continue
    live=get('/api/v2/interferometer/sessions/'+a.receiver+'/live?reference=0&target=1&bins=256')
    require_quiesceable_x(fetch('http://192.168.100.162:8080/api/status'),a.receiver)
    assert fetch('http://192.168.100.117:8010/api/v2/status')['streaming'] is False
    atomic_json(out/'previous-state.json',{'live':live,'source':get('/api/v2/interferometer/sessions/'+a.source),'receiver':get('/api/v2/interferometer/sessions/'+a.receiver)})
    meta=json.loads((ROOT/'config/t510/current_release.json').read_text());bit=meta['bitstream_sha256']
   elif phase=='offline':
    remote(H,'docker start centerhub-independent-test-20261126','db-start')
    run(['cargo','test','-p','center-hub','-p','processor-agent','--locked'],cwd=HUB,label='hub-agent-tests')
    run(['cargo','test','-p','center-hub','database_and_device_peers_enforce_independent_lifecycle_and_unknown_writes','--','--ignored','--nocapture'],cwd=HUB,label='fault-injection-db',env={'SCIENCE_PYTHON':str(HUB/'.venv-science/bin/python'),'SCIENCE_MODEL':str(HUB/'science/model.py'),'T510_TEST_DATABASE_URL':'postgres://runtime_test@127.0.0.1:15439/runtime_test'})
    run([ROOT/'build/test-venv/bin/python','-m','pytest','-q','tests/test_t510_independent_tracking_experiment.py','tests/test_t510_independent_control.py','tests/test_t510_science_worker.py','tests/test_t510_runtime_identity.py','tests/test_t510_control_resilience_queue.py','tests/test_t510_science_hardware_queue.py'],label='python-tests')
    run(['cargo','test','--manifest-path',ROOT/'rust/t510_board_agent/Cargo.toml','--locked'],label='board-tests')
    if a.repair_maintenance_from:run(['npm','--prefix','web','test','--','--run'],cwd=HUB,label='web-tests')
   elif phase=='board_build':
    import ziglang
    zig=str(Path(ziglang.__file__).with_name('zig'))
    run(['cargo','zigbuild','--manifest-path',ROOT/'rust/t510_board_agent/Cargo.toml','--target','aarch64-unknown-linux-musl','--release','--locked'],env={'CARGO_ZIGBUILD_ZIG_PATH':zig})
   elif phase=='stage':
    remote(H,shlex.join(['mkdir','-p',hc]),'hub-directory')
    exclusions=['--exclude='+x for x in ('.git','target','build','node_modules','.venv-science','__pycache__','.pytest_cache','dist')]
    run(['rsync','-a',*exclusions,str(HUB)+'/',H+':'+hc+'/'],'hub-stage')
    if not a.resume_from:
     remote(S,shlex.join(['mkdir','-p',sc+'/crates']),'processor-directory')
     run(['rsync','-a',HUB/'Cargo.toml',HUB/'Cargo.lock',S+':'+sc+'/'],'processor-workspace')
     run(['rsync','-a',str(HUB/'crates')+'/',S+':'+sc+'/crates/'],'processor-source')
     package=out/'board-software';(package/'bin').mkdir(parents=True);(package/'python').mkdir()
     shutil.copy2(ROOT/'rust/t510_board_agent/target/aarch64-unknown-linux-musl/release/t510-board-agent',package/'bin/t510-board-agent')
     for path in (ROOT/'build/board/latest/package/python').glob('*.py'):shutil.copy2(ROOT/'python'/path.name,package/'python'/path.name)
     shutil.copy2(ROOT/'deploy/t510/install-agent-software.sh',package/'install-agent-software.sh')
     atomic_json(package/'software-manifest.json',{str(p.relative_to(package)):sha(p) for base in (package/'bin',package/'python') for p in base.iterdir() if p.is_file()})
     remote(B,shlex.join(['mkdir','-p',bc]),'board-directory');run(['rsync','-a',str(package)+'/',B+':'+bc+'/'],'board-stage')
   elif phase=='quiesce':
    action(a.receiver,'stop');action(a.source,'stop');atomic_json(out/'quiet.json',quiet())
   elif phase=='maintenance':
    v=c.call('/api/v1/science/observations/'+maintenance_id+'/actions/maintenance_begin',{'operation_id':str(uuid.uuid4())});assert v['state']=='MAINTENANCE'
   elif phase=='processor_build':remote(S,'cd '+shlex.quote(sc)+' && ~/.cargo/bin/cargo test -p processor-agent --locked && ~/.cargo/bin/cargo build --release -p processor-agent --locked')
   elif phase=='board_install':remote(B,shlex.join(['sudo','-S','-p','','bash',bc+'/install-agent-software.sh',bc,'/var/lib/t510-agent/qualification/'+task,bit]),input='xilinx\n')
   elif phase=='processor_install':remote(S,'sudo -n systemctl stop processor-agent.service && sudo -n install -m 755 '+shlex.quote(sc+'/target/release/processor-agent')+' /usr/local/bin/processor-agent && sudo -n systemctl start processor-agent.service && systemctl is-active processor-agent.service')
   elif phase=='hub_install':remote(H,shlex.join(['bash',hc+'/deploy/install-hub.sh',hc,'/var/backups/center-hub/'+task]))
   elif phase=='ready':
    c=client();deadline=time.monotonic()+CONTROL_WAIT_SECONDS
    while not any(v.get('online') and v['approval_state']=='APPROVED' for v in get('/api/v1/agents')['items']):
     if time.monotonic()>deadline:raise RuntimeError('Agent not reconnected')
     time.sleep(1)
    if not a.resume_from:
     proof=cold_read_probe(lambda:remote(B,"sudo -S -p '' systemctl restart t510-agent.service",'cold-read-restart',input='xilinx\n'),event=event)
     atomic_json(out/'cold-disconnect.json',proof)
    cap=fetch('http://192.168.100.117:8010/api/v2/interferometer/capabilities');assert cap['operation_receipts'] is True
    if not a.resume_from:
     assert cap['lifecycle_receipts'] and cap['http_disconnect_preserves_execution']
     legacy=fetch('http://192.168.100.117:8010/api/v2/operations/'+str(uuid.uuid4()));assert legacy['state']=='NOT_FOUND'
    receipt=fetch('http://192.168.100.117:8010/api/v2/receiver/models/status?operation_id='+str(uuid.uuid4()));assert receipt['operation']['state']=='NOT_FOUND'
    v=c.call('/api/v1/science/observations/'+maintenance_id+'/actions/maintenance_end',{'operation_id':str(uuid.uuid4()),'expected_core_version':'0x0001003a'});assert v['state']!='MAINTENANCE'
    atomic_json(out/'ready.json',{'status':'PASS','capabilities':cap,'receipt':receipt,'quiet':quiet()})
   elif phase=='short_fault_recording':recording(out/'short',120,a.source,a.receiver,inject=True)
   elif phase=='eight_hours':
    assert json.loads((out/'short/result.json').read_text())['status']=='PASS'
    source=json.loads((out/'short/prepared-source.json').read_text())['id'];receiver=json.loads((out/'short/prepared-receiver.json').read_text())['id']
    recording(out/'eight-hours',28800,source,receiver)
   done.append(phase)
  result={'status':'PASS','steps':[{'name':v,'returncode':0} for v in done]}
 except BaseException as exc:
  import traceback
  (out/'failure-traceback.log').write_text(traceback.format_exc())
  result={'status':'FAIL','failed_step':phase,'error':str(exc),'steps':[{'name':v,'returncode':0} for v in done]}
 atomic_json(out/'result.json',result);atomic_json(out/'progress.json',{'state':result['status'],'step':phase,'pid':os.getpid(),'completed_steps':result['steps']})
 if result['status']!='PASS':raise SystemExit(1)
if __name__=='__main__':main()
