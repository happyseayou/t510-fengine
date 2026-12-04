import os
from pathlib import Path
import pytest
from python.t510_task_status import TaskStore
from scripts import t510_gui_task_status as gui

@pytest.mark.parametrize('status,index',[
    ('Running opt_design...',3),('Running place_design...',4),
    ('Running phys_opt_design...',5),('Running route_design...',6),
    ('Running post_route_phys_opt_design...',7),('Running write_bitstream...',8),
    ('Queued route_design...',6),('route_design Running',6),
])
def test_live_vivado_status_prefix_selects_actual_implementation_step(tmp_path,monkeypatch,status,index):
    monkeypatch.setattr(gui,'ROOT',tmp_path)
    directory=tmp_path/'build/prefix-gui'
    gui.emit(directory,'impl','live step',os.getpid(),status)
    task=TaskStore(tmp_path).snapshot_all()['tasks'][0]
    assert task['steps'][index]['state']=='RUNNING'
    assert task['completed']==index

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

def test_diagnostic_build_never_claims_real_ip_numeric_or_science_qualification(tmp_path,monkeypatch):
    import json
    monkeypatch.setattr(gui,'ROOT',tmp_path);directory=tmp_path/'build/diagnostic-gui'
    gui.emit(directory,'prepare','diagnostic chain armed',os.getpid(),verification_profile='diagnostic')
    gui.emit(directory,'real_ip','structural only',os.getpid(),verification_profile='diagnostic')
    snapshot=TaskStore(tmp_path).snapshot_all()['tasks'][0]
    assert snapshot['current_step']=='快速完整性与顶层停流验证'
    assert snapshot['scope']['real_xfft_executed'] is False
    gui.emit(directory,'BUILT_PENDING_REVIEW','diagnostic bitstream complete',os.getpid(),verification_profile='diagnostic')
    result=json.loads((directory/'result.json').read_text())
    assert result['status']=='BUILT_PENDING_REVIEW'
    for field in ('real_xfft_executed','numeric_qualified','science_qualified','release_qualified'):
        assert result[field] is False

def test_registered_memory_gate_names_match_the_instantiated_two_queues():
    root=Path(__file__).resolve().parents[1]
    gate=(root/'scripts/t510_placed_resource_gate.tcl').read_text()
    top=(root/'rtl/t510_fengine_top.sv').read_text()
    control=(root/'rtl/independent_control_plane.sv').read_text()
    assert 'u_independent_control_plane (' in top
    assert '*u_independent_control_plane/${queue}/*' in gate
    for name in ('receiver_queue','source_queue'):assert name+' (' in control
    assert '$registered_model_bram!=4' in gate
