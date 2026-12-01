#!/usr/bin/env python3
"""Fail-stop F/Hub/X offline checks with a read-only task-page record.

Uses a separately provisioned test PostgreSQL instance, never the production DB.
Does not run Vivado, deploy services, touch the board, or start a receiver.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from python.t510_task_status import register,atomic_json

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    hub=ROOT.parent/'Center-HUB';x=ROOT.parent/'X-engine'
    env=os.environ.copy();env.update(CARGO_TERM_COLOR='never',SCIENCE_PYTHON=str(hub/'.venv-science/bin/python'),SCIENCE_MODEL=str(hub/'science/model.py'),
        T510_TEST_DATABASE_URL='postgres://runtime_test@127.0.0.1:15439/runtime_test',T510_INTERFEROMETER_CONTRACTS=str(out/'hub-contracts.json'))
    jobs=[
        ('hub-unit','Hub编译、事务及现有控制回归',hub,['cargo','test','-p','center-hub','--','--nocapture'],'rust'),
        ('hub-db','独立数据库＋模拟F/X：启停、续传、换目标、未知回包',hub,['cargo','test','-p','center-hub','database_and_device_peers_enforce_independent_lifecycle_and_unknown_writes','--','--ignored','--nocapture'],'rust'),
        ('sky-model','独立天文模型、关闭补偿与源不变',hub,[str(hub/'.venv-science/bin/python'),'-m','pytest','-q','science/tests/test_independent_model.py'],'pytest'),
        ('agent','Board Agent接口与工作进程回归',ROOT/'rust/t510_board_agent',['cargo','test','--lib'],'rust'),
        ('board-contract','F侧独立事务、时间及所有权合同',ROOT,[str(ROOT/'build/test-venv/bin/python'),'-m','pytest','-q','tests/test_t510_independent_control.py','tests/test_t510_independent_contract.py','tests/test_t510_science_control.py','tests/test_t510_science_bridge.py','tests/test_t510_science_worker.py'],'pytest'),
        ('hub-x-contract','X逐字段验证Hub实际导出的v6合同',x,['cargo','test','-p','xengine-live','accepts_contracts_exported_by_hub_runtime','--','--ignored','--nocapture'],'rust'),
        ('x-record','X完整记录、整数相关合同与排空回归',x,['cargo','test','-p','xengine-live','--lib'],'rust'),
        ('web-tests','现有Hub页面回归（新控制台尚待接线）',hub/'web',['npm','test','--','--reporter=dot'],'web'),
        ('web-build','现有Hub页面类型检查与构建',hub/'web',['npm','run','build'],'build'),
        ('test-db-stop','保留证据并关闭隔离测试数据库',ROOT,['ssh','-o','BatchMode=yes','-o','ConnectTimeout=6','root@192.168.99.119','docker stop centerhub-independent-test-20261126'],'cleanup'),
    ]
    register(ROOT,out,'Hub独立调度 · 三组件软件联动检查','软件联动',
        [{'id':name,'label':label,'role':'test' if kind!='cleanup' else 'cleanup'} for name,label,_,_,kind in jobs],
        '每项代表一组检查；使用隔离数据库、模拟Board Agent／X及实际跨仓库合同，不代表真实F-X、布线时序或实机资格。',pid=os.getpid())
    sources=[Path(__file__).resolve(),hub/'crates/center-hub/src/interferometer.rs',hub/'crates/center-hub/src/interferometer_runtime.rs',hub/'crates/center-hub/src/interferometer_runtime_tests.rs',hub/'crates/center-hub/src/main.rs',hub/'crates/center-hub/src/science.rs',hub/'crates/center-hub/migrations/0008_independent_sessions.sql',hub/'science/independent_model.py',x/'crates/xengine-live/src/managed.rs',ROOT/'python/t510_independent_control.py']
    hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources};atomic_json(out/'sources.json',hashes)
    steps=[];current=None
    try:
        for name,label,cwd,command,kind in jobs:
            current=name;atomic_json(out/'progress.json',{'state':'RUNNING','step':name,'completed_steps':steps,'pid':os.getpid()})
            print(label,flush=True)
            if any(hashlib.sha256(p.read_bytes()).hexdigest()!=hashes[str(p)] for p in sources):raise RuntimeError('sources changed after queue submission')
            started=time.monotonic()
            with (out/(name+'.log')).open('w') as log:
                result=subprocess.run(command,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
            text=(out/(name+'.log')).read_text(errors='replace');rc=result.returncode
            if rc==0 and kind=='rust' and not re.search(r'test result: ok\. [1-9][0-9]* passed',text):rc=1
            if rc==0 and kind=='pytest' and not re.search(r'[1-9][0-9]* passed',text):rc=1
            if rc==0 and kind=='web' and not re.search(r'[1-9][0-9]* passed',text):rc=1
            steps.append({'name':name,'returncode':rc,'duration_seconds':round(time.monotonic()-started,2)})
            if rc:raise RuntimeError(name+' failed; inspect '+str(out/(name+'.log')))
        result={'status':'PASS','steps':steps,'scope':'offline component checks and simulated device/isolated database lifecycle; no hardware qualification'}
    except Exception as exc:
        result={'status':'FAIL','steps':steps,'failed_step':current,'error':str(exc)}
        raise
    finally:
        atomic_json(out/'result.json',result);atomic_json(out/'progress.json',{'state':result['status'],'completed_steps':steps,'pid':os.getpid()})
    print(json.dumps(result),flush=True)

if __name__=='__main__':main()
