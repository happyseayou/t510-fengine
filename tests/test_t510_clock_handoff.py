"""RFDC clock handoff contract, including failures before observation setup."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from python.t510_control import FEngineConfig, FEngineController
from python.t510_fengine import T510FEngine


class ReachedMts(Exception):
    pass


def setup_core(monkeypatch, *, fail_shutdown=None, lock=True):
    monkeypatch.setattr('python.t510_fengine.time.sleep',lambda _:None)
    core=object.__new__(T510FEngine)
    events=[];quiesced=set()
    names=[f'{kind}{index}' for kind in ('adc','dac') for index in range(4)]
    class Tile:
        def __init__(self,name):self.name=name
        def Shutdown(self):
            events.append('shutdown:'+self.name)
            if self.name==fail_shutdown:raise RuntimeError('shutdown failed')
            quiesced.add(self.name)
        def Reset(self):
            assert 'clock' in events, 'reset before stable clock'
            events.append('reset:'+self.name)
    core.rfdc=SimpleNamespace(adc_tiles=[Tile(n) for n in names[:4]],dac_tiles=[Tile(n) for n in names[4:]])
    status={'configured':True,'selected_ref':'external_10mhz',
            'profile_id':core.PRODUCTION_CLOCK_PROFILE,'pll1_lock':1,'pll2_lock':1,'sysref_policy':'continuous'}
    core.clock=SimpleNamespace(read_status=Mock(return_value=status))
    core.stop=Mock(side_effect=lambda:events.append('stop'))
    def configure_clock(**kwargs):
        assert quiesced==set(names), 'LMK interrupted before every RFDC tile shut down'
        events.append('clock')
        return dict(status,configured=lock)
    core.configure_clock=Mock(side_effect=configure_clock)
    for name in ('_write_sync_config','set_adc_active_mask','set_sync_mode','set_mode','configure_rfdc'):
        setattr(core,name,Mock())
    core._configure_rfdc_sysref_locked_pair=Mock(side_effect=ReachedMts())
    return core,events,names


def initialize(core,**kwargs):
    return core.apply_sysref_locked_observation_config(observe_center_hz=200e6,
        dac_signal_hz=200e6,initialize=True,force_clock_reconfigure=True,**kwargs)


def test_every_tile_shuts_down_before_clock_interrupt_and_reset(monkeypatch):
    core,events,names=setup_core(monkeypatch)
    with pytest.raises(ReachedMts):initialize(core)
    assert events==['stop']+['shutdown:'+n for n in names]+['clock']+['reset:'+n for n in names]
    core._configure_rfdc_sysref_locked_pair.assert_called_once()


@pytest.mark.parametrize('tile',[f'{kind}{index}' for kind in ('adc','dac') for index in range(4)])
def test_any_shutdown_failure_prevents_clock_reset_and_mts(monkeypatch,tile):
    core,events,_=setup_core(monkeypatch,fail_shutdown=tile)
    with pytest.raises(RuntimeError,match='shutdown failed'):initialize(core)
    core.configure_clock.assert_not_called()
    assert not any(e.startswith('reset:') for e in events)
    core._configure_rfdc_sysref_locked_pair.assert_not_called()


def test_clock_lock_failure_prevents_reset_and_mts(monkeypatch):
    core,events,_=setup_core(monkeypatch,lock=False)
    with pytest.raises(RuntimeError,match='clock did not lock'):initialize(core)
    assert not any(e.startswith('reset:') for e in events)
    core._configure_rfdc_sysref_locked_pair.assert_not_called()


def test_preserved_clock_still_runs_mts_without_shutdown_or_rewrite(monkeypatch):
    core,events,_=setup_core(monkeypatch)
    with pytest.raises(ReachedMts):
        core.apply_sysref_locked_observation_config(observe_center_hz=200e6,dac_signal_hz=200e6,
            initialize=True,force_clock_reconfigure=False,require_clock_preserved=True)
    assert events==['stop']
    core.configure_clock.assert_not_called()
    core._configure_rfdc_sysref_locked_pair.assert_called_once()


def test_prepare_mutes_dac_before_initialization_can_fail():
    core=Mock()
    def fail(**kwargs):
        core.set_dac_enable_mask.assert_called_once_with(0)
        raise RuntimeError('RFDC restart failed')
    core.apply_mts_locked_observation_config.side_effect=fail
    controller=FEngineController('unused.bit',core=core)
    with pytest.raises(RuntimeError,match='RFDC restart failed'):
        controller.prepare(FEngineConfig(),fresh_download=False)
    core.configure_science.assert_not_called()
    core.start.assert_not_called()


@pytest.mark.parametrize('failure',['shutdown','clock'])
def test_full_handoff_failure_never_downloads_or_resets_after_failed_prerequisite(monkeypatch,failure):
    from python import t510_hw as hw
    controller=Mock();core=controller.require_core.return_value
    monkeypatch.setattr(hw,'_config_from_saved_request',Mock())
    if failure=='shutdown':core.shutdown_all_rfdc_tiles.side_effect=RuntimeError('shutdown failed')
    else:core.configure_clock.return_value={'configured':False}
    with pytest.raises(RuntimeError):
        hw._apply_clock_profile(controller,{},profile_id='160m_10m_cont_manual_clkin2',sample_rate_msps=320,center_mhz=200)
    controller.connect.assert_not_called()
    core.reset_all_rfdc_tiles.assert_not_called()
    controller.prepare.assert_not_called()
