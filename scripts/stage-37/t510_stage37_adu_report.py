#!/usr/bin/env python3
"""Render the complete per-ADC gain/ADU scan table without changing evidence."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


FIELDS = (
    "setting", "mode", "adc", "actual_gain", "std_i_adu", "std_q_adu",
    "predicted_i_adu", "predicted_q_adu", "prediction_error_i_adu",
    "prediction_error_q_adu", "iq_target_pass", "saturation_components",
    "bin_3134_i_adu", "bin_3134_q_adu", "bin_3182_i_adu",
    "bin_3182_q_adu", "bin_3328_i_adu", "bin_3328_q_adu",
    "selected_bins_target_pass",
)
ORDER = ("0.0625", "0.5", "1.0", "1.2", "2.0", "4.0", "16.0", "adaptive")


def normalized(row: dict) -> dict:
    value = {key: row.get(key, "") for key in FIELDS}
    for bin_id in (3134, 3182, 3328):
        pair = row.get("selected_bins", {}).get(str(bin_id))
        if pair is not None:
            value[f"bin_{bin_id}_i_adu"] = pair[0]
            value[f"bin_{bin_id}_q_adu"] = pair[1]
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    source = json.loads(args.table.read_text())
    if source.get("complete") is not True or source.get("format") != "T510_GAIN_ADU_TABLE_V1":
        raise RuntimeError("ADU source table is incomplete or has an unexpected format")
    rows = source.get("rows", [])
    expected = {(setting, mode, adc) for setting in ORDER
                for mode in ("time_only", "spec_only") for adc in range(8)}
    actual = {(row["setting"], row["mode"], row["adc"]) for row in rows}
    if len(rows) != len(expected) or actual != expected:
        raise RuntimeError("per-ADC table does not have the complete setting/mode matrix")
    if args.csv.exists():
        raise RuntimeError(f"refusing to overwrite {args.csv}")
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    with args.csv.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for setting in ORDER:
            for mode in ("time_only", "spec_only"):
                for row in sorted((r for r in rows if r["setting"] == setting and
                                   r["mode"] == mode), key=lambda r: r["adc"]):
                    writer.writerow(normalized(row))


if __name__ == "__main__":
    main()
