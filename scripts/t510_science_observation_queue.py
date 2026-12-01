#!/usr/bin/env python3
"""Current-only deployment and a finite eight-hour science observation.

The complete fail-stop continuation is armed before healthy handoff. Does not
build or publish FPGA firmware. A submitted science task owns its lifecycle.
"""
from __future__ import annotations
import argparse,hashlib,json,os,shlex,subprocess,sys,time,uuid
from pathlib import Path
from t510_science_hardware_queue import (ROOT,HUB,XENGINE,SPARK,HUB_HOST,REMOTE_HUB,REMOTE_SPARK,REMOTE_XENGINE,BOARD,HubClient,password,ssh,write)
PLAN=['prior_queue_terminal','candidate_contracts','build_agent','reserve_maintenance','stage_agent','install_agent','worker_gate','stage_hub','install_hub','agent_ready','maintenance_end','verify_model_api','stage_observation','submit_complete_observation']
def queue_plan(recover=False,startup=False):
 if startup:return ['prior_queue_terminal','candidate_contracts','reserve_maintenance']+PLAN[7:-1]+['submit_startup_check']
 return (['recover_maintenance','candidate_contracts']+PLAN[6:]) if recover else list(PLAN)
def recovery_state(previous,config,requested):
 if (previous.get('state')!='FAIL' or previous.get('phase')!='worker_gate' or
     previous.get('completed')!=PLAN[:6] or not previous.get('finished_at')):
  raise RuntimeError('maintenance recovery requires a terminal worker gate failure after verified Agent installation')
 if config!=requested:raise RuntimeError('maintenance recovery configuration differs')
 return str(uuid.UUID(previous['maintenance_observation']))
class Queue:
 def __init__(self,a):
  self.a=a;self.out=a.directory.resolve();self.cfg=json.loads(a.config.read_text());self.client=None;self.obs=None
  if self.out.exists():raise RuntimeError('task directory exists; inspect its original state')
  self.out.mkdir(parents=True);write(self.out/'config.json',self.cfg)
  self.state=dict(state='RUNNING',healthy=False,pid=os.getpid(),plan=queue_plan(bool(a.resume_maintenance_from),a.hub_startup_check),completed=[],started_at=time.time(),firmware_change=False,seconds=a.seconds,dump_ms=500,startup_regression=a.hub_startup_check)
  roots=[HUB/n for n in ('crates','science','scripts','web/src','web/package.json','web/package-lock.json','deploy','Cargo.toml','Cargo.lock','compose.yaml')]+[XENGINE/n for n in ('crates','apps','cuda','scripts','configs','Cargo.toml','Cargo.lock','proto','deploy')]+[ROOT/n for n in ('python','rust/t510_board_agent/src','rust/t510_board_agent/assets','rust/t510_board_agent/Cargo.toml','rust/t510_board_agent/Cargo.lock','deploy/t510','scripts/t510_publish_board.sh','scripts/t510_science_worker_gate.py','config/t510/current_release.json')]+[Path(__file__).resolve(),ROOT/'scripts/t510_science_hardware_queue.py']
  self.sources={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for root in roots for p in (root.rglob('*') if root.is_dir() else [root]) if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
  write(self.out/'sources.json',self.sources);self.save()
 def save(self,**v):self.state.update(v,updated_at=time.time());write(self.out/'queue.json',self.state)
 def event(self,v):
  with (self.out/'events.jsonl').open('a') as f:f.write(json.dumps(dict(v,utc_ns=str(time.time_ns())))+'\n');f.flush();os.fsync(f.fileno())
 def step(self,name,fn):
  for path,sha in self.sources.items():
   if hashlib.sha256(Path(path).read_bytes()).hexdigest()!=sha:raise RuntimeError('candidate source changed: '+path)
  self.save(phase=name);result=fn();self.state['completed'].append(name);self.save();return result
 def command(self,name,args,input=None):
  with (self.out/(name+'.log')).open('x') as log:
   child=subprocess.Popen(list(map(str,args)),stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,text=True)
   self.save(child_pid=child.pid,command=name)
   if name in ('agent_build','hub_install') and not self.state['healthy']:
    time.sleep(1)
    if child.poll() is None:self.save(healthy=True)
   child.communicate(input,timeout=14400)
  if child.returncode:raise RuntimeError(name+' failed; see '+str(self.out/(name+'.log')))
 def remote(self,name,host,cmd,**kw):return self.command(name,ssh(host,cmd),**kw)
 def action(self,name,**v):return self.client.call('/api/v1/science/observations/'+self.obs+'/actions/'+name,dict(operation_id=str(uuid.uuid4()),**v))
 def prior(self):
  prev=json.loads((self.a.predecessor/'queue.json').read_text())
  if prev['state']!='QUICK_VALIDATION_PASS':raise RuntimeError('prior short validation is not terminal PASS')
  for pid in (prev.get('pid'),prev.get('child_pid')):
   if not pid:continue
   try:os.kill(pid,0)
   except ProcessLookupError:pass
   else:raise RuntimeError('prior queue process still exists')
  if self.a.failed_audit:
   summary=json.loads((self.a.failed_audit/'summary.json').read_text());failed=json.loads((self.a.failed_audit/'science/queue.json').read_text())
   if summary['status']!='INCOMPLETE_FAIL' or failed['state']!='failed':raise RuntimeError('retry requires terminal failed observation evidence')
   self.remote('prior_failed_queue_exited',SPARK,shlex.join(['python3','-c',"import pathlib,sys;assert not pathlib.Path('/proc/'+sys.argv[1]).exists();print('PASS original observation process exited')",str(failed['pid'])]))
   self.save(retries_failure=str(self.a.failed_audit),failed_observation=summary['observation_id'])
  self.remote('receiver_idle',SPARK,"python3 - <<'CHECK'\nimport json,urllib.request\ns=json.load(urllib.request.urlopen('http://127.0.0.1:50053/api/status',timeout=10));assert s['state']=='idle' and not s['running'] and not s['recording'].get('writer_active');print('PASS receiver idle and no active writer')\nCHECK")
  if self.a.hub_startup_check:
   if not self.a.fault_observation:raise RuntimeError('startup repair requires the preserved failed observation identity')
   client=HubClient(self.cfg,self.event);old=client.call('/api/v1/science/observations/'+str(uuid.UUID(self.a.fault_observation)))
   if old['state']!='STOPPED':raise RuntimeError('failed manual observation must be stopped and drained first')
   failed=[e for e in old['events'] if e['action']=='reconcile' and e['status']=='FAILED']
   if not failed:raise RuntimeError('manual origin fault receipt missing')
   receipt=client.call(f"/api/v1/science/observations/{old['id']}/operations/{failed[-1]['operation_id']}")
   if 'approved plan cannot rewrite previous segments/origin' not in receipt['result'].get('message',''):raise RuntimeError('manual failure differs from reviewed origin fault')
   write(self.out/'manual-fault-receipt.json',receipt);self.save(repairs_manual_observation=old['id'])
 def reserve(self):
  self.client=HubClient(self.cfg,self.event);cfg=json.loads(json.dumps(self.cfg['science_configuration']));cfg.update(mode='snapshot',model_tag=str(time.time_ns()),source_model_id=str(time.time_ns()+1));cfg.setdefault('metadata',{})['purpose']='long-observation-maintenance'
  result=self.client.call('/api/v1/science/observations',dict(collector_id=self.cfg['collector_id'],agent_node_id=self.cfg['agent_node_id'],configuration=cfg));self.obs=result['id'];self.save(maintenance_observation=self.obs);self.action('service_start');self.action('maintenance_begin')
 def recover(self):
  previous_dir=self.a.resume_maintenance_from.resolve();previous=json.loads((previous_dir/'queue.json').read_text())
  self.obs=recovery_state(previous,json.loads((previous_dir/'config.json').read_text()),self.cfg)
  for pid in (previous.get('pid'),previous.get('child_pid')):
   if pid and Path('/proc',str(pid)).exists():raise RuntimeError('original task process still exists; do not take over')
  allowed={str(Path(__file__).resolve()),str(ROOT/'scripts/t510_science_worker_gate.py')}
  for name,sha in json.loads((previous_dir/'sources.json').read_text()).items():
   if name not in allowed and hashlib.sha256(Path(name).read_bytes()).hexdigest()!=sha:
    raise RuntimeError('installed candidate changed since terminal gate failure: '+name)
  release=json.loads((ROOT/'config/t510/current_release.json').read_text())
  if previous['bitstream_sha256']!=release['bitstream_sha256']:raise RuntimeError('firmware identity changed')
  self.client=HubClient(self.cfg,self.event)
  actual=self.client.call('/api/v1/science/observations/'+self.obs)
  if actual['state']!='MAINTENANCE':raise RuntimeError('original maintenance lease is no longer active')
  self.remote('receiver_maintenance_readback',SPARK,"python3 - <<'CHECK'\nimport subprocess\np=subprocess.check_output(['systemctl','show','xengine.service','--property=MainPID','--value'],text=True).strip();assert p=='0',p\nprint('PASS X-engine stopped under retained Hub maintenance')\nCHECK")
  manifest=json.loads((previous_dir/'agent-software/software-manifest.json').read_text())
  code="import pathlib,json,hashlib,sys;p=pathlib.Path('/opt/t510-agent/current');expected=json.load(sys.stdin);assert json.loads((p/'config/software-release.json').read_text())==expected;assert all(hashlib.sha256((p/n).read_bytes()).hexdigest()==sha for n,sha in expected.items());print('PASS installed Agent matches original verified software manifest')"
  self.remote('agent_software_readback',BOARD,shlex.join(['python3','-c',code]),input=json.dumps(manifest))
  self.save(resumes_terminal_gate=str(previous_dir),maintenance_observation=self.obs,bitstream_sha256=previous['bitstream_sha256'],reused_verified_agent=True)
 def agent_ready(self):
  end=time.monotonic()+90
  while time.monotonic()<end:
   rows=self.client.call('/api/v1/agents')['items']
   if any(r['node_id']==self.cfg['agent_node_id'] and r['online'] and r['approval_state']=='APPROVED' for r in rows):return
   time.sleep(1)
  raise RuntimeError('Processor Agent has not reconnected; maintenance retained')
 def build_agent(self):
  self.command('agent_build',['bash',ROOT/'scripts/t510_publish_board.sh','--build-only'])
  package=ROOT/'build/board/latest/package';software=self.out/'agent-software';(software/'bin').mkdir(parents=True)
  import shutil
  shutil.copy2(package/'bin/t510-board-agent',software/'bin/t510-board-agent');shutil.copytree(package/'python',software/'python')
  manifest={str(p.relative_to(software)):hashlib.sha256(p.read_bytes()).hexdigest() for p in software.rglob('*') if p.is_file()}
  write(software/'software-manifest.json',manifest);shutil.copy2(ROOT/'deploy/t510/install-agent-software.sh',software/'install.sh')
  release=json.loads((ROOT/'config/t510/current_release.json').read_text());self.save(bitstream_sha256=release['bitstream_sha256'])
 def stage_agent(self):
  stage='/home/xilinx/.cache/t510/'+self.out.name+'-software';self.save(agent_stage=stage)
  self.remote('agent_stage_directory',BOARD,shlex.join(['mkdir','-p',stage]))
  self.command('agent_rsync',['rsync','-a',str(self.out/'agent-software')+'/',BOARD+':'+stage+'/'])
 def install_agent(self):
  stage=self.state['agent_stage'];evidence='/var/lib/t510-agent/evidence/'+self.out.name
  self.remote('agent_install',BOARD,shlex.join(['sudo','-S','-p','','bash',stage+'/install.sh',stage,evidence,self.state['bitstream_sha256']]),input='xilinx\n')
 def worker_gate(self):
  self.command('worker_gate',[sys.executable,ROOT/'scripts/t510_science_worker_gate.py','--directory',self.out/'worker-gate','--restart-idle-worker'])
 def run(self):
  try:
   if self.a.resume_maintenance_from:self.step('recover_maintenance',self.recover)
   else:self.step('prior_queue_terminal',self.prior)
   program='check_science_startup.py' if self.a.hub_startup_check else 'observe_science.py'
   self.step('candidate_contracts',lambda:self.command('candidate_contracts',[HUB/'.venv-science/bin/python',HUB/'scripts'/program,'--plan','--seconds',str(self.a.seconds),'--dump-ms','500']))
   if self.a.hub_startup_check:self.step('reserve_maintenance',self.reserve)
   elif not self.a.resume_maintenance_from:
    self.step('build_agent',self.build_agent)
    self.step('reserve_maintenance',self.reserve)
    self.step('stage_agent',self.stage_agent)
    self.step('install_agent',self.install_agent)
   if not self.a.hub_startup_check:self.step('worker_gate',self.worker_gate)
   excludes=['--exclude='+s for s in ('.git','target','node_modules','build','__pycache__','.venv-science')]
   self.step('stage_hub',lambda:self.command('hub_rsync',['rsync','-a','--delete',*excludes,str(HUB)+'/',HUB_HOST+':'+REMOTE_HUB+'/']))
   self.step('install_hub',lambda:self.remote('hub_install',HUB_HOST,shlex.join(['env','CENTER_HUB_QUIESCE_API=1','CENTER_HUB_MAINTENANCE_OBSERVATION='+self.obs,'bash',REMOTE_HUB+'/deploy/install-hub.sh',REMOTE_HUB,'/var/lib/center-hub/backups'])))
   self.client=HubClient(self.cfg,self.event)
   self.step('agent_ready',self.agent_ready)
   self.step('maintenance_end',lambda:self.action('maintenance_end',expected_core_version='0x00010039'))
   def verify():
    self.remote('recording_capabilities',SPARK,"python3 -c \"import json,urllib.request;s=json.load(urllib.request.urlopen('http://127.0.0.1:50053/api/config'));assert s['recording_dump_ms']==[100,500] and s['recording_max_seconds']==28800;print(json.dumps(s))\"")
    result=self.client.call('/api/v1/science/observations/'+self.obs+'/tracking?limit=1');assert result['models']==[] and result['model_segment_seconds']==2
    old=self.client.call('/api/v1/science/observations/cd83e7ad-e08d-4dab-9f42-d533c54436c5/tracking?limit=2');assert len(old['models'])==2 and all(r['hardware_load_verified'] for r in old['models']);write(self.out/'model-api-proof.json',old)
   self.step('verify_model_api',verify)
   remote='/var/lib/xengine/qualification/'+self.out.name;self.save(remote_observation_evidence=remote)
   def stage():
    self.command('observation_rsync',['rsync','-a',*excludes,str(HUB)+'/',SPARK+':'+REMOTE_SPARK+'/'])
    self.remote('observation_directory',SPARK,shlex.join(['mkdir','-p',str(Path(remote).parent)]))
    self.command('observation_config',['scp',self.out/'config.json',SPARK+':'+remote+'.config.json'])
   self.step('stage_observation',stage)
   args=[REMOTE_SPARK+'/.venv-science/bin/python',REMOTE_SPARK+'/scripts/'+program,'--submit','--config',remote+'.config.json','--directory',remote,'--seconds',str(self.a.seconds),'--dump-ms','500','--predecessor',str(self.a.predecessor)]
   code="import os,sys;os.environ['CENTER_HUB_PASSWORD']=sys.stdin.read();os.execv(sys.argv[1],sys.argv[1:])"
   self.step('submit_startup_check' if self.a.hub_startup_check else 'submit_complete_observation',lambda:self.remote('observation_submit',SPARK,shlex.join(['python3','-c',code,*args]),input=password()))
   proof=json.loads((self.out/'observation_submit.log').read_text());assert proof['submitted'] and proof['complete_sequence_armed'];write(self.out/'observation-submission.json',proof)
   self.save(state='STARTUP_CHECK_SUBMITTED' if self.a.hub_startup_check else 'OBSERVATION_QUEUE_SUBMITTED',healthy=True,finished_at=time.time(),scientific_result='pending',handoff=True)
  except BaseException as exc:
   self.save(state='FAIL',healthy=False,error=str(exc),finished_at=time.time())
   # Never roll back or repeat an unknown hardware mutation. Installation
   # traps stop partially published components; all operation IDs are saved.
   raise

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',type=Path);p.add_argument('--directory',type=Path,required=True);p.add_argument('--predecessor',type=Path);p.add_argument('--seconds',type=int,default=28800);p.add_argument('--failed-audit',type=Path);p.add_argument('--resume-maintenance-from',type=Path);p.add_argument('--hub-startup-check',action='store_true');p.add_argument('--fault-observation');g=p.add_mutually_exclusive_group(required=True);g.add_argument('--run',action='store_true');g.add_argument('--submit',action='store_true');g.add_argument('--status',action='store_true');a=p.parse_args()
 if a.status:print((a.directory/'queue.json').read_text());return
 if not a.config or not a.predecessor:p.error('--config and --predecessor required')
 if a.hub_startup_check and (a.resume_maintenance_from or a.failed_audit or not a.fault_observation):p.error('startup repair requires --fault-observation and an independent new maintenance lease')
 if a.run:Queue(a).run();return
 if a.directory.exists():raise RuntimeError('queue exists; inspect without resubmitting')
 a.directory.parent.mkdir(parents=True,exist_ok=True);log=a.directory.with_suffix('.launcher.log')
 with log.open('xb') as f:child=subprocess.Popen([sys.executable,__file__,'--run','--config',str(a.config.resolve()),'--directory',str(a.directory.resolve()),'--predecessor',str(a.predecessor.resolve()),'--seconds',str(a.seconds),*(['--failed-audit',str(a.failed_audit.resolve())] if a.failed_audit else []),*(['--resume-maintenance-from',str(a.resume_maintenance_from.resolve())] if a.resume_maintenance_from else []),*(['--hub-startup-check','--fault-observation',a.fault_observation] if a.hub_startup_check else [])],stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
 for _ in range(300):
  q=a.directory/'queue.json'
  if q.exists():
   value=json.loads(q.read_text())
   if value['state']=='FAIL':raise RuntimeError(value['error'])
   if value['healthy']:print(json.dumps(dict(submitted=True,pid=child.pid,phase=value['phase'],queue=str(q),all_continuations_armed=True,observation_start_pending=True)));return
  if child.poll() is not None:raise RuntimeError('launcher exited; inspect '+str(log))
  time.sleep(.2)
 raise RuntimeError('health not yet confirmed; process retained, inspect original task')
if __name__=='__main__':main()
