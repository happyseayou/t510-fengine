#!/usr/bin/env python3
"""One-ADC DSA controlled-tone gate and response with SSA3032X Plus TG.

Physical input: TG OUT -> XQY-PS2-DC/3-SE IN, OUT1 -> selected ADC,
OUT2 -> 50-ohm termination. Other ADCs keep independent 50-ohm loads.
The caller must confirm this wiring before submitting the complete queue.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import signal
import socket
import sys
import time
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from t510_stage37_adu_scan import Scan, base, delta_errors, sha256  # noqa: E402
from t510_stage36_short_gate import packets  # noqa: E402
from t510_stage36_tg_analyze import raw_headroom  # noqa: E402

TONE_BIN = 3201
DSA_SETTINGS = (20, 23, 27)


class Ssa:
    def __init__(self, address: str):
        self.socket = socket.create_connection((address, 5025), timeout=4)
        self.socket.settimeout(4)

    def close(self) -> None:
        self.socket.close()

    def query(self, command: str) -> str:
        self.socket.sendall((command + "\n").encode())
        answer = self.socket.recv(512).decode(errors="replace").strip()
        if not answer:
            raise RuntimeError(f"empty SSA reply to {command}")
        return answer

    def write(self, command: str) -> None:
        self.socket.sendall((command + "\n").encode())
        time.sleep(0.12)

    def off(self) -> None:
        self.write(":OUTPut OFF")
        if self.query(":OUTPut?") != "0":
            raise RuntimeError("TG did not read back OFF")

    def ready(self) -> dict:
        values = {q: self.query(q) for q in
                  ("*IDN?", ":OUTPut?", ":SOURce:POWer?",
                   ":FREQuency:CENTer?", ":FREQuency:SPAN?")}
        if ("SSA3032X Plus" not in values["*IDN?"] or
                values[":OUTPut?"] != "0" or
                abs(float(values[":SOURce:POWer?"]) + 20) > .01 or
                abs(float(values[":FREQuency:CENTer?"]) - 130078125) > 1 or
                abs(float(values[":FREQuency:SPAN?"])) > 1):
            raise RuntimeError(f"SSA TG identity not safe: {values}")
        return values

    def on(self) -> None:
        self.ready()
        self.write(":OUTPut ON")
        if self.query(":OUTPut?") != "1":
            raise RuntimeError("TG did not read back ON")


def tone_stats(path: Path) -> dict:
    headroom = raw_headroom(path)
    seen = [dict() for _ in range(16)]
    for port, words, _ in packets(path):
        block = (words[9] >> 16) & 65535
        if not 0 <= block < 16 or port != 4308 + block:
            raise RuntimeError("SPEC block/port mismatch")
        group = words[5] // 16
        if group in seen[block]:
            raise RuntimeError("duplicate SPEC group")
        seen[block][group] = words[4]
    common = sorted(set.intersection(*(set(x) for x in seen)))
    if len(common) < 32 or any(b != a + 1 for a, b in zip(common, common[1:])):
        raise RuntimeError("insufficient contiguous full-band frames")
    for group in common:
        if len({x[group] for x in seen}) != 1:
            raise RuntimeError("SPEC sample0 disagreement")
    selected = set(common)
    power = np.zeros((4096, 8), dtype=np.float64)
    count = np.zeros(4096, dtype=np.int64)
    for _, words, data in packets(path):
        if words[5] // 16 not in selected:
            continue
        block = (words[9] >> 16) & 65535
        sl = slice(block * 256, (block + 1) * 256)
        iq = data.astype(np.float64)
        power[sl] += np.sum(iq * iq, axis=2)
        count[sl] += 1
    if not np.all(count == len(selected)):
        raise RuntimeError("incomplete SPEC power integration")
    power /= count[:, None]
    local = power[3000:3400].copy()
    local[190:211] = np.nan
    floor = np.nanmedian(local, axis=0)
    peaks = np.argmax(power, axis=0)
    band = power[TONE_BIN-2:TONE_BIN+3].sum(axis=0)
    snr = 10 * np.log10(np.maximum(band, 1e-12) / np.maximum(floor * 5, 1e-12))
    if not np.all(np.isfinite(snr)):
        raise RuntimeError("non-finite tone statistic")
    return {"complete_frames": len(common), "tone_bin": TONE_BIN,
            "peak_bin_by_adc": peaks.tolist(),
            "tone_band_power_count2_by_adc": band.tolist(),
            "local_floor_count2_by_adc": floor.tolist(),
            "tone_over_local_floor_db_by_adc": snr.tolist(),
            "headroom": headroom}


class ToneQueue:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.adc = args.adc
        self.root = args.output.resolve()
        self.scan = Scan(args)
        self.ssa: Ssa | None = None
        self.owns = False
        self.state = {"format": "T510_DSA_TONE_ONE_ADC_V1", "status": "armed",
                      "adc": self.adc,
                      "physical_input": f"TG_OUT_to_splitter_IN_OUT1_to_ADC{self.adc}_OUT2_to_50ohm; others_independent_50ohm_operator_confirmed",
                      "source": {"model": "SSA3032X Plus", "ip": args.ssa_ip,
                                 "frequency_hz": 130078125, "level_dbm": -20,
                                 "zero_span": True},
                      "settings_db": list(DSA_SETTINGS),
                      "phases": [{"dsa_db": db, "status": "pending"} for db in DSA_SETTINGS],
                      "created_unix_ms": base.unix_ms()}

    def save(self) -> None:
        self.state["updated_unix_ms"] = base.unix_ms()
        base.write_json_atomic(self.root / "state.json", self.state)

    def preflight(self) -> None:
        self.ssa = Ssa(self.args.ssa_ip)
        self.state["ssa_before"] = self.ssa.ready()
        board = self.scan.board()
        self.scan.verify_board(board, mode="spec_only")
        if board.get("streaming") or board.get("dac", {}).get("enable_mask") != 0:
            raise RuntimeError("board must be stopped and DAC muted")
        receiver = self.scan.receiver()
        if receiver.get("stats", {}).get("packets_per_sec", 0) > .5:
            raise RuntimeError("receiver is accepting samples")
        for name in ("time", "autocorrelation", "crosscorrelation"):
            task = self.scan.receiver(f"/api/measure/{name}/status")
            if task.get("status") in ("armed", "running", "draining"):
                raise RuntimeError(f"receiver {name} task active")
        self.state.update(board_before=board, receiver_before=receiver)
        self.save()

    def set_dsa(self, db: int) -> dict:
        assert self.ssa is not None
        self.ssa.off()
        board = self.scan.board()
        if board.get("streaming"):
            raise RuntimeError("DSA update requires STOP")
        applied = self.scan.board("/api/v2/gain", body={
            "expected_board_id": 1, "receiver_stream_accepting": False,
            "channels": [{"adc": self.adc, "dsa_db": db}]}, timeout=30)
        actual = self.scan.board("/api/v2/gain")
        rows = actual.get("channels", [])
        if (actual.get("valid") is not True or len(rows) != 8 or
                rows[self.adc].get("dsa_db") != db or
                any(row.get("dsa_db") != 27 for index, row in enumerate(rows)
                    if index != self.adc) or
                any(row.get("time_code") != 4096 or row.get("spec_code") != 4096 for row in rows)):
            raise RuntimeError("DSA/digital gain readback mismatch")
        return {"applied": applied, "readback": actual}

    def capture(self, db: int, source_on: bool) -> dict:
        assert self.ssa is not None
        name = "on" if source_on else "off"
        root = self.root / f"dsa_{db:02d}db" / name
        root.mkdir(parents=True, exist_ok=False)
        before = self.scan.board()
        self.scan.verify_board(before, mode="spec_only")
        if before.get("streaming"):
            raise RuntimeError("capture requires stopped board")
        if source_on:
            self.ssa.on()
        else:
            self.ssa.off()
        row = {"dsa_db": db, "source_on": source_on, "status": "starting",
               "ssa_output_readback": self.ssa.query(":OUTPut?")}
        base.write_json_atomic(root / "state.json", row)
        self.owns = True
        try:
            self.scan.board("/api/v2/start", body={"expected_board_id": 1}, timeout=30)
            time.sleep(2)
            start = self.scan.board()
            rx_start = self.scan.receiver()
            if not start.get("streaming"):
                raise RuntimeError("START did not reach streaming")
            row.update(status="capturing", board_before=start, receiver_before=rx_start)
            base.write_json_atomic(root / "state.json", row)
            raw = root / "raw.pcap"
            row["capture"] = base.http_to_new_file(
                self.args.receiver_base + "/api/capture/spec-pcap", raw,
                body={"packets_per_block": 66, "include_time": False,
                      "time_only": False}, timeout=60)
            end = self.scan.board()
            rx_end = self.scan.receiver()
        finally:
            # Try both safety actions even if either API is unavailable.
            cleanup_errors = []
            try:
                self.ssa.off()
            except Exception as exc:
                cleanup_errors.append(f"TG OFF: {exc}")
            try:
                self.scan.board("/api/v2/stop", body={"reason": "stage37_dsa_tone"}, timeout=30)
            except Exception:
                try:
                    self.scan.force_stop_and_mute()
                except Exception as exc:
                    cleanup_errors.append(f"board STOP: {exc}")
            if cleanup_errors:
                raise RuntimeError("; ".join(cleanup_errors))
        stopped = self.scan.board()
        if stopped.get("streaming"):
            raise RuntimeError("board still streaming after STOP")
        self.scan.verify_board(end, mode="spec_only")
        if start.get("digital_scaling") != end.get("digital_scaling"):
            raise RuntimeError("digital scale drift")
        if start.get("gain", {}).get("configuration_sha256") != end.get("gain", {}).get("configuration_sha256"):
            raise RuntimeError("gain configuration drift")
        errors = delta_errors(start.get("counters", {}), end.get("counters", {}),
                              ("rfdc_dropped", "science_dropped_beats", "spec_dropped",
                               "time_dropped", "tx_frames_dropped", "tx_route_error",
                               "tx_route_miss"), "board")
        errors += delta_errors(start.get("channelizer", {}), end.get("channelizer", {}),
                               ("overflow_count", "data_halt_count", "xfft_event_count",
                                "fir_saturation_count", "xfft_tlast_unexpected_count",
                                "xfft_tlast_missing_count", "xfft_fft_overflow_count",
                                "xfft_data_out_halt_count", "xfft_status_halt_count",
                                "capture_backpressure_count", "frame_sample0_overflow_count",
                                "coefficient_error_count"), "channelizer")
        errors += delta_errors(rx_start.get("stats", {}), rx_end.get("stats", {}),
                               ("kernel_drops", "ring_drops", "worker_ring_drops",
                                "app_drops", "parse_errors", "seq_gaps", "frame_gaps",
                                "sample0_gaps", "spec_seq_gaps", "spec_frame_gaps"), "receiver")
        if errors:
            raise RuntimeError(f"capture integrity errors: {errors}")
        values = tone_stats(raw)
        if not values["headroom"]["passed"]:
            raise RuntimeError("IQ16 tone headroom failed")
        saturation_start = start["gain"]["saturation"]["spec"]
        saturation_end = end["gain"]["saturation"]["spec"]
        delta = [int(b) - int(a) for a, b in zip(saturation_start, saturation_end)]
        if any(delta):
            raise RuntimeError(f"gain saturation during tone capture: {delta}")
        row.update(status="PASS", board_after=end, receiver_after=rx_end,
                   board_stopped=stopped, measurement=values,
                   raw_sha256=sha256(raw), raw_bytes=raw.stat().st_size,
                   integrity_errors=errors, gain_saturation_delta=delta)
        base.write_json_atomic(root / "state.json", row)
        return row

    def run(self) -> None:
        self.root.mkdir(parents=True, exist_ok=False)
        self.save()
        error = None
        try:
            self.preflight()
            self.state.update(status="running", results={})
            self.save()
            for index, db in enumerate(DSA_SETTINGS):
                phase = self.state["phases"][index]
                phase["status"] = "running"
                self.state["current_setting_db"] = db
                self.save()
                applied = self.set_dsa(db)
                off = self.capture(db, False)
                on = self.capture(db, True)
                observed = on["measurement"]
                if (abs(observed["peak_bin_by_adc"][self.adc] - TONE_BIN) > 2 or
                        observed["tone_over_local_floor_db_by_adc"][self.adc] < 10):
                    raise RuntimeError(f"ADC{self.adc} tone gate failed at DSA {db} dB")
                on_power = observed["tone_band_power_count2_by_adc"][self.adc]
                off_power = off["measurement"]["tone_band_power_count2_by_adc"][self.adc]
                net_power = on_power - off_power
                if net_power <= 0:
                    raise RuntimeError("non-positive baseline-subtracted tone power")
                phase.update(status="PASS", net_tone_power_count2=net_power)
                self.state["results"][str(db)] = {"gain_apply": applied,
                    "off": off, "on": on, "net_tone_power_count2": net_power}
                self.save()
            baseline = self.state["results"]["20"]["net_tone_power_count2"]
            response = {}
            for db in DSA_SETTINGS:
                power = self.state["results"][str(db)]["net_tone_power_count2"]
                measured = 10 * math.log10(power / baseline)
                expected = -(db - 20)
                response[str(db)] = {"measured_relative_db": measured,
                                     "expected_relative_db": expected,
                                     "error_db": measured - expected}
                if abs(measured - expected) > 1.5:
                    raise RuntimeError(f"DSA response at {db} dB differs by more than 1.5 dB")
            self.state.update(status="PASS", response=response,
                              finished_unix_ms=base.unix_ms())
            self.save()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.state.update(status="FAIL", error=error,
                              traceback=traceback.format_exc(),
                              finished_unix_ms=base.unix_ms())
            self.save()
            raise
        finally:
            cleanup_errors = []
            if self.ssa is not None:
                try:
                    self.ssa.off()
                    self.state["ssa_final_off"] = True
                except Exception as exc:
                    cleanup_errors.append(f"TG OFF: {exc}")
                self.ssa.close()
            if self.owns:
                try:
                    self.state["hardware_safe_cleanup"] = self.scan.force_stop_and_mute()
                    final = self.scan.board()
                    if final.get("streaming") or final.get("dac", {}).get("enable_mask") != 0:
                        raise RuntimeError("final STOP/mute readback failed")
                    self.state["final_board"] = final
                except Exception as exc:
                    cleanup_errors.append(f"board STOP/mute: {exc}")
            if cleanup_errors:
                self.state.update(status="FAIL", cleanup_errors=cleanup_errors)
                self.save()
                if error is None:
                    raise RuntimeError("; ".join(cleanup_errors))
            else:
                self.save()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--agent-base", default="http://192.168.100.117:8010")
    parser.add_argument("--receiver-base", default="http://192.168.100.162:8089")
    parser.add_argument("--board-ssh", default="xilinx@192.168.100.117")
    parser.add_argument("--ssa-ip", default="192.168.100.178")
    parser.add_argument("--adc", type=int, choices=range(8), required=True)
    args = parser.parse_args()
    def interrupted(_sig, _frame):
        raise KeyboardInterrupt("termination requested; run cleanup")
    signal.signal(signal.SIGTERM, interrupted)
    ToneQueue(args).run()


if __name__ == "__main__":
    main()
