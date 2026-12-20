import json
import os
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from python import t510_task_status as status
from scripts.t510_task_monitor import server
from scripts.t510_independent_rtl_check import queue_plan, suite_tops


def fixture(tmp_path, monkeypatch, process=None):
    root = tmp_path / 'repo'
    directory = root / 'build/run-1'
    monkeypatch.setattr(status, 'process_identity', lambda pid: process)
    plan = [{'id': 'compile', 'label': '编译', 'role': 'compile'},
            {'id': 'science-simulate', 'label': '源与接收验证', 'role': 'test'}]
    status.register(root, directory, '源与接收检查', 'RTL仿真', plan, '不等于实机资格', pid=123)
    return status.TaskStore(root), directory


def test_terminal_result_wins_and_requires_the_whole_plan(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    status.atomic_json(path / 'progress.json', {'state': 'RUNNING', 'step': 'compile'})
    status.atomic_json(path / 'result.json', {'status': 'PASS', 'steps': [{'name': 'compile', 'returncode': 0}]})
    assert store.snapshot('run-1')['status'] == 'UNCONFIRMED'
    status.atomic_json(path / 'result.json', {'status': 'PASS', 'steps': [
        {'name': s['id'], 'returncode': 0} for s in queue_plan('core')][:1] +
        [{'name': 'science-simulate', 'returncode': 0}]})
    actual = store.snapshot('run-1')
    assert actual['status'] == 'PASS' and actual['completed'] == 2
    assert actual['tests_passed'] == actual['tests_total'] == 1


@pytest.mark.parametrize('change', ['missing', 'duplicate', 'extra', 'nonzero'])
def test_inconsistent_pass_cannot_appear_green(tmp_path, monkeypatch, change):
    store, path = fixture(tmp_path, monkeypatch)
    steps = [{'name': 'compile', 'returncode': 0}, {'name': 'science-simulate', 'returncode': 0}]
    if change == 'missing': steps.pop()
    if change == 'duplicate': steps.append(dict(steps[-1]))
    if change == 'extra': steps.append({'name': 'other', 'returncode': 0})
    if change == 'nonzero': steps[-1]['returncode'] = 1
    status.atomic_json(path / 'result.json', {'status': 'PASS', 'steps': steps})
    assert store.snapshot('run-1')['status'] == 'UNCONFIRMED'


def test_failed_assertion_overrides_zero_exit_and_later_steps_not_run(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    status.atomic_json(path / 'result.json', {'status': 'FAIL', 'error': 'completion marker missing',
        'steps': [{'name': 'compile', 'returncode': 0}]})
    actual = store.snapshot('run-1')
    assert actual['status'] == 'FAIL' and actual['steps'][0]['state'] == 'FAIL'
    assert actual['steps'][1]['state'] == 'NOT_RUN'


def test_running_needs_the_original_process_not_a_reused_pid(tmp_path, monkeypatch):
    identity = {'pid':123, 'start_ticks':'12345', 'command_sha256':'original'}
    store, path = fixture(tmp_path, monkeypatch, identity)
    status.atomic_json(path / 'progress.json', {'state':'RUNNING', 'step':'compile', 'completed_steps':[]})
    assert store.snapshot('run-1')['status'] == 'RUNNING'
    monkeypatch.setattr(status, 'process_identity', lambda pid: {**identity, 'start_ticks':'99999'})
    actual = store.snapshot('run-1')
    assert actual['status'] == 'INTERRUPTED' and '未留下最终结果' in actual['error']


def test_partial_json_is_uncertain_and_atomic_final_recovers(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    (path / 'progress.json').write_text('{"state":')
    assert store.snapshot('run-1')['status'] == 'UNAVAILABLE'
    status.atomic_json(path / 'result.json', {'status':'FAIL', 'steps':[], 'error':'worker failed'})
    assert store.snapshot('run-1')['status'] == 'FAIL'


def test_registered_logs_are_bounded_and_paths_and_symlinks_cannot_escape(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    (path / 'compile.log').write_text('x'*100000+'最后一行')
    actual = store.log('run-1', 'compile')
    assert actual['truncated'] and actual['text'].endswith('最后一行')
    assert len(actual['text'].encode()) <= 65536
    (tmp_path / 'secret.log').write_text('not public')
    (path / 'science-simulate.log').symlink_to(tmp_path / 'secret.log')
    with pytest.raises(ValueError): store.log('run-1', 'science-simulate')
    with pytest.raises(KeyError): store.log('run-1', '../../secret')
    with pytest.raises(KeyError): store.evidence('run-1', 'config')
    with pytest.raises(KeyError): store.directory('../run-1')


def test_manifest_is_immutable_and_unregistered_directories_are_not_public(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    manifest = json.loads((path / 'task.json').read_text())
    status.register(store.root, path, manifest['title'], manifest['kind'], manifest['plan'], manifest['scope'])
    with pytest.raises(ValueError, match='differently'):
        status.register(store.root, path, 'changed', manifest['kind'], manifest['plan'], manifest['scope'])
    hidden = store.root / 'build/unregistered'
    hidden.mkdir()
    assert [t['id'] for t in store.snapshot_all()['tasks']] == ['run-1']
    with pytest.raises(KeyError): store.directory('unregistered')


def test_task_id_cannot_move_to_a_directory_without_its_manifest(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    original = (path / 'task.json').read_bytes()
    manifest = json.loads(original)
    target = store.root / 'build' / 'other-parent' / path.name
    with pytest.raises(ValueError, match='differently'):
        status.register(store.root, target, manifest['title'], manifest['kind'],
                        manifest['plan'], manifest['scope'])
    assert not target.exists()
    assert (path / 'task.json').read_bytes() == original


def test_real_http_endpoints_are_read_only_and_do_not_serve_configuration(tmp_path, monkeypatch):
    store, path = fixture(tmp_path, monkeypatch)
    (path / 'compile.log').write_text('actual log line')
    httpd = server(store.root, '127.0.0.1', 0)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    url = f'http://127.0.0.1:{httpd.server_port}'
    try:
        with urlopen(url + '/') as response:
            assert '任务跑到哪里了' in response.read().decode()
            assert "default-src 'self'" in response.headers['Content-Security-Policy']
        with urlopen(url + '/api/tasks') as response:
            assert json.load(response)['read_only']
        with urlopen(url + '/api/tasks/run-1/logs/compile') as response:
            assert json.load(response)['text'] == 'actual log line'
        for suffix in ('/config.json', '/api/tasks/run-1/evidence/config', '/../../AGENTS.md'):
            with pytest.raises(HTTPError) as exc: urlopen(url + suffix)
            assert exc.value.code == 404
        with pytest.raises(HTTPError) as exc: urlopen(Request(url + '/api/tasks', data=b'{}'))
        assert exc.value.code == 405
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join()


def test_process_identity_reads_actual_start_time():
    actual = status.process_identity(os.getpid())
    assert actual and actual['pid'] == os.getpid() and actual['start_ticks'].isdigit()


@pytest.mark.parametrize('suite,count', [('all',56),('core',2),('integration',10),('packetizer',11)])
def test_public_plan_covers_exactly_the_executed_queue(suite,count):
    plan = queue_plan(suite)
    assert len(plan) == count and len({s['id'] for s in plan}) == count
    assert [s['id'][:-len('-simulate')] for s in plan if s['role']=='test'] == suite_tops(suite)
