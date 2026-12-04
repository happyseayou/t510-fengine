#!/usr/bin/env python3
"""Audit targeted structural proof for a diagnostic FPGA build, never release qualification."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.t510_timing_integrity_check import CASES

ERRORS = ("CHECK FAILED", "ERROR:", "FATAL:", "Fatal:")


def check(proof):
    proof = Path(proof).resolve()
    result = json.loads((proof / "result.json").read_text())
    expected = ["compile"] + [name + suffix for name in CASES for suffix in ("-elaborate", "-simulate")]
    steps = result.get("steps", [])
    if (result.get("status") != "PASS" or result.get("science_qualified") is not False
            or [s.get("name") for s in steps] != expected
            or any(s.get("returncode") != 0 for s in steps)):
        raise ValueError("complete diagnostic structural proof required")
    manifest = json.loads((proof / "sources.json").read_text())
    required = {str(p.relative_to(ROOT)) for p in (ROOT / "rtl").glob("*.sv")}
    required |= {str(p.relative_to(ROOT)) for p in (ROOT / "rtl").glob("*.v")}
    required |= {"sim/" + name + ".sv" for name in CASES}
    required |= {"sim/tb_axis_correction_descriptor_fifo.sv", "sim/tb_common.svh", "python/t510_task_status.py", "scripts/t510_timing_integrity_check.py"}
    if set(manifest) != required:
        raise ValueError("diagnostic source coverage differs from the current fast profile")
    for name, digest in manifest.items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("diagnostic proof source changed: " + name)
    for step in expected:
        text = (proof / (step + ".log")).read_text()
        if any(token in text for token in ERRORS):
            raise ValueError("diagnostic proof contains an error: " + step)
        if step.endswith("-simulate") and CASES[step.removesuffix("-simulate")] not in text:
            raise ValueError("missing diagnostic completion marker: " + step)
    return {
        "schema": "t510.integrity-diagnostic-proof.v1", "status": "PASS", "profile": "diagnostic",
        "structural_checks": len(CASES), "proof": str(proof),
        "numeric_qualified": False, "science_qualified": False, "release_qualified": False,
        "real_xfft_executed": False,
    }


def preflight(proof=None):
    vivado = Path("/run/media/astrolab/data/xilinx-ep/Vivado/2022.2")
    for name in ("xvlog", "xelab", "xsim"):
        if not (vivado / "bin" / name).is_file():
            raise ValueError("missing diagnostic simulation tool: " + name)
    result = check(proof) if proof else {
        "schema": "t510.integrity-diagnostic-proof.v1", "profile": "diagnostic",
        "structural_checks": len(CASES), "structural_pending": True,
        "numeric_qualified": False, "science_qualified": False, "release_qualified": False,
        "real_xfft_executed": False,
    }
    return {**result, "status": "READY"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--preflight", action="store_true")
    g.add_argument("--status", type=Path)
    p.add_argument("--proof", type=Path)
    p.add_argument("--fresh", action="store_true")
    a = p.parse_args()
    if a.preflight:
        if a.fresh == (a.proof is not None):
            p.error("select exactly one of --fresh and --proof")
        print(json.dumps(preflight(a.proof), sort_keys=True))
    else:
        path = a.status / "result.json"
        if not path.exists():
            print("RUNNING")
        elif json.loads(path.read_text()).get("status") == "FAIL":
            print("FAIL")
        else:
            check(a.status)
            print("PASS")


if __name__ == "__main__":
    main()
