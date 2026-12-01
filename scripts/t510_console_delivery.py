#!/usr/bin/env python3
"""Fail-stop deployment and short independent-session acceptance through Hub.

No Vivado, firmware download, legacy receiver, automatic fallback or Git writes.
The live checks prove lifecycle/transport/record integrity, not full scientific
phase accuracy or manual acceptance. Every mutation has one durable operation ID.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
import urllib.request

ROOT=Path(__file__).resolve().parents[1];HUB=ROOT.parent/'Center-HUB';X=ROOT.parent/'X-engine'
sys.path.insert(0,str(ROOT))
from python.t510_task_status import register,atomic_json,process_identity
from scripts.t510_science_hardware_queue import HubClient
from scripts.t510_current_hardware_handoff import validate_python_package

SPARK='astrolab@192.168.100.162';HUB_HOST='root@192.168.99.119';BOARD='xilinx@192.168.100.117'
API='/api/v2/interferometer'
PLAN=[('preflight','确认上轮PASS、三端空闲及候选源码'),('db_start','启动隔离数据库'),
 ('hub_tests','Hub事务、配置及身份单元检查'),('hub_db','隔离数据库与模拟F/X完整生命周期'),
 ('model_tests','独立源与接收天文模型检查'),('board_tests','Board控制与源关闭回执检查'),
 ('web_tests','两块式页面与科学显示检查'),('web_build','页面类型检查与构建'),('browser','浏览器桌面／手机、陈旧数据检查'),
 ('stage','暂存三端候选与软件包'),('x_build','SPARK构建受管X及整数GPU门禁'),
 ('x_contract','SPARK验证Hub实际导出的SPEC v6合同'),('processor_build','构建current Processor Agent'),
 ('maintenance','Hub取得维护控制权'),('board_install','只更新Board软件，不下载固件'),('hub_install','备份数据库并发布current Hub'),
 ('x_install','发布唯一current受管X'),('processor_install','发布current Processor Agent'),('maintenance_end','回读并结束维护'),
 ('live160','160：外部接收、独立单音、录制／复读、接收重启与源续传'),
 ('live320','320：外部接收、独立单音、录制／复读、接收重启与源续传'),
 ('seal','停流／关源、保存人工草稿与证据索引'),('db_stop','停止隔离测试数据库')]

HUB_X_CONTRACT_TEST = 'accepts_contracts_exported_by_hub_runtime_without_losing_integer_identity'
# Each SSH invocation gets a fresh non-interactive shell. build_current.sh's
# PATH applies only to that subprocess, not to the following contract check.
SPARK_RUST_ENV = 'export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH" CARGO_BUILD_JOBS=4'
HUB_RECOVERY_STEPS = (
    'preflight', 'db_start', 'hub_tests', 'hub_db', 'stage', 'maintenance',
    'hub_install', 'maintenance_end', 'live160', 'live320', 'seal', 'db_stop',
)
X_RECOVERY_STEPS = (
    'preflight', 'stage', 'x_build', 'x_contract', 'maintenance',
    'x_install', 'maintenance_end', 'live160', 'live320', 'seal', 'db_stop',
)

def recovery_target(previous):
    """Select the component from a recognized failure with a full recovery procedure."""
    result = json.loads((previous/'result.json').read_text())
    error = result.get('error') or ''
    if result['status'] != 'FAIL' or result['failed_step'] != 'live160':
        raise RuntimeError('recovery requires a terminal first-rate failure')
    if error == 'Hub RECONCILE_REQUIRED: None':
        return 'hub_starvation'
    if error == 'sky_time_mapping_id':
        return 'hub_busy'
    if 'timing_auto UNKNOWN:' in error and 'diagnostics/timing/capture' in error and 'NOT_FOUND' in error:
        return 'hub_timing'
    if 'INVALID_JSON' in error and 'receiver_stream_accepting' in error:
        return 'hub'
    if re.fullmatch(r'X fault: RX\d+: legacy packet is replay-only', error):
        return 'x'
    raise RuntimeError('no recovery procedure for the recorded failure')

def recovery_session(previous, frozen, target):
    """Verify the completed deployment prefix and the original hardware operation IDs."""
    result = json.loads((previous/'result.json').read_text())
    task = json.loads((previous/'task.json').read_text())
    process = task['process']
    if process_identity(process['pid']) == process:
        raise RuntimeError('original delivery is still running')
    keys = [key for key, _ in PLAN] if target in ('hub', 'hub_timing') else list(HUB_RECOVERY_STEPS)
    prefix = keys[:keys.index('live160')]
    expected_steps = [{'name': key, 'returncode': 0} for key in prefix]
    if result['status'] != 'FAIL' or result['failed_step'] != 'live160' or result['steps'] != expected_steps:
        raise RuntimeError('live recovery requires proven completed publication and a terminal first-rate failure')

    old_sources = json.loads((previous/'sources.json').read_text())
    repair_paths = [
        HUB/'crates/center-hub/src/interferometer_runtime.rs',
        HUB/'crates/center-hub/src/interferometer_runtime_tests.rs',
    ] if target in ('hub', 'hub_timing', 'hub_busy', 'hub_starvation') else [X/'crates/xengine-live/src/lib.rs']
    allowed_changes = {str(Path(__file__).resolve()), *(str(p) for p in repair_paths)}
    if any(old_sources.get(p) != frozen.get(p) for p in old_sources.keys() | frozen.keys() if p not in allowed_changes):
        raise RuntimeError('candidate drift outside the reviewed component repair')

    with (previous/'events.jsonl').open() as events:
        intents = [event['intent'] for event in map(json.loads, events) if 'intent' in event]
    if target in ('hub_busy','hub_starvation'):
        expected=['prepare_instrument','start','stop','prepare_instrument','source_configure','timing_auto','start','start','record_start','stop']
        if target=='hub_starvation':expected+=['start','stop']
        if [op['action'] for op in intents] != expected:
            raise RuntimeError('unexpected continuity failure operation history')
        return intents
    if target == 'hub_timing':
        expected = ['prepare_instrument','start','stop','prepare_instrument','source_configure','timing_auto','stop']
        if [op['action'] for op in intents] != expected:
            raise RuntimeError('unrecognized timing failure history')
        if len({op['session_id'] for op in intents[:3]}) != 1 or len({op['session_id'] for op in intents[4:]}) != 1:
            raise RuntimeError('timing failure session identities changed')
        return intents
    actions = ['prepare_instrument', 'stop'] if target in ('hub', 'hub_timing', 'hub_busy', 'hub_starvation') else ['prepare_instrument', 'start', 'stop']
    if [op['action'] for op in intents] != actions:
        raise RuntimeError('unrecognized hardware operation history in failed delivery')
    if len({op['session_id'] for op in intents}) != 1:
        raise RuntimeError('all operation IDs must refer to the same stopped session')
    return intents

def needs_failure_stop(session):
    # prepare_instrument reserves resources but deliberately leaves a draft.
    return (session['state'] not in ('DRAFT','STOPPED','FAULT_STOPPED')
            or (session['state']=='DRAFT' and bool(session.get('runtime',{}).get('instrument'))))

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def fetch(url):
 with urllib.request.urlopen(url,timeout=30) as response:
  v=json.load(response);return v.get('result',v)
def compact(v):return {k:v.get(k) for k in ('state','control_mode','running','error','valid_data','age_ms','observation_id','model','counters','recording')}
def ssh(host,cmd):return ['ssh','-o','BatchMode=yes','-o','ConnectTimeout=8',host,cmd]
def frozen_sources():
 files=[Path(__file__).resolve(),ROOT/'python/t510_independent_control.py',ROOT/'deploy/t510/install-agent-software.sh',ROOT/'config/t510/current_release.json']
 for base in (HUB/'crates',HUB/'science',HUB/'migrations',HUB/'deploy',HUB/'web/src',HUB/'scripts',X/'crates',X/'apps',X/'configs',X/'scripts',X/'cuda'):
  files.extend(p for p in base.rglob('*') if p.is_file() and not any(x in p.parts for x in ('node_modules','target','__pycache__','build')) and p.suffix not in ('.pyc','.png'))
 files.extend(HUB/p for p in ('Cargo.toml','Cargo.lock','compose.yaml','web/package.json','web/package-lock.json','web/Dockerfile'))
 files.extend(X/p for p in ('Cargo.toml','Cargo.lock'))
 return {str(p):sha(p) for p in files}

class Delivery:
 def __init__(self,out,previous,resume_live=None):
  self.resume_live=resume_live.resolve() if resume_live else None
  self.repair=recovery_target(self.resume_live) if self.resume_live else None
  self.out=out.resolve();self.out.mkdir(parents=True,exist_ok=False);self.previous=previous.resolve()
  recovery_steps = HUB_RECOVERY_STEPS if self.repair in ('hub', 'hub_timing', 'hub_busy', 'hub_starvation') else X_RECOVERY_STEPS
  self.plan=[(k,v) for k,v in PLAN if not self.resume_live or k in recovery_steps]
  if self.resume_live:
   component='Hub' if self.repair=='hub' else 'X-engine'
   labels={'preflight':'复核失败回执、资源释放与已发布组件','stage':f'暂存已修复的{component}候选'}
   self.plan=[(k,labels.get(k,v)) for k,v in self.plan]
  self.id=self.out.name;self.hub_cache='/var/cache/center-hub-candidate/'+self.id;self.x_cache='/home/astrolab/.cache/xengine-current-candidate/'+self.id
  self.processor_cache='/home/astrolab/.cache/center-hub-current-candidate/'+self.id;self.board_cache='/home/xilinx/.cache/t510/'+self.id
  self.current='preflight';self.done=[];self.client=None;self.owned=[];self.state={'status':'RUNNING','pid':os.getpid(),'healthy':False,'scope':'software deployment and short real lifecycle checks; scientific/manual acceptance pending'}
  self.frozen=frozen_sources();atomic_json(self.out/'sources.json',self.frozen)
  register(ROOT,self.out,'独立虚拟源＋F／X控制台 · 发布与短时联测','控制台交付',
   [{'id':k,'label':v,'role':'test' if k in ('hub_tests','hub_db','model_tests','board_tests','web_tests','browser','x_contract','live160','live320') else 'deploy'} for k,v in self.plan],
   (f'续接已发布的三端，发布{component}修复后执行160／320联测。' if self.resume_live else
    '先离线／候选构建，再数据库备份与current发布，最后两采样率真实独立源／接收、500 ms记录及复读。')
   +'完整失败即停。科学资格和人工复现仍待验。',pid=os.getpid(),review_file='review.json')
 def save(self,**kw):
  self.state.update(kw,phase=self.current,completed=self.done,updated_unix_s=time.time());atomic_json(self.out/'queue.json',self.state)
  atomic_json(self.out/'progress.json',{'state':self.state['status'],'step':self.current,'completed_steps':[{'name':n,'returncode':0} for n in self.done]})
 def event(self,v):
  with (self.out/'events.jsonl').open('a') as f:f.write(json.dumps({'utc_ns':str(time.time_ns()),**v})+'\n')
 def unchanged(self):
  if frozen_sources()!=self.frozen:raise RuntimeError('candidate sources changed after queue submission')
 def command(self,name,args,cwd=ROOT,env=None,input=None,timeout=3600):
  self.unchanged()
  with (self.out/(self.current+'.log')).open('a') as log:
   log.write('\n'+name+'\n');log.flush()
   child=subprocess.Popen(args,cwd=cwd,env={**os.environ,**(env or {})},stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,text=True)
   self.save(healthy=True,child_pid=child.pid,detail=name)
   try:child.communicate(input,timeout=timeout)
   except subprocess.TimeoutExpired:raise RuntimeError(name+' timed out; child retained for reconciliation')
   if child.returncode:raise RuntimeError(name+' failed; inspect '+self.current+'.log')
 def remote(self,name,host,cmd,**kw):return self.command(name,ssh(host,cmd),**kw)
 def call(self,path,body=None):return self.client.call(path,body)
 def legacy(self,action,**body):return self.call('/api/v1/science/observations/'+self.maintenance_id+'/actions/'+action,{'operation_id':str(uuid.uuid4()),**body})
 def action(self,session,action,**body):
  operation=str(uuid.uuid4());intent={'session_id':session,'action':action,'operation_id':operation,**body};self.event({'intent':intent})
  # One POST only. A lost response is reconciled by GET of this same journal.
  try:self.call(API+'/sessions/'+session+'/actions/'+action,{'operation_id':operation,**body})
  except Exception as exc:self.event({'post_outcome':'UNKNOWN_OR_REJECTED','operation_id':operation,'error':str(exc)})
  deadline=time.monotonic()+240
  while time.monotonic()<deadline:
   v=self.call(API+'/sessions/'+session+'/operations/'+operation)
   if v['state']=='DONE':return v.get('result')
   if v['state'] in ('FAILED','UNKNOWN'):raise RuntimeError(action+' '+v['state']+': '+json.dumps(v.get('result')))
   time.sleep(.7)
  raise RuntimeError('operation still unconfirmed; never replay: '+operation)
 def wait(self,read,predicate,seconds=50):
  end=time.monotonic()+seconds
  while time.monotonic()<end:
   value=read()
   if predicate(value):return value
   self.save(detail='等待实际数据／执行回执');time.sleep(1)
  raise RuntimeError('actual-state deadline elapsed')
 def preflight(self):
  result=json.loads((self.previous/'result.json').read_text());assert result['status']=='PASS' and len(result['steps'])==12
  meta=json.loads((ROOT/'config/t510/current_release.json').read_text());assert meta['core_version']=='0x0001003a';assert sha(ROOT/'build/vivado/latest/overlay/t510_fengine.bit')==meta['bitstream_sha256'];self.bit=meta['bitstream_sha256']
  old=json.loads((self.previous/'queue.json').read_text());self.maintenance_id=old['observation_id']
  cfg=json.loads((HUB/'science/qualification.example.json').read_text());self.client=HubClient(cfg,self.event)
  boards=self.call('/api/v1/collectors')['items'];matches=[b for b in boards if '192.168.100.117' in b['base_url']];assert len(matches)==1 and matches[0]['claimed_by'] is None;self.collector=matches[0]['id']
  agents=self.call('/api/v1/agents')['items'];matches=[a for a in agents if a.get('online') and a['approval_state']=='APPROVED' and ('spark' in (a['node_id']+' '+a.get('resources',{}).get('hostname','')).lower())];assert len(matches)==1;self.agent=matches[0]['node_id']
  observations=self.call('/api/v1/science/observations')['items'];assert not any(o['state'] in ('OBSERVING','WAITING_VALID_DATA','WARMING','PREPARED','MAINTENANCE') for o in observations)
  board=fetch('http://192.168.100.117:8010/api/v2/status');x=fetch('http://192.168.100.162:8080/api/status')
  assert board['core_version']=='0x0001003a' and not board['streaming'] and board['dac']['enable_mask']==0
  assert x['control_mode']=='managed' and not x['running'] and not x['managed']['prepared'] and not x['recording'].get('writer_active')
  atomic_json(self.out/'before.json',{'board':board,'x':compact(x),'collector':self.collector,'agent':self.agent})
  if self.resume_live:
   self.verify_live_recovery()
 def verify_live_recovery(self):
  intents = recovery_session(self.resume_live, self.frozen, self.repair)
  if self.repair in ('hub_busy','hub_starvation'):
   for intent in intents:
    base=API+'/sessions/'+intent['session_id']
    receipt=self.call(base+'/operations/'+intent['operation_id'])
    if receipt['state']!='DONE':raise RuntimeError('all continuity-check operations must be confirmed')
    session=self.call(base)
    if session['state'] not in ('STOPPED','FAULT_STOPPED'):
     raise RuntimeError('continuity failure sessions must be stopped')
   source=self.call(API+'/sessions/'+intents[4]['session_id'])
   failure=source['runtime'].get('failure','')
   matched=('HARDWARE_BUSY' in failure and 'time/pps' in failure) if self.repair=='hub_busy' else failure=='模型期限不足，停止科学有效性并保留现场'
   if source['state']!='FAULT_STOPPED' or not matched:
    raise RuntimeError('confirmed source fault proof required')
   fault=self.call(API+'/sessions/'+source['id']+'/operations/'+source['runtime']['fault_stop_operation'])
   if fault['state']!='DONE':raise RuntimeError('source fault stop must be confirmed')
   intents=[intents[-1]]
  if self.repair == 'hub_timing':
   for intent in intents:
    base=API+'/sessions/'+intent['session_id']
    receipt=self.call(base+'/operations/'+intent['operation_id'])
    if intent['action']=='timing_auto':
     steps=[(v['endpoint'],v['state']) for v in receipt['steps']]
     if receipt['state']!='UNKNOWN' or steps!=[('board:diagnostics/timing/marker','DONE'),('board:diagnostics/timing/capture','UNKNOWN')] or 'NOT_FOUND' not in str(receipt['result']):
      raise RuntimeError('confirmed timing route rejection required')
    elif receipt['state']!='DONE':raise RuntimeError('other operations must be confirmed complete')
    session=self.call(base)
    if session['state'] not in ('DRAFT','STOPPED','FAULT_STOPPED'):
     raise RuntimeError('previous timing sessions must be stopped or unstarted')
   intents=intents[4:]
  url = API+'/sessions/'+intents[0]['session_id']
  session = self.call(url)
  receipts = [self.call(url+'/operations/'+op['operation_id']) for op in intents]
  if session['state'] != 'STOPPED' or receipts[-1]['state'] != 'DONE':
   raise RuntimeError('previous observation must have a confirmed stop')
  if self.repair == 'hub':
   failure = receipts[0]
   steps = [(v['endpoint'],v['state']) for v in failure['steps']]
   error = failure['result'].get('error','')
   if (failure['state'] != 'UNKNOWN' or steps != [('board:configure','DONE'),('board:gain','UNKNOWN')]
       or 'INVALID_JSON' not in error or 'missing field `receiver_stream_accepting`' not in error):
    raise RuntimeError('previous gain schema rejection required')
  elif self.repair not in ('hub_timing','hub_busy','hub_starvation') and any(receipt['state'] != 'DONE' for receipt in receipts):
   raise RuntimeError('packet rejection recovery requires confirmed prepare, start and stop')
  board_url='http://192.168.100.117:8010/api/v2'
  queues = {kind:fetch(board_url+'/'+kind+'/models/status') for kind in ('source','receiver')}
  if any(q['active'] is not False or q['armed'] is not False or q['staged'] != 0 or q['errors'] != 0 for q in queues.values()):
   raise RuntimeError('previous model queues must be empty and inactive')
  source = fetch(board_url+'/source/configuration')
  if source['status'] & 7 or source['flags'] & 1:
   raise RuntimeError('previous virtual source must be disabled')
  atomic_json(self.out/'resume.json',{'previous':str(self.resume_live),'session_id':session['id'],
    'operations':intents,'confirmed_stop':intents[-1]['operation_id'],
    'queues':queues,'repair':self.repair,'scope':'new observation sessions'})
 def check(self,kind):
  env={'CARGO_TERM_COLOR':'never','SCIENCE_PYTHON':str(HUB/'.venv-science/bin/python'),'SCIENCE_MODEL':str(HUB/'science/model.py'),'T510_TEST_DATABASE_URL':'postgres://runtime_test@127.0.0.1:15439/runtime_test','T510_INTERFEROMETER_CONTRACTS':str(self.out/'hub-contracts.json')}
  jobs={
   'hub_tests':(HUB,['cargo','test','-p','center-hub','--','--nocapture']),
   'hub_db':(HUB,['cargo','test','-p','center-hub','database_and_device_peers_enforce_independent_lifecycle_and_unknown_writes','--','--ignored','--nocapture']),
   'model_tests':(HUB,[str(HUB/'.venv-science/bin/python'),'-m','pytest','-q','science/tests/test_independent_model.py']),
   'board_tests':(ROOT,[str(ROOT/'build/test-venv/bin/python'),'-m','pytest','-q','tests/test_t510_independent_control.py','tests/test_t510_independent_contract.py','tests/test_t510_science_worker.py','tests/test_t510_runtime_identity.py']),
   'web_tests':(HUB,['npm','--prefix','web','test','--','--reporter=dot']),
   'web_build':(HUB,['npm','--prefix','web','run','build']),
   'browser':(HUB,['node','scripts/check_interferometer_console.cjs',str(self.out/'browser')])}
  cwd,args=jobs[kind];self.command(kind,args,cwd=cwd,env=env)
  if kind=='hub_tests':
   self.command('Board API timing route contract',[str(ROOT/'build/test-venv/bin/python'),'-m','pytest','-q','tests/test_t510_hub_timing_contract.py'],cwd=ROOT)
  log=(self.out/(kind+'.log')).read_text()
  if kind in ('hub_tests','hub_db','model_tests','board_tests','web_tests') and not re.search(r'[1-9][0-9]* passed',log):raise RuntimeError('test completion marker missing')
 def x_contract(self):
  contract = self.x_cache + '/build/hub-contracts.json'
  evidence = self.resume_live if self.repair == 'x' else self.out
  self.command('copy actual Hub v6 contracts', ['scp', str(evidence/'hub-contracts.json'), SPARK+':'+contract])
  command = '\n'.join([
   'set -eu',
   SPARK_RUST_ENV,
   'cd '+shlex.quote(self.x_cache),
   'export T510_INTERFEROMETER_CONTRACTS='+shlex.quote(contract),
   'test -s "$T510_INTERFEROMETER_CONTRACTS"',
   'cargo test --locked -p xengine-live --no-default-features --lib '
   + HUB_X_CONTRACT_TEST + ' -- --ignored --nocapture',
  ])
  self.remote('actual Hub-X contract check', SPARK, command)
  log = (self.out/'x_contract.log').read_text()
  if not re.search(r'^test (?:\w+::)*' + re.escape(HUB_X_CONTRACT_TEST) + r' \.\.\. ok$', log, re.M):
   raise RuntimeError('Hub-X contract test did not execute successfully; inspect x_contract.log')
 def stage(self):
  exclusions=['--exclude='+p for p in ('.git','target','build','node_modules','.venv-science','__pycache__','.pytest_cache','dist')]
  candidates=[(SPARK,self.x_cache,X)] if self.repair=='x' else [(HUB_HOST,self.hub_cache,HUB)]
  if not self.resume_live:
   candidates.extend([(SPARK,self.x_cache,X),(SPARK,self.processor_cache,HUB)])
  for host,path,source in candidates:
   self.remote('create candidate',host,'test ! -e '+shlex.quote(path)+' && mkdir -p '+shlex.quote(path))
   self.command('stage source',['rsync','-a',*exclusions,str(source)+'/',host+':'+path+'/'])
  if self.resume_live:
   return
  package=self.out/'board-software';(package/'bin').mkdir(parents=True);(package/'python').mkdir()
  prior=ROOT/'build/board/latest/package';shutil.copy2(prior/'bin/t510-board-agent',package/'bin/t510-board-agent')
  for p in (prior/'python').glob('*.py'):shutil.copy2(ROOT/'python'/p.name,package/'python'/p.name)
  shutil.copy2(ROOT/'deploy/t510/install-agent-software.sh',package/'install-agent-software.sh');validate_python_package(package)
  atomic_json(package/'software-manifest.json',{str(p.relative_to(package)):sha(p) for base in (package/'bin',package/'python') for p in base.iterdir() if p.is_file()})
  self.remote('create board candidate',BOARD,'test ! -e '+shlex.quote(self.board_cache)+' && mkdir -p '+shlex.quote(self.board_cache))
  self.command('stage board software',['rsync','-a',str(package)+'/',BOARD+':'+self.board_cache+'/'])
 def environment(self,rate,kind):
  cfg=json.loads((HUB/'science/example.json').read_text())
  configuration={'label':f'独立源／接收联测 {rate} MS/s（虚拟）','sample_rate_hz':rate*1_000_000,'center_hz':200_000_000,'band_hz':[200_000_000-rate*500_000,200_000_000+rate*500_000-rate*1_000_000/4096],'clock_reference':'onboard_tcxo','time':{'kind':kind},'wiring_id':'eight-dac-adc-loopback-qualified-20261105',
   'input_map':[{'global_input':i,'board_id':1,'board_input':i,'antenna':'A'+str(i),'polarization':'X'} for i in range(8)]}
  if kind=='simulated':configuration['array']=cfg['array'];configuration['time']['utc']='2026-11-05T00:00:00Z'
  return self.call(API+'/environments',{'collector_id':self.collector,'agent_node_id':self.agent,'configuration':configuration})
 def session(self,env,kind,source=None):
  target={'frame':'icrs','ra_deg':180,'dec_deg':30}
  configuration={'target':target,'tone_hz':220_000_000,'amplitude_percent':25} if kind=='source' else {'input_kind':'dac_loopback' if source else 'external','compensation':'tracking' if source else 'off','recording_mode':'interactive',**({'target':target} if source else {})}
  value=self.call(API+'/sessions',{'environment_id':env['id'],'kind':kind,'source_session_id':source,'configuration':configuration});self.owned.append((kind,value['id']));return value
 def live(self,sid):return self.call(API+'/sessions/'+sid+'/live?reference=0&target=1&bins='+str(self.bin))
 def ready(self,sid):
  def check(v):
   if v['runtime'].get('state')=='faulted':
    atomic_json(self.out/(self.current+'-fault.json'),v)
    raise RuntimeError('X fault: '+str(v['runtime'].get('error')))
   confirmed = self.call(API+'/sessions/'+sid)
   if confirmed['state'] in ('FAULT_STOPPED', 'RECONCILE_REQUIRED'):
    atomic_json(self.out/(self.current+'-fault.json'),{'live':v,'session':confirmed})
    raise RuntimeError(f"Hub {confirmed['state']}: {confirmed['runtime'].get('failure')}")
   # Live output can precede the Hub maintenance tick that enables recording.
   return (v['valid_data'] is True and v['data']['ready'] is True
           and v['runtime']['observation_id']==sid and confirmed['state']=='OBSERVING'
           and confirmed['runtime']['science_valid'] is True)
  return self.wait(lambda:self.live(sid),check,50)
 def smoke(self,rate):
  self.bin=512 if rate==160 else 256
  # First prove that ordinary F/X reception needs neither DAC nor sky metadata.
  env=self.environment(rate,'relative');receiver=self.session(env,'receiver');rid=receiver['id']
  self.action(rid,'prepare_instrument');before=fetch('http://192.168.100.117:8010/api/v2/source/configuration')
  self.action(rid,'start');actual=self.ready(rid);atomic_json(self.out/f'external-{rate}.json',actual);time.sleep(3);self.action(rid,'stop')
  after=fetch('http://192.168.100.117:8010/api/v2/source/configuration');assert before['source_epoch']==after['source_epoch']
  # Independent virtual source, calibrated physical time mapping, then receiver.
  env=self.environment(rate,'simulated');source=self.session(env,'source');receiver=self.session(env,'receiver',source['id']);sid=source['id'];rid=receiver['id']
  self.action(rid,'prepare_instrument');self.action(sid,'source_configure');self.action(sid,'timing_auto');self.action(sid,'start')
  started=self.wait(lambda:self.call(API+'/sessions/'+sid),lambda v:v['state']=='SOURCE_RUNNING',35);tail=int(started['runtime']['queued_until_sample0'])
  self.action(rid,'start');actual=self.ready(rid)
  matrix=actual['data']['matrix'];snr=matrix['snr_db'];coherence=matrix['coherence']
  if len(snr)!=8 or any(v is None or v<30 for v in snr) or any(v is None or v<.99 for v in coherence):raise RuntimeError('signal conditions not met: eight SNR>=30 dB and all coherences>=0.99 required')
  atomic_json(self.out/f'loopback-{rate}.json',actual)
  started_record=self.action(rid,'record_start',mode='interactive',dump_ms=500,duration_seconds=6,selection={'reference':0,'target':1,'bins':[self.bin]})
  record_id=started_record['id']
  record=self.wait(lambda:self.live(rid),lambda v:v['runtime']['recording'].get('id')==record_id and v['runtime']['recording'].get('sealed') is True,30)['runtime']['recording'];assert record['complete'] is True,record
  atomic_json(self.out/f'recording-{rate}.json',record)
  directory=record['directory'];assert directory.startswith('/var/lib/xengine/') and '..' not in directory
  self.remote('HDF5 integer products and manifest readback',SPARK,shlex.join(['/opt/xengine/current/bin/xengine','--current-review',directory]))
  before=fetch('http://192.168.100.117:8010/api/v2/source/configuration');self.action(rid,'stop');after=fetch('http://192.168.100.117:8010/api/v2/source/configuration')
  atomic_json(self.out/f'continuity-{rate}.json',{'before':before,'after':after})
  for key in ('source_epoch','time_mapping_id','sky_time_mapping_id','adc_origin','dac_origin','baseband_frequency_hz'):assert before[key]==after[key],key
  assert int(after['raw_sample0'])>int(before['raw_sample0'])
  self.action(rid,'start');again=self.ready(rid);assert again['data']['model']['source_epoch']==before['source_epoch']
  refreshed=self.wait(lambda:self.call(API+'/sessions/'+sid),lambda v:int(v['runtime']['queued_until_sample0'])>tail,55)
  self.action(rid,'stop');self.action(sid,'stop')
  stopped_source=fetch('http://192.168.100.117:8010/api/v2/source/configuration');assert stopped_source['status']&7==0 and stopped_source['flags']&1==0,'source reset must not revive calibration tone'
  atomic_json(self.out/f'lifecycle-{rate}.json',{'status':'PASS','source_epoch':before['source_epoch'],'source_tail_initial':str(tail),'source_tail_after_refill':refreshed['runtime']['queued_until_sample0'],'receiver_restart_source_epoch':again['data']['model']['source_epoch'],'source_stopped':stopped_source,'full_science_qualification':'pending'})
  self.last_env=env
 def seal(self):
  board=fetch('http://192.168.100.117:8010/api/v2/status');x=fetch('http://192.168.100.162:8080/api/status');assert not board['streaming'] and not x['running']
  source=self.session(self.last_env,'source');receiver=self.session(self.last_env,'receiver',source['id'])
  link='http://192.168.99.119/?tab=science&environment='+self.last_env['id']+'&source='+source['id']+'&receiver='+receiver['id']
  atomic_json(self.out/'review.json',{'status':'PASS','core_version':board['core_version'],'bitstream_sha256':self.bit,'hub_console':link,'x_panel':'http://192.168.100.162:8080/','board_streaming':False,'x_running':False,'scope':'two rates: real independent lifecycle, source continuity/refill, 500 ms record and integer HDF5 readback','scientific_phase_qualification':'pending','manual_acceptance':'pending','external_reference':'pending','wideband':'pending'})
 def run(self):
  error=None
  try:
   for key,_ in self.plan:
    self.current=key;self.save();self.unchanged()
    if key=='preflight':self.preflight()
    elif key=='db_start':self.remote('start isolated PostgreSQL',HUB_HOST,'set -eu\ndocker start centerhub-independent-test-20261126\nfor i in $(seq 1 30); do if docker exec centerhub-independent-test-20261126 pg_isready -q -U runtime_test -d runtime_test; then exit 0; fi; sleep 1; done\nexit 1')
    elif key in ('hub_tests','hub_db','model_tests','board_tests','web_tests','web_build','browser'):self.check(key)
    elif key=='stage':self.stage()
    elif key=='x_build':
     self.remote('build managed current X',SPARK,'set -eu\ncd '+shlex.quote(self.x_cache)+'\nln -s /home/astrolab/X-engine/target target\nexport CARGO_BUILD_JOBS=4 XENGINE_CONTROL_MODE=managed\nbash scripts/build_current.sh')
    elif key=='x_contract':self.x_contract()
    elif key=='processor_build':self.remote('build current Processor Agent',SPARK,'set -eu\ncd '+shlex.quote(self.processor_cache)+'\nln -s /home/astrolab/Center-HUB/target target\n'+SPARK_RUST_ENV+'\ncargo build --locked --release -p processor-agent')
    elif key=='maintenance':
     v=self.legacy('maintenance_begin');assert v['state']=='MAINTENANCE';self.maintenance=True
    elif key=='board_install':
     evidence='/var/lib/t510-agent/qualification/'+self.id
     self.remote('install current Board software',BOARD,shlex.join(['sudo','-S','-p','','bash',self.board_cache+'/install-agent-software.sh',self.board_cache,evidence,self.bit]),input='xilinx\n')
    elif key=='hub_install':self.remote('backup and install current Hub',HUB_HOST,shlex.join(['bash',self.hub_cache+'/deploy/install-hub.sh',self.hub_cache,'/var/backups/center-hub/'+self.id]),timeout=7200)
    elif key=='x_install':self.remote('install current managed X',SPARK,shlex.join(['bash',self.x_cache+'/scripts/install_current.sh',self.x_cache+'/build/current']))
    elif key=='processor_install':
     self.remote('install current Processor Agent',SPARK,'set -eu\nsudo -n systemctl stop processor-agent.service\nsudo -n install -m 0755 '+shlex.quote(self.processor_cache+'/target/release/processor-agent')+' /usr/local/bin/processor-agent\nsudo -n systemctl start processor-agent.service\nsystemctl is-active processor-agent.service')
     cfg=json.loads((HUB/'science/qualification.example.json').read_text());self.client=HubClient(cfg,self.event)
     self.wait(lambda:self.call('/api/v1/agents'),lambda v:any(a['node_id']==self.agent and a.get('online') for a in v['items']),30)
    elif key=='maintenance_end':
     if self.repair in ('hub', 'hub_timing', 'hub_busy', 'hub_starvation'):
      cfg=json.loads((HUB/'science/qualification.example.json').read_text())
      self.client=HubClient(cfg,self.event)
      self.wait(lambda:self.call('/api/v1/agents'),lambda v:any(a['node_id']==self.agent and a.get('online') for a in v['items']),30)
     v=self.legacy('maintenance_end',expected_core_version='0x0001003a')
     assert v['state']=='STOPPED'
    elif key=='live160':self.smoke(160)
    elif key=='live320':self.smoke(320)
    elif key=='seal':self.seal()
    elif key=='db_stop':self.remote('stop isolated PostgreSQL',HUB_HOST,'docker stop centerhub-independent-test-20261126')
    self.done.append(key);self.save()
   self.state['status']='PASS'
  except Exception as exc:
   error=str(exc);self.state['status']='FAIL';self.state['error']=error
   # Stop only sessions created by this queue, once each. Unknown stops remain
   # evidence; no reset/retry/old receiver is started as a fallback.
   for kind,sid in reversed(self.owned):
    try:
     current=self.call(API+'/sessions/'+sid)
     if needs_failure_stop(current):self.action(sid,'stop')
    except Exception as stop_error:self.event({'failure_stop_error':str(stop_error),'session_id':sid})
  finally:
   self.save();atomic_json(self.out/'result.json',{'status':self.state['status'],'steps':[{'name':n,'returncode':0} for n in self.done],'failed_step':self.current if error else None,'error':error,'scope':self.state['scope']})
  if error:raise RuntimeError(error)

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--output',type=Path,required=True)
 p.add_argument('--previous',type=Path,required=True)
 p.add_argument('--resume-live',type=Path,help='terminal delivery with a supported first-rate failure and confirmed stop')
 a=p.parse_args()
 Delivery(a.output,a.previous,a.resume_live).run()
if __name__=='__main__':main()
