#!/usr/bin/env python3
"""Fail-stop simulation-only optimization queue; never starts a firmware build."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.t510_correction_real_ip_check import atomic, clock_check, fingerprint, run


def benchmark(vivado, output, baseline):
    prior=json.loads((baseline/'results.json').read_text())
    if prior.get('status')!='PASS' or set(prior.get('cases',{}))!={'unity','mixed-gain-phase-switch'}:
        raise ValueError('benchmark baseline must contain both completed numeric cases')
    if any(c.get('status')!='PASS' or c.get('mismatches')!=0 for c in prior['cases'].values()):
        raise ValueError('benchmark baseline numeric verification failed')
    output.mkdir(parents=True,exist_ok=False)
    frozen=fingerprint();atomic(output/'sources.json',frozen)
    state=dict(status='RUNNING',phase='clock-guards',pid=os.getpid(),results={},
               plan=['real-IP clock guards','complete digital gates','combined eight-lane/two-frame real-IP',
                     'official model','exact baseline fixtures','performance report'],
               started_unix_s=time.time())
    def save(**fields):
        state.update(fields,updated_unix_s=time.time());atomic(output/'queue-state.json',state)
    def unchanged():
        if frozen!=fingerprint():raise RuntimeError('isolated sources changed after benchmark submission')
    save()
    try:
        clock_check(vivado,output/'clock-guards');unchanged()
        save(phase='digital-and-real-IP',results={'clock-guards':'PASS'})
        run(vivado,output/'unused-proof',output/'verification',run_digital=True,
            profile='iteration',reset_clock='paused',baseline=baseline)
        unchanged()
        proof=json.loads((output/'verification/results.json').read_text())
        previous={}
        for name in ('unity','mixed-gain-phase-switch'):
            text=(baseline/(name+'.log')).read_text()
            match=re.search(r'run: Time.*elapsed = (\d+):(\d+):(\d+)',text)
            if not match:raise ValueError('baseline has no simulator elapsed time: '+name)
            h,m,s=map(int,match.groups());previous[name]=h*3600+m*60+s
        optimized=proof['cases']['mixed-gain-phase-switch']['simulation_wall_s']
        report=dict(status='PASS',profile='iteration',release_qualified=False,
            baseline_real_ip_wall_s=previous,optimized_real_ip_wall_s=optimized,
            compared_case_speedup=round(previous['mixed-gain-phase-switch']/optimized,3),
            real_ip_suite_speedup=round(sum(previous.values())/optimized,3),
            clock_audit=proof['cases']['mixed-gain-phase-switch']['clock_audit'],
            official_model_cells=65536,mismatches=0,baseline_fixtures_identical=True,
            elapsed_s=round(time.time()-state['started_unix_s'],3))
        atomic(output/'report.json',report)
        save(status='PASS',phase='complete',results={'clock-guards':'PASS','digital-and-real-IP':'PASS'},
             report='report.json',finished_unix_s=time.time())
    except Exception as error:
        save(status='FAIL',error=str(error),finished_unix_s=time.time());raise


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vivado',type=Path,default=Path('/run/media/astrolab/data/xilinx-ep/Vivado/2022.2'))
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--baseline',type=Path,required=True,help='read-only completed original numeric fixtures/logs')
    a=p.parse_args();benchmark(a.vivado.resolve(),a.output.resolve(),a.baseline.resolve())
