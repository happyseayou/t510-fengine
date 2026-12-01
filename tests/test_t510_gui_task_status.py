import os
from pathlib import Path
import pytest
from python.t510_task_status import TaskStore
from scripts import t510_gui_task_status as gui

def test_gui_stage_updates_without_querying_tools_and_bitstream_is_pending_review(tmp_path,monkeypatch):
    monkeypatch.setattr(gui,'ROOT',tmp_path)
    directory=tmp_path/'build/current-gui'
    gui.emit(directory,'prepare','full chain armed',os.getpid())
    gui.emit(directory,'impl','placing',os.getpid(),'place_design Running','synth_design Complete!')
    snapshot=TaskStore(tmp_path).snapshot_all()['tasks'][0]
    assert snapshot['status']=='RUNNING' and snapshot['completed']==4
    assert snapshot['current_step']=='实现 · 布局与资源检查'
    gui.emit(directory,'BUILT_PENDING_REVIEW','new write_bitstream complete',os.getpid(),'write_bitstream Complete!')
    snapshot=TaskStore(tmp_path).snapshot_all()['tasks'][0]
    assert snapshot['status']=='BUILT_PENDING_REVIEW' and snapshot['completed']==9

def test_failed_route_keeps_the_failure_and_does_not_complete_following_steps(tmp_path,monkeypatch):
    monkeypatch.setattr(gui,'ROOT',tmp_path);directory=tmp_path/'build/failed-gui'
    gui.emit(directory,'impl','route',os.getpid(),'route_design Running')
    gui.emit(directory,'FAILED','exact setup slack is negative',os.getpid(),'route_design ERROR')
    snapshot=TaskStore(tmp_path).snapshot_all()['tasks'][0]
    assert snapshot['status']=='FAIL' and snapshot['steps'][6]['state']=='FAIL'
    assert snapshot['steps'][7]['state']==snapshot['steps'][8]['state']=='NOT_RUN'
    assert 'negative' in snapshot['error']

def test_registered_memory_gate_names_match_the_instantiated_two_queues():
    root=Path(__file__).resolve().parents[1]
    gate=(root/'scripts/t510_placed_resource_gate.tcl').read_text()
    top=(root/'rtl/t510_fengine_top.sv').read_text()
    control=(root/'rtl/independent_control_plane.sv').read_text()
    assert 'u_independent_control_plane (' in top
    assert '*u_independent_control_plane/${queue}/*' in gate
    for name in ('receiver_queue','source_queue'):assert name+' (' in control
    assert '$registered_model_bram!=4' in gate
