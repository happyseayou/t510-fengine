#!/usr/bin/env python3
"""Publish status supplied by the GUI-owned queue; never queries Vivado."""
import argparse,json,sys,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from python.t510_task_status import register,atomic_json,read_json

STEPS=[('memory_synth','单音与抗混叠资源映射'),('real_ip','数字门禁＋真实XFFT／官方数值模型'),
       ('synth','整机综合与内存／源保护检查'),('opt','实现 · 逻辑优化'),('place','实现 · 布局与资源检查'),
       ('phys_opt','实现 · 布局后物理优化'),('route','实现 · 布线与精确时序检查'),
       ('post_route','实现 · 布线后物理优化'),('bitstream','生成bitstream并执行写入前门禁')]

def emit(directory,phase,detail,pid,impl_status='',synth_status='',verification_profile='iteration'):
    if verification_profile not in ('iteration','qualification','diagnostic'):
        raise ValueError('unknown GUI verification profile')
    steps=list(STEPS)
    if verification_profile=='diagnostic':
        steps=[(key,'快速完整性与顶层停流验证' if key=='real_ip' else label) for key,label in steps]
    directory=Path(directory).resolve()
    if not(directory/'task.json').exists():
        import hashlib
        scope='同一已attach GUI自动执行资源／数字检查→综合→实现→bitstream；生成后待用户确认并复核，未自动发布或上板。'
        title='F-engine · FPGA完整构建'
        manifest=ROOT/'config/t510/current_build.json'
        if manifest.is_file():
            candidate=read_json(manifest)
            title=f"core{int(candidate['target_core_version'],16)&0xffff:x}／SPEC v{candidate['spec_header_version']} · FPGA完整构建"
        if verification_profile=='diagnostic':
            title='F-engine完整性诊断 · FPGA构建'
            scope={'verification_profile':'diagnostic','real_xfft_executed':False,'numeric_qualified':False,
                'science_qualified':False,'release_qualified':False,'automatic_deployment':False,
                'physical_gates':'unchanged resource, memory/source mapping, timing and DRC gates'}
        register(ROOT,directory,title,'Vivado GUI构建',
            [{'id':key,'label':label,'role':'build'} for key,label in steps],scope,
            pid=pid,task_id='gui-'+hashlib.sha256(str(directory).encode()).hexdigest()[:16])
    previous=read_json(directory/'progress.json') if (directory/'progress.json').exists() else {}
    current=phase
    if phase=='prepare':current='memory_synth'
    if phase=='impl':
        token=impl_status.strip().lower().removeprefix('running ').removeprefix('queued ')
        current=next((step for prefix,step in [('post_route_phys_opt','post_route'),('write_bitstream','bitstream'),
            ('route_design','route'),('phys_opt_design','phys_opt'),('place_design','place'),('opt_design','opt')]
            if token.startswith(prefix)),'opt')
    terminal=phase in ('FAILED','BUILT_PENDING_REVIEW')
    if phase=='FAILED':current=previous.get('step') or 'memory_synth'
    if phase=='BUILT_PENDING_REVIEW':current='bitstream'
    names=[key for key,_ in steps]
    index=names.index(current)
    completed=[{'name':key,'returncode':0} for key in names[:index]]
    result_status='RUNNING'
    if terminal:
        if phase=='FAILED':
            result_status='FAIL';completed.append({'name':current,'returncode':1})
            result={'status':'FAIL','failed_step':current,'error':detail,'steps':completed}
        else:
            result_status='BUILT_PENDING_REVIEW';completed=[{'name':key,'returncode':0} for key in names]
            result={'status':result_status,'steps':completed,'scope':'GUI bitstream generated; final reports, export and hardware qualification pending'}
        result.update(verification_profile=verification_profile,science_qualified=False,release_qualified=False)
        if verification_profile=='diagnostic':
            result.update(real_xfft_executed=False,numeric_qualified=False)
        atomic_json(directory/'result.json',result)
    atomic_json(directory/'progress.json',{'state':result_status,'step':current,'detail':detail,
        'gui_phase':phase,'impl_status':impl_status,'synth_status':synth_status,'pid':pid,'completed_steps':completed})
    with (directory/(current+'.log')).open('a') as log:log.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {phase} {detail} {impl_status} {synth_status}\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory',type=Path,required=True);p.add_argument('--phase',required=True)
    p.add_argument('--detail',default='');p.add_argument('--pid',type=int,required=True)
    p.add_argument('--impl-status',default='');p.add_argument('--synth-status',default='')
    p.add_argument('--verification-profile',choices=('iteration','qualification','diagnostic'),default='iteration')
    a=p.parse_args();emit(a.directory,a.phase,a.detail,a.pid,a.impl_status,a.synth_status,a.verification_profile)
