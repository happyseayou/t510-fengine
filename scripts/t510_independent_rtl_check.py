#!/usr/bin/env python3
"""Short standalone independent control simulations; no project/build mutation."""
import argparse,json,os,subprocess,sys,resource,shutil,re,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from python.t510_session import encode,SEGMENT_TICKS
from python.t510_task_status import register,atomic_json

COMPLETION_MARKERS={
    'tb_spec_quality':'PASS: tb_spec_quality',
    'tb_spec_quant':'PASS: tb_spec_quant',
    'tb_spec_iq4':'PASS: tb_spec_iq4',
    'tb_spec_iq8':'PASS: tb_spec_iq8',
    'tb_feng_static_context':'PASS: tb_feng_static_context',
    'tb_independent_controls':'PASS independent queues: atomic descriptors, separate lifetime, refill and source continuity',
    'tb_pps_sample_capture':'PASS PPS atomic capture, fixed synchronization latency and reference loss',
    'tb_science_absolute_model':'PASS absolute F time, prewarm exclusion, future target revision and cancel',
    'tb_science_model_reader_copy':'PASS complete two-bank model copies: 8 lanes, all 64-bit fields, unrelated clocks, holds and interrupted reset',
    'tb_science_source_controller':'PASS source controller warmup/map/future-start/rollover/expiry/rejection/recovery/epoch-saturation',
    'tb_science_source_absolute_controller':'PASS absolute source controller: mapped time, independent descriptors, phase epoch continuity and expiry',
    'tb_spec_udp_cmac512':'PASS: tb_spec_udp_cmac512',
    'tb_spec_udp_cmac512_v7':'PASS: tb_spec_udp_cmac512_v7',
    'tb_independent_control_plane':'PASS: tb_independent_control_plane',
    'tb_feng_ctrl_axi':'PASS: tb_feng_ctrl_axi',
    'tb_rfdc_adc_axis_adapter':'PASS: tb_rfdc_adc_axis_adapter',
    'tb_rfdc_adc_axis_adapter_continuous':'PASS: tb_rfdc_adc_axis_adapter_continuous',
    'tb_independent_spec_start_grid':'PASS: tb_independent_spec_start_grid',
    'tb_independent_time_context':'PASS: tb_independent_time_context',
    'tb_independent_metadata':'PASS: tb_independent_metadata',
    'tb_independent_effective':'PASS: tb_independent_effective',
    'tb_independent_pfb_transport':'PASS: tb_independent_pfb_transport',
    'tb_science_effective':'PASS dynamic effective: first VALID bin0 bypass, all bins consistent, transition and epoch reset',
    'tb_science_pfb_metadata':'PASS PFB compact pipelined metadata: 1007 windows, fixed/source transitions, dynamic segments, numeric payload independence and clear',
    'tb_axis_correction_descriptor_fifo':'PASS: tb_axis_correction_descriptor_fifo',
    'tb_axis_correction_descriptor_fifo_v6':'PASS: tb_axis_correction_descriptor_fifo_v6',
    'tb_axis_spec_descriptor_fifo':'PASS: tb_axis_spec_descriptor_fifo',
    'tb_axis_spec_descriptor_fifo_v6':'PASS: tb_axis_spec_descriptor_fifo_v6',
}

CASE_LABELS={
    'tb_spec_quality':'逐谱 FIR 和 FFT 掩码、边界与队列保护',
    'tb_spec_quant':'SPEC 量化全值域及跨时钟域回读',
    'tb_spec_iq4':'SPEC IQ4',
    'tb_spec_iq8':'SPEC IQ8',
    'tb_feng_static_context':'固定补偿的v6时间身份与背压',
    'tb_independent_controls':'独立模型队列与续传',
    'tb_pps_sample_capture':'PPS与当前采样时间捕获',
    'tb_science_absolute_model':'接收模型绝对数据时间',
    'tb_science_model_reader_copy':'八路模型原子读取',
    'tb_science_source_controller':'单音源控制与故障恢复',
    'tb_science_source_absolute_controller':'独立源时间与相位连续性',
    'tb_spec_udp_cmac512':'SPEC8 IQ16 连续发包',
    'tb_spec_udp_cmac512_v7':'SPEC v8包头与全部16块',
    'tb_independent_control_plane':'源与接收独立启停',
    'tb_feng_ctrl_axi':'AXI控制寄存器',
    'tb_rfdc_adc_axis_adapter':'历史ADC采样适配',
    'tb_rfdc_adc_axis_adapter_continuous':'接收闲置时物理时间连续',
    'tb_independent_spec_start_grid':'真实谱帧预约起点、160相位和错过起点',
    'tb_independent_time_context':'不可变接收与天空时间绑定',
    'tb_independent_metadata':'源历史、实际回执与失联失效',
    'tb_independent_effective':'新观测的实际生效时间',
    'tb_independent_pfb_transport':'PFB→FFT→跨时钟元数据传输',
    'tb_science_effective':'历史模型生效时间回归',
    'tb_science_pfb_metadata':'PFB跨模型窗口标记',
    'tb_axis_correction_descriptor_fifo':'接收描述符FIFO历史宽度',
    'tb_axis_correction_descriptor_fifo_v6':'接收描述符FIFO v6宽度',
    'tb_axis_spec_descriptor_fifo':'频谱描述符FIFO历史宽度',
    'tb_axis_spec_descriptor_fifo_v6':'频谱描述符FIFO v6宽度',
}

def suite_tops(suite):
    if suite=='packetizer':return ['tb_spec_quality','tb_spec_quant','tb_spec_iq4','tb_spec_iq8','tb_spec_udp_cmac512','tb_spec_udp_cmac512_v7']
    if suite=='integration':return ['tb_feng_ctrl_axi','tb_rfdc_adc_axis_adapter','tb_rfdc_adc_axis_adapter_continuous','tb_independent_control_plane']
    if suite=='core':return []
    if suite=='v6':return [top for top in COMPLETION_MARKERS if top.startswith('tb_independent') or top.endswith(('_v6','_v7')) or top.startswith('tb_science_source') or top in ('tb_science_effective','tb_science_pfb_metadata','tb_pps_sample_capture','tb_feng_static_context')]
    if suite=='all':return list(COMPLETION_MARKERS)
    raise ValueError('unknown suite')

def queue_plan(suite):
    plan=[{'id':'compile','label':'编译全部RTL及测试台','role':'compile'}]
    for top in suite_tops(suite):
        plan.extend([{'id':top+'-elaborate','label':CASE_LABELS[top]+' · 展开','role':'elaborate'},
                     {'id':top+'-simulate','label':CASE_LABELS[top]+' · 验证','role':'test'}])
    if suite in ('all','integration','v6','core'):
        plan.append({'id':'core-top-elaborate','label':'完整核心顶层静态展开','role':'elaborate'})
    return plan

def validate_simulation_log(top,log):
    # XSim can exit zero after $error + $finish. A subtest's PASS is not
    # completion of its parent test, and must never hide an assertion.
    if re.search(r'CHECK FAILED|^\s*(?:ERROR|Error|Fatal|FATAL):',log,re.MULTILINE):
        raise RuntimeError(top+' reported a simulation error')
    marker=re.escape(COMPLETION_MARKERS[top])
    if not re.search(r'^(?:\[[^\n]*\]\s*)?'+marker+r'\s*$',log,re.MULTILINE):
        raise RuntimeError(top+' missing test completion marker')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--suite',choices=['all','packetizer','integration','v6','core'],default='all')
    args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if (out/'result.json').exists():raise RuntimeError('evidence already exists')
    register(ROOT,out,'独立源与接收 · RTL集成验证（'+args.suite+'）','RTL仿真',queue_plan(args.suite),
             '控制、时间绑定、源历史及SPEC8 传输检查；PFB使用零滤波器与快速FFT替身，不代表FFT数值、布线时序或实机资格通过。',pid=os.getpid(),task_id='rtl-'+hashlib.sha256(str(out).encode()).hexdigest()[:16])
    atomic_json(out/'progress.json',{'state':'RUNNING','step':None,'completed_steps':[],'pid':os.getpid()})
    v=Path('/run/media/astrolab/data/xilinx-ep/Vivado/2022.2');env=os.environ.copy()
    env['LD_LIBRARY_PATH']=':'.join(str(v/p) for p in ['lib/lnx64.o/SuSE','lib/lnx64.o'])
    env['LOCPATH']=str(out/'locale');(out/'locale').mkdir(exist_ok=True)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    subprocess.run(['localedef','--no-archive','-i','en_US','-f','UTF-8',str(out/'locale/en_US.UTF-8')],check=True)
    words=[];crcs=[]
    for q in range(2):
        for n in range(48):
            s={'revision_id':'1','segment_id':str(n+1),'reference_sample0':str(400+n*SEGMENT_TICKS),'valid_until_sample0':str(400+(n+1)*SEGMENT_TICKS),
               'channels':[dict(adc=i,delay_q48='0',delay_rate_q48='0',phase_u64=str((n<<32)+i*65536),phase_rate_i64='0') for i in range(8)]}
            e=encode(s,'source' if q else 'receiver',str(18+q),'7',320,42)
            words.extend(e['words']);crcs.append(e['crc32'])
    for name,data in [('independent-models',words),('independent-crcs',crcs)]:
        (out/(name+'.mem')).write_text('\n'.join(f'{n:08x}' for n in data)+'\n')
    plane_words=[];plane_crcs=[]
    for batch,session in enumerate((18,19,20)):
        start=131072 if batch==2 else 65536
        for n in range(32):
            s={'revision_id':'2' if batch==2 else '1','segment_id':str(n+1),
               'reference_sample0':str(start+n*SEGMENT_TICKS),'valid_until_sample0':str(start+(n+1)*SEGMENT_TICKS),
               'channels':[dict(adc=i,delay_q48='0',delay_rate_q48='0',phase_u64=str(i<<56),phase_rate_i64='0') for i in range(8)]}
            e=encode(s,'source' if batch==1 else 'receiver',str(session),'7',320,42)
            plane_words.extend(e['words']);plane_crcs.append(e['crc32'])
    for name,data in [('independent-plane-models',plane_words),('independent-plane-crcs',plane_crcs)]:
        (out/(name+'.mem')).write_text('\n'.join(f'{n:08x}' for n in data)+'\n')
    (out/'rtl').mkdir(exist_ok=True)
    shutil.copyfile(ROOT/'rtl/science_source_tone_quarter.mem',out/'rtl/science_source_tone_quarter.mem')
    steps=[]
    def run(name,cmd):
        print(name,flush=True)
        atomic_json(out/'progress.json',{'state':'RUNNING','step':name,'completed_steps':steps,'pid':os.getpid()})
        with (out/(name+'.log')).open('w') as f:p=subprocess.run(cmd,cwd=out,env=env,stdout=f,stderr=subprocess.STDOUT)
        steps.append({'name':name,'returncode':p.returncode})
        if p.returncode:raise RuntimeError(name+' failed; see '+str(out/(name+'.log')))
    try:
        benches=['sim/'+top+'.sv' for top in COMPLETION_MARKERS if top!='tb_rfdc_adc_axis_adapter_continuous']
        rtl=sorted((ROOT/'rtl').glob('*.sv'))+sorted((ROOT/'rtl').glob('*.v'))
        sources=[*rtl,*[ROOT/p for p in benches],Path(__file__).resolve(),ROOT/'sim/tb_common.svh']
        (out/'sources.json').write_text(json.dumps({str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},indent=2)+'\n')
        run('compile',[str(v/'bin/xvlog'),'--sv','-d','T510_SIM_FFT_MODEL','-i',str(ROOT/'sim'),str(v/'data/verilog/src/glbl.v'),*[str(p) for p in rtl],*[str(ROOT/p) for p in benches]])
        tops=suite_tops(args.suite)
        for top in tops:
            run(top+'-elaborate',[str(v/'bin/xelab'),top,'glbl','-L','xpm','-L','unisims_ver','--timescale','1ns/1ps','--snapshot',top+'-snapshot'])
            batch=out/(top+'.tcl');batch.write_text('run all\nquit\n')
            run(top+'-simulate',[str(v/'bin/xsim'),top+'-snapshot','-tclbatch',str(batch)])
            log=(out/(top+'-simulate.log')).read_text()
            validate_simulation_log(top,log)
            bits={'tb_spec_iq4':4,'tb_spec_iq8':8,'tb_spec_udp_cmac512_v7':16}.get(top)
            if bits:
                name=f'spec8-iq{bits}.bin'
                if (out/name).read_bytes() != (ROOT/'tests/data'/name).read_bytes():
                    raise RuntimeError(f'{top} differs from the SPEC8 UDP reference vector')
        if args.suite in ('all','integration','v6','core'):
            run('core-top-elaborate',[str(v/'bin/xelab'),'t510_fengine_top','glbl','-L','xpm','-L','unisims_ver','--timescale','1ns/1ps','--snapshot','core-top-snapshot'])
        result={'status':'PASS','suite':args.suite,'scope':'control and metadata simulations, optional zero-filter PFB/fast-FFT transport, and core-top elaboration; not FFT numerical, routed timing or hardware qualification','steps':steps}
    except Exception as e:
        result={'status':'FAIL','suite':args.suite,'error':str(e),'steps':steps};raise
    finally:
        atomic_json(out/'result.json',result)
        atomic_json(out/'progress.json',{'state':result['status'],'completed_steps':steps,'pid':os.getpid()})
    print(json.dumps(result))
if __name__=='__main__':main()
