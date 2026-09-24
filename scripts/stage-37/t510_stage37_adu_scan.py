#!/usr/bin/env python3
"""Fail-closed Stage 37 eight-load gain/ADU scan on the receiver host.

Run with the receiver analysis venv. The operator must first confirm eight
independent 50-ohm ADC loads. No historical reading is treated as a live datum.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "stage-35"))
sys.path.insert(0, str(HERE.parent / "stage-36"))
import t510_stage35_s2_queue as base  # noqa: E402
from t510_stage36_short_gate import spec_stats, time_stats  # noqa: E402

CORE = "0x00010037"
BIT_SHA256 = "df290a2bc1cb1ec2bbd486c2f5364e31c11b907b48e46e9926f6abdffc464e12"
NORMAL_GAINS = (1.0, 0.5, 1.2, 2.0, 4.0)
BOUNDARY_GAINS = (1 / 16, 16.0)
BOARD_ERRORS = ("rfdc_dropped", "science_dropped_beats", "spec_dropped", "time_dropped",
                "tx_frames_dropped", "tx_route_error", "tx_route_miss")
RECEIVER_ERRORS = ("kernel_drops", "ring_drops", "worker_ring_drops", "app_drops",
                   "parse_errors", "seq_gaps", "frame_gaps", "sample0_gaps",
                   "spec_seq_gaps", "spec_frame_gaps")
CHANNELIZER_ERRORS = ("overflow_count", "data_halt_count", "xfft_event_count",
                      "fir_saturation_count", "xfft_tlast_unexpected_count",
                      "xfft_tlast_missing_count", "xfft_fft_overflow_count",
                      "xfft_data_out_halt_count", "xfft_status_halt_count",
                      "capture_backpressure_count", "frame_sample0_overflow_count",
                      "coefficient_error_count")


def code(value: float) -> int:
    """Positive Q5.12 midpoint-up quantization, matching the API contract."""
    return int(value * 4096 + 0.5)


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for part in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def delta_errors(left: dict, right: dict, keys: tuple[str, ...], prefix: str) -> list[str]:
    errors = []
    for key in keys:
        before = int(left.get(key, 0) or 0)
        after = int(right.get(key, 0) or 0)
        if before != after:
            errors.append(f"{prefix}.{key} delta={after-before}")
    return errors


def rows_for(result: dict, mode: str) -> list[list[float]]:
    return result["std_iq"] if mode == "time_only" else result["median_std_iq_by_adc"]


def proposed_codes(baseline: dict) -> tuple[list[int], list[int]]:
    codes = []
    for mode in ("time_only", "spec_only"):
        values = rows_for(baseline[mode]["measurement"], mode)
        group = []
        for i, q in values:
            if i <= 0 or q <= 0:
                raise RuntimeError("baseline I/Q sigma must be positive")
            target = 10.0 / ((i + q) / 2.0)
            group.append(max(256, min(65536, code(target))))
        codes.append(group)
    return codes[0], codes[1]


class Scan:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.root = args.output.resolve()
        self.template = json.loads(args.template.read_text())
        self.catalog = json.loads(args.catalog.read_text())["bitstreams"][0]
        self.state = {
            "format": "T510_GAIN_ADU_SCAN_V1", "status": "armed",
            "physical_input": "eight_independent_50ohm_operator_confirmed",
            "sample_rate_msps": 320, "center_mhz": 200.0,
            "clock_reference": "onboard_tcxo", "dac_enable_mask": 0,
            "bitstream_sha256": BIT_SHA256, "core_version": CORE,
            "phases": [{"label": str(g), "status": "pending"} for g in NORMAL_GAINS + BOUNDARY_GAINS]
                      + [{"label": "adaptive", "status": "pending"}],
            "created_unix_ms": base.unix_ms(),
        }
        self.owns = False
        self.clock_ready = False

    def save(self) -> None:
        self.state["updated_unix_ms"] = base.unix_ms()
        base.write_json_atomic(self.root / "state.json", self.state)

    def board(self, path: str = "/api/v2/status", *, body: dict | None = None,
              timeout: float = 60) -> dict:
        return base.http_json(self.args.agent_base + path,
                              method="GET" if body is None else "POST",
                              body=body, timeout=timeout)

    def receiver(self, path: str = "/api/state", *, body: dict | None = None,
                 timeout: float = 60) -> dict:
        return base.http_json(self.args.receiver_base + path,
                              method="GET" if body is None else "POST",
                              body=body, timeout=timeout)

    def verify_board(self, snapshot: dict, *, mode: str | None = None) -> None:
        errors = []
        if snapshot.get("core_version") != CORE:
            errors.append("core version")
        if int(snapshot.get("board_id", -1)) != 1:
            errors.append("board ID")
        if snapshot.get("clock", {}).get("clock_reference") != "onboard_tcxo":
            errors.append("clock reference")
        if snapshot.get("clock", {}).get("pll1_lock") != 1 or snapshot.get("clock", {}).get("pll2_lock") != 1:
            errors.append("clock PLL lock")
        profile = snapshot.get("profile", {})
        if int(profile.get("sample_rate_msps", -1)) != 320:
            errors.append("sample rate")
        if mode is not None and profile.get("mode") != mode:
            errors.append("output mode")
        if abs(float(profile.get("center_mhz", 0)) - 200.0) > 1e-6:
            errors.append("center frequency")
        if snapshot.get("dac", {}).get("enable_mask") != 0:
            errors.append("DAC not muted")
        gain = snapshot.get("gain", {})
        if gain.get("valid") is not True or gain.get("state") != "VALID":
            errors.append("gain invalid")
        scaling = snapshot.get("digital_scaling", {})
        if scaling.get("ok") is not True or scaling.get("core_version") != CORE:
            errors.append("digital scaling invalid")
        if scaling.get("pfb_output_shift") != 16 or scaling.get("fft_shift") != 0x556:
            errors.append("PFB/FFT scale")
        if snapshot.get("error_flags"):
            errors.append("FPGA error flags")
        if errors:
            raise RuntimeError(f"board identity failed: {errors}")

    def preflight(self) -> None:
        if self.catalog.get("sha256") != BIT_SHA256 or self.catalog.get("core_version") != CORE:
            raise RuntimeError("current catalog does not match verified bitstream/core")
        if self.catalog.get("mts_qualifications", {}).get("onboard_tcxo", {}).get("status") != "qualified":
            raise RuntimeError("onboard TCXO catalog is not qualified")
        status = self.board()
        if status.get("streaming") or status.get("dac", {}).get("enable_mask") != 0:
            raise RuntimeError("board must be stopped and DAC muted before scan")
        clock = status.get("clock", {})
        if (clock.get("clock_reference") != "onboard_tcxo" or
                clock.get("pll1_lock") != 1 or clock.get("pll2_lock") != 1):
            raise RuntimeError("onboard TCXO must be selected and locked before clock-preserving scan")
        self.clock_ready = True
        for name in ("time", "autocorrelation", "crosscorrelation"):
            task = self.receiver(f"/api/measure/{name}/status")
            if task.get("status") in ("armed", "running", "draining"):
                raise RuntimeError(f"receiver {name} task active")
        stats = self.receiver().get("stats", {})
        if stats.get("packets_per_sec", 0) > 0.5:
            raise RuntimeError("receiver is still receiving samples")
        self.state["board_before"] = status
        self.state["receiver_before"] = {k: stats.get(k) for k in ("interface", "backend", "worker_count")}
        self.save()

    def configure(self, mode: str) -> dict:
        if not self.clock_ready:
            raise RuntimeError("onboard clock preflight is required before configure")
        self.receiver("/api/config", body={
            "sample_rate_msps": 320, "output_mode": mode, "center_mhz": 200.0,
            "expected_mhz": 200.0, "dac_mhz": 200.0,
            "target_mhz_by_channel": [200.0] * 8, "channel_mask": 255, "paused": False,
        })
        body = copy.deepcopy(self.template)
        body.update(board_id=1, bitstream_id="fengine-current",
                    clock_reference="onboard_tcxo",
                    profile={"sample_rate_msps": 320, "mode": mode, "center_mhz": 200.0},
                    update_mode="clock_preserving",
                    receiver_stream_accepting=False)
        enabled = "TIME" if mode == "time_only" else "SPEC"
        for endpoint in body["endpoints"]:
            endpoint["enabled"] = endpoint["stream"] == enabled
        self.owns = True
        configured = self.board("/api/v2/configure", body=body, timeout=300)
        if configured.get("bitstream", {}).get("sha256") != BIT_SHA256:
            raise RuntimeError("configured bitstream SHA256 mismatch")
        self.verify_board(self.board(), mode=mode)
        return configured

    def force_stop_and_mute(self) -> dict:
        """Recover even when a failed CONFIGURE left the DAC default mask set."""
        source = (
            "from python.t510_control import FEngineController; "
            "c=FEngineController('/opt/t510-agent/current/overlay/t510_fengine.bit'); "
            "c.connect(download=False); x=c.require_core(); x.stop(); "
            "x.set_dac_enable_mask(0); s=x.read_status(); d=x.read_dac_channels(); "
            "assert not s['streaming'] and d['enable_mask']==0; "
            "print('STOPPED_DAC_MUTED')"
        )
        command = ["sudo", "-S", "-p", "", "env", "XILINX_XRT=/usr",
                   "PYTHONPATH=/opt/t510-agent/current",
                   "/usr/local/share/pynq-venv/bin/python3", "-c", source]
        completed = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
             self.args.board_ssh, shlex.join(command)],
            input=os.environ.get("PYNQ_SUDO_PASSWORD", "xilinx") + "\n",
            capture_output=True, text=True, timeout=90,
        )
        if completed.returncode or "STOPPED_DAC_MUTED" not in completed.stdout:
            raise RuntimeError(f"hardware STOP/mute failed: {completed.stderr or completed.stdout}")
        return {"verified": True, "board_ssh": self.args.board_ssh}

    def apply_gain(self, time_codes: list[int], spec_codes: list[int]) -> dict:
        channels = [{"adc": adc, "time_gain": time_codes[adc] / 4096,
                     "spec_gain": spec_codes[adc] / 4096, "dsa_db": 0}
                    for adc in range(8)]
        applied = self.board("/api/v2/gain", body={"expected_board_id": 1,
            "receiver_stream_accepting": False, "channels": channels})
        actual = self.board("/api/v2/gain")
        if actual.get("valid") is not True:
            raise RuntimeError("gain transaction not valid after apply")
        for adc, row in enumerate(actual.get("channels", [])):
            if row.get("adc") != adc or row.get("time_code") != time_codes[adc] or row.get("spec_code") != spec_codes[adc] or row.get("dsa_db") != 0:
                raise RuntimeError(f"gain readback mismatch ADC{adc}")
        if len(actual.get("channels", [])) != 8:
            raise RuntimeError("gain readback missing channels")
        return {"applied": applied, "readback": actual}

    def capture(self, label: str, mode: str, time_codes: list[int], spec_codes: list[int]) -> dict:
        tag = "time" if mode == "time_only" else "spec"
        phase_dir = self.root / label / tag
        phase_dir.mkdir(parents=True, exist_ok=False)
        row: dict = {"mode": mode, "requested_time_codes": time_codes,
                     "requested_spec_codes": spec_codes, "status": "configuring"}
        base.write_json_atomic(phase_dir / "state.json", row)
        row["configure"] = self.configure(mode)
        row["gain_apply"] = self.apply_gain(time_codes, spec_codes)
        idle = self.board(); self.verify_board(idle, mode=mode)
        if idle.get("streaming"):
            raise RuntimeError("board started before explicit START")
        row["idle"] = idle
        base.write_json_atomic(phase_dir / "state.json", row)
        pre_receiver = self.receiver()
        self.board("/api/v2/start", body={"expected_board_id": 1}, timeout=30)
        time.sleep(3)
        before = self.board(); before_rx = self.receiver()
        self.verify_board(before, mode=mode)
        if not before.get("streaming"):
            raise RuntimeError("board not streaming after START")
        row.update(status="capturing", board_before=before,
                   receiver_before=before_rx, receiver_prestart=pre_receiver)
        base.write_json_atomic(phase_dir / "state.json", row)
        raw = phase_dir / "raw.pcap"
        request = ({"packets_per_block": 8192, "include_time": True, "time_only": True}
                   if mode == "time_only" else
                   {"packets_per_block": 4098, "include_time": False, "time_only": False})
        row["capture"] = base.http_to_new_file(
            self.args.receiver_base + "/api/capture/spec-pcap", raw, body=request, timeout=300)
        after = self.board(); after_rx = self.receiver()
        self.board("/api/v2/stop", body={"reason": "stage37_gain_scan"}, timeout=30)
        stopped = self.board()
        if stopped.get("streaming"):
            raise RuntimeError("board still streaming after STOP")
        self.verify_board(after, mode=mode)
        if before.get("digital_scaling") != after.get("digital_scaling"):
            raise RuntimeError("digital scale drift during capture")
        if before.get("gain", {}).get("configuration_sha256") != after.get("gain", {}).get("configuration_sha256"):
            raise RuntimeError("gain configuration drift during capture")
        errors = delta_errors(before.get("counters", {}), after.get("counters", {}), BOARD_ERRORS, "board")
        errors += delta_errors(before.get("channelizer", {}), after.get("channelizer", {}), CHANNELIZER_ERRORS, "channelizer")
        errors += delta_errors(before_rx.get("stats", {}), after_rx.get("stats", {}), RECEIVER_ERRORS, "receiver")
        if errors:
            raise RuntimeError(f"capture integrity errors: {errors}")
        result = time_stats(raw) if mode == "time_only" else spec_stats(raw, phase_dir)
        row.update(status="PASS", board_after=after, receiver_after=after_rx,
                   board_stopped=stopped, measurement=result, raw_sha256=sha256(raw),
                   raw_bytes=raw.stat().st_size, integrity_errors=errors)
        base.write_json_atomic(phase_dir / "state.json", row)
        return row

    def run_pair(self, label: str, time_codes: list[int], spec_codes: list[int]) -> dict:
        pair = {"label": label, "time_codes": time_codes, "spec_codes": spec_codes,
                "status": "running"}
        for mode in ("time_only", "spec_only"):
            pair[mode] = self.capture(label, mode, time_codes, spec_codes)
            self.state["current_mode"] = mode
            self.save()
        pair["status"] = "PASS"
        return pair

    def summary(self) -> dict:
        baseline = self.state["results"]["1.0"]
        rows = []
        for label, result in self.state["results"].items():
            for mode in ("time_only", "spec_only"):
                measurement = result[mode]["measurement"]
                values = rows_for(measurement, mode)
                reference = rows_for(baseline[mode]["measurement"], mode)
                for adc, (i, q) in enumerate(values):
                    gain_code = result["time_codes" if mode == "time_only" else "spec_codes"][adc]
                    ratio = gain_code / 4096
                    predicted = [v * ratio for v in reference[adc]]
                    row = {"setting": label, "mode": mode, "adc": adc,
                           "actual_gain": ratio, "std_i_adu": i, "std_q_adu": q,
                           "predicted_i_adu": predicted[0], "predicted_q_adu": predicted[1],
                           "prediction_error_i_adu": i - predicted[0],
                           "prediction_error_q_adu": q - predicted[1],
                           "iq_target_pass": 8 <= i <= 12 and 8 <= q <= 12}
                    if mode == "spec_only":
                        row["selected_bins"] = {key: value[adc]
                                                for key, value in measurement["selected_bins"].items()}
                        row["selected_bins_target_pass"] = all(
                            8 <= x <= 12 for pair in row["selected_bins"].values() for x in pair)
                    gain_before = result[mode]["board_before"]["gain"]["saturation"]
                    gain_after = result[mode]["board_after"]["gain"]["saturation"]
                    kind = "time" if mode == "time_only" else "spec"
                    row["saturation_components"] = (int(gain_after[kind][adc]) -
                                                    int(gain_before[kind][adc]))
                    rows.append(row)
        return {"format": "T510_GAIN_ADU_TABLE_V1", "rows": rows,
                "baseline": "live 1x measurement under confirmed eight independent 50-ohm loads",
                "normal_settings": list(NORMAL_GAINS), "boundary_settings": list(BOUNDARY_GAINS),
                "complete": True}

    def run(self) -> None:
        self.root.mkdir(parents=True, exist_ok=False)
        self.save()
        error = None
        try:
            self.preflight()
            self.state["status"] = "running"; self.state["results"] = {}; self.save()
            for index, gain in enumerate(NORMAL_GAINS + BOUNDARY_GAINS):
                label = str(gain)
                self.state["current_setting"] = label
                self.state["phases"][index]["status"] = "running"; self.save()
                codes = [code(gain)] * 8
                self.state["results"][label] = self.run_pair(label, codes, codes)
                self.state["phases"][index]["status"] = "PASS"; self.save()
            adaptive_time, adaptive_spec = proposed_codes(self.state["results"]["1.0"])
            index = len(NORMAL_GAINS + BOUNDARY_GAINS)
            self.state["phases"][index].update(status="running", time_codes=adaptive_time,
                                                spec_codes=adaptive_spec)
            self.save()
            self.state["results"]["adaptive"] = self.run_pair(
                "adaptive", adaptive_time, adaptive_spec)
            self.state["phases"][index]["status"] = "PASS"; self.save()
            summary = self.summary()
            base.write_json_new(self.root / "adu_table.json", summary)
            self.state.update(status="PASS", finished_unix_ms=base.unix_ms(),
                              adu_table_sha256=sha256(self.root / "adu_table.json"))
            self.save()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.state.update(status="FAIL", error=error, traceback=traceback.format_exc(),
                              finished_unix_ms=base.unix_ms())
            self.save()
            raise
        finally:
            if self.owns:
                try:
                    self.state["hardware_safe_cleanup"] = self.force_stop_and_mute()
                    safe = self.board()
                    if safe.get("streaming") or safe.get("dac", {}).get("enable_mask") != 0:
                        raise RuntimeError("final STOP/mute readback failed")
                    self.state["final_board"] = safe
                    self.save()
                except Exception as exc:
                    self.state["cleanup_error"] = f"{type(exc).__name__}: {exc}"
                    self.state["status"] = "FAIL"
                    self.save()
                    if error is None:
                        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--agent-base", default="http://192.168.100.117:8010")
    parser.add_argument("--receiver-base", default="http://127.0.0.1:8089")
    parser.add_argument("--board-ssh", default="xilinx@192.168.100.117")
    args = parser.parse_args()
    Scan(args).run()


if __name__ == "__main__":
    main()
