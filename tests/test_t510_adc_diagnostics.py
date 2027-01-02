import json
import math
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from python import t510_hw as hw
from python.t510_science_worker import COMMANDS


def test_iq_stats():
    assert hw._adc_iq_stats([(0, 0)])['papr_db'] is None
    s = hw._adc_iq_stats([(-32768, -32768), (0, 0)])
    assert s['i_mean'] == -16384 and s['q_std'] == 16384
    assert s['i_peak_abs'] == s['q_peak_abs'] == s['complex_rms'] == 32768
    assert s['complex_peak'] == pytest.approx(math.sqrt(2)*32768)
    assert s['papr_db'] == pytest.approx(10*math.log10(2))


@pytest.fixture
def capture(tmp_path, monkeypatch):
    monkeypatch.setattr(hw, 'CORRECTION_STATE_PATH', tmp_path / 'correction.json')
    owner = dict(owner_id='hub', owner_generation='1', observation_id='obs')
    hw._science_path().write_text(json.dumps(dict(state='VERIFIED', owner=owner)))
    request = dict(request=dict(expected_board_id=124),
                   science_context=dict(**owner, operation_id='snapshot-1'))
    core = Mock()
    core.read_status.return_value = dict(board_id=124, streaming=True, rfdc_adc_valid=True,
                                         rfdc_active_mask=0x3fff, science_output_mode=2)
    core.capture_preview_fast.return_value = dict(sample0=2**63+7, count=1024,
        input_mask=255, sample_rate_hz=320000000, iq={a: [(a, -a)]*1024 for a in range(8)})
    core.read_gain_counters.return_value = dict(spec=[9, 1, 0xffffffff] + [3]*5)
    monkeypatch.setattr(hw, '_controller', lambda req: SimpleNamespace(require_core=lambda: core))
    monkeypatch.setattr(hw, '_gain_snapshot', lambda ctrl: dict(
        saturation=dict(spec=[3]*8), valid=True, configuration_sha256='abc', channels=[]))
    monkeypatch.setitem(sys.modules, 'xrfdc', SimpleNamespace(_ffi=SimpleNamespace(new=lambda typ: [0])))
    def block(a):
        def read(name, value):
            assert name == 'GetIntrStatus'
            if a == 3:
                raise OSError('driver unavailable')
            value[0] = [0x08000000, 0x10, 0x40000000, 0, 0x04000000, 0, 0, 0][a]
        return SimpleNamespace(_call_function=read)
    core.rfdc.adc_tiles = [SimpleNamespace(blocks=[block(2*t), block(2*t+1)]) for t in range(4)]
    return request, core


def test_live_capture(capture):
    request, core = capture
    assert 'adc-capture' in COMMANDS
    before = hw._science_path().read_bytes()
    result = hw._science_dispatch('adc-capture', request)
    json.dumps(result, allow_nan=False)
    assert hw._science_path().read_bytes() == before
    assert result['sample0'] == str(2**63+7)
    core.capture_preview_fast.assert_called_once_with(n=1024, input_mask=255, timeout=1.0)
    channels = result['channels']
    assert [c['fir_clip_delta'] for c in channels[:4]] == [6, None, None, 0]
    assert channels[0]['rfdc']['adc_overrange']
    assert channels[1]['rfdc']['datapath_overflow'] and not channels[1]['rfdc']['adc_overrange']
    assert channels[2]['rfdc']['data_overflow']
    assert channels[3]['rfdc']['adc_overrange'] is None and not channels[3]['rfdc']['available']
    assert channels[4]['rfdc']['adc_overvoltage']
    assert channels[6]['iq']['i_mean'] == 6
    assert channels[7]['iq'] is None and not channels[7]['active']


@pytest.mark.parametrize('fault', ['no_headers', 'wrong_owner', 'unowned', 'board', 'stopped', 'invalid'])
def test_capture_fences(capture, fault):
    request, core = capture
    if fault == 'no_headers':
        del request['science_context']
    elif fault == 'wrong_owner':
        request['science_context']['owner_generation'] = '2'
    elif fault == 'unowned':
        hw._science_path().unlink()
    elif fault == 'board':
        request['request']['expected_board_id'] = 125
    elif fault == 'stopped':
        core.read_status.return_value['streaming'] = False
    else:
        core.read_status.return_value['rfdc_adc_valid'] = False
    with pytest.raises(hw.HelperError):
        hw._science_dispatch('adc-capture', request)
    core.capture_preview_fast.assert_not_called()


def test_partial_capture(capture):
    request, core = capture
    core.capture_preview_fast.return_value['iq'][0] = [(0, 0)]
    with pytest.raises(RuntimeError, match='incomplete'):
        hw._science_dispatch('adc-capture', request)


def test_isolated_capture_checks_idle_guards_and_receipt(capture, monkeypatch):
    from python import t510_independent_control as independent
    import uuid
    request, core = capture
    request['science_context']['operation_id'] = str(uuid.uuid4())
    with pytest.raises(hw.HelperError):
        hw._science_dispatch('adc-idle', request)
    hw._science_path().unlink()
    core.read_status.return_value['streaming'] = False
    core.read_scheduled_sync_status.return_value = {}
    preview = core.capture_preview_fast.return_value.copy()
    preview['calibration_dry_run'] = dict(science_udp_stopped=True, science_control_restored=True,
        tx_control_restored=True, packet_counter_deltas=dict(time_packet_count=0,spec_packet_count=0,tx_frame_sent_count=0))
    core.capture_preview_calibration_quiescent.return_value = preview
    queue = dict(armed=False, active=False, publishing=False, staged=1)
    monkeypatch.setattr(independent,'status',lambda *_:queue)
    with pytest.raises(hw.HelperError):
        hw._science_dispatch('adc-idle',request)
    queue['staged'] = 0
    result = hw._science_dispatch('adc-idle',request)
    assert result['mode']=='idle' and 'rail_fraction' in result['channels'][0]['iq']
    assert hw._science_dispatch('adc-idle',request)==result
    core.capture_preview_calibration_quiescent.assert_called_once()
    assert json.loads(hw._science_path().read_text())['owner'] is None
