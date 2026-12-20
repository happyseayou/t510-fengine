import json
from pathlib import Path
import pytest
from scripts import t510_science_gate as gate
from scripts import t510_correction_real_ip_check as ip


def test_iteration_scope(tmp_path,monkeypatch):
    for key, path in [('ROOT','rtl/x'), ('HUB','web/src/x'), ('XENGINE','crates/x')]:
        root = tmp_path/key
        monkeypatch.setattr(gate,key,root)
        (root/path).parent.mkdir(parents=True)
        (root/path).write_text('before')
    local, full = gate.fingerprint(True), gate.fingerprint()
    assert len(local)==1 and len(full)==3
    (gate.HUB/'web/src/x').write_text('after')
    (gate.XENGINE/'crates/x').write_text('after')
    assert local==gate.fingerprint(True) and full!=gate.fingerprint()
    (gate.ROOT/'rtl/x').write_text('after')
    assert local!=gate.fingerprint(True)


def test_pending_digital_fail_closed(tmp_path):
    state=tmp_path/'queue-state.json'
    for status in ['FAIL','RUNNING']:
        state.write_text(json.dumps(dict(status=status,pid=99999999)))
        with pytest.raises(RuntimeError):
            ip.await_proof(tmp_path,lambda:None)
    state.write_text(json.dumps(dict(status='PASS')))
    ip.await_proof(tmp_path,lambda:None)
    with pytest.raises(FileNotFoundError):
        ip.check_proof(tmp_path)
