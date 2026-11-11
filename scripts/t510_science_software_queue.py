#!/usr/bin/env python3
"""One immutable fail-stop software deployment + core38 Hub/F/X bridge queue.

Builds and tests candidates before service handoff. No Vivado command, core39
firmware publication, network changes, rollback or repeat of unknown writes. --submit
arms the entire queue and returns after healthy startup. Secrets stay in memory.
"""
from __future__ import annotations
import argparse,datetime,hashlib,json,os,shlex,shutil,subprocess,sys,time,urllib.request,urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];HUB=ROOT.parent/'Center-HUB';X=ROOT.parent/'X-engine'
sys.path.insert(0,str(ROOT))
from scripts.t510_science_gate import fingerprint
PLAN=['frozen-offline-gates','build-board-agent','stage-candidates','build-hub-images',
      'build-spark-binaries-and-science-environment','quiesce-old-receiver',
      'GPU-package-gate','update-agent-preserving-core38','backup-and-migrate-hub',
      'install-managed-X-and-processor-agent','reconcile-inactive-legacy-intent','core38-Hub-fixed-bridge','seal']
HOSTS={'hub':'root@192.168.99.119','spark':'astrolab@192.168.100.162','board':'xilinx@192.168.100.117'}
CACHE='/home/astrolab/.cache/science-candidate'

def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2)+'\n');tmp.replace(path)
def ssh(host,command):return ['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10',HOSTS[host],command]
def http(path,body=None,timeout=90):
 req=urllib.request.Request('http://192.168.100.117:8010'+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=timeout) as response:return json.load(response)

def run(out):
 out=out.resolve();out.mkdir(parents=True,exist_ok=False)
 frozen=fingerprint();write(out/'sources.json',frozen)
 state=dict(state='RUNNING',phase='initializing',healthy=False,plan=PLAN,steps=[],pid=os.getpid(),
            firmware='published-core38-unchanged',qualification_scope='fixed-control-bridge-only',human_signoff='pending')
 live={'quiesced':False,'hub':False,'agent':False,'spark':False}
 def save():write(out/'state.json',state)
 def step(name,cmd,cwd=ROOT,env=None,input=None):
  if fingerprint()!=frozen:raise RuntimeError('source changed during immutable software queue')
  state['phase']=name;entry=dict(name=name,state='RUNNING',started_unix_s=time.time());state['steps'].append(entry);save()
  with (out/(name+'.log')).open('w') as log:
   child=subprocess.Popen([str(x) for x in cmd],cwd=cwd,env=env,stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
   entry['pid']=child.pid
   # The complete continuation is persisted before reporting the first worker healthy.
   state['healthy']=child.poll() is None;save()
   child.communicate(input.encode() if input is not None else None)
  entry.update(state='PASS' if child.returncode==0 else 'FAIL',returncode=child.returncode,finished_unix_s=time.time());save()
  if child.returncode:raise RuntimeError(f'{name} failed; see {out/(name+".log")}')
  print(name+' PASS',flush=True)
 try:
  save()
  step('offline',[ROOT/'build/test-venv/bin/python',ROOT/'scripts/t510_science_gate.py','--output',out/'offline'])
  env=os.environ.copy()
  if not shutil.which('zig'):
   import ziglang
   env['CARGO_ZIGBUILD_ZIG_PATH']=str(Path(ziglang.__file__).with_name('zig'))
  step('agent-build',['cargo','zigbuild','--manifest-path',ROOT/'rust/t510_board_agent/Cargo.toml','--target','aarch64-unknown-linux-musl','--release'],env=env)
  # Staging areas contain source/packages only, never a second running version.
  for host,directory in [('hub','/var/cache/center-hub-candidate'),('spark',CACHE),('board','/home/xilinx/.cache/t510-agent-candidate')]:
   step('mkdir-'+host,ssh(host,'mkdir -p '+shlex.quote(directory)))
  excludes=['--exclude='+n for n in ('.git','target','node_modules','.venv-science','build','__pycache__','.pytest_cache')]
  step('stage-hub',['rsync','-a',*excludes,str(HUB)+'/',HOSTS['hub']+':/var/cache/center-hub-candidate/'])
  step('stage-spark-hub',['rsync','-a',*excludes,str(HUB)+'/',HOSTS['spark']+':'+CACHE+'/hub/'])
  step('stage-spark-x',['rsync','-a',*excludes,str(X)+'/',HOSTS['spark']+':'+CACHE+'/x/'])
  step('stage-board-python',['rsync','-a','--exclude=__pycache__',str(ROOT/'python')+'/',HOSTS['board']+':/home/xilinx/.cache/t510-agent-candidate/python/'])
  agent=ROOT/'rust/t510_board_agent/target/aarch64-unknown-linux-musl/release/t510-board-agent'
  step('stage-board-binary',['rsync','-a',agent,HOSTS['board']+':/home/xilinx/.cache/t510-agent-candidate/t510-board-agent'])
  # Images finish building while the old control plane still runs.
  step('hub-images',ssh('hub','bash /var/cache/center-hub-candidate/deploy/build-hub.sh /var/cache/center-hub-candidate'))
  commands=f'''set -eu
export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH"
export CUDA_HOME=/usr/local/cuda XENGINE_CUDA_ARCHITECTURES=121 CARGO_BUILD_JOBS=4
mkdir -p /home/astrolab/X-engine/target /home/astrolab/Center-HUB/target
cd {CACHE}/x
test -e target || ln -s /home/astrolab/X-engine/target target
cargo build --locked --release -p xengine -p xengine-monitor
cd {CACHE}/hub
test -e target || ln -s /home/astrolab/Center-HUB/target target
cargo build --locked --release -p processor-agent
python3 -m venv .venv-science
.venv-science/bin/pip install -r science/requirements.txt
.venv-science/bin/python -m unittest discover -s science/tests -q
'''
  step('spark-builds',ssh('spark',commands))
  # Preserve the old live status, and never interrupt an active recording.
  check="""python3 - <<'CHECK'
import json,subprocess,urllib.request,urllib.error
try:
 v=json.load(urllib.request.urlopen('http://127.0.0.1:50053/api/record/status',timeout=10))
 assert v.get('state') not in ('armed','recording','draining'),'active recording prevents handoff'
except (urllib.error.URLError,TimeoutError):
 state=dict(line.split('=',1) for line in subprocess.check_output(['systemctl','show','xengine.service','--property=ActiveState,MainPID'],text=True).splitlines())
 assert state.get('ActiveState') in ('inactive','failed') and state.get('MainPID')=='0','unavailable running receiver must be reconciled'
 v={'state':'stopped','service':state,'record_status_unavailable':True}
print(json.dumps(v))
CHECK"""
  step('old-state',ssh('spark',check))
  step('quiesce',ssh('spark','sudo -n systemctl stop xengine.service && sudo -n systemctl stop t510-time-rx.service'))
  live['quiesced']=True
  for attempt in range(8):
   try:
    stopped=http('/api/v2/stop',{});write(out/'F-stop.json',stopped);break
   except urllib.error.HTTPError as error:
    payload=json.load(error)
    if payload.get('code')!='HARDWARE_BUSY':raise
    time.sleep(min(2**attempt,8))
  else:raise RuntimeError('explicitly unexecuted HARDWARE_BUSY did not clear; no unknown write retry')
  step('x-package',ssh('spark',f'cd {CACHE}/x && export PATH="$HOME/.cargo/bin:/usr/local/cuda/bin:$PATH" && XENGINE_CONTROL_MODE=managed CARGO_BUILD_JOBS=4 scripts/build_current.sh'))
  # Update only software. Existing overlay/catalogue and published core38 SHA stay intact.
  install='''set -eu
base=/opt/t510-agent/current
stage=/home/xilinx/.cache/t510-agent-candidate
mkdir -p /var/lib/t510-agent/evidence
stamp=$(date -u +%Y%m%dT%H%M%SZ)
tar -C "$base" -czf "/var/lib/t510-agent/evidence/agent-before-$stamp.tar.gz" bin python
systemctl stop t510-agent.service
install -m 0755 "$stage/t510-board-agent" "$base/bin/t510-board-agent"
cp -a "$stage/python/." "$base/python/"
systemctl start t510-agent.service
systemctl is-active --quiet t510-agent.service
'''
  installer=out/'agent-install.sh';installer.write_text(install)
  step('stage-board-install',['scp',installer,HOSTS['board']+':/home/xilinx/.cache/t510-agent-candidate/install.sh'])
  live['agent']=True
  step('agent-install',ssh('board',"sudo -S -p '' bash /home/xilinx/.cache/t510-agent-candidate/install.sh"),input=os.environ.get('PYNQ_SUDO_PASSWORD','xilinx')+'\n')
  until=time.monotonic()+30
  while True:
   try:ready=http('/health/ready',timeout=2);break
   except (OSError,urllib.error.URLError):
    if time.monotonic()>until:raise
    time.sleep(.5)
  write(out/'agent-ready.json',ready)
  live['hub']=True
  step('hub-install',ssh('hub','bash /var/cache/center-hub-candidate/deploy/install-hub.sh /var/cache/center-hub-candidate /var/lib/center-hub/backups'))
  live['spark']=True
  step('spark-install',ssh('spark',f'''set -eu
sudo -n systemctl stop processor-agent.service
sudo -n install -m 0755 {CACHE}/hub/target/release/processor-agent /usr/local/bin/processor-agent
sudo -n install -m 0644 {CACHE}/hub/deploy/systemd/processor-agent.service /etc/systemd/system/processor-agent.service
sudo -n systemctl daemon-reload
sudo -n systemctl start processor-agent.service
cd {CACHE}/x
scripts/install_current.sh build/current
'''))
  # Credential is read over the authorised SSH channel, never printed or stored.
  password=subprocess.run(ssh('hub','cd /opt/center-hub/current && docker compose --env-file /etc/center-hub/hub.env exec -T hub-api printenv ADMIN_PASSWORD'),capture_output=True,text=True,check=True).stdout.rstrip('\n')
  config=json.loads((HUB/'science/qualification.example.json').read_text())
  config.update(collector_id='51000000-0000-0000-0000-000000000001',agent_node_id='spark-426d',
      wiring_id='eight-dac-adc-loopback-qualified-20261105',qualification_profile='fixed_bridge',expected_core_version='0x00010038')
  for rate,path in config['board_configurations'].items():config['board_configurations'][rate]=json.loads((HUB/'science'/path).read_text())
  # Bridge uses existing approved loopback wiring; scientific qualification remains pending.
  cfg=out/'bridge-config.json';write(cfg,config)
  step('bridge-config',['scp',cfg,HOSTS['spark']+':'+CACHE+'/bridge-config.json'])
  code="import os,sys,subprocess;os.environ['CENTER_HUB_PASSWORD']=sys.stdin.readline().rstrip('\\n');sys.exit(subprocess.call(['.venv-science/bin/python','science/handoff.py','--config','"+CACHE+"/bridge-config.json','--output','/var/lib/xengine/qualification/hub-handoff-"+out.name+"']))"
  step('hub-handoff',ssh('spark','cd '+CACHE+'/hub && .venv-science/bin/python -c '+shlex.quote(code)),input=password+'\n')
  # Use a separately quoted Python program instead of interpolating any credential.
  code="import os,sys,subprocess;os.environ['CENTER_HUB_PASSWORD']=sys.stdin.readline().rstrip('\\n');sys.exit(subprocess.call(['.venv-science/bin/python','scripts/qualify_science.py','--run','--profile','fixed_bridge','--config','"+CACHE+"/bridge-config.json','--directory','/var/lib/xengine/qualification/hub-fixed-bridge-"+out.name+"']))"
  step('fixed-bridge',ssh('spark','cd '+CACHE+'/hub && .venv-science/bin/python -c '+shlex.quote(code)),input=password+'\n')
  step('bridge-evidence',['rsync','-a',HOSTS['spark']+':/var/lib/xengine/qualification/hub-fixed-bridge-'+out.name+'/',str(out/'fixed-bridge')+'/'])
  state.update(state='SOFTWARE_BRIDGE_PASS_PENDING_FIRMWARE',phase='sealed',healthy=False)
 except BaseException as exc:
  state.update(state='FAILED',healthy=False,error=str(exc))
  # Stop only components this queue has already changed. No old-component restart.
  cleanups=[]
  if live['spark']:cleanups.append(ssh('spark','sudo -n systemctl stop xengine.service'))
  if live['hub']:cleanups.append(ssh('hub','systemctl stop center-hub.service'))
  if live['agent']:cleanups.append(ssh('board',"sudo -S -p '' systemctl stop t510-agent.service"))
  for cmd in cleanups:
   try:subprocess.run(cmd,input=(os.environ.get('PYNQ_SUDO_PASSWORD','xilinx')+'\n').encode() if HOSTS['board'] in cmd else None,timeout=60,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   except Exception:pass
  save();raise
 finally:state['finished_unix_s']=time.time();save()

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);g=p.add_mutually_exclusive_group(required=True);g.add_argument('--plan',action='store_true');g.add_argument('--submit',action='store_true');g.add_argument('--run',action='store_true');g.add_argument('--status',action='store_true');a=p.parse_args();out=a.output.resolve()
 if a.plan:print(json.dumps(dict(plan=PLAN,hardware_core='0x00010038',firmware_programming='published-core38-only-during-bridge-configure'),indent=2));return
 if a.status:print((out/'state.json').read_text());return
 if a.run:run(out);return
 if out.exists():raise RuntimeError('evidence directory already exists; inspect original queue')
 out.parent.mkdir(parents=True,exist_ok=True)
 with out.with_suffix('.launcher.log').open('xb') as log:child=subprocess.Popen([sys.executable,__file__,'--run','--output',str(out)],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
 until=time.monotonic()+20
 while time.monotonic()<until:
  if (out/'state.json').is_file():
   v=json.loads((out/'state.json').read_text())
   proof=out/'offline/queue-state.json'
   first_pass=False
   if proof.is_file():
    steps=json.loads(proof.read_text()).get('steps',[])
    first_pass=bool(steps and steps[0].get('state')=='PASS')
   if v.get('healthy') and first_pass:print(json.dumps(dict(submitted=True,pid=child.pid,state=str(out/'state.json'),plan=PLAN,handoff=True)));return
   if v['state']=='FAILED':raise RuntimeError(v.get('error'))
  if child.poll() is not None:raise RuntimeError('queue exited before healthy handoff; inspect launcher log')
  time.sleep(.2)
 raise RuntimeError('health unconfirmed; original process retained; inspect without resubmitting')
if __name__=='__main__':main()
