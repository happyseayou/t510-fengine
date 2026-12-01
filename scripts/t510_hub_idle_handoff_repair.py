#!/usr/bin/env python3
"""Repair a confirmed stale idle-X maintenance stop through the current Hub.

Never clears X owner fencing or edits observation state directly. Deployment
backs up the database; recovery uses the original Hub operation API.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT.parent / 'Center-HUB'
sys.path.insert(0, str(ROOT))
from python.t510_task_status import register, atomic_json
from scripts.t510_current_hardware_handoff import fetch, ssh
from scripts.t510_science_hardware_queue import HubClient
from scripts.t510_correction_real_ip_check import fingerprint

PLAN = [('preflight','核对失败回执与F/X空闲状态'),
        ('tests','Hub完整单元回归与空闲控制权保护'),
        ('stage','冻结并传输current Hub候选'),
        ('install','构建Hub、备份数据库并发布current'),
        ('reconcile','通过Hub确认停止、释放旧维护占用'),
        ('seal','封存回读；硬件发布仍待执行')]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--failure',type=Path,required=True)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    register(ROOT,out,'Hub维护交接 · 空闲X控制权修复','控制软件修复',
             [{'id':k,'label':v,'role':'test' if k=='tests' else 'deploy'} for k,v in PLAN],
             '保留X控制权栅栏；仅处理确认空闲的旧观测停止。无固件下载、无科学合格声明。',pid=os.getpid())
    frozen=fingerprint();atomic_json(out/'sources.json',frozen)
    done=[];phase='preflight'
    def save(**extra):
        atomic_json(out/'progress.json',dict(state='RUNNING',step=phase,pid=os.getpid(),
            completed_steps=[{'name':n,'returncode':0} for n in done],**extra))
    def command(args,cwd=ROOT):
        if fingerprint()!=frozen:raise RuntimeError('sources changed after submission')
        with (out/(phase+'.log')).open('a') as log:
            child=subprocess.Popen(args,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            save(child_pid=child.pid,healthy=True)
            rc=child.wait(timeout=14400)
        if rc:raise RuntimeError(f'{phase} returned {rc}')
    def event(value):
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps(value)+'\n')
    def quiet():
        x=fetch('http://192.168.100.162:8080/api/status')
        b=fetch('http://192.168.100.117:8010/api/v2/status')
        b=b.get('result',b)
        assert x['control_mode']=='managed' and x['state']=='idle' and x['running'] is False
        assert x['managed']['prepared'] is False and x['recording']['state']=='idle'
        assert x['recording']['writer_active'] is False and x['recording']['writer_queue_depth']==0
        assert b['streaming'] is False and b['dac']['enable_mask']==0
        return {'x':{k:x[k] for k in ('state','running','recording','observation_id','owner_generation')},
                'board':{'core_version':b['core_version'],'streaming':b['streaming'],'dac_enable_mask':0}}
    try:
        result=json.loads((a.failure/'result.json').read_text())
        receipt=json.loads((a.failure/'stop-reconciliation.json').read_text())
        assert result['status']=='FAIL' and result['failed_step']=='maintenance'
        assert receipt['status']=='FAILED' and 'owner fence rejected stale' in receipt['result']['message']
        obs=receipt['observation_id'];base='/api/v1/science/observations/'+obs
        cfg=json.loads((HUB/'science/qualification.example.json').read_text())
        client=HubClient(cfg,event);actual=client.call(base)
        assert actual['state']=='FAULT'
        before=quiet();assert int(before['x']['owner_generation'])>int(actual['owner_generation'])
        atomic_json(out/'before.json',before)
        remote='/var/cache/center-hub-candidate/'+out.name
        for phase,_ in PLAN:
            save()
            if phase=='tests':
                command(['cargo','test','-p','center-hub','--','--nocapture'],HUB)
                log=(out/'tests.log').read_text()
                assert 'idle_stop_preserves_newer_fence_only_with_complete_quiescent_readback ... ok' in log
            elif phase=='stage':
                command(ssh('root@192.168.99.119','test ! -e '+shlex.quote(remote)+' && mkdir -p '+shlex.quote(remote)))
                command(['rsync','-a',*['--exclude='+s for s in ('.git','target','build','node_modules','.venv-science','__pycache__')],str(HUB)+'/', 'root@192.168.99.119:'+remote+'/'])
            elif phase=='install':
                quiet()
                command(ssh('root@192.168.99.119',shlex.join(['bash',remote+'/deploy/install-hub.sh',remote,'/var/backups/center-hub/'+out.name])))
            elif phase=='reconcile':
                quiet();client=HubClient(cfg,event)
                # HTTP readiness precedes the processor WebSocket reconnect.
                # Poll reads only; never retry the stop mutation.
                deadline=time.monotonic()+120
                while True:
                    agents=client.call('/api/v1/agents')['items']
                    if any(v.get('node_id')==actual['agent_node_id'] and v.get('online') is True for v in agents):
                        break
                    if time.monotonic()>=deadline:raise RuntimeError('processor agent did not reconnect after Hub restart')
                    time.sleep(2)
                operation=str(uuid.uuid4());atomic_json(out/'stop-intent.json',{'operation_id':operation,'observation_id':obs})
                try:
                    client.call(base+'/actions/stop',{'operation_id':operation})
                except Exception:
                    atomic_json(out/'stop-reconciliation.json',client.call(base+'/operations/'+operation))
                    raise
                receipt=client.call(base+'/operations/'+operation)
                atomic_json(out/'stop-reconciliation.json',receipt)
                assert receipt['status']=='DONE' and receipt['result']['xengine']['already_idle'] is True
                assert client.call(base)['state']=='STOPPED'
            elif phase=='seal':
                after=quiet();atomic_json(out/'after.json',after)
                assert after['x']['owner_generation']==before['x']['owner_generation']
                assert after['x']['observation_id']==before['x']['observation_id']
                collectors=client.call('/api/v1/collectors')['items']
                assert next(c for c in collectors if c['id']==actual['collector_id'])['claimed_by'] is None
            done.append(phase)
        atomic_json(out/'result.json',{'status':'PASS','steps':[{'name':n,'returncode':0} for n in done],
            'scope':'Hub idle stop and ownership reconciliation only; new firmware handoff pending'})
        atomic_json(out/'progress.json',{'state':'PASS','step':phase,'pid':os.getpid(),'completed_steps':[{'name':n,'returncode':0} for n in done]})
    except BaseException as exc:
        atomic_json(out/'progress.json',{'state':'FAIL','step':phase,'pid':os.getpid(),'completed_steps':[{'name':n,'returncode':0} for n in done]})
        atomic_json(out/'result.json',{'status':'FAIL','failed_step':phase,'error':str(exc),
            'steps':[{'name':n,'returncode':0} for n in done]})
        raise
if __name__=='__main__':main()
