#!/usr/bin/env python3
"""Check current Python defaults against the exact artifact, without hardware.

Import in an isolated interpreter so an already imported workspace module cannot
hide a missing/stale module in the package that is actually being installed.
"""
import ast
import argparse
import json
from pathlib import Path
import subprocess
import sys

PROBE = r'''
import inspect,json,sys
sys.path.insert(0,sys.argv[1])
from python import t510_control as ctrl,t510_scaling as scale,t510_gain as gain,t510_correction as corr
from python.t510_core_contract import CURRENT_CORE_VERSION,spec_contract
from python.t510_ref_watchdog import ReferenceWatchdog
values=dict(current=CURRENT_CORE_VERSION,controller=ctrl.EXPECTED_CORE_VERSION,
 controller_default=inspect.signature(ctrl.FEngineController).parameters['expected_core_version'].default,
 watchdog_default=inspect.signature(ReferenceWatchdog).parameters['expected_core_version'].default,
 scaling=scale.CURRENT_CORE_VERSION,gain=gain.CORE_VERSION,correction=corr.CORE_VERSION)
print(json.dumps(dict(versions=values,spec=spec_contract(CURRENT_CORE_VERSION))))
'''


def check(root, metadata):
    result = subprocess.run([sys.executable, "-I", "-c", PROBE, str(Path(root).resolve())],
                            text=True, capture_output=True, check=True)
    actual = json.loads(result.stdout)
    expected = int(metadata["core_version"], 16)
    mismatches = {name: hex(value) for name, value in actual["versions"].items() if value != expected}
    if mismatches:
        raise ValueError("Python current identity differs from artifact " + metadata["core_version"] + ": " + str(mismatches))
    if actual["spec"] != {"version": metadata["spec_header_version"], "header_bytes": metadata["spec_header_bytes"]}:
        raise ValueError("Python SPEC header contract differs from artifact")
    return {"status": "PASS", "core_version": metadata["core_version"], "python_root": str(Path(root).resolve()), **actual}


def validate_python_package(package):
    folder = package / "python"
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.ImportFrom):
                if node.level == 1:
                    names = [node.module.split(".")[0]] if node.module else [n.name for n in node.names]
                elif node.module == "python":
                    names = [n.name for n in node.names]
                elif node.module and node.module.startswith("python."):
                    names = [node.module.split(".")[1]]
            elif isinstance(node, ast.Import):
                names = [n.name.split(".")[1] for n in node.names if n.name.startswith("python.")]
            for name in names:
                if not (folder / (name + ".py")).is_file():
                    raise ValueError(f"packaged dependency missing: {path.name} requires {name}")
    for name in ("t510_independent_control", "t510_session", "t510_time_contract", "t510_routing"):
        if not (folder / (name + ".py")).is_file():
            raise ValueError("independent control dependency missing: " + name)
    if not (package / 'config/contracts/current.json').is_file():
        raise ValueError('component contract registry missing from package')


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--python-root", type=Path, required=True)
    p.add_argument("--metadata", type=Path, required=True)
    args = p.parse_args()
    validate_python_package(args.python_root)
    print(json.dumps(check(args.python_root, json.loads(args.metadata.read_text())), indent=2))
