#!/usr/bin/env python3
"""Hub v3 recording queue and read-only per-node scientific review.

No board or X control bypasses Hub. Uncertain writes are reconciled by the same
operation UUID; observations continue if the read-only observer loses contact.
"""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
HUB=ROOT.parent/'Center-HUB'
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(HUB/'science'))
from scripts.t510_hub_client import HubClient
from python.t510_task_status import atomic_json,register

BASE='/api/v3/interferometer'


def models(client,session):
    rows=[];cursor=str(uuid.UUID(int=0))
    while True:
        page=client.call(f'{BASE}/sessions/{session}/models?after={cursor}&view=full')
        rows.extend(page['items'])
        if len(page['items'])<32:return rows
        next_cursor=page['next']
        if next_cursor==cursor:raise RuntimeError('model pagination did not advance')
        cursor=next_cursor


def recording_files(snapshot):
    files={}
    for node,value in snapshot['nodes'].items():
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',node):raise ValueError('invalid node identity')
        recording=value.get('recording') or {}
        rows=recording.get('files',[])
        if not isinstance(rows,list):raise ValueError('recording files must be an explicit node file list')
        paths=[row if isinstance(row,str) else row['path'] for row in rows]
        if any(not isinstance(p,str) or not p.startswith('/') or '..' in Path(p).parts or not p.endswith('.h5') for p in paths):
            raise ValueError('node file path must be an absolute sealed HDF5 path')
        files[node]=paths
    return files


def copy_files(files,cfg,out):
    paths=[]
    for node,values in files.items():
        if len(values)!=1:raise RuntimeError('exactly one sealed observation file required for node '+node)
        target=cfg.get('nodes',{}).get(node,{})
        host=target.get('ssh_host');root=target.get('measurement_root')
        if not isinstance(host,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@:-]*',host) or not isinstance(root,str) or not root.startswith('/'):
            raise RuntimeError('explicit nodes.'+node+'.ssh_host and measurement_root required to copy files')
        source=Path(values[0]);source.relative_to(root)
        local=out/'archive'/(node+'.h5');local.parent.mkdir(parents=True,exist_ok=True)
        if local.exists():raise RuntimeError('refusing to overwrite collected observation '+str(local))
        with (out/('copy-'+node+'.log')).open('w') as log:
            subprocess.run(['scp','-o','BatchMode=yes','-o','ConnectTimeout=10',host+':'+str(source),str(local)],stdout=log,stderr=subprocess.STDOUT,check=True)
        paths.append(local)
    return paths


def local_root(cfg,expected_nodes):
    """Validate locality before any recording, without opening a science file."""
    node=cfg.get('local_node_id')
    if not isinstance(node,str) or set(expected_nodes)!={node} or set(cfg.get('nodes',{}))!={node}:
        raise ValueError('node-local storage requires exactly the explicitly declared local_node_id')
    target=cfg['nodes'][node]
    if target.get('local_hostname')!=socket.gethostname():raise ValueError('node-local hostname differs from this machine')
    root=target.get('measurement_root')
    if not isinstance(root,str) or not Path(root).is_absolute() or '..' in Path(root).parts:
        raise ValueError('absolute canonical local measurement_root required')
    root_path=Path(root).resolve(strict=True)
    if not root_path.is_dir() or root_path!=Path(root):raise ValueError('measurement_root must be a canonical directory')
    return node,root_path


def local_files(files,cfg):
    """Use the sealed originals on the one declared local processing node."""
    node,root_path=local_root(cfg,files)
    if len(files[node])!=1:raise ValueError('one sealed local observation file required')
    path=Path(files[node][0]);actual=path.resolve(strict=True)
    actual.relative_to(root_path)
    if actual!=path or not actual.is_file() or actual.suffix!='.h5':raise ValueError('local file must be a canonical sealed HDF5 path')
    from node_store import NodeObservation
    archive=NodeObservation(actual)
    if archive.contract['node_id']!=node:raise ValueError('local HDF5 node identity differs')
    return [actual]


def stop_sessions(client,receiver_id,source_id,expected_nodes,source_boards,out,event,timeout=180):
    """One explicit stop per session; verify original receipts and actual drain."""
    from scripts.t510_independent_tracking_experiment import wait_operation
    def stop(identifier):
        operation=str(uuid.uuid4());path=f'{BASE}/sessions/{identifier}';body={'operation_id':operation}
        event({'state':'stop_intent','session_id':identifier,'body':body})
        wait_operation(lambda:client.call(path+'/actions/stop',body,timeout=15),lambda:client.call(path+'/operations/'+operation,timeout=8),operation,event)
        return path,operation
    receiver_path,receiver_operation=stop(receiver_id)
    deadline=time.monotonic()+timeout
    while True:
        receiver=client.call(receiver_path);snapshot=client.call(receiver_path+'/recording')
        nodes=snapshot.get('nodes',{})
        drained=set(nodes)==set(expected_nodes) and all(n.get('state')=='IDLE' and n.get('running') is False and n.get('writer_active') is False for n in nodes.values())
        if receiver['state']=='STOPPED' and drained:break
        if receiver['state'] in ('FAULT_PENDING','RECONCILE_REQUIRED','FAULT_STOPPED') or time.monotonic()>deadline:
            raise RuntimeError('receiver stop/drain unconfirmed; source stop not submitted')
        time.sleep(1)
    atomic_json(out/'receiver-stopped.json',{'session':receiver,'nodes':snapshot,'operation':client.call(receiver_path+'/operations/'+receiver_operation)})
    source_path,source_operation=stop(source_id)
    source=client.call(source_path);receipt=client.call(source_path+'/operations/'+source_operation)
    if source['state']!='STOPPED' or receipt['state']!='DONE':raise RuntimeError('source stop not confirmed')
    for board in source_boards:
        endpoint=f'board/{board["board_id"]}/source/models/reset'
        steps=[s for s in receipt.get('steps',[]) if s['endpoint']==endpoint and s['state']=='DONE']
        if len(steps)!=1:raise RuntimeError('source disable receipt missing for '+endpoint)
        actual=steps[0].get('result',{}).get('source',{})
        if actual.get('source_epoch')!=board['hardware_session_id'] or type(actual.get('status')) is not int or type(actual.get('flags')) is not int or actual['status']&7 or actual['flags']&1:
            raise RuntimeError('source DAC disable readback differs from stopped session')
    atomic_json(out/'source-stopped.json',{'session':source,'operation':receipt,'dac_disabled':True})
    return {'receiver_stopped':True,'writers_drained':True,'source_stopped':True,'dac_disabled':True}


def _main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--receiver',required=True);p.add_argument('--source');p.add_argument('--output',type=Path,required=True)
    p.add_argument('--hub-config',type=Path,default=HUB/'science/current-workflow.example.json')
    p.add_argument('--duration-seconds',type=int,default=60);p.add_argument('--dump-ms',type=int,choices=[100,500,1000],default=500)
    p.add_argument('--storage-mode',choices=['copy','node-local'])
    p.add_argument('--stop-after',action='store_true',help='after seal and evidence capture, stop/drain receiver and disable source before read-only review')
    p.add_argument('--externally-monitored',action='store_true',help='the invoking registered queue owns monitoring; retain child plan/progress/result without a second task registration')
    mode=p.add_mutually_exclusive_group(required=True);mode.add_argument('--plan',action='store_true');mode.add_argument('--submit',action='store_true');mode.add_argument('--status',action='store_true')
    science=p.add_mutually_exclusive_group();science.add_argument('--calibration',type=Path);science.add_argument('--calibrate',action='store_true')
    a=p.parse_args(argv)
    if not 1<=a.duration_seconds<=28800:p.error('duration-seconds must be 1..28800')
    uuid.UUID(a.receiver)
    if a.source:uuid.UUID(a.source)
    plan={'schema':'t510.node-experiment.v1','api':BASE,'receiver':a.receiver,'source':a.source,
        'duration_seconds':a.duration_seconds,'dump_ms':a.dump_ms,'steps':['record','seal','execution_evidence',*(['stop_receiver_source'] if a.stop_after else []),'resolve_node_files','integrity','independent_science'],
        'storage_mode':a.storage_mode or 'configuration_or_copy','stop_after':a.stop_after,'externally_monitored':a.externally_monitored,
        'storage_schema':'xengine.node-observation.v1','science_qualification':'requires_independent_calibration_and_execution_evidence'}
    if a.plan:
        print(json.dumps(plan,ensure_ascii=False));return 0
    out=a.output.resolve()
    if a.submit:out.mkdir(parents=True,exist_ok=False)
    elif not out.is_dir():p.error('status requires the existing queue output directory')
    if a.submit:
        if not a.externally_monitored:
            registry_root=ROOT if out.is_relative_to(ROOT/'build') else HUB
            register(registry_root,out,'节点观测录制与独立科学复核','科学比较',[{'id':x,'label':x,'role':'test'} for x in plan['steps']],
                'Hub v3唯一控制；按节点直接封存；未知事务先对账；不合并、不删除、不自动复用基线。',task_id=out.name,pid=os.getpid())
        atomic_json(out/'plan.json',plan)
    cfg=json.loads(a.hub_config.read_text())
    validity_policy=cfg.get('validity_policy','strict_zero_flags')
    if validity_policy not in ('strict_zero_flags','predicted_coarse_transitions_v1'):raise ValueError('unknown scientific validity policy')
    if a.submit:atomic_json(out/'acceptance-policy.json',{'validity_policy':validity_policy,'strict_file_result_preserved':True,'raw_flags_preserved':True,'only_valid_samples_used':True})
    def event(value):
        with (out/'hub-events.jsonl').open('a') as f:f.write(json.dumps(value,ensure_ascii=False)+'\n')
    client=HubClient(cfg,event)
    path=f'{BASE}/sessions/{a.receiver}'
    if a.status:
        state=client.call(path+'/recording');atomic_json(out/'recording-status.json',state);print(json.dumps(state));return 0
    completed=[]
    def progress(step,state='RUNNING'):
        atomic_json(out/'progress.json',{'state':state,'step':step,'pid':os.getpid(),'completed_steps':[{'name':name,'returncode':0} for name in completed]})
    progress('record')
    receiver=client.call(path);source_id=a.source or receiver.get('source_session_id')
    if not source_id:raise ValueError('tone science requires an explicitly bound independent source session')
    if receiver.get('source_session_id')!=source_id:raise ValueError('receiver/source binding mismatch')
    source=client.call(f'{BASE}/sessions/{source_id}')
    environment=client.call(f'{BASE}/environments/{receiver["environment_id"]}')
    expected_nodes={n['node_id'] for n in receiver['configuration']['topology']['nodes']}
    if set(cfg.get('nodes',{}))!=expected_nodes:raise ValueError('file-location nodes differ from receiver topology')
    storage=a.storage_mode or cfg.get('storage_mode','copy')
    if storage not in ('copy','node-local'):raise ValueError('unknown storage mode')
    if storage=='node-local':local_root(cfg,expected_nodes)
    atomic_json(out/'initial.json',{'receiver':receiver,'source':source,'environment':environment})
    operation=str(uuid.uuid4());body={'operation_id':operation,'duration_seconds':a.duration_seconds,'dump_ms':a.dump_ms,'recording_id':str(uuid.uuid4())}
    atomic_json(out/'record-intent.json',body)
    from scripts.t510_independent_tracking_experiment import wait_operation
    receipt=wait_operation(lambda:client.call(path+'/actions/record_start',body,timeout=15),
        lambda:client.call(path+'/operations/'+operation,timeout=8),operation,event)
    atomic_json(out/'record-receipt.json',receipt)
    completed.append('record');progress('seal')
    deadline=time.monotonic()+a.duration_seconds+600
    while True:
        state=client.call(path+'/recording',timeout=15);atomic_json(out/'recording-status.json',state)
        nodes=state.get('nodes',{})
        if any(n.get('recording',{}).get('state')=='FAULT' for n in nodes.values()):raise RuntimeError('node writer fault; acquisition evidence retained')
        if set(nodes)==expected_nodes and all(not n.get('writer_active',False) and n.get('recording',{}).get('state')=='SEALED' and n['recording'].get('recording_id')==body['recording_id'] for n in nodes.values()):break
        if time.monotonic()>deadline:raise RuntimeError('recording did not seal before observer deadline; inspect existing queue, do not resubmit')
        time.sleep(2)
    files=recording_files(state);atomic_json(out/'node-files.json',files)
    completed.append('seal');progress('execution_evidence')
    receiver=client.call(path);source=client.call(f'{BASE}/sessions/{source_id}')
    evidence={'schema':'centerhub.node-science-evidence.v1','environment':environment,'receiver':receiver,'source':source,
        'receiver_models':models(client,a.receiver),'source_models':models(client,source_id)}
    atomic_json(out/'observation.json',evidence)
    completed.append('execution_evidence')
    stopped=None
    if a.stop_after:
        progress('stop_receiver_source')
        stopped=stop_sessions(client,a.receiver,source_id,expected_nodes,source['boards'],out,event)
        completed.append('stop_receiver_source')
    progress('resolve_node_files')
    paths=local_files(files,cfg) if storage=='node-local' else copy_files(files,cfg,out)
    atomic_json(out/'archive-index.json',{'storage_mode':storage,'files':[str(p) for p in paths],'original_files_retained':True,'source_shutdown':stopped})
    completed.append('resolve_node_files');progress('integrity')
    from independent_review import review_node_observations
    integrity=review_node_observations(paths,out/'integrity.json')
    if integrity.get('cluster_complete') is not True or (validity_policy=='strict_zero_flags' and integrity.get('acquisition_result')!='PASS'):raise RuntimeError('node acquisition/coverage failed; evidence retained')
    completed.append('integrity');progress('independent_science')
    from node_review import calibrate,review_science
    if a.calibrate:result=calibrate(paths,evidence,out/'calibration.json',validity_policy)
    elif a.calibration:result=review_science(paths,evidence,a.calibration,out/'science.json',validity_policy)
    else:result={**integrity,'status':'CONDITIONS_NOT_MET','reason':'independent prior instrument calibration required'}
    result.update(archive_index=str(out/'archive-index.json'),source_shutdown=stopped)
    atomic_json(out/'result.json',result);print(json.dumps(result,ensure_ascii=False))
    if result.get('status')=='PASS':completed.append('independent_science')
    progress('independent_science','PASS' if result.get('status')=='PASS' else 'FAIL')
    return 0 if result.get('status')=='PASS' else 1


def main(argv=None):
    try:return _main(argv)
    except Exception as exc:
        # Only mark the observer queue failed. Never cancel an autonomous writer
        # or replay its operation because this client lost transport/evidence.
        args=list(sys.argv[1:] if argv is None else argv)
        output=next((v.split('=',1)[1] for v in args if v.startswith('--output=')),None)
        if '--output' in args and args.index('--output')+1<len(args):output=args[args.index('--output')+1]
        result={'status':'FAIL','scope':'observer_queue','science_qualification':'not_assessed','reason':str(exc),'automatic_hardware_cleanup':False}
        if output and Path(output).is_dir():
            out=Path(output);atomic_json(out/'result.json',result)
            atomic_json(out/'progress.json',{'state':'FAIL','step':'observer','pid':os.getpid(),'reason':str(exc)})
        print(json.dumps(result,ensure_ascii=False),file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
