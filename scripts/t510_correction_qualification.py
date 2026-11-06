#!/usr/bin/env python3
"""Submit TCXO release qualification followed by fixed-correction tone acceptance.

Install the current receiver first. This queue owns every board-side phase,
stops on failure, and preserves evidence. Manual panel acceptance remains a
separate human check; external-reference qualification remains pending.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.t510_correction_verify import Campaign, PROOF_CHECKS
from scripts.t510_release_qualification import QualificationQueue, atomic_json


class Queue:
    def __init__(self,args):
        self.args=args
        self.evidence=args.evidence.resolve()
        self.qualification=QualificationQueue(argparse.Namespace(
            reference='onboard_tcxo',package=args.package,evidence=self.evidence/'qualification',
            queue_id=args.queue_id,board_ssh=args.board_ssh,receiver_ssh=args.receiver_ssh,
            agent_base=args.agent_url,reuse_discovery=getattr(args,'reuse_discovery',None),
            reuse_fixed=getattr(args,'reuse_fixed',None),reuse_matrix_dir=None))
        self.campaign=Campaign(argparse.Namespace(
            output=self.evidence/'tone',digital_results=args.digital_results,
            configure=args.package/'config/qualification-template.json',board_id=1,
            agent_url=args.agent_url,receiver_url=args.receiver_url))
        self.state=dict(format='T510_CORRECTION_QUALIFICATION_V1',status='ARMED',pid=os.getpid(),
            phases=['onboard_tcxo_release_qualification','correction_tone_320_160'],completed=[],
            manual_panel='pending',external_10mhz='pending',automatic_continuation_armed=True)

    def save(self,**changes):
        self.state.update(changes,updated_unix_ns=time.time_ns())
        atomic_json(self.evidence/'queue-state.json',self.state)

    def plan(self):
        proof=json.loads(self.args.digital_results.read_text())
        if any(proof.get(k)!='PASS' for k in PROOF_CHECKS):
            raise RuntimeError('all digital gates must pass before hardware qualification')
        qualification=self.qualification.plan()
        reused=self.qualification.validated_reuse_discovery()
        fixed=self.qualification.validated_reuse_fixed(reused)
        return dict(status='PLAN_PASS',qualification=qualification,
            reuse_discovery=str(reused[0]) if reused else None,reuse_fixed=str(fixed[0]) if fixed else None,
            tone=dict(rates=[320,160],baseline_seconds=2,repetitions=3,steps_per_rate=6),
            manual_panel='pending',external_10mhz='pending')

    def run(self):
        self.plan()
        self.evidence.mkdir(parents=True,exist_ok=False)
        self.save(status='RUNNING',phase='onboard_tcxo_release_qualification')
        try:
            self.qualification.run()
            self.state['completed'].append('onboard_tcxo_release_qualification')
            self.save(phase='correction_tone_320_160')
            self.campaign.run()
            self.state['completed'].append('correction_tone_320_160')
            self.save(status='PASS',phase='complete',automatic_continuation_armed=False)
        except Exception as exc:
            cleanup=[]
            # Qualification performs its own fail-stop. After it passes, reuse
            # its verified stop/mute path for a tone acceptance failure.
            if self.state['phase']=='correction_tone_320_160':
                cleanup=self.qualification.safe_failure()
            self.save(status='FAIL',error=str(exc),traceback=traceback.format_exc(),
                cleanup_errors=cleanup,automatic_continuation_armed=False)
            raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--package',type=Path,default=ROOT/'build/board/latest/package')
    p.add_argument('--digital-results',type=Path,required=True)
    p.add_argument('--evidence',type=Path,required=True)
    p.add_argument('--queue-id',default=time.strftime('correction-%Y%m%dT%H%M%SZ',time.gmtime()))
    p.add_argument('--board-ssh',default='xilinx@192.168.100.117')
    p.add_argument('--receiver-ssh',default='astrolab@192.168.100.162')
    p.add_argument('--agent-url',default='http://192.168.100.117:8010')
    p.add_argument('--receiver-url',default='http://192.168.100.162:8089')
    p.add_argument('--reuse-discovery',type=Path,help='reuse validated matching discovery 40/40 evidence')
    p.add_argument('--reuse-fixed',type=Path,help='reuse validated matching fixed 40/40 evidence')
    p.add_argument('--plan',action='store_true')
    args=p.parse_args()
    if not args.queue_id or not all(c.isalnum() or c in '-_' for c in args.queue_id):
        p.error('queue id may contain only letters, digits, dash, underscore')
    queue=Queue(args)
    if args.plan:print(json.dumps(queue.plan(),indent=2))
    else:
        if not os.environ.get('PYNQ_SUDO_PASSWORD'):p.error('PYNQ_SUDO_PASSWORD is required')
        queue.run()


if __name__=='__main__':main()
