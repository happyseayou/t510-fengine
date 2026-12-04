#!/usr/bin/env python3
"""Bounded counter-coded transport diagnostics; no synthesis or hardware writes."""
import argparse, hashlib, json, os, resource, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from python.t510_task_status import register,atomic_json

CASES={
 'tb_feng_integrity':'PASS integrity guards:',
 'tb_feng_output_reservation':'PASS output reservation:',
 'tb_feng_ctrl_axi':'PASS: tb_feng_ctrl_axi',
 'tb_t510_fengine_top_smoke':'PASS: tb_t510_fengine_top_integrity_control',
 'tb_spec_packet_integrity':'PASS packet integrity:',
 'tb_science_ingress':'PASS correction ingress',
 'tb_coarse_metadata_pipeline':'PASS coarse metadata:',
 'tb_axis_correction_descriptor_fifo_v6':'PASS: tb_axis_correction_descriptor_fifo_v6',
 'tb_pfb_ingress_control':'PASS PFB ingress control:',
 'tb_spec_timing_integrity':'PASS: tb_spec_timing_integrity',
 'tb_coarse_data_time_gap':'PASS coarse data/time gap:',
}
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--cases',nargs='+',choices=list(CASES),default=list(CASES));a=p.parse_args(argv)
 # Refuse an existing directory before any result writes: failed attempts and
 # completed evidence are never overwritten by a retry.
 out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
 steps=[];result={'status':'FAIL','science_qualified':False};phase='register_task'
 try:
  plan=[{'id':'compile','label':'Compile frozen RTL and diagnostic benches','role':'compile'}]
  for top in a.cases:
   plan.extend([{'id':top+'-elaborate','label':top+' elaborate','role':'elaborate'}, {'id':top+'-simulate','label':top,'role':'test'}])
  # Nested GUI queues all use a directory named "quick". Bind the task to its
  # full evidence path, rather than reusing that basename across observations.
  task_id='timing-'+hashlib.sha256(str(out).encode()).hexdigest()[:16]
  register(ROOT,out,'时间/样本身份 · 逐级离线诊断','RTL simulation',plan,
           {'hardware':False,'FFT_model':'fast substitute, zero FIR','science_qualified':False},
           pid=os.getpid(),task_id=task_id)
  phase='prepare_environment'
  v=Path('/run/media/astrolab/data/xilinx-ep/Vivado/2022.2')
  env=os.environ.copy();env['LD_LIBRARY_PATH']=':'.join(str(v/p) for p in ['lib/lnx64.o/SuSE','lib/lnx64.o'])
  env['LOCPATH']=str(out/'locale');(out/'locale').mkdir();resource.setrlimit(resource.RLIMIT_CORE,(0,0))
  subprocess.run(['localedef','--no-archive','-i','en_US','-f','UTF-8',str(out/'locale/en_US.UTF-8')],check=True)
  phase='freeze_sources'
  benches=[ROOT/'sim'/(t+'.sv') for t in CASES]+[ROOT/'sim/tb_axis_correction_descriptor_fifo.sv']
  rtl=sorted((ROOT/'rtl').glob('*.sv'))+sorted((ROOT/'rtl').glob('*.v'))
  source_files=[*rtl,*benches,ROOT/'sim/tb_common.svh',ROOT/'python/t510_task_status.py',Path(__file__)]
  frozen={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in source_files}
  atomic_json(out/'sources.json',frozen)
  def run(name,cmd,marker=None):
   nonlocal phase
   phase=name
   if any(hashlib.sha256((ROOT/relative).read_bytes()).hexdigest()!=digest for relative,digest in frozen.items()):
    raise RuntimeError('source changed after diagnostic submission')
   atomic_json(out/'progress.json',{'state':'RUNNING','step':name,'completed_steps':steps})
   with (out/(name+'.log')).open('w') as log:
    proc=subprocess.run(cmd,cwd=out,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=240)
   text=(out/(name+'.log')).read_text()
   failed=proc.returncode!=0 or (marker and marker not in text) or any(s in text for s in ['CHECK FAILED','ERROR:','FATAL:','Fatal:'])
   steps.append({'name':name,'returncode':1 if failed else 0})
   if failed:raise RuntimeError(name+' failed; evidence retained')
  run('compile',[str(v/'bin/xvlog'),'--sv','-d','T510_SIM_FFT_MODEL','-i',str(ROOT/'sim'),str(v/'data/verilog/src/glbl.v'),*[str(f) for f in rtl+benches]])
  for top in a.cases:
   marker=CASES[top]
   run(top+'-elaborate',[str(v/'bin/xelab'),top,'glbl','-L','xpm','-L','unisims_ver','--timescale','1ns/1ps','--snapshot',top+'-snapshot'])
   batch=out/(top+'.tcl');batch.write_text('run all\nquit\n')
   options=['-testplusarg','INTEGRITY_CONTROL_ONLY'] if top=='tb_t510_fengine_top_smoke' else []
   run(top+'-simulate',[str(v/'bin/xsim'),top+'-snapshot','-tclbatch',str(batch),*options],marker)
  if any(hashlib.sha256((ROOT/relative).read_bytes()).hexdigest()!=digest for relative,digest in frozen.items()):
   raise RuntimeError('source changed during diagnostic validation')
  result['status']='PASS'
 except Exception as e:
  result.update(error=type(e).__name__+': '+str(e),failed_step=phase)
 finally:
  result['steps']=steps;atomic_json(out/'result.json',result)
 print(json.dumps(result));return 0 if result['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
