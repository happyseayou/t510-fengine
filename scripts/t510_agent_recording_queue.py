#!/usr/bin/env python3
"""Fail-stop Agent read-lane deployment, short archive gate, then 8h recording."""
import argparse,json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from python.t510_task_status import register,atomic_json

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--source',default='21500c46-2df8-4d3f-b1fd-0575fa02e840');p.add_argument('--receiver',default='422185d4-fd1d-487d-bc0b-ef7e5c5e081d');a=p.parse_args();out=a.output.resolve();out.mkdir(exist_ok=False,parents=True)
 plan=['idle_check','stage','agent_tests','agent_build','deploy','agent_probe','short_recording','eight_hours']
 register(ROOT,out,'控制链修复 → 短测 → 8小时单文件观测','自动联测',[{'id':x,'label':x,'role':'test'} for x in plan],'只读查询与写控制分离；失败即停，短测通过后才开始8小时。',pid=os.getpid())
 done=[];phase=plan[0];installed=False
 def run(args,name):
  with (out/(name+'.log')).open('w') as f:subprocess.run([str(x) for x in args],stdout=f,stderr=subprocess.STDOUT,check=True)
 def remote(cmd,name):run(['ssh','astrolab@192.168.100.162',cmd],name)
 def recording(path,seconds,source,receiver):
  run([sys.executable,ROOT/'scripts/t510_independent_tracking_experiment.py','--output',path,'--prepare-rate','320','--continuous-seconds',seconds,'--single-file','--source',source,'--receiver',receiver],phase)
  assert json.loads((path/'result.json').read_text())['status']=='PASS'
 try:
  for phase in plan:
   atomic_json(out/'progress.json',{'state':'RUNNING','step':phase,'pid':os.getpid(),'completed_steps':[{'name':x,'returncode':0} for x in done]})
   if phase=='idle_check':
    remote("python3 - <<'CHECK'\nimport json,urllib.request\nv=json.load(urllib.request.urlopen('http://127.0.0.1:50053/api/status',timeout=10));assert not v['running'];assert not v['recording'].get('writer_active');print('X idle, no writer')\nb=json.load(urllib.request.urlopen('http://192.168.100.117:8010/api/v2/status',timeout=15));b=b.get('result',b);assert b['streaming'] is False and b['dac']['enable_mask']==0;print('F stopped, DAC muted')\nCHECK",phase)
   elif phase=='stage':
    remote('mkdir -p /home/astrolab/.cache/processor-agent-current-source/crates','stage-directory')
    run(['rsync','-a',ROOT.parent/'Center-HUB/Cargo.toml',ROOT.parent/'Center-HUB/Cargo.lock','astrolab@192.168.100.162:/home/astrolab/.cache/processor-agent-current-source/'],'stage-workspace')
    run(['rsync','-a',str(ROOT.parent/'Center-HUB/crates')+'/','astrolab@192.168.100.162:/home/astrolab/.cache/processor-agent-current-source/crates/'],'stage-crates')
   elif phase=='agent_tests':remote('cd /home/astrolab/.cache/processor-agent-current-source && ~/.cargo/bin/cargo test -p processor-agent --locked',phase)
   elif phase=='agent_build':remote('cd /home/astrolab/.cache/processor-agent-current-source && ~/.cargo/bin/cargo build --release -p processor-agent --locked',phase)
   elif phase=='deploy':
    installed=True
    remote('sudo -n systemctl stop processor-agent.service && sudo -n install -m 755 /home/astrolab/.cache/processor-agent-current-source/target/release/processor-agent /usr/local/bin/processor-agent && sudo -n systemctl start processor-agent.service && systemctl is-active processor-agent.service',phase)
   elif phase=='agent_probe':
    from scripts.t510_science_hardware_queue import HubClient
    c=HubClient(json.loads((ROOT.parent/'Center-HUB/science/qualification.example.json').read_text()),lambda _:None)
    import time
    time.sleep(3)
    v=c.call('/api/v2/interferometer/sessions/'+a.receiver+'/live?reference=0&target=1&bins=256')
    assert v['runtime']['running'] is False
    atomic_json(out/'agent-probe.json',{'status':'PASS','state':v['runtime']['state']})
   elif phase=='short_recording':recording(out/'short',60,a.source,a.receiver)
   elif phase=='eight_hours':
    source=json.loads((out/'short/prepared-source.json').read_text())['id'];receiver=json.loads((out/'short/prepared-receiver.json').read_text())['id']
    recording(out/'eight-hours',28800,source,receiver)
   done.append(phase)
  result={'status':'PASS','steps':[{'name':x,'returncode':0} for x in done]}
 except BaseException as e:
  result={'status':'FAIL','failed_step':phase,'error':str(e),'steps':[{'name':x,'returncode':0} for x in done]}
  if installed and phase in ('deploy','agent_probe'):
   try:remote('sudo -n systemctl stop processor-agent.service','stop-failed-component')
   except Exception:pass
 atomic_json(out/'result.json',result);atomic_json(out/'progress.json',{'state':result['status'],'step':phase,'pid':os.getpid(),'completed_steps':result['steps']})
if __name__=='__main__':main()
