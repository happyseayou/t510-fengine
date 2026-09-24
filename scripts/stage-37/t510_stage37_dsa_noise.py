#!/usr/bin/env python3
"""Measure independent 50-ohm noise baselines at each planned DSA setting.

The complete TIME/SPEC queue is submitted once. The operator must confirm that
all eight ADCs still have independent 50-ohm terminations and TG is off.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from t510_stage37_adu_scan import Scan, base, sha256  # noqa: E402

DSA_SETTINGS = (0, 20, 23, 27)


class DsaNoiseScan(Scan):
    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.dsa_db = 0
        self.state.update(
            format="T510_DSA_50OHM_NOISE_V1",
            physical_input="eight_independent_50ohm_operator_confirmed_TG_off",
            digital_gain=1.0,
            dsa_settings_db=list(DSA_SETTINGS),
            phases=[{"dsa_db": db, "status": "pending"} for db in DSA_SETTINGS],
        )

    def apply_gain(self, time_codes: list[int], spec_codes: list[int]) -> dict:
        if time_codes != [4096] * 8 or spec_codes != [4096] * 8:
            raise RuntimeError("DSA noise baseline requires unity digital gain")
        channels = [{"adc": adc, "time_gain": 1.0, "spec_gain": 1.0,
                     "dsa_db": self.dsa_db} for adc in range(8)]
        applied = self.board("/api/v2/gain", body={
            "expected_board_id": 1, "receiver_stream_accepting": False,
            "channels": channels,
        })
        actual = self.board("/api/v2/gain")
        if actual.get("valid") is not True or len(actual.get("channels", [])) != 8:
            raise RuntimeError("incomplete or invalid gain readback")
        for adc, row in enumerate(actual["channels"]):
            if (row.get("adc") != adc or row.get("time_code") != 4096 or
                    row.get("spec_code") != 4096 or row.get("dsa_db") != self.dsa_db):
                raise RuntimeError(f"ADC{adc} DSA/gain readback mismatch")
        return {"applied": applied, "readback": actual}

    def run(self) -> None:
        self.root.mkdir(parents=True, exist_ok=False)
        self.save()
        error = None
        try:
            self.preflight()
            self.state.update(status="running", results={})
            self.save()
            for index, db in enumerate(DSA_SETTINGS):
                self.dsa_db = db
                label = f"dsa_{db:02d}db"
                self.state["current_setting"] = label
                self.state["phases"][index]["status"] = "running"
                self.save()
                result = self.run_pair(label, [4096] * 8, [4096] * 8)
                self.state["results"][label] = result
                self.state["phases"][index]["status"] = "PASS"
                self.save()
            rows = []
            for db in DSA_SETTINGS:
                result = self.state["results"][f"dsa_{db:02d}db"]
                time = result["time_only"]["measurement"]
                spec = result["spec_only"]["measurement"]
                for adc in range(8):
                    rows.append({"adc": adc, "dsa_db": db,
                                 "time_std_iq_adu": time["std_iq"][adc],
                                 "spec_median_std_iq_adu": spec["median_std_iq_by_adc"][adc],
                                 "spec_selected_bins": {bin_id: value[adc]
                                     for bin_id, value in spec["selected_bins"].items()},
                                 "time_clip_iq": time["clip_iq"][adc]})
            table = {"format": "T510_DSA_50OHM_NOISE_TABLE_V1",
                     "physical_input": self.state["physical_input"],
                     "digital_gain": 1.0, "rows": rows}
            base.write_json_new(self.root / "dsa_noise_table.json", table)
            self.state.update(status="PASS", finished_unix_ms=base.unix_ms(),
                              table_sha256=sha256(self.root / "dsa_noise_table.json"))
            self.save()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.state.update(status="FAIL", error=error,
                              traceback=traceback.format_exc(),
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
    DsaNoiseScan(parser.parse_args()).run()


if __name__ == "__main__":
    main()
