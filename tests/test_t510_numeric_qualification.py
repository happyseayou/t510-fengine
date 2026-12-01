import hashlib
import json

import pytest

from python.t510_task_status import TaskStore
from scripts import t510_numeric_qualification as gate


def test_physical_binding_rejects_changed_rtl_or_stimulus():
    for path in ("rtl/pfb_channelizer.sv", "sim/tb_pfb_channelizer.sv", "xdc/cdc_exceptions.xdc"):
        with pytest.raises(ValueError, match="source changed"):
            gate.check_source_binding({path: "old"}, {path: "new"})
    assert gate.check_source_binding({}, {str(gate.ROOT / "scripts/t510_numeric_qualification.py"): "new"})


def make_export(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    build = tmp_path / "build/gui"
    build.mkdir(parents=True)
    (build / "export-state.txt").write_text("PASS\n")
    overlay = tmp_path / "build/vivado/latest/overlay"
    overlay.mkdir(parents=True)
    for name in ("t510_fengine.bit", "t510_fengine.hwh", "t510_fengine.tcl"):
        (overlay / name).write_text("data")
    (overlay / "t510_fengine.manifest.txt").write_text("core_version=0x0001003a\nspec_header_version=6\nspec_header_bytes=256\n")
    review = dict(core_version="0x0001003a", spec_header_version=6, spec_header_bytes=256,
                  bitstream_sha256=hashlib.sha256(b"data").hexdigest())
    return build, overlay, review


def test_export_requires_real_receipt_and_matching_protocol_and_sha(tmp_path, monkeypatch):
    build, overlay, review = make_export(tmp_path, monkeypatch)
    gate.validate_export(build, review)
    for field in ("bitstream_sha256", "core_version", "spec_header_version", "spec_header_bytes"):
        with pytest.raises(ValueError):
            gate.validate_export(build, dict(review, **{field: "wrong"}))
    (build / "export-state.txt").write_text("RUNNING\n")
    with pytest.raises(ValueError, match="export has not passed"):
        gate.validate_export(build, review)


def test_failed_gui_export_stops_before_numeric_runner_and_preserves_task(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.setattr(gate, "fingerprint", lambda: {})
    monkeypatch.setattr(gate, "validate_build", lambda build: ({"bitstream_sha256": "abc"}, []))
    build = tmp_path / "build/gui"
    build.mkdir(parents=True)
    (build / "export-state.txt").write_text("FAIL export error")
    def forbidden(*args, **kwargs):
        pytest.fail("must not launch numerical work after a failed export")
    monkeypatch.setattr(gate.subprocess, "Popen", forbidden)
    out = tmp_path / "build/qualification"
    with pytest.raises(RuntimeError, match="GUI export failed"):
        gate.run(build, out, tmp_path, 1)
    result = json.loads((out / "result.json").read_text())
    assert result["status"] == "FAIL" and result["failed_step"] == "export" and result["steps"] == []
    status = TaskStore(tmp_path).snapshot_all()["tasks"][0]
    assert status["status"] == "FAIL"
    assert [step["state"] for step in status["steps"]] == ["FAIL", "NOT_RUN", "NOT_RUN"]
