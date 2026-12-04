#!/usr/bin/env python3
"""One fail-stop offline queue for integrity RTL and real-XFFT qualification.

Only HDL simulation, software tests and official-model comparisons. No Vivado
project/build submission, board access, receiver startup or firmware deployment.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from python.t510_task_status import atomic_json, register
from scripts.t510_correction_real_ip_check import fingerprint, preflight, read_status, check_proof
from scripts.t510_correction_rtl_check import BENCHES


def sources():
    result = fingerprint()
    beamformer = ROOT.parent / "Beamformer"
    for name in ("src", "cuda", "vendor/spec", "Cargo.toml", "Cargo.lock", "build.rs"):
        item = beamformer / name
        for path in ([item] if item.is_file() else item.rglob("*") if item.exists() else []):
            if path.is_file():
                result[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    vivado = Path("/run/media/astrolab/data/xilinx-ep/Vivado/2022.2")
    ready = preflight(vivado, None, "qualification", "paused")
    plan = [
        {"id": "digital-rtl", "label": "完整数字RTL门禁：原队列及缺拍/首错/打包/逐样本回归", "role": "test"},
        {"id": "real-ip-qualification", "label": "三仓软件、独立RTL、真实XFFT两组及官方模型", "role": "test"},
    ]
    scope = {
        "hardware": False, "synthesis": False, "science_qualified": False,
        "digital_benches": BENCHES, "top_coefficient_load": "bus",
        "digital_auxiliary_checks": ["top-time-context", "top-coarse-context", "pfb-live-correction"],
        "real_ip": ready["cases"], "official_model_required": True,
        "automatic_continuation": True, "failure_policy": "stop_first_failure",
    }
    if args.plan:
        print(json.dumps({"status": "READY", "plan": plan, "scope": scope}, ensure_ascii=False))
        return 0
    out.mkdir(parents=True, exist_ok=False)
    register(ROOT, out, "多板完整性修复 · 完整离线验证", "RTL / real XFFT", plan, scope, pid=os.getpid())
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    frozen = sources()
    atomic_json(out / "sources.json", frozen)
    atomic_json(out / "preflight.json", ready)
    completed = []
    result = {"status": "FAIL", "hardware": False, "science_qualified": False}
    commands = [
        ("digital-rtl", [sys.executable, str(ROOT / "scripts/t510_correction_rtl_check.py"),
                         "--output", str(out / "digital"), "--top-load", "bus"]),
        ("real-ip-qualification", [sys.executable, str(ROOT / "scripts/t510_correction_real_ip_check.py"),
                                   "--proof", str(out / "digital"), "--output", str(out / "real-ip"),
                                   "--profile", "qualification"]),
    ]
    try:
        for step, command in commands:
            if sources() != frozen:
                raise RuntimeError("source changed after queue submission")
            progress = {"state": "RUNNING", "step": step, "completed_steps": completed}
            atomic_json(out / "progress.json", progress)
            print(step + " started", flush=True)
            with (out / (step + ".log")).open("w") as log:
                proc = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                        start_new_session=True)
                deadline = time.monotonic() + 8 * 3600
                try:
                    while proc.poll() is None:
                        if time.monotonic() >= deadline:
                            raise RuntimeError(step + " exceeded its bounded eight-hour deadline")
                        child_state = out / ("digital" if step == "digital-rtl" else "real-ip") / "queue-state.json"
                        if child_state.is_file():
                            progress["detail"] = json.loads(child_state.read_text()).get("phase")
                        atomic_json(out / "progress.json", progress)
                        time.sleep(2)
                finally:
                    if proc.poll() is None:
                        os.killpg(proc.pid, signal.SIGTERM)
                        try:
                            proc.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(proc.pid, signal.SIGKILL); proc.wait()
            if proc.returncode:
                completed.append({"name": step, "returncode": proc.returncode})
                raise RuntimeError(step + " failed; original logs retained")
            if step == "digital-rtl":
                check_proof(out / "digital", required_top_load="bus")
            elif read_status(out / "real-ip", "qualification") != "PASS":
                raise RuntimeError("real-IP queue did not produce complete qualification evidence")
            if sources() != frozen:
                raise RuntimeError("source changed during " + step)
            completed.append({"name": step, "returncode": 0})
            print(step + " PASS", flush=True)
        result["status"] = "PASS"
        result["numeric_qualification"] = "PASS"
    except Exception as error:
        result["error"] = str(error)
    finally:
        result["steps"] = completed
        atomic_json(out / "result.json", result)
    print(json.dumps(result), flush=True)
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
