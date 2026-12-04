#!/usr/bin/env python3
"""Sequential current-firmware external-reference MTS queue, never retries.

This queue qualifies MTS only. It neither starts a receiver nor claims common
time or F/FX/FB science qualification. Caller must release Hub ownership first.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from python.t510_task_status import atomic_json, register


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--directory', type=Path, required=True)
    p.add_argument('--package', type=Path, default=ROOT/'build/board/latest/package')
    p.add_argument('--boards', type=Path, required=True, help='JSON list: id, ssh, agent_url')
    p.add_argument('--run', action='store_true')
    a = p.parse_args()
    boards = json.loads(a.boards.read_text())
    assert boards and len({b['id'] for b in boards}) == len(boards)
    plan = [{'id': 'board-'+str(b['id']), 'label': 'Board '+str(b['id'])+' external MTS 40+40', 'role': 'test'} for b in boards]
    out = a.directory.resolve()
    if not a.run:
        out.mkdir(parents=True, exist_ok=False)
        atomic_json(out/'boards.json', boards)
        # Freeze the runner and reusable queue implementation before submission.
        shutil.copy2(__file__, out/'runner.py')
        shutil.copy2(ROOT/'scripts/t510_release_qualification.py', out/'qualification.py')
        # qualification.py derives ROOT from its location, so run the frozen
        # module with an explicit repository root through the worker below.
        for b in boards:
            shutil.copytree(a.package, out/('package-'+str(b['id'])))
        atomic_json(out/'sources.json', {name: hashlib.sha256((out/name).read_bytes()).hexdigest() for name in ['runner.py','qualification.py']})
        with (out/'queue.log').open('x') as log:
            child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--run', '--directory', str(out), '--boards', str(out/'boards.json')], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        register(ROOT, out, 'Two-board external-reference MTS', 'qualification', plan,
                 'MTS only; no transport, common time or science qualification', pid=child.pid)
        print(json.dumps({'pid':child.pid,'directory':str(out),'task_url':'http://192.168.100.192:8090/'}))
        return
    completed=[];step=None
    with (ROOT/'build/external-reference-qualification.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            for b,step in zip(boards,plan):
                atomic_json(out/'progress.json',{'state':'RUNNING','step':step['id'],'completed_steps':completed})
                package=out/('package-'+str(b['id']))
                evidence=out/step['id']
                env=dict(os.environ)
                # Public default for the explicitly documented laboratory image.
                env.setdefault('PYNQ_SUDO_PASSWORD','xilinx')
                code="import runpy,sys; n=runpy.run_path(sys.argv.pop(1)); n['main'].__globals__['ROOT']=__import__('pathlib').Path(sys.argv.pop(1)); n['main']()"
                argv=[sys.executable,'-c',code,str(out/'qualification.py'),str(ROOT),'--reference','external_10mhz','--mts-only','--package',str(package),'--evidence',str(evidence),'--queue-id',out.name+'-'+str(b['id']),'--board-ssh',b['ssh'],'--agent-base',b['agent_url']]
                with (out/(step['id']+'.log')).open('x') as log:
                    result=subprocess.run(argv,stdout=log,stderr=subprocess.STDOUT,env=env)
                state=json.loads((evidence/'queue-state.json').read_text())
                if result.returncode or state['status']!='PASS':
                    raise RuntimeError(f"{step['id']} failed: {state.get('error','see log')}")
                completed.append({'name':step['id'],'returncode':0})
            atomic_json(out/'result.json',{'status':'PASS','steps':completed,'scope':'external reference MTS only','science_qualified':False})
        except BaseException as e:
            atomic_json(out/'result.json',{'status':'FAIL','steps':completed,'failed_step':step['id'] if step else 'preflight','error':str(e),'science_qualified':False})
            raise


if __name__=='__main__':
    main()
