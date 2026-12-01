import json
import os
from pathlib import Path
import sys

import pytest

from python.t510_task_status import TaskStore
from scripts import t510_current_hardware_handoff as gate


def test_bitstream_dedup_preserves_every_path_and_distinct_or_active_content(tmp_path):
    base = tmp_path / "cache"
    files = []
    for name, contents in (("a", b"one"), ("b", b"one"), ("c", b"two"), ("d", b"one")):
        p = base / name / "overlay/t510_fengine.bit"
        p.parent.mkdir(parents=True)
        p.write_bytes(contents)
        files.append(p)
    before = {p: p.read_bytes() for p in files}
    active_inode = files[3].stat().st_ino
    result = gate.deduplicate_bitstreams(base, files[3])
    assert len(result) == 1
    assert files[0].stat().st_ino == files[1].stat().st_ino
    assert files[2].stat().st_ino != files[0].stat().st_ino
    assert files[3].stat().st_ino == active_inode
    assert {p: p.read_bytes() for p in files} == before
    assert gate.deduplicate_bitstreams(base, files[3]) == []


def test_dedup_does_not_follow_external_or_directory_symlinks(tmp_path):
    base = tmp_path / "cache"
    path = base / "a/overlay/t510_fengine.bit"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"data")
    other = tmp_path / "outside/overlay/t510_fengine.bit"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"data")
    (base / "b").symlink_to(other.parent.parent, target_is_directory=True)
    inode = other.stat().st_ino
    assert gate.deduplicate_bitstreams(base, tmp_path / "active") == []
    assert other.stat().st_ino == inode


def test_packaged_internal_imports_must_be_closed(tmp_path):
    p = tmp_path / "python"
    p.mkdir()
    for n in ("t510_independent_control", "t510_session", "t510_time_contract"):
        (p / (n + ".py")).write_text("")
    (p / "t510_hw.py").write_text("from python import t510_independent_control\n")
    gate.validate_python_package(tmp_path)
    (p / "t510_session.py").write_text("from .missing import FORMAT\n")
    with pytest.raises(ValueError, match="requires missing"):
        gate.validate_python_package(tmp_path)


@pytest.mark.parametrize("streaming", [False, True])
def test_managed_x_install_never_writes_f(tmp_path, monkeypatch, streaming):
    from urllib import request
    root = Path(__file__).resolve().parents[1].parent / "X-engine"
    text = (root / "scripts/install_current.sh").read_text()
    program = text.split("<<'PYTHON'\n", 1)[1].split("\nPYTHON", 1)[0]
    config = tmp_path / "config.yaml"
    config.write_text("board_agent_url: http://board\n")
    release = tmp_path / "release.json"
    release.write_text(json.dumps({"control_mode": "managed"}))
    urls = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return json.dumps({"result": {"streaming": streaming, "dac": {"enable_mask": 0}}}).encode()
    def read_only(url, **kwargs):
        assert isinstance(url, str), "F mutation Request must never be issued in managed mode"
        urls.append(url)
        return Response()
    monkeypatch.setattr(request, "urlopen", read_only)
    monkeypatch.setattr(sys, "argv", ["installer", str(config), str(release)])
    if streaming:
        with pytest.raises(AssertionError, match="Hub must stop"):
            exec(compile(program, "managed-install", "exec"), {})
    else:
        with pytest.raises(SystemExit) as result:
            exec(compile(program, "managed-install", "exec"), {})
        assert result.value.code == 0
    assert urls == ["http://board/api/v2/status"]


def test_preflight_failure_keeps_all_hardware_steps_unrun(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.setattr(gate, "fingerprint", lambda: {})
    def reject(self): raise ValueError("formal proof not complete")
    monkeypatch.setattr(gate.Queue, "preflight", reject)
    def forbidden(*args, **kwargs): pytest.fail("no hardware writes permitted after preflight failure")
    monkeypatch.setattr(gate.Queue, "remote", forbidden)
    out = tmp_path / "build/handoff"
    q = gate.Queue(out, tmp_path / "proof", "obs")
    with pytest.raises(ValueError, match="formal proof"):
        q.run()
    status = TaskStore(tmp_path).snapshot_all()["tasks"][0]
    assert status["status"] == "FAIL" and status["steps"][0]["state"] == "FAIL"
    assert all(step["state"] == "NOT_RUN" for step in status["steps"][1:])
    assert json.loads((out / "queue.json").read_text())["status"] == "FAIL"


def test_recovery_refuses_to_take_over_a_live_original_worker(tmp_path,monkeypatch):
    monkeypatch.setattr(gate,'ROOT',tmp_path);monkeypatch.setattr(gate,'fingerprint',lambda:{})
    prior=tmp_path/'build/old';prior.mkdir(parents=True)
    original={'status':'FAIL','phase':'tcxo','observation_id':'obs','pid':123,
              'completed':[k for k,_ in gate.STEPS[:7]]}
    (prior/'queue.json').write_text(json.dumps(original))
    (prior/'result.json').write_text(json.dumps({'status':'FAIL','cleanup_errors':[]}))
    (prior/'task.json').write_text(json.dumps({'process':{'pid':123,'start_ticks':'1'}}))
    monkeypatch.setattr(gate,'process_identity',lambda pid:{'pid':123,'start_ticks':'1'})
    q=gate.Queue(tmp_path/'build/new',tmp_path/'proof','obs',resume_from=prior)
    with pytest.raises(RuntimeError,match='still alive'):
        q.reconcile_failed_handoff({'state':'MAINTENANCE'})


def test_identity_delta_requires_bound_algorithm_and_regression_evidence(tmp_path):
    proof=tmp_path/'proof';(proof/'verification').mkdir(parents=True)
    old={path:'old' for path in gate.RUNTIME_IDENTITY_ONLY}
    current={path:'new' for path in gate.RUNTIME_IDENTITY_ONLY}
    (proof/'verification/sources.json').write_text(json.dumps(old))
    comparison=tmp_path/'comparison.json'
    comparison.write_text(json.dumps({'status':'PASS','files':[
        {'file':Path(path).name,'equal_after_identity_only_normalization':True,
         'before_sha256':'old','after_sha256':'new'} for path in gate.RUNTIME_IDENTITY_ONLY
        if Path(path).name!='t510_core_contract.py']}))
    log=tmp_path/'tests.log';log.write_text('10 passed\n')
    report=tmp_path/'review.json'
    record={'status':'PASS','algorithm_comparison':'PASS','proof_directory':str(proof.resolve()),
            'proof_sources_sha256':gate.digest(proof/'verification/sources.json'),
            'regression_status':'PASS','regression_log':str(log),'regression_log_sha256':gate.digest(log),
            'algorithm_comparison_file':str(comparison),'algorithm_comparison_sha256':gate.digest(comparison),
            'runtime_sources':current}
    report.write_text(json.dumps(record))
    assert gate.validate_identity_review(report,proof,current)['status']=='PASS'
    changed=dict(current);changed[str(gate.ROOT/'python/t510_gain.py')]='modified arithmetic'
    with pytest.raises(ValueError,match='numerical operations'):
        gate.validate_identity_review(report,proof,changed)
    log.write_text('changed after review')
    with pytest.raises(ValueError,match='regression evidence changed'):
        gate.validate_identity_review(report,proof,current)


def test_hub_idle_stop_review_rejects_any_change_outside_control_patch():
    source = gate.HUB_CONTROL.read_text()
    qualified_sha = 'ff0aa68f1332fd83a57aa1b24ec892c39c1b83774c501d7e750c9df38e38ab21'
    assert gate.validate_idle_stop_delta(qualified_sha, source)['status'] == 'PASS'
    # A changed scientific threshold cannot inherit the previous numeric proof.
    changed = source.replace('"adc_dsa_db":6', '"adc_dsa_db":0')
    assert changed != source
    with pytest.raises(ValueError, match='extend beyond'):
        gate.validate_idle_stop_delta(qualified_sha, changed)
    with pytest.raises(ValueError, match='extend beyond'):
        gate.validate_idle_stop_delta('0' * 64, source)
