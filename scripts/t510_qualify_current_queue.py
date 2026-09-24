#!/usr/bin/env python3
"""Package the current release, then qualify both reference sources in order."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]

def save(root: Path, value: dict) -> None:
    temporary = root / 'queue-state.tmp'
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')
    temporary.replace(root / 'queue-state.json')

def run(root: Path, reuse_onboard: tuple[Path, Path] | None = None) -> None:
    root.mkdir(parents=True, exist_ok=False)
    state = dict(status='RUNNING', phase='package_build', completed=[],
                 started_unix_s=time.time(), evidence_dir=str(root))
    save(root, state)
    env = dict(os.environ)
    # The lab default PYNQ image uses the public xilinx/xilinx credential.
    env.setdefault('PYNQ_SUDO_PASSWORD', 'xilinx')
    commands = [('package_build', ['bash', str(ROOT/'scripts/t510_publish_board.sh'), '--build-only'])]
    for reference in ('onboard_tcxo', 'external_10mhz'):
        argv = [sys.executable, str(ROOT/'scripts/t510_release_qualification.py'),
                '--reference', reference, '--package', str(ROOT/'build/board/latest/package'),
                '--evidence', str(root/reference), '--queue-id', root.name+'-'+reference]
        if reference == 'onboard_tcxo' and reuse_onboard is not None:
            argv.extend(['--reuse-discovery', str(reuse_onboard[0].resolve()),
                         '--reuse-fixed', str(reuse_onboard[1].resolve())])
        commands.append((reference, argv))
    try:
        for phase, argv in commands:
            state.update(phase=phase, updated_unix_s=time.time())
            save(root, state)
            with (root/f'{phase}.log').open('x') as log:
                completed = subprocess.run(argv, cwd=ROOT, env=env, stdout=log,
                                           stderr=subprocess.STDOUT)
            if completed.returncode:
                raise RuntimeError(f'{phase} returned {completed.returncode}; see {phase}.log')
            state['completed'].append(phase)
            save(root, state)
        state.update(status='PASS', phase='complete', finished_unix_s=time.time())
        save(root, state)
    except Exception as exc:
        state.update(status='FAIL', error=str(exc), traceback=traceback.format_exc(),
                     finished_unix_s=time.time())
        save(root, state)
        raise

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--reuse-onboard-discovery', type=Path)
    parser.add_argument('--reuse-onboard-fixed', type=Path)
    args = parser.parse_args()
    if bool(args.reuse_onboard_discovery) != bool(args.reuse_onboard_fixed):
        parser.error('both onboard reuse paths are required together')
    reuse = (args.reuse_onboard_discovery, args.reuse_onboard_fixed) if args.reuse_onboard_discovery else None
    run(args.evidence.resolve(), reuse)
