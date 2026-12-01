#!/usr/bin/env python3
"""Current X control repair, immutable ledger check and bounded startup handoff.

The complete build/install/migrate/startup chain is armed at launch. The Hub
keeps ownership; failure preserves maintenance and evidence without fallback.
"""
import argparse,json,os,shlex,subprocess,sys,time
from pathlib import Path
from t510_science_observation_queue import Queue as ObservationQueue
from t510_science_hardware_queue import ROOT,HUB,XENGINE,SPARK,REMOTE_SPARK,REMOTE_XENGINE,HubClient,password,write

PLAN=['preflight','candidate_contracts','reserve_maintenance','stage_candidate',
      'build_engine','install_engine','maintenance_end','ledger_migration_gate','submit_startup_check']

class Queue(ObservationQueue):
 def __init__(self,a):
  a.resume_maintenance_from=None;a.hub_startup_check=True
  super().__init__(a)
  p=Path(__file__).resolve();self.sources[str(p)]=__import__('hashlib').sha256(p.read_bytes()).hexdigest()
  write(self.out/'sources.json',self.sources)
  self.save(plan=PLAN,scope='X control ledger only; no Hub or firmware deployment')
 def command(self,name,args,input=None):
  with (self.out/(name+'.log')).open('x') as log:
   child=subprocess.Popen(list(map(str,args)),stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,text=True)
   self.save(child_pid=child.pid,command=name)
   if name=='engine_build':
    time.sleep(1)
    if child.poll() is None:self.save(healthy=True,all_continuations_armed=True)
   child.communicate(input,timeout=14400)
  if child.returncode:raise RuntimeError(name+' failed; inspect '+str(self.out/(name+'.log')))
 def preflight(self):
  failed=json.loads((self.a.failed_evidence/'observation.json').read_text())
  if failed['state']!='FAULT' or 'operation ledger full' not in json.dumps(failed):
   raise RuntimeError('preserved operation-ledger fault evidence required')
  self.client=HubClient(self.cfg,self.event)
  actual=self.client.call('/api/v1/science/observations/'+failed['id'])
  if actual['state']!='STOPPED':raise RuntimeError('failed observation must be owner-stopped and drained first')
  self.remote('receiver_idle',SPARK,"python3 - <<'PY'\nimport urllib.request,json\ns=json.load(urllib.request.urlopen('http://127.0.0.1:50053/api/status',timeout=10));assert s['state']=='idle' and not s['running'] and not s['recording'].get('writer_active',False);print('PASS idle; no active writer')\nPY")
  legacy=json.loads((self.a.failed_evidence/'managed-state-after-stop.json').read_text())
  if len(legacy['operations'])<4096 or legacy['prepared'] or any(v['state']!='complete' for v in legacy['operations'].values()):
   raise RuntimeError('requires preserved full ledger after confirmed stop')
  self.save(failed_observation=failed['id'],legacy_operations=len(legacy['operations']))
 def stage(self):
  excludes=['--exclude='+n for n in ('.git','target','build','node_modules','__pycache__','.venv-science')]
  self.command('engine_rsync',['rsync','-a',*excludes,str(XENGINE)+'/',SPARK+':'+REMOTE_XENGINE+'/'])
  self.command('startup_rsync',['rsync','-a',*excludes,str(HUB)+'/',SPARK+':'+REMOTE_SPARK+'/'])
  remote='/var/lib/xengine/qualification/'+self.out.name
  self.save(remote_observation_evidence=remote)
  self.command('legacy_copy',['scp',self.a.failed_evidence/'managed-state-after-stop.json',SPARK+':'+remote+'.legacy.json'])
  self.command('config_copy',['scp',self.out/'config.json',SPARK+':'+remote+'.config.json'])
 def build(self):
  cmd='set -eu\ncd '+shlex.quote(REMOTE_XENGINE)+'\n'
  cmd+='if test ! -e target; then ln -s /home/astrolab/X-engine/target target; fi\n'
  cmd+='test "$(readlink -f target)" = "$(readlink -f /home/astrolab/X-engine/target)"\nXENGINE_CONTROL_MODE=managed bash scripts/build_current.sh'
  self.remote('engine_build',SPARK,cmd)
 def install(self):
  cmd='set -eu\ncd '+shlex.quote(REMOTE_XENGINE)+'\nexpected=$(sha256sum build/current/bin/xengine | cut -d " " -f 1)\n'
  cmd+='bash scripts/install_engine.sh build/current/bin/xengine "$expected" build/current/evidence/gpu.json '+shlex.quote('/var/lib/xengine/qualification/installations/'+self.out.name)
  self.remote('engine_install',SPARK,cmd)
 def ledger_gate(self):
  remote=self.state['remote_observation_evidence']
  self.remote('ledger_migration',SPARK,shlex.join(['python3',REMOTE_XENGINE+'/scripts/check_managed_ledger.py','--legacy',remote+'.legacy.json','--output',remote+'.ledger-check.json']))
 def submit_startup(self):
  remote=self.state['remote_observation_evidence']
  args=[REMOTE_SPARK+'/.venv-science/bin/python',REMOTE_SPARK+'/scripts/check_science_startup.py','--submit','--config',remote+'.config.json','--directory',remote,'--seconds',str(self.a.seconds),'--dump-ms','500','--predecessor',str(self.a.failed_evidence)]
  code="import os,sys;os.environ['CENTER_HUB_PASSWORD']=sys.stdin.read();os.execv(sys.argv[1],sys.argv[1:])"
  self.remote('startup_submit',SPARK,shlex.join(['python3','-c',code,*args]),input=password())
  proof=json.loads((self.out/'startup_submit.log').read_text())
  if not proof['submitted'] or not proof['complete_sequence_armed']:raise RuntimeError('startup continuation not confirmed')
  write(self.out/'startup-submission.json',proof)
 def run(self):
  try:
   self.step('preflight',self.preflight)
   self.step('candidate_contracts',lambda:self.command('startup_plan',[HUB/'.venv-science/bin/python',HUB/'scripts/check_science_startup.py','--plan','--seconds',str(self.a.seconds)]))
   self.step('reserve_maintenance',self.reserve)
   self.step('stage_candidate',self.stage)
   self.step('build_engine',self.build)
   self.step('install_engine',self.install)
   self.step('maintenance_end',lambda:self.action('maintenance_end',expected_core_version='0x00010039'))
   self.step('ledger_migration_gate',self.ledger_gate)
   self.step('submit_startup_check',self.submit_startup)
   self.save(state='STARTUP_CHECK_SUBMITTED',finished_at=time.time(),handoff=True,scientific_qualification='not rerun')
  except BaseException as exc:
   self.save(state='FAIL',healthy=False,error=str(exc),finished_at=time.time());raise

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--config',type=Path);p.add_argument('--failed-evidence',type=Path);p.add_argument('--directory',type=Path,required=True);p.add_argument('--seconds',type=int,default=65)
 m=p.add_mutually_exclusive_group(required=True);m.add_argument('--submit',action='store_true');m.add_argument('--run',action='store_true');m.add_argument('--status',action='store_true');m.add_argument('--plan',action='store_true');a=p.parse_args()
 if a.plan:print(json.dumps({'plan':PLAN,'hardware_access':False,'startup_seconds':a.seconds}));return
 if a.status:print((a.directory/'queue.json').read_text());return
 if not a.config or not a.failed_evidence:p.error('--config and --failed-evidence required')
 if not 65<=a.seconds<=120:p.error('startup check must be 65..120 seconds')
 if a.run:Queue(a).run();return
 if a.directory.exists():raise RuntimeError('task exists; inspect original, do not duplicate')
 a.directory.parent.mkdir(parents=True,exist_ok=True)
 with a.directory.with_suffix('.launcher.log').open('xb') as log:
  child=subprocess.Popen([sys.executable,__file__,'--run','--config',str(a.config.resolve()),'--failed-evidence',str(a.failed_evidence.resolve()),'--directory',str(a.directory.resolve()),'--seconds',str(a.seconds)],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 for _ in range(900):
  path=a.directory/'queue.json'
  if path.exists():
   state=json.loads(path.read_text())
   if state['state']=='FAIL':raise RuntimeError(state['error'])
   if state['healthy']:print(json.dumps({'submitted':True,'pid':child.pid,'phase':state['phase'],'queue':str(path),'all_continuations_armed':True,'observation_start_pending':True}));return
  if child.poll() is not None:raise RuntimeError('launcher exited; inspect original evidence')
  time.sleep(.2)
 raise RuntimeError('health not confirmed; task retained, inspect without resubmitting')
if __name__=='__main__':main()
