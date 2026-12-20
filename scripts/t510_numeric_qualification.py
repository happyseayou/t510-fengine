#!/usr/bin/env python3
"""Qualify a reviewed GUI bitstream without rebuilding or accessing hardware.

The GUI owns export; this worker only reads its receipt. The existing numeric
runner owns the complete per-word AXI, three-repository, RTL and real-IP queue.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from python.t510_task_status import atomic_json, register
from scripts.t510_correction_real_ip_check import fingerprint, read_status, check_proof

PLAN = [
    {"id": "export", "label": "GUI导出与固件身份校验", "role": "check"},
    {"id": "qualification", "label": "正式数值资格：逐字AXI／三端软件／RTL／两组真实XFFT与官方模型", "role": "test"},
    {"id": "verify", "label": "复核完整证明、源码与固件SHA并封存", "role": "check"},
]
# Bookkeeping changes after successful routing do not alter the physical netlist.
POST_BUILD_ONLY = {
    "config/t510/current_build.json", "config/t510/current_release.json",
    "config/t510/config.example.json", "scripts/t510_numeric_qualification.py",
    "tests/test_t510_numeric_qualification.py",
}


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_source_binding(previous, current):
    changed = []
    for name in sorted(set(previous) | set(current)):
        if previous.get(name) == current.get(name):
            continue
        path = Path(name)
        relative = str(path.relative_to(ROOT)) if path.is_absolute() and path.is_relative_to(ROOT) else name
        if relative not in POST_BUILD_ONLY:
            raise ValueError("source changed after physical build: " + name)
        changed.append(name)
    return changed


def validate_build(build):
    result = json.loads((build / "result.json").read_text())
    expected = ["memory_synth", "real_ip", "synth", "opt", "place", "phys_opt", "route", "post_route", "bitstream"]
    if (result.get("status") != "BUILT_PENDING_REVIEW" or
            [s.get("name") for s in result.get("steps", [])] != expected or
            any(s.get("returncode") != 0 for s in result["steps"])):
        raise ValueError("GUI chain is not complete")
    review = json.loads((build / "review.json").read_text())
    if review.get("status") != "PHYSICAL_REVIEW_PASS" or not review.get("physical_sources_match_submission"):
        raise ValueError("physical review has not passed")
    artifacts = build / "final-artifacts"
    if (artifacts / "current_route_gate.txt").read_text().strip() != "PASS routing_errors 0":
        raise ValueError("illegal physical route")
    if not (artifacts / "current_pre_bitstream_gate.txt").read_text().startswith("PASS "):
        raise ValueError("exact pre-bitstream gate did not pass")
    for stage in ("placed", "route", "final"):
        if (artifacts / f"current_{stage}_cascade_drc.status").read_text().strip() != "PASS CASC-31 violations 0 waivers_disabled 1":
            raise ValueError("dedicated cascade gate did not pass")
    if sha(artifacts / "t510_fengine_board_top.bit") != review["bitstream_sha256"]:
        raise ValueError("reviewed bitstream changed")
    profile = json.loads((build / "preflight.json").read_text()).get("profile")
    changed = check_source_binding(json.loads((build / "sources.json").read_text()), fingerprint(profile))
    return review, changed


def validate_export(build, review):
    if (build / "export-state.txt").read_text().strip() != "PASS":
        raise ValueError("GUI export has not passed")
    overlay = ROOT / "build/vivado/latest/overlay"
    for name in ("t510_fengine.bit", "t510_fengine.hwh", "t510_fengine.tcl", "t510_fengine.manifest.txt"):
        if not (overlay / name).is_file() or (overlay / name).stat().st_size == 0:
            raise ValueError("export missing: " + name)
    if sha(overlay / "t510_fengine.bit") != review["bitstream_sha256"]:
        raise ValueError("exported bitstream differs from reviewed build")
    manifest = dict(line.split("=", 1) for line in (overlay / "t510_fengine.manifest.txt").read_text().splitlines() if "=" in line)
    if any(manifest.get(key) != str(review[key]) for key in ("core_version", "spec_header_version", "spec_header_bytes")):
        raise ValueError("export manifest has a different hardware/protocol identity")


def run(build, output, vivado, export_timeout):
    output.mkdir(parents=True, exist_ok=False)
    register(ROOT, output, "current固件 · 导出与正式数值资格", "发布前离线资格", PLAN,
             "不重复物理构建，不部署或操作板卡；正式逐字AXI、三仓软件、独立RTL、两组真实XFFT及官方模型；失败即停。",
             pid=os.getpid(), review_file="review.json")
    completed = []
    current = "export"

    def progress(detail):
        atomic_json(output / "progress.json", {"state": "RUNNING", "step": current,
                    "completed_steps": completed, "detail": detail, "pid": os.getpid()})

    def passed():
        completed.append({"name": current, "returncode": 0})

    try:
        progress("等待原GUI导出回执；不接管或查询Vivado")
        review, changed = validate_build(build)
        frozen = fingerprint()
        atomic_json(output / "sources.json", frozen)
        atomic_json(output / "review.json", {"status": "RUNNING", "build": str(build),
                    "bitstream_sha256": review["bitstream_sha256"], "post_build_bookkeeping_changes": changed,
                    "hardware_qualification": "pending"})
        deadline = time.monotonic() + export_timeout
        with (output / "export.log").open("w") as log:
            while True:
                receipt = build / "export-state.txt"
                state = receipt.read_text().strip() if receipt.exists() else "PENDING"
                if state == "PASS":
                    break
                if state.startswith("FAIL"):
                    raise RuntimeError("GUI export failed: " + state)
                if time.monotonic() >= deadline:
                    raise RuntimeError("GUI export receipt timed out; do not restart or take over the GUI")
                progress("原GUI正在加载布线网表并导出，回执=" + state)
                time.sleep(5)
            validate_export(build, review)
            log.write("PASS GUI export identity, bitstream SHA and required files\n")
        passed()
        current = "qualification"
        progress("启动完整正式数值队列，源文件已冻结")
        command = [sys.executable, str(ROOT / "scripts/t510_correction_real_ip_check.py"),
                   "--output", str(output / "verification"), "--run-digital", "--profile", "qualification",
                   "--vivado", str(vivado)]
        atomic_json(output / "command.json", {"argv": command})
        with (output / "qualification.log").open("w") as log:
            child = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            while child.poll() is None:
                state_path = output / "verification/queue-state.json"
                try:
                    state = json.loads(state_path.read_text())
                    detail = "正式数值资格 · " + state["phase"]
                    digital = output / "verification/digital/queue-state.json"
                    if state["phase"] == "digital-rtl" and digital.exists():
                        detail += " · " + str(json.loads(digital.read_text()).get("phase", ""))
                except (OSError, ValueError, KeyError):
                    detail = "正式数值队列启动中，详见qualification日志"
                progress(detail)
                time.sleep(5)
            if child.returncode:
                raise RuntimeError(f"formal numeric queue returned {child.returncode}; see qualification.log and verification/queue-state.json")
        if read_status(output / "verification", "qualification") != "PASS":
            raise RuntimeError("formal numeric proof is not complete PASS")
        passed()
        current = "verify"
        progress("复核正式逐字AXI范围、两组真实IP完成标志和不可变源码／固件")
        if fingerprint() != frozen:
            raise RuntimeError("sources changed during qualification")
        check_proof(output / "verification/digital", required_top_load="bus")
        validate_export(build, review)
        with (output / "verify.log").open("w") as log:
            log.write("PASS formal proof profile, per-word AXI, immutable source and bitstream SHA\n")
        passed()
        atomic_json(output / "review.json", {"status": "PASS", "scope": "formal offline numeric qualification only",
                    "build": str(build), "verification": str(output / "verification"),
                    "bitstream_sha256": review["bitstream_sha256"], "hardware_qualification": "pending"})
        atomic_json(output / "result.json", {"status": "PASS", "steps": completed,
                    "scope": "export and formal numeric proof; deployment and hardware qualification pending"})
    except BaseException as exc:
        atomic_json(output / "result.json", {"status": "FAIL", "steps": completed,
                    "failed_step": current, "error": str(exc), "traceback": traceback.format_exc()})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--vivado", type=Path, default=Path("/run/media/astrolab/data/xilinx-ep/Vivado/2022.2"))
    parser.add_argument("--export-timeout", type=float, default=1800)
    args = parser.parse_args()
    run(args.build.resolve(), args.output.resolve(), args.vivado.resolve(), args.export_timeout)
