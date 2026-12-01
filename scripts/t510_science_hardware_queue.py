#!/usr/bin/env python3
"""Current TCXO qualification followed by the complete Hub tone-science queue.

One supervised, fail-stop maintenance handoff; no fallback and no Git writes.
--plan does not contact hardware. Inspect an existing task with --status.
"""
from __future__ import annotations
import argparse,hashlib,http.cookiejar,json,os,shlex,subprocess,sys,tarfile,time,traceback,urllib.error,urllib.request,uuid,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
HUB=ROOT.parent/'Center-HUB'
SPARK='astrolab@192.168.100.162'
BOARD='xilinx@192.168.100.117'
HUB_HOST='root@192.168.99.119'
REMOTE_HUB='/var/cache/center-hub-candidate'
REMOTE_SPARK='/home/astrolab/.cache/science-candidate/hub'
XENGINE=ROOT.parent/'X-engine'
REMOTE_XENGINE='/home/astrolab/.cache/science-candidate/xengine'
PLAN=['preflight','board_storage','reserve_resources','build_receiver','stage_hub','install_hub',
      'stage_processor','update_processor','agent_ready','maintenance_begin','install_receiver',
      'onboard_tcxo','capture_handoff','maintenance_end','verify_current','startup_signal_gate','tone_science','seal']

def queue_plan(resume,tcxo=False,matrix=False,science=False,hub=False):
 if hub:
  return ['hub_recovery_check','stage_hub','install_hub']+[
   step for step in PLAN if step not in ('reserve_resources','stage_hub','install_hub')]
 if science:return ['preflight','reserve_resources','maintenance_begin','build_qualified_agent','board_storage','stage_qualified_agent','install_qualified_agent','stage_science_review',
  'stage_hub','install_hub','stage_xengine','build_xengine','install_xengine','maintenance_end','verify_current','verify_control_size','startup_signal_gate','tone_science','seal']
 if matrix:return ['preflight','reserve_resources','board_storage','install_receiver','onboard_tcxo',
  'capture_handoff','maintenance_end','verify_current','startup_signal_gate','tone_science','seal']
 if tcxo:return ['preflight','reserve_resources','board_storage','stage_qualified_agent',
  'install_qualified_agent','install_receiver','onboard_tcxo','capture_handoff',
  'maintenance_end','verify_current','startup_signal_gate','tone_science','seal']
 plan=list(PLAN)
 if resume:plan.insert(plan.index('maintenance_begin'),'maintenance_reconcile')
 return plan

def science_configuration_compatible(previous,current):
 # A new qualification may explicitly adopt the approved input attenuation;
 # unrelated changes to wiring, models, routing or hardware remain forbidden.
 old=dict(previous);new=dict(current)
 actual=new.pop('signal_condition',None);prior=old.pop('signal_condition',None)
 approved={'adc_dsa_db':6,'time_gain':1,'spec_gain':1}
 return old==new and actual==approved and (prior is None or prior==approved)

def apt_cache_allowed(path):
 p=Path(path)
 return str(p)==path and (path in ('/var/cache/apt/pkgcache.bin','/var/cache/apt/srcpkgcache.bin')
  or (str(p.parent)=='/var/lib/apt/lists' and p.name.startswith('ports.ubuntu.com_ubuntu-ports_dists_jammy_')))

def verify_cache_archive(archive,files):
 expected={row['path'].lstrip('/'):row for row in files}
 if len(expected)!=len(files) or any(not apt_cache_allowed(row['path']) for row in files):
  raise RuntimeError('cache manifest contains an unsafe path')
 with tarfile.open(archive,'r:gz') as bundle:
  members=bundle.getmembers()
  if len(members)!=len(expected) or {member.name for member in members}!=set(expected):
   raise RuntimeError('cache archive member mismatch')
  for member in members:
   row=expected[member.name]
   if not member.isfile() or member.size!=row['size']:
    raise RuntimeError('cache archive type/size mismatch')
   digest=hashlib.file_digest(bundle.extractfile(member),'sha256').hexdigest()
   if digest!=row['sha256']:raise RuntimeError('cache archive checksum mismatch')

def maintenance_rejection(obs):
 if obs['state']=='FAULT':
  for event in reversed(obs['events']):
   if event['action']=='maintenance_begin' and event['status']=='FAILED' and event['result']==obs['last_result']:
    failure=event['result']
    try:error=json.loads(failure['message'])
    except (ValueError,KeyError,TypeError):break
    if failure.get('error')=='SCIENCE_UPSTREAM' and error.get('code')=='SCHEMA_VALIDATION_FAILED':
     return event['operation_id']
 raise RuntimeError('maintenance result is not a definite schema rejection; readback and manual reconciliation required')

def science_maintenance_recovery(previous):
 """Only stopped repair steps with no unconfirmed device installation."""
 if previous.get('state')!='FAIL' or not previous.get('previous_failure'):return False
 completed=set(previous.get('completed',[]));phase=previous.get('phase')
 if phase=='build_xengine':return 'install_xengine' not in completed
 if phase in ('build_qualified_agent','board_storage'):
  return ('maintenance_begin' in completed and 'stage_qualified_agent' not in completed and
   (phase!='board_storage' or 'build_qualified_agent' in completed))
 return False

def write(path,value):
 path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2)+'\n');tmp.replace(path)
def ssh(host,command):return ['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10',host,command]
def password():
 return subprocess.check_output(ssh(HUB_HOST,'cd /opt/center-hub/current && docker compose --env-file /etc/center-hub/hub.env exec -T hub-api printenv ADMIN_PASSWORD'),text=True,stderr=subprocess.DEVNULL,timeout=20).rstrip('\n')

def connection_retry(read,seconds=180,clock=time.monotonic,sleep=time.sleep):
 """Authentication/read-only setup only; never wrap a hardware mutation."""
 deadline=clock()+seconds;attempt=0
 while True:
  try:return read()
  except Exception as exc:
   transient=(isinstance(exc,(TimeoutError,ConnectionError,urllib.error.URLError,json.JSONDecodeError,subprocess.TimeoutExpired))
              or isinstance(exc,subprocess.CalledProcessError) and exc.returncode==255)
   if isinstance(exc,urllib.error.HTTPError):transient=exc.code in (408,429,502,503,504)
   if not transient or clock()>=deadline:raise
   sleep(min(5,.5*2**min(attempt,4),max(0,deadline-clock())));attempt+=1
class HubClient:
 def __init__(self,cfg,event):
  self.cfg=cfg;self.event=event;self.csrf=''
  self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
  secret=connection_retry(password)
  connection_retry(lambda:self.call('/api/v1/auth/login',{'username':cfg['username'],'password':secret},private=True,timeout=8))
  self.csrf=connection_retry(lambda:self.call('/api/v1/auth/me',private=True,timeout=8))['csrf_token']
 def call(self,path,body=None,private=False,timeout=240):
  headers={'accept':'application/json'}
  if body is not None:headers.update({'content-type':'application/json','x-csrf-token':self.csrf})
  request=urllib.request.Request(self.cfg['hub_url'].rstrip('/')+path,
   data=None if body is None else json.dumps(body).encode(),headers=headers)
  if not private:self.event(dict(state='submitted',path=path,body=body))
  # Never retry a mutation whose result is unknown.
  try:
   with self.opener.open(request,timeout=timeout) as response:value=json.load(response)
  except urllib.error.HTTPError as exc:
   raw=exc.read().decode(errors='replace')
   try:failure=json.loads(raw)
   except ValueError:failure={'message':raw}
   exc.control_payload=failure  # Preserve typed errors for read/reconcile logic.
   if not private:self.event(dict(state='rejected',path=path,status=exc.code,result=failure))
   raise
  if not private:self.event(dict(state='completed',path=path,result=value))
  return value

class Queue:
 def __init__(self,out,config,resume_from=None,tcxo_from=None,matrix_from=None,science_from=None,hub_from=None):
  self.out=out;self.cfg=json.loads(config.read_text());self.client=None;self.obs=None
  self.matrix_from=matrix_from
  self.science_from=science_from
  self.hub_from=hub_from
  self.tcxo_from=tcxo_from or matrix_from
  self.resume_from=resume_from or self.tcxo_from
  self.plan=queue_plan(self.resume_from,bool(self.tcxo_from),bool(matrix_from),bool(science_from),bool(hub_from))
  self.state=dict(state='RUNNING',healthy=False,pid=os.getpid(),plan=self.plan,completed=[],
   core_version='0x00010039',reference='onboard_tcxo',external_reference='pending',
   started_at=time.time(),human_signoff='pending')
 def save(self,**values):self.state.update(values,updated_at=time.time());write(self.out/'queue.json',self.state)
 def event(self,value):
  value['utc_ns']=str(time.time_ns())
  with (self.out/'events.jsonl').open('a') as f:f.write(json.dumps(value)+'\n');f.flush();os.fsync(f.fileno())
 def freeze(self):
  sys.path.insert(0,str(ROOT));from scripts.t510_correction_real_ip_check import fingerprint
  # Qualification intentionally updates only the catalog's new MTS evidence.
  files={k:v for k,v in fingerprint().items() if not k.endswith('config/t510/config.example.json')}
  files.update({str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'deploy/t510').rglob('*') if p.is_file()})
  for name in ('t510_science_start_probe.py','t510_capture_fft_headroom.py','t510_science_hardware_queue.py'):
   p=ROOT/'scripts'/name;files[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
  if self.science_from:
   paths=[HUB/n for n in ('science','scripts/qualify_science.py','crates','deploy','Cargo.toml','Cargo.lock','compose.yaml','web/src','web/package.json','web/package-lock.json','web/index.html','docs')]+[XENGINE/n for n in ('apps','crates','cuda','proto','configs','deploy','scripts','Cargo.toml','Cargo.lock','docs')]
   for path in paths:
    for p in (path.rglob('*') if path.is_dir() else [path]):
     if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc':files[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
  return files
 def unchanged(self):
  if self.freeze()!=self.frozen:raise RuntimeError('source changed during the hardware queue; preserve the original task')
 def action(self,name,**values):
  return self.client.call('/api/v1/science/observations/'+self.obs+'/actions/'+name,
   dict(operation_id=str(uuid.uuid4()),**values))
 def step(self,name,operation):
  self.unchanged();self.save(phase=name);result=operation()
  self.state['completed'].append(name);self.save();return result
 def command(self,name,args,input=None,timeout=43200):
  with (self.out/(name+'.log')).open('x') as log:
   child=subprocess.Popen([str(a) for a in args],cwd=ROOT,stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
    stdout=log,stderr=subprocess.STDOUT,text=True,env=dict(os.environ,PYNQ_SUDO_PASSWORD='xilinx'))
   self.save(command=name,child_pid=child.pid,
    healthy=self.state['healthy'] or name in ('receiver_build','qualified_agent_build','install_qualified_agent','receiver_install','science_xengine_build','science_hub_install'))
   child.communicate(input,timeout=timeout)
  if child.returncode:raise RuntimeError(f'{name} failed ({child.returncode}); see {name}.log')
 def remote(self,name,host,command,**kw):return self.command(name,ssh(host,command),**kw)
 def check_hub_recovery(self):
  original=(self.hub_from/'queue.json').read_bytes()
  previous=json.loads(original)
  if (previous['state']!='FAIL' or previous['phase']!='install_hub' or
      previous['completed']!=PLAN[:PLAN.index('install_hub')] or
      not previous.get('finished_at') or (self.hub_from/'onboard_tcxo').exists()):
   raise RuntimeError('Hub recovery requires a terminal install failure before board handoff')
  for pid in (previous['pid'],previous['child_pid']):
   if pid<=0:raise RuntimeError('invalid original process identity')
   try:os.kill(pid,0)
   except ProcessLookupError:pass
   else:raise RuntimeError('original Hub install process still exists; do not take over')
  if self.cfg!=json.loads((self.hub_from/'requested-config.json').read_text()):
   raise RuntimeError('Hub recovery configuration differs from original request')
  old_package=json.loads((self.hub_from/'package_identity.log').read_text())
  release=json.loads((ROOT/'config/t510/current_release.json').read_text())
  if old_package['status']!='PASS' or old_package['bitstream_sha256']!=release['bitstream_sha256']:
   raise RuntimeError('Hub recovery requires the same reviewed firmware package')
  self.obs=str(uuid.UUID(previous['maintenance_observation']))
  self.remote('hub_failed_unit_readback',HUB_HOST,
   'set -eu; state=$(systemctl show center-hub.service --property=ActiveState --value); '
   'printf "%s\\n" "$state"; test "$state" = failed || test "$state" = inactive')
  self.save(resumes=str(self.hub_from),maintenance_observation=self.obs,
   original_state_sha256=hashlib.sha256(original).hexdigest(),bitstream_sha256=release['bitstream_sha256'])
 def install_hub(self,exclusions):
  self.step('stage_hub',lambda:self.command('hub_rsync',['rsync','-a','--delete',*exclusions,str(HUB)+'/',HUB_HOST+':'+REMOTE_HUB+'/']))
  self.step('install_hub',lambda:self.remote('hub_install',HUB_HOST,shlex.join(['bash',REMOTE_HUB+'/deploy/install-hub.sh',REMOTE_HUB,'/var/lib/center-hub/backups'])))
 def preflight(self):
  if self.science_from:
   previous=json.loads((self.science_from/'queue.json').read_text())
   proof=self.science_from
   self.science_maintenance=None
   if previous['state']=='FAIL' and previous['phase']=='verify_control_size' and {'install_hub','install_xengine','maintenance_end','verify_current'}<=set(previous['completed']) and previous.get('previous_failure'):
    try:os.kill(previous['pid'],0)
    except ProcessLookupError:pass
    else:raise RuntimeError('previous control gate task still exists; do not take over')
    deployed=json.loads((self.science_from/'sources.json').read_text())
    old_hub={k:v for k,v in deployed.items() if k.startswith(str(HUB)+'/')}
    new_hub={k:v for k,v in self.frozen.items() if k.startswith(str(HUB)+'/')}
    if not old_hub or old_hub!=new_hub:raise RuntimeError('Hub sources changed since verified deployment; use a full repair queue')
    hub_proof=json.loads((self.science_from/'control-size-proof.json').read_text())
    if hub_proof['status']!='PASS':raise RuntimeError('Hub control-size proof is not PASS')
    self.reuse_hub_install=True
    self.plan=[n for n in self.plan if n not in ('stage_hub','install_hub')];self.state['plan']=self.plan
    self.failed_science_evidence=previous['failed_remote_science_evidence']
    self.save(resumes_control_gate=str(self.science_from),failed_remote_science_evidence=self.failed_science_evidence,reused_hub_deployment=True,reused_hub_proof_sha256=hashlib.sha256((self.science_from/'control-size-proof.json').read_bytes()).hexdigest())
    proof=Path(previous['previous_failure']);previous=json.loads((proof/'queue.json').read_text())
   if previous['state']=='FAIL' and previous['phase']=='tone_science' and previous.get('previous_failure'):
    try:os.kill(previous['pid'],0)
    except ProcessLookupError:pass
    else:raise RuntimeError('previous science repair is still present; do not take over')
    self.save(resumes_science=str(self.science_from),failed_remote_science_evidence=previous['remote_science_evidence'])
    self.failed_science_evidence=previous['remote_science_evidence']
    proof=Path(previous['previous_failure'])
    previous=json.loads((proof/'queue.json').read_text())
   if science_maintenance_recovery(previous):
    try:os.kill(previous['pid'],0)
    except ProcessLookupError:pass
    else:raise RuntimeError('original repair process still exists; do not take over')
    self.science_maintenance=previous['maintenance_observation']
    self.obs=self.science_maintenance
    self.save(maintenance_observation=self.obs,resumes_repair=str(self.science_from))
    proof=Path(previous['previous_failure'])
    previous=json.loads((proof/'queue.json').read_text())
   if previous['state']!='FAIL' or previous['phase']!='tone_science' or 'onboard_tcxo' not in previous['completed']:
    raise RuntimeError('science recovery requires a terminal science failure after successful TCXO qualification')
   try:os.kill(previous['pid'],0)
   except ProcessLookupError:pass
   else:raise RuntimeError('original task is still present; do not take over')
   tcxo=json.loads((proof/'onboard_tcxo/queue-state.json').read_text())
   release=json.loads((ROOT/'config/t510/current_release.json').read_text())
   if tcxo['status']!='PASS' or tcxo['bitstream_sha256']!=release['bitstream_sha256'] or tcxo['core_version']!='0x00010039':
    raise RuntimeError('unchanged core39 and passing TCXO identity required; this recovery cannot publish firmware')
   if not science_configuration_compatible(json.loads((proof/'requested-config.json').read_text()),self.cfg):raise RuntimeError('science recovery configuration differs beyond the approved DSA 6 dB signal condition')
   self.remote('original_science_terminal',SPARK,shlex.join(['python3','-c',
    "import json,os,sys;from pathlib import Path;q=json.loads((Path(sys.argv[1])/'queue.json').read_text());assert q['state']=='failed';assert not Path('/proc/'+str(q['pid'])).exists();print('PASS original science queue failed and process exited')",getattr(self,'failed_science_evidence',previous['remote_science_evidence'])]))
   self.save(previous_failure=str(proof),previous_state_sha256=hashlib.sha256((proof/'queue.json').read_bytes()).hexdigest(),
    reused_tcxo_sha256=hashlib.sha256((proof/'onboard_tcxo/queue-state.json').read_bytes()).hexdigest(),bitstream_sha256=tcxo['bitstream_sha256'],qualification_restart='all_186_stages_new_records')
  self.client=HubClient(self.cfg,self.event)
  if self.hub_from:
   obs=self.client.call('/api/v1/science/observations/'+self.obs)
   events=[(event['action'],event['status']) for event in obs['events']]
   if (obs['state']!='DRAFT' or obs['collector_id']!=self.cfg['collector_id'] or
       obs['agent_node_id']!=self.cfg['agent_node_id'] or obs['batches'] or
       ('service_start','DONE') not in events or
       any(action not in ('service_start','read') or status!='DONE' for action,status in events)):
    raise RuntimeError('original Hub lease has advanced or an operation is unresolved')
   write(self.out/'reconciled-observation.json',obs)
  if getattr(self,'science_maintenance',None):
   obs=self.client.call('/api/v1/science/observations/'+self.obs)
   if obs['state']!='MAINTENANCE' or obs['collector_id']!=self.cfg['collector_id'] or obs['agent_node_id']!=self.cfg['agent_node_id']:
    raise RuntimeError('retained science maintenance identity differs; reconcile before further work')
   write(self.out/'reconciled-maintenance.json',obs)
  if self.resume_from:
   previous=json.loads((self.resume_from/'queue.json').read_text())
   expected_phase='onboard_tcxo' if self.tcxo_from else 'maintenance_begin'
   if previous['state']!='FAIL' or previous['phase']!=expected_phase or 'onboard_tcxo' in previous['completed']:
    raise RuntimeError('resume is restricted to stopped, pre-qualification maintenance failures')
   try:os.kill(previous['pid'],0)
   except ProcessLookupError:pass
   else:raise RuntimeError('original process still exists; inspect without taking over')
   if self.cfg!=json.loads((self.resume_from/'requested-config.json').read_text()):
    raise RuntimeError('resume configuration differs from the original request')
   self.obs=previous['maintenance_observation']
   obs=self.client.call('/api/v1/science/observations/'+self.obs)
   if obs['collector_id']!=self.cfg['collector_id'] or obs['agent_node_id']!=self.cfg['agent_node_id']:
    raise RuntimeError('original maintenance resource identity mismatch')
   if self.tcxo_from:
    self.validate_tcxo_resume(previous,obs)
   else:self.failed_operation=maintenance_rejection(obs)
   write(self.out/'reconciled-observation.json',obs)
   self.save(resumes=str(self.resume_from),maintenance_observation=self.obs,
    failed_operation_id=getattr(self,'failed_operation',None),original_state_sha256=hashlib.sha256((self.resume_from/'queue.json').read_bytes()).hexdigest())
  collectors=self.client.call('/api/v1/collectors')['items']
  collector=next(r for r in collectors if r['id']==self.cfg['collector_id'])
  if collector.get('claimed_by')!=self.obs:raise RuntimeError('collector belongs to another observation or the original lease was released')
  rows=self.client.call('/api/v1/processers')['items']
  if any(r['agent_node_id']==self.cfg['agent_node_id'] and
    (r['actual_state'] not in ('STOPPED','FAILED') or r['desired_state']!='STOPPED' or r.get('claimed_by') or r.get('pid')) for r in rows):
   raise RuntimeError('legacy processor has active or uncertain intent')
  self.command('package_identity',[sys.executable,ROOT/'scripts/t510_current_release.py',
   '--allow-unqualified','--source-build',ROOT/'config/t510/current_build.json'])
  runtime_check=("assert subprocess.check_output(['systemctl','show','xengine.service','--property=ActiveState','--value'],text=True).strip()=='inactive'\nassert subprocess.check_output(['systemctl','show','xengine.service','--property=MainPID','--value'],text=True).strip()=='0'" if self.resume_from or getattr(self,'science_maintenance',None) else "s=json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/status'))\nassert s['state']=='idle' and not s['running'] and s['control_mode']=='managed'")
  self.remote('spark_preflight',SPARK,"python3 - <<'PY'\nimport json,urllib.request,shutil,subprocess\n"+runtime_check+"\nassert shutil.disk_usage('/var/lib/xengine/measurements').free>130*1024**3\na=json.loads(subprocess.check_output(['ip','-j','addr','show','dev','enp1s0f0np0']))[0]\nassert a['mtu']==9000 and any(i.get('local')=='10.0.1.16' and i.get('prefixlen')==24 for i in a['addr_info'])\nassert subprocess.check_output(['systemctl','show','t510-time-rx.service','--property=ActiveState','--value'],text=True).strip()=='inactive'\nprint('PASS receivers quiescent, network values unchanged, disk reserve')\nPY")
  if self.matrix_from:
   with urllib.request.urlopen('http://192.168.100.117:8010/api/v2/status',timeout=45) as response:actual=json.load(response)
   write(self.out/'board-quiescent-readback.json',actual)
   status=actual.get('result',actual)
   if status['core_version']!='0x00010039' or status['streaming'] is not False or status['dac']['enable_mask']!=0 or status['error_flags']!=0:
    raise RuntimeError('matrix recovery requires core39 stopped/muted with zero FPGA error flags')
  elif self.tcxo_from:
   stage=self.qualified_stage
   digest=json.loads((ROOT/'config/t510/current_release.json').read_text())['bitstream_sha256']
   code="import hashlib,json,subprocess;from pathlib import Path;from python.t510_control import FEngineController;"+ \
    "assert all(subprocess.check_output(['systemctl','show',unit,'--property=ActiveState','--value'],text=True).strip()=='inactive' for unit in ('t510-agent.service','t510-ref-watchdog.service'));"+ \
    "assert hashlib.sha256(Path("+repr(stage+'/overlay/t510_fengine.bit')+").read_bytes()).hexdigest()=="+repr(digest)+";"+ \
    "c=FEngineController("+repr(stage+'/overlay/t510_fengine.bit')+");c.connect(download=False);x=c.require_core();s=x.read_status();d=x.read_dac_channels();"+ \
    "assert int(s['core_version'])==0x10039 and not s['streaming'] and d['enable_mask']==0;print(json.dumps({'core_version':s['core_version'],'streaming':s['streaming'],'dac_enable_mask':d['enable_mask']}))"
   self.remote('board_quiescent_readback',BOARD,shlex.join(['sudo','-S','-p','','env','XILINX_XRT=/usr',
    'PYTHONDONTWRITEBYTECODE=1','PYTHONPATH='+stage,'/usr/local/share/pynq-venv/bin/python3','-c',code]),input='xilinx\n')
 def validate_tcxo_resume(self,previous,obs):
  inner=json.loads((self.tcxo_from/'onboard_tcxo/queue-state.json').read_text())
  sys.path.insert(0,str(ROOT))
  from scripts.t510_release_qualification import QualificationQueue,MODES
  allowed_phase={f'matrix_{rate}_{mode}' for rate,mode in MODES} if self.matrix_from else {'catalog_install'}
  if inner['status']!='FAIL' or inner['phase'] not in allowed_phase or inner.get('cleanup_errors')!=[] \
   or not {'mts_discovery_40','mts_fixed_40'}.issubset(inner['completed']) or obs['state']!='MAINTENANCE':
   raise RuntimeError('TCXO resume requires completed matching MTS, confirmed cleanup and a retained maintenance lease')
  if self.matrix_from and 'catalog_install' not in inner['completed']:
   raise RuntimeError('matrix recovery requires completed current Agent installation')
  proof=self.tcxo_from/'onboard_tcxo'
  check=QualificationQueue(argparse.Namespace(evidence=self.out/'onboard_tcxo',package=ROOT/'build/board/latest/package',
   queue_id=self.out.name+'-tcxo',reference='onboard_tcxo',reuse_discovery=proof/'mts_discovery.json',reuse_fixed=proof/'mts_fixed.json'))
  check.validate_package();check.validated_reuse_fixed(check.validated_reuse_discovery())
  self.qualified_stage='/home/xilinx/.cache/t510/'+inner['queue_id']
  self.save(reused_mts={name:hashlib.sha256((proof/name).read_bytes()).hexdigest() for name in ('mts_discovery.json','mts_fixed.json')})
 def board_storage(self):
  sys.path.insert(0,str(ROOT))
  from scripts.t510_release_qualification import required_board_free_bytes
  required=required_board_free_bytes(ROOT/'build/board/latest/package')
  # Preserve caches off-board before removing only regenerable APT metadata.
  scan="""import hashlib,json,shutil
from pathlib import Path
paths=[Path('/var/cache/apt/pkgcache.bin'),Path('/var/cache/apt/srcpkgcache.bin')]+list(Path('/var/lib/apt/lists').glob('ports.ubuntu.com_ubuntu-ports_dists_jammy_*'))
rows=[]
for path in sorted(paths):
 if path.is_file() and not path.is_symlink():
  with path.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(f.read()).hexdigest()
  rows.append({'path':str(path),'size':path.stat().st_size,'sha256':digest})
print(json.dumps({'free_bytes':shutil.disk_usage('/opt').free,'files':rows}))
"""
  self.remote('apt_cache_scan',BOARD,shlex.join(['python3','-c',scan]))
  manifest=json.loads((self.out/'apt_cache_scan.log').read_text().splitlines()[-1])
  write(self.out/'apt-cache-manifest.json',manifest)
  if manifest['free_bytes']>required:return
  files=manifest['files']
  if not files:raise RuntimeError('insufficient board storage with no regenerable APT cache; preserve experimental data')
  if any(not apt_cache_allowed(row['path']) for row in files):raise RuntimeError('unsafe APT cache manifest')
  archive=self.out/'apt-cache.tar.gz'
  with archive.open('xb') as output,(self.out/'apt-cache-backup.log').open('x') as errors:
   subprocess.run(ssh(BOARD,shlex.join(['tar','-C','/','-czf','-','--',*[row['path'].lstrip('/') for row in files]])),
    stdin=subprocess.DEVNULL,stdout=output,stderr=errors,timeout=300,check=True)
  verify_cache_archive(archive,files)
  write(self.out/'apt-cache-backup.json',{'status':'VERIFIED','sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'files':files})
  cleanup="""import hashlib,json,shutil,sys
from pathlib import Path
files=json.loads(sys.argv[1])
for row in files:
 p=Path(row['path'])
 assert str(p)==row['path'] and (str(p) in ('/var/cache/apt/pkgcache.bin','/var/cache/apt/srcpkgcache.bin') or (str(p.parent)=='/var/lib/apt/lists' and p.name.startswith('ports.ubuntu.com_ubuntu-ports_dists_jammy_')))
 assert p.is_file() and not p.is_symlink() and p.stat().st_size==row['size']
 assert hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256']
for row in files:Path(row['path']).unlink()
free=shutil.disk_usage('/opt').free
print(json.dumps({'removed_paths':[r['path'] for r in files],'free_bytes':free}))
assert free>int(sys.argv[2]),'insufficient space after cache cleanup; do not touch experimental data'
"""
  self.remote('apt_cache_cleanup',BOARD,shlex.join(['sudo','-S','-p','','python3','-c',cleanup,json.dumps(files),str(required)]),input='xilinx\n')
 def install_qualified_agent(self):
  self.remote('install_qualified_agent',BOARD,shlex.join(['sudo','-S','-p','','bash',
   self.qualified_stage+'/deploy/install-on-board.sh',self.qualified_stage]),input='xilinx\n')
 def reserve(self):
  if self.resume_from or getattr(self,'science_maintenance',None):return  # Keep the verified lease; never start X as a fallback.
  cfg=json.loads(json.dumps(self.cfg['science_configuration']))
  cfg.update(mode='snapshot',model_tag=str(time.time_ns()),source_model_id=str(time.time_ns()+1))
  cfg.setdefault('metadata',{}).update(wiring_id=self.cfg['wiring_id'],purpose='hardware_qualification',queue_id=self.out.name)
  result=self.client.call('/api/v1/science/observations',dict(collector_id=self.cfg['collector_id'],agent_node_id=self.cfg['agent_node_id'],configuration=cfg))
  self.obs=result['id'];self.save(maintenance_observation=self.obs)
  # Existing Hub action atomically reserves both resources before upgrading Hub.
  self.action('service_start')
 def agent_ready(self):
  deadline=time.monotonic()+60
  while time.monotonic()<deadline:
   rows=self.client.call('/api/v1/agents')['items']
   if any(r['node_id']==self.cfg['agent_node_id'] and r['online'] and r['approval_state']=='APPROVED' for r in rows):return
   time.sleep(1)
  raise RuntimeError('updated Processor Agent did not reconnect; ownership retained')
 def verify_current(self):
  # Legacy collector discovery is still a core32-only adapter. Science uses
  # the current v2 hardware snapshot; never apply the old stored configuration.
  value=self.action('read')
  if value['result']['hardware']['source']['core_version']!='0x00010039':
   raise RuntimeError('Hub current/v2 readback differs from the qualified core')
 def science_and_seal(self):
  self.cfg.update(qualification_profile='tone_science',expected_core_version='0x00010039')
  config=self.out/'science-config.json';write(config,self.cfg)
  remote_config='/home/astrolab/.cache/science-candidate/science-qualification.json'
  self.command('science_config',['scp',config,SPARK+':'+remote_config])
  remote_evidence='/var/lib/xengine/qualification/'+self.out.name
  wrapper="import os,sys,subprocess;os.environ['CENTER_HUB_PASSWORD']=sys.stdin.readline().strip();sys.exit(subprocess.call("+repr(['.venv-science/bin/python','scripts/qualify_science.py','--run','--profile','tone_science','--config',remote_config,'--directory',remote_evidence])+'))'
  self.save(remote_science_evidence=remote_evidence)
  self.step('tone_science',lambda:self.remote('tone_science',SPARK,'cd '+shlex.quote(REMOTE_SPARK)+' && .venv-science/bin/python -c '+shlex.quote(wrapper),input=password()+'\n'))
  self.step('seal',lambda:self.command('science_evidence',['rsync','-a',SPARK+':'+remote_evidence+'/',str(self.out/'science')+'/']))
  self.save(state='AUTOMATIC_PASS',phase='complete',healthy=False,finished_at=time.time())
 def science_recovery(self):
  self.step('maintenance_begin',lambda:self.event({'state':'maintenance_reused','observation':self.obs}) if getattr(self,'science_maintenance',None) else self.action('maintenance_begin'))
  # A science-only repair may change the Board Agent's Python estimator while
  # keeping the qualified FPGA unchanged. Refresh the complete current Agent
  # under Hub maintenance; the installer never downloads/configures the FPGA.
  self.qualified_stage='/home/xilinx/.cache/t510/'+self.out.name+'-agent'
  def build_agent():
   self.command('qualified_agent_build',['bash',ROOT/'scripts/t510_publish_board.sh','--build-only'])
   package=ROOT/'build/board/latest/package'
   self.command('qualified_agent_identity',[sys.executable,ROOT/'scripts/t510_current_release.py',
    '--metadata',package/'config/current_release.json','--catalog',package/'config/config.example.json',
    '--bitstream',package/'overlay/t510_fengine.bit','--require-reference','onboard_tcxo'])
  self.step('build_qualified_agent',build_agent)
  self.step('board_storage',self.board_storage)
  self.step('stage_qualified_agent',lambda:self.command('stage_qualified_agent',['rsync','-a',
   str(ROOT/'build/board/latest/package')+'/',BOARD+':'+self.qualified_stage+'/']))
  self.step('install_qualified_agent',self.install_qualified_agent)
  self.step('stage_science_review',lambda:self.command('review_rsync',['rsync','-a','--exclude=__pycache__',
   str(HUB/'science')+'/',SPARK+':'+REMOTE_SPARK+'/science/']))
  self.command('qualification_script',['scp',HUB/'scripts/qualify_science.py',SPARK+':'+REMOTE_SPARK+'/scripts/qualify_science.py'])
  exclusions=['--exclude='+s for s in ('.git','target','node_modules','build','__pycache__')]
  if not getattr(self,'reuse_hub_install',False):
   self.step('stage_hub',lambda:self.command('science_hub_rsync',['rsync','-a','--delete',*exclusions,'--exclude=.venv-science',str(HUB)+'/',HUB_HOST+':'+REMOTE_HUB+'/']))
   self.step('install_hub',lambda:self.remote('science_hub_install',HUB_HOST,shlex.join(['env','CENTER_HUB_QUIESCE_API=1','CENTER_HUB_MAINTENANCE_OBSERVATION='+str(self.obs),'bash',REMOTE_HUB+'/deploy/install-hub.sh',REMOTE_HUB,'/var/lib/center-hub/backups'])))
   self.client=HubClient(self.cfg,self.event)
  self.step('stage_xengine',lambda:self.command('xengine_rsync',['rsync','-a',*exclusions,str(XENGINE)+'/',SPARK+':'+REMOTE_XENGINE+'/']))
  build='set -eu\ncd '+shlex.quote(REMOTE_XENGINE)+'\n'
  build+='if test ! -e target; then ln -s /home/astrolab/X-engine/target target; fi\n'
  build+='test "$(readlink -f target)" = "$(readlink -f /home/astrolab/X-engine/target)"\nXENGINE_CONTROL_MODE=managed bash scripts/build_current.sh'
  # command() publishes healthy only once this complete continuation is armed.
  self.step('build_xengine',lambda:self.remote('science_xengine_build',SPARK,build))
  install='set -eu\ncd '+shlex.quote(REMOTE_XENGINE)+'\n'
  install+='expected=$(sha256sum build/current/bin/xengine | cut -d " " -f 1)\n'
  install+='bash scripts/install_engine.sh build/current/bin/xengine "$expected" build/current/evidence/gpu.json '+shlex.quote('/var/lib/xengine/qualification/installations/'+self.out.name)
  self.step('install_xengine',lambda:self.remote('science_xengine_install',SPARK,install))
  self.step('maintenance_end',lambda:self.action('maintenance_end',expected_core_version='0x00010039'))
  self.step('verify_current',self.verify_current)
  self.step('verify_control_size',self.verify_control_size)
  self.step('startup_signal_gate',self.startup_signal_gate)
  self.science_and_seal()
 def startup_signal_gate(self):
  probe=self.out/'startup-probe'
  self.command('startup_probe',[sys.executable,ROOT/'scripts/t510_science_start_probe.py',
   '--config',self.out/'requested-config.json','--directory',probe])
  result=json.loads((probe/'result.json').read_text())
  if result['state']!='CAPTURED_AND_STOPPED' or result['receiver']['state']=='faulted':
   raise RuntimeError('startup F/X probe failed; full qualification not started')
  counters=result['final_channelizer']
  if any(result['correction_saturation']) or any(result['source_saturation']):
   raise RuntimeError('source/correction saturation in startup probe')
  errors={k:counters[k] for k in ('overflow_count','xfft_fft_overflow_count','fir_saturation_count',
   'xfft_tlast_missing_count','xfft_tlast_unexpected_count','frame_sample0_overflow_count',
   'data_halt_count','capture_backpressure_count') if counters.get(k,0)}
  if errors:raise RuntimeError('startup hardware errors: '+json.dumps(errors))
  vendor=probe/'vendor-cmodel';vendor.mkdir()
  archive=Path(os.environ.get('XILINX_VIVADO','/run/media/astrolab/data/xilinx-ep/Vivado/2022.2'))/'data/ip/xilinx/xfft_v9_1/cmodel/xfft_v9_1_bitacc_cmodel_lin64.zip'
  with zipfile.ZipFile(archive) as model:
   for name in ('libgmp.so.11','libIp_xfft_v9_1_bitacc_cmodel.so'):(vendor/name).write_bytes(model.read(name))
  for index in range(2):
   report=probe/f'fft-headroom-{index}.json'
   self.command(f'fft_headroom_{index}',[ROOT/'build/test-venv/bin/python',ROOT/'scripts/t510_capture_fft_headroom.py',
    '--capture',probe/f'capture-{index}.json','--vendor',vendor,'--output',report])
   rows=json.loads(report.read_text())['channels']
   if [r['adc'] for r in rows]!=list(range(8)) or any(r['all_phase_headroom_db'] is None or r['all_phase_headroom_db']<=0 or any(s['fft_overflow'] for s in r['replay']) for r in rows):
    raise RuntimeError('eight-input official FFT headroom replay failed; keep captures, do not change thresholds')
  write(probe/'gate.json',dict(status='PASS',scope='startup_and_integer_headroom_only',
   signal_condition=self.cfg['signal_condition'],scientific_qualification=False))
 def verify_control_size(self):
  remote=getattr(self,'failed_science_evidence',None)
  if remote:
   raw=subprocess.check_output(ssh(SPARK,shlex.join(['python3','-c',"import json,sys;from pathlib import Path;print(json.loads((Path(sys.argv[1])/'queue.json').read_text())['active_observation'])",remote])),text=True)
   observation=raw.strip();start=time.monotonic();snapshot=self.client.call('/api/v1/science/observations/'+observation)
   size=len(json.dumps(snapshot,separators=(',',':')).encode())
   if size>8*1024**2 or snapshot.get('history_view')!='operation_references':raise RuntimeError('runtime observation still copies excessive operation history')
   completed=next(e for e in reversed(snapshot['events']) if e['status']=='DONE' and e['action']=='read')
   proof=self.client.call(completed['result_ref'])
   if proof['operation_id']!=completed['operation_id'] or proof.get('result') is None:raise RuntimeError('original operation result not independently accessible')
   write(self.out/'control-size-proof.json',dict(status='PASS',observation_id=observation,runtime_bytes=size,read_seconds=time.monotonic()-start,operation_count=len(snapshot['events']),original_result_operation_id=proof['operation_id'],original_result_sha256=hashlib.sha256(json.dumps(proof,sort_keys=True).encode()).hexdigest()))
   code="""import hashlib,json,urllib.request,urllib.parse
from pathlib import Path
with urllib.request.urlopen('http://127.0.0.1:50053/api/status',timeout=8) as f:raw=f.read()
s=json.loads(raw);m=s['managed'];assert len(raw)<512*1024
assert all(o['state']=='pending' and 'result' not in o for o in m['operations'].values())
ledger=json.loads(Path('/var/lib/xengine/managed-state.json').read_text());assert m['operation_count']==len(ledger['operations'])
op=next(k for k,v in ledger['operations'].items() if v['state']=='complete')
with urllib.request.urlopen('http://127.0.0.1:50053/api/managed/operations/'+urllib.parse.quote(op,safe=''),timeout=8) as f:value=json.load(f)
assert value['operation']==ledger['operations'][op]
print(json.dumps({'status':'PASS','status_bytes':len(raw),'operation_count':m['operation_count'],'retained_operation_id':op,'retained_operation_sha256':hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()}))
"""
   self.remote('xengine_status_bound',SPARK,shlex.join(['python3','-c',code]))
 def run(self):
  if (self.out/'queue.json').exists():raise RuntimeError('queue exists; inspect, do not resubmit')
  self.out.mkdir(parents=True,exist_ok=True);self.frozen=self.freeze();write(self.out/'sources.json',self.frozen)
  write(self.out/'requested-config.json',self.cfg)
  self.save(configuration_sha256=hashlib.sha256((self.out/'requested-config.json').read_bytes()).hexdigest())
  try:
   exclusions=['--exclude='+item for item in ['.git','target','node_modules','.venv-science','build','__pycache__']]
   if self.hub_from:
    self.step('hub_recovery_check',self.check_hub_recovery)
    self.install_hub(exclusions)
   self.step('preflight',self.preflight)
   if not (self.science_from or self.tcxo_from):
    self.step('board_storage',self.board_storage)
   if not self.hub_from:
    self.step('reserve_resources',self.reserve)
   if self.science_from:
    self.science_recovery();return
   if self.matrix_from:
    # APT's daily timer can regenerate caches; verify disk reserve again.
    self.step('board_storage',self.board_storage)
   elif self.tcxo_from:
    self.step('board_storage',self.board_storage)
    self.step('stage_qualified_agent',lambda:self.command('stage_qualified_agent',['rsync','-a',
     str(ROOT/'build/board/latest/package')+'/',BOARD+':'+self.qualified_stage+'/']))
    self.step('install_qualified_agent',self.install_qualified_agent)
   else:
    self.step('build_receiver',lambda:self.command('receiver_build',['bash',ROOT/'scripts/t510_publish_receiver.sh','--build-only']))
    if not self.hub_from:
     self.install_hub(exclusions)
     self.client=HubClient(self.cfg,self.event)
    self.step('stage_processor',lambda:self.command('processor_rsync',['rsync','-a','--delete',*exclusions,str(HUB)+'/',SPARK+':'+REMOTE_SPARK+'/']))
    self.step('update_processor',lambda:self.remote('processor_update',SPARK,
     'set -eu\nexport PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"\ncd '+shlex.quote(REMOTE_SPARK)+'\n'
     'cargo build --locked --release -p processor-agent\n'
     'sudo -n systemctl stop processor-agent.service\nsudo -n install -m 0755 target/release/processor-agent /usr/local/bin/processor-agent\nsudo -n systemctl start processor-agent.service\nsudo -n systemctl is-active --quiet processor-agent.service'))
    self.step('agent_ready',self.agent_ready)
    if self.resume_from:self.step('maintenance_reconcile',lambda:self.action('maintenance_reconcile',failed_operation_id=self.failed_operation))
    self.step('maintenance_begin',lambda:self.action('maintenance_begin'))
   self.step('install_receiver',lambda:self.command('receiver_install',['bash',ROOT/'scripts/t510_publish_receiver.sh','--install']))
   reuse_args=[]
   if self.tcxo_from:
    reuse_args=['--reuse-discovery',self.tcxo_from/'onboard_tcxo/mts_discovery.json',
     '--reuse-fixed',self.tcxo_from/'onboard_tcxo/mts_fixed.json']
   self.step('onboard_tcxo',lambda:self.command('onboard_tcxo',[sys.executable,ROOT/'scripts/t510_release_qualification.py',
    '--reference','onboard_tcxo','--evidence',self.out/'onboard_tcxo','--queue-id',self.out.name+'-tcxo',*reuse_args]))
   self.step('capture_handoff',lambda:self.remote('capture_handoff',SPARK,
    'sudo -n systemctl stop t510-time-rx.service\nsudo -n systemctl disable t510-time-rx.service\n'
    'test "$(systemctl is-active t510-time-rx.service || true)" = inactive'))
   self.step('maintenance_end',lambda:self.action('maintenance_end',expected_core_version='0x00010039'))
   self.step('verify_current',self.verify_current)
   self.step('startup_signal_gate',self.startup_signal_gate)
   self.science_and_seal()
  except BaseException as exc:
   # Inner qualification already stops/mutes F on failure. Retain Hub ownership
   # and stop the temporary receiver; never start X as an automatic fallback.
   if (self.tcxo_from and 'reserve_resources' in self.state['completed']) or 'maintenance_begin' in self.state['completed']:
    try:
     subprocess.run(ssh(SPARK,'sudo -n systemctl stop t510-time-rx.service'),stdin=subprocess.DEVNULL,
      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30,check=True)
    except Exception as cleanup:
     self.state['receiver_cleanup_error']=str(cleanup)
   self.save(state='FAIL',healthy=False,error=str(exc),traceback=traceback.format_exc(),finished_at=time.time())
   raise

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--output',type=Path,required=True);p.add_argument('--config',type=Path)
 resume=p.add_mutually_exclusive_group()
 resume.add_argument('--resume-hub-install-from',type=Path,help='recover a terminal Hub install failure before board handoff; retain its draft lease')
 resume.add_argument('--resume-maintenance-from',type=Path,help='reconcile a terminal pre-qualification schema rejection; retain its Hub lease and evidence')
 resume.add_argument('--resume-tcxo-from',type=Path,help='recover a terminal catalog-install failure with matching MTS proof; retain the maintenance lease')
 resume.add_argument('--resume-matrix-from',type=Path,help='recover a stopped mode-matrix failure after current Agent installation; verify and reuse matching MTS proof')
 resume.add_argument('--resume-science-from',type=Path,help='update scientific evidence/review after a terminal science failure; keep qualified firmware and restart all 186 science stages')
 mode=p.add_mutually_exclusive_group(required=True)
 for name in ['plan','submit','run','status']:mode.add_argument('--'+name,action='store_true')
 a=p.parse_args();out=a.output.resolve()
 plan=queue_plan(a.resume_maintenance_from,bool(a.resume_tcxo_from),bool(a.resume_matrix_from),bool(a.resume_science_from),bool(a.resume_hub_install_from))
 if a.plan:print(json.dumps(dict(plan=plan,reference='onboard_tcxo',external_reference='pending',hardware_access=False,science_stages=186),indent=2));return
 if a.status:print((out/'queue.json').read_text());return
 if not a.config:p.error('--config is required')
 if a.run:Queue(out,a.config.resolve(),*[path.resolve() if path else None for path in (a.resume_maintenance_from,a.resume_tcxo_from,a.resume_matrix_from,a.resume_science_from,a.resume_hub_install_from)]).run();return
 if out.exists():raise RuntimeError('output exists; inspect the original task')
 out.parent.mkdir(parents=True,exist_ok=True)
 with out.with_suffix('.launcher.log').open('xb') as log:
  resume_args=['--resume-maintenance-from',str(a.resume_maintenance_from.resolve())] if a.resume_maintenance_from else []
  if a.resume_tcxo_from:resume_args=['--resume-tcxo-from',str(a.resume_tcxo_from.resolve())]
  if a.resume_matrix_from:resume_args=['--resume-matrix-from',str(a.resume_matrix_from.resolve())]
  if a.resume_science_from:resume_args=['--resume-science-from',str(a.resume_science_from.resolve())]
  if a.resume_hub_install_from:resume_args=['--resume-hub-install-from',str(a.resume_hub_install_from.resolve())]
  child=subprocess.Popen([sys.executable,__file__,'--run','--output',str(out),'--config',str(a.config.resolve()),*resume_args],
   stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 print(json.dumps(dict(submitted=True,pid=child.pid,state_file=str(out/'queue.json'),plan=plan)))
if __name__=='__main__':main()
