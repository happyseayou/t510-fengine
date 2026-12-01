#!/usr/bin/env python3
"""Bounded fail-stop tone RTL gate; no Vivado build or hardware access.

Run with the build venv containing numpy. --extended covers 512 clock beats
for all supported frequencies, IQ formats and marker states; no envelope,
source-ring or broadband gates are retained. No hardware or synthesis access.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def fingerprint():
    names = ["rtl/t510_dac_loopback_source.sv", "sim/tb_dac_packing.sv", "rtl/science_dac_source.sv", "rtl/science_source_controller.sv", "rtl/science_model_reader.sv",
             "rtl/science_timing_capture.sv", "rtl/t510_fengine_board_top.sv",
             "python/t510_science_source.py", "scripts/t510_science_source_check.py",
             "tests/test_t510_science_source.py", "sim/tb_science_dac_source.sv",
             "scripts/t510_source_guard_check.py",
             "scripts/t510_source_prewarm_netlist_check.py", "tests/test_t510_source_guard.py",
             "scripts/t510_source_phase_netlist_check.py", "scripts/t510_source_phase_netlist_check.tcl",

             "sim/tb_science_source_guards.sv", "sim/tb_science_source_controller.sv",
             "rtl/science_source_coefficients.json"]
    names += [str(p.relative_to(ROOT)) for p in sorted((ROOT / "rtl").glob("science_source_*.mem"))]
    hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(names)}
    return {"sha256": hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(), "files": hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--iverilog-base")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--fingerprint", action="store_true")
    args = parser.parse_args()
    frozen = fingerprint()
    if args.fingerprint:
        print(json.dumps(frozen, sort_keys=True))
        return 0
    evidence = args.output or ROOT / "build" / ("science-source-rtl-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    evidence.mkdir(parents=True, exist_ok=False)
    evidence = evidence.resolve()
    (evidence / "sources.json").write_text(json.dumps(frozen, indent=2) + "\n")
    status = {"status": "RUNNING", "pid": os.getpid(), "extended": args.extended,
              "source_sha256": frozen["sha256"], "steps": []}

    def save():
        temporary = evidence / "status.tmp"
        temporary.write_text(json.dumps(status, indent=2) + "\n")
        temporary.replace(evidence / "status.json")

    def run(name, command):
        if fingerprint() != frozen:
            raise RuntimeError("source changed during queue; evidence preserved")
        step = {"name": name, "command": [str(x) for x in command], "state": "running"}
        status["steps"].append(step)
        save()
        started = time.monotonic()
        with (evidence / (name + ".log")).open("w") as log:
            result = subprocess.run(step["command"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        step.update(state="passed" if result.returncode == 0 else "failed", returncode=result.returncode,
                    seconds=round(time.monotonic()-started, 3))
        save()
        if result.returncode:
            raise RuntimeError(f"{name} failed; see {evidence / (name + '.log')}")

    save()
    print(f"Source RTL queue started: {evidence}", flush=True)
    try:
        run("python-numerics", [sys.executable, "-m", "unittest", "tests.test_t510_science_source", "tests.test_t510_source_guard", "-v"])
        guard=[sys.executable,"scripts/t510_source_guard_check.py","--rtl","--output",evidence/"delay-guard",
               "--iverilog",args.iverilog,"--vvp",args.vvp]
        if args.iverilog_base:guard += ["--iverilog-base",args.iverilog_base]
        run("delay-guard",guard)
        from python.t510_science_source import source_error_budget, tone_quantization_gate
        for name, check in [("transfer-budget",source_error_budget),
                            ("tone-quantization",tone_quantization_gate)]:
            result=check()
            (evidence / (name+".json")).write_text(json.dumps(result,indent=2)+"\n")
            status["steps"].append({"name":name,"state":"passed" if result["pass_gate"] else "failed","result":result})
            save()
            if not result["pass_gate"]:
                raise RuntimeError(f"{name} failed; evidence preserved")
        compiler = [args.iverilog]
        if args.iverilog_base:
            compiler += ["-B", args.iverilog_base]
        for top, files in [
            ("tb_dac_packing", ["rtl/t510_dac_loopback_source.sv", "rtl/science_dac_source.sv", "sim/tb_dac_packing.sv"]),
            ("tb_science_dac_source", ["rtl/science_dac_source.sv", "sim/tb_science_dac_source.sv"]),
            ("tb_science_source_guards", ["rtl/science_dac_source.sv", "sim/tb_science_source_guards.sv"]),
            ("tb_science_source_controller", ["rtl/science_dac_source.sv", "rtl/science_model_reader.sv",
                                             "rtl/science_source_controller.sv", "sim/tb_science_source_controller.sv"]),
        ]:
            run("compile-" + top, compiler + ["-g2012", "-s", top, "-o", evidence / (top + ".vvp")] + files)
        run("dac-packing", [args.vvp, evidence / "tb_dac_packing.vvp"])
        run("guards", [args.vvp, evidence / "tb_science_source_guards.vvp"])
        run("controller", [args.vvp, evidence / "tb_science_source_controller.vvp"])
        run("controller-early-arm", [args.vvp, evidence / "tb_science_source_controller.vvp", "+EARLY_ARM"])
        from tests.test_t510_science_source import compare_rtl
        for frequency in range(3):
            for marker in (False,True):
                name=f"warm-zero-f{frequency}-marker{int(marker)}"
                output=evidence/(name+".txt")
                run(name,[args.vvp,evidence/"tb_science_dac_source.vvp",f"+OUTPUT={output}",
                    "+IQMODE=2",f"+FREQUENCY={frequency}",f"+MARKER={int(marker)}",
                    "+ZERO_MODEL=1","+CYCLES=96"])
                status['steps'][-1]['comparison']=compare_rtl(output,iq_mode=2,frequency=frequency,marker=marker,zero=True)
                save()
            for mode in (0,2,3):
                for marker in (False,True):
                    endpoints=not marker
                    name=f"tone-f{frequency}-iq{mode}-marker{int(marker)}"
                    output=evidence/(name+".txt")
                    run(name,[args.vvp,evidence/"tb_science_dac_source.vvp",f"+OUTPUT={output}",
                        f"+IQMODE={mode}",f"+FREQUENCY={frequency}",f"+MARKER={int(marker)}",
                        f"+ENDPOINTS={int(endpoints)}",f"+CYCLES={512 if args.extended else 96}"])
                    result=compare_rtl(output,iq_mode=mode,endpoints=endpoints,frequency=frequency,marker=marker)
                    (evidence/(name+"-comparison.json")).write_text(json.dumps(result,indent=2)+"\n")
                    status['steps'][-1]['comparison']=result;save()
        if fingerprint() != frozen:
            raise RuntimeError("source changed during queue; evidence preserved")
        status["status"] = "PASS"
    except Exception as exc:
        status.update(status="FAIL", error=str(exc))
        save()
        (evidence / "results.json").write_text(json.dumps(status, indent=2) + "\n")
        print(str(exc), file=sys.stderr)
        return 1
    save()
    (evidence / "results.json").write_text(json.dumps(status, indent=2) + "\n")
    print(f"Source RTL queue passed: {evidence}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
