#!/usr/bin/env python3
"""A bounded gate in Hub maintenance: real read latency and idle-worker recovery.

No FPGA/RFDC/DAC/model writes. Restart injection kills only an identified idle
worker, with F stopped and DAC muted. No write request is retried.
"""
import argparse,json,pathlib,time,subprocess,shlex,statistics

def get(base,path):
 import urllib.request,urllib.error
 t=time.monotonic()
 try:
  with urllib.request.urlopen(base.rstrip('/')+'/api/v2/'+path,timeout=45) as r:v=json.load(r)
 except urllib.error.HTTPError as exc:
  raise RuntimeError(f'{path}: HTTP {exc.code}: {exc.read().decode(errors="replace")}') from exc
 return v.get('result',v),time.monotonic()-t

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--base',default='http://192.168.100.117:8010');p.add_argument('--directory',type=pathlib.Path,required=True);p.add_argument('--restart-idle-worker',action='store_true');a=p.parse_args();a.directory.mkdir(parents=True,exist_ok=False);out={'state':'RUNNING','hardware_writes':False,'restart_injection':a.restart_idle_worker}
 def save(): (a.directory/'result.json').write_text(json.dumps(out,indent=2)+'\n')
 save()
 try:
  cap,_=get(a.base,'capabilities');assert cap['science_worker']['enabled'] and cap['science_worker']['fallback'] is False
  tr,cold=get(a.base,'tracking/status');assert tr['errors']==0
  actual,_=get(a.base,'status');assert actual['streaming'] is False and actual['dac']['enable_mask']==0 and actual['core_version']=='0x00010039'
  source,_=get(a.base,'source');warm=[]
  for _ in range(3):
   value,seconds=get(a.base,'tracking/status');assert value['errors']==0 and value['state'] not in ('ACTIVE','QUEUED');warm.append(seconds)
  assert max(warm)<=.5,('warm queue read exceeded 0.5 s',warm)
  before,_=get(a.base,'tracking/worker');out.update(cold_seconds=cold,warm_seconds=warm,worker_before=before,source_epoch=source['source_epoch']);save()
  if a.restart_idle_worker:
   pid=int(before['worker_pid']);code="""import os,pathlib,signal,subprocess,time,sys
pid=int(sys.argv[1]);p=pathlib.Path('/proc')/str(pid)
cmd=(p/'cmdline').read_bytes();assert b't510_hw.py' in cmd and b'--worker' in cmd
ppid=int((p/'stat').read_text().split()[3])
actual=int(subprocess.check_output(['systemctl','show','t510-agent.service','--property=MainPID','--value'],text=True));assert ppid==actual
os.kill(pid,signal.SIGKILL)
# kill() only queues a signal. Confirm exit before asking for idle recovery;
# a worker killed during an exchange must instead report an unknown outcome.
deadline=time.monotonic()+5
while p.exists():
 try: state=(p/'stat').read_text().split()[2]
 except FileNotFoundError: break
 if state=='Z': break
 if time.monotonic()>=deadline: raise RuntimeError('injected worker has not exited')
 time.sleep(.01)
print('PASS injected idle worker exit confirmed')
"""
   subprocess.run(['ssh','-o','BatchMode=yes','xilinx@192.168.100.117',shlex.join(['sudo','-S','-p','','python3','-c',code,str(pid)])],input='xilinx\n',text=True,check=True,capture_output=True)
   value,seconds=get(a.base,'tracking/status');assert value['errors']==0
   after,_=get(a.base,'tracking/worker');new_source,_=get(a.base,'source');assert after['worker_pid']!=pid and after['spawns']==before['spawns']+1 and new_source['source_epoch']==source['source_epoch']
   warm_value,recovered=get(a.base,'tracking/status');assert recovered<=.5 and warm_value['errors']==0
   out.update(worker_after=after,recovery_seconds=seconds,recovered_warm_seconds=recovered)
  out['state']='PASS';save();print(json.dumps(out))
 except BaseException as e:out.update(state='FAIL',error=str(e));save();raise
if __name__=='__main__':main()
