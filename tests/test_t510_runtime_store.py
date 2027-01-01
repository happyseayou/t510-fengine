import errno
import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from python import t510_runtime_store as store, t510_science_control as journal
from python.t510_ref_watchdog import ReferenceWatchdog, _write_json_atomic


def test_archive_replays_exact_control_and_pins_unknown(tmp_path, monkeypatch):
    path = tmp_path / 'receiver-models.json'
    monkeypatch.setattr(store, 'HOT_RECORDS', 2)
    journal.save(path, {'owner':{'session_id':'42'}, 'operations':{
        'a':dict(sha256='abc', state='DONE', result={'tail':'123'}),
        'b':dict(state='REJECTED', error='rejected'),
        'c':dict(state='UNKNOWN', request={'must':'remain'})}})
    saved = journal.load(path)
    # Interrupt between archive and checkpoint. Hot originals still usable.
    with patch.object(journal, 'save', side_effect=OSError(errno.ENOSPC, 'full')):
        with pytest.raises(OSError):
            store.compact(path, saved)
    assert journal.load(path) == saved
    state = store.compact(path, saved)
    assert list(state['operations']) == ['c']
    assert state['owner'] == saved['owner']
    assert journal.operation_result(path, store.lookup(path, state, 'operations', 'a')) == {'tail':'123'}
    assert store.lookup(path, state, 'operations', 'b')['state'] == 'REJECTED'
    with patch.object(sqlite3,'connect',side_effect=AssertionError):
        assert store.lookup(path, state, 'operations', 'fresh') is None
    store.archive(tmp_path).unlink()
    with pytest.raises(sqlite3.Error):
        store.lookup(path, state, 'operations', 'a')


def test_bounded_receipts_do_not_evict_pending_or_replay(tmp_path, monkeypatch):
    folder = tmp_path / 't510-model-operations'
    folder.mkdir()
    monkeypatch.setattr(store, 'RECEIPTS', 16)
    ids = [str(uuid4()) for _ in range(80)]
    journal.save(tmp_path/'source-models.append.json', {'operation_id':ids[0]})
    for n, op in enumerate(ids):
        path = folder / (op + '.json')
        store.admit_receipt(path)
        state = {1:'STARTED', 2:'UNKNOWN', 3:'FAILED'}.get(n, 'DONE')
        journal.save(path, dict(action='append', state=state, operation_id=op))
        os.utime(path, (n+1, n+1))
    assert len(list(folder.glob('*.json'))) <= 16
    assert all((folder/(op+'.json')).exists() for op in ids[:4] + ids[-2:])
    for op in ids[4:60]:
        assert store.retired(folder, op)
        with pytest.raises(RuntimeError, match='reconcile'):
            store.admit_receipt(folder/(op+'.json'))


def test_stop_and_append_reserves_are_independent(tmp_path,monkeypatch):
    store.provision(tmp_path)
    assert store.health(tmp_path)['control_reserve_ready']
    monkeypatch.setattr(store.shutil,'disk_usage',lambda _: SimpleNamespace(free=0))
    store.admit_receipt(tmp_path/'t510-model-operations'/'op.json')
    assert not (tmp_path/'.t510-reserve-append').exists()
    assert (tmp_path/'.t510-reserve-stop').exists()
    store.prepare(tmp_path/'science.json',{},'stop-control')
    assert not (tmp_path/'.t510-reserve-stop').exists()


def test_failed_state_write_keeps_fault_latched_and_no_leaked_temp(tmp_path):
    path = tmp_path/'state.json'
    _write_json_atomic(path, {'fault_latched':True})
    watchdog = ReferenceWatchdog.__new__(ReferenceWatchdog)
    watchdog.state_path = path
    watchdog.state_write_errors = 0
    watchdog._state = lambda **kw: kw
    with patch.object(Path, 'replace', side_effect=OSError(errno.ENOSPC, 'full')):
        watchdog._write_state(mode='MONITORING',healthy=False)
    assert watchdog.state_write_errors == 1
    assert json.loads(path.read_text()) == {'fault_latched':True}
    assert list(tmp_path.iterdir()) == [path]


def test_first_archive_creates_directory_without_recreating_lost_history(tmp_path, monkeypatch):
    db = tmp_path / 'state' / 'history.sqlite'
    monkeypatch.setattr(store, 'archive', lambda root: db)
    monkeypatch.setattr(store, 'HOT_BYTES', 1)
    path = tmp_path / 'science.json'
    journal.save(path, dict(legacy_operations={'op': dict(
        state='DONE', sha256='a', command='sync-prepare', result={'prepared': True})}))
    state = store.prepare(path, journal.load(path), 'sync-prepare')
    assert db.is_file()
    assert store.lookup(path, state, 'legacy_operations', 'op')['state'] == 'DONE'
    db.unlink()
    other = tmp_path / 'receiver-models.json'
    journal.save(other, dict(operations={'other': dict(state='DONE', sha256='b', result={})}))
    with pytest.raises(sqlite3.Error):
        store.prepare(other, journal.load(other), 'sync-prepare')
    assert not db.exists()
    assert 'other' in journal.load(other)['operations']
