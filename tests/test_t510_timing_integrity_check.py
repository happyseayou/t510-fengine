import json
from pathlib import Path

import pytest

from python.t510_task_status import TaskStore
from scripts import t510_timing_integrity_check as runner


def fail_environment(monkeypatch):
    def unavailable(command, **kwargs):
        assert command[0] == 'localedef'
        raise FileNotFoundError('test environment has no localedef')
    monkeypatch.setattr(runner.subprocess, 'run', unavailable)
    monkeypatch.setattr(runner.resource, 'setrlimit', lambda *args: None)


def test_two_gui_queues_can_register_quick_children_without_rebinding_history(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    fail_environment(monkeypatch)
    children = [tmp_path / 'build' / queue / 'quick' for queue in ('gui-1', 'gui-2')]
    first_manifest = None
    for child in children:
        assert runner.main(['--output', str(child), '--cases', 'tb_feng_integrity']) == 1
        result = json.loads((child / 'result.json').read_text())
        assert result['status'] == 'FAIL' and result['failed_step'] == 'prepare_environment'
        assert result['steps'] == [] and 'localedef' in result['error']
        if first_manifest is None:
            first_manifest = (child / 'task.json').read_bytes()
    tasks = TaskStore(tmp_path).snapshot_all()['tasks']
    assert len(tasks) == 2 and len({task['id'] for task in tasks}) == 2
    assert all(task['status'] == 'FAIL' for task in tasks)
    assert (children[0] / 'task.json').read_bytes() == first_manifest


def test_registration_failure_leaves_terminal_result_before_any_tool_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    def refused(*args, **kwargs):
        raise ValueError('task registration rejected')
    def forbidden(*args, **kwargs):
        raise AssertionError('tool ran after failed registration')
    monkeypatch.setattr(runner, 'register', refused)
    monkeypatch.setattr(runner.subprocess, 'run', forbidden)
    child = tmp_path / 'build' / 'gui' / 'quick'
    assert runner.main(['--output', str(child)]) == 1
    result = json.loads((child / 'result.json').read_text())
    assert result['status'] == 'FAIL' and result['failed_step'] == 'register_task'
    assert result['steps'] == [] and result['error'] == 'ValueError: task registration rejected'


def test_retry_cannot_overwrite_a_failed_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'ROOT', tmp_path)
    fail_environment(monkeypatch)
    child = tmp_path / 'build' / 'gui' / 'quick'
    args = ['--output', str(child), '--cases', 'tb_feng_integrity']
    assert runner.main(args) == 1
    evidence = {name: (child / name).read_bytes() for name in ('task.json', 'result.json')}
    with pytest.raises(FileExistsError):
        runner.main(args)
    assert all((child / name).read_bytes() == content for name, content in evidence.items())
