from types import SimpleNamespace
import pytest
from python import t510_rf_workpoints as rf
from python import t510_independent_control as independent
from python import t510_science_control as journal


def rig(monkeypatch):
    writes = []
    class Block:
        def __init__(self, kind, channel):
            self.kind, self.channel = kind, channel
            self.settings = {'Freq': -200.0 if kind == 'adc' else 200.0, 'EventSource': 2, 'MixerMode': 1}
        @property
        def MixerSettings(self): return dict(self.settings)
        @MixerSettings.setter
        def MixerSettings(self, settings):
            if self.kind == 'adc' and settings.get('EventSource') == 0:
                raise ValueError('4 GSPS ADC rejects immediate mixer events')
            writes.append((self.kind, self.channel, settings)); self.settings = dict(settings)
        def UpdateEvent(self, event): pass
        def ResetNCOPhase(self): raise AssertionError('must not reset NCO phase')
    banks = {kind: [SimpleNamespace(blocks=[Block(kind, i) for i in range(8)])] for kind in ('adc', 'dac')}
    def mixers():
        return {'available': True, 'mixers': [{'kind': kind, 'tile': 0, 'block': i, 'frequency_mhz': block.MixerSettings['Freq']}
                for kind, tiles in banks.items() for i, block in enumerate(tiles[0].blocks)]}
    source = dict(source_epoch='9007199254740999', time_mapping_id='12', sky_time_mapping_id='13', baseband_frequency_hz=20_000_000, peak_adu=4000, flags=1)
    live = dict(board_id=1, science_sample_rate_msps=320, streaming=False)
    queues = {k: dict(armed=False, active=False, staged=0, publishing=False) for k in ('receiver', 'source')}
    queues['source']['active'] = True
    monkeypatch.setattr(independent, 'status', lambda core, kind: dict(queues[kind]))
    monkeypatch.setattr(journal, 'source_status', lambda core: dict(source))
    core = SimpleNamespace(read_status=lambda: dict(live), read_rfdc_mixer_frequencies=mixers,
                           rfdc=SimpleNamespace(adc_tiles=banks['adc'], dac_tiles=banks['dac']))
    body = dict(expected_board_id=1, receiver_stream_accepting=False, sample_rate_hz=320_000_000, center_hz=300_000_000, expected_other_center_hz=200_000_000)
    return core, body, writes, source, live, queues


def test_receiver_retunes_with_live_dac_and_preserves_source_epoch(monkeypatch):
    core, body, writes, source, live, queues = rig(monkeypatch)
    result = rf.apply(core, rf.prepare(core, 'receiver', body))
    assert result['after']['receiver']['center_hz'] == 300_000_000
    assert result['after']['source']['center_hz'] == 200_000_000
    assert len(writes) == 8 and {kind for kind, _, _ in writes} == {'adc'}
    assert result['preserved_source']['source_epoch'] == '9007199254740999'
    assert source['flags'] == 1 and queues['source']['active']
    assert not result['rf_phase_qualified'] and result['receiver_epoch_required']


def test_dac_retune_preserves_adc_and_refuses_an_active_source(monkeypatch):
    core, body, writes, source, live, queues = rig(monkeypatch)
    with pytest.raises(rf.Rejected, match='queue'): rf.prepare(core, 'source', body)
    assert not writes
    queues['source']['active'] = False
    source['flags'] = 0
    result = rf.apply(core, rf.prepare(core, 'source', {**body, 'center_hz': 250_000_000}))
    assert result['after']['receiver']['center_hz'] == 200_000_000
    assert result['after']['source']['center_hz'] == 250_000_000
    assert len(writes) == 8 and {kind for kind, _, _ in writes} == {'dac'}


@pytest.mark.parametrize('change', ['streaming', 'rate', 'other', 'queue', 'scheduled_sync'])
def test_rf_precheck_never_writes_an_unready_converter(monkeypatch, change):
    core, body, writes, source, live, queues = rig(monkeypatch)
    if change == 'streaming': live['streaming'] = True
    if change == 'rate': body['sample_rate_hz'] = 160_000_000
    if change == 'other': body['expected_other_center_hz'] = 250_000_000
    if change == 'queue': queues['receiver']['armed'] = True
    if change == 'scheduled_sync': core.read_scheduled_sync_status=lambda:{'armed':True}
    with pytest.raises(rf.Rejected): rf.prepare(core, 'receiver', body)
    assert not writes


def test_partial_rf_update_keeps_before_evidence_and_never_replays(monkeypatch, tmp_path):
    from python import t510_hw as hw
    import uuid
    core, body, writes, source, live, queues = rig(monkeypatch)
    def fail(_event): raise OSError('lost RFDC acknowledgement')
    core.rfdc.adc_tiles[0].blocks[3].UpdateEvent = fail
    monkeypatch.setattr(hw, '_controller', lambda request: SimpleNamespace(require_core=lambda: core))
    monkeypatch.setattr(hw, 'CORRECTION_STATE_PATH', tmp_path / 'correction.json')
    operation = str(uuid.uuid4())
    request = dict(request=body, science_context=dict(owner_id='hub:test',owner_generation='1',observation_id='test',operation_id=operation))
    with pytest.raises(OSError): hw._science_dispatch('receiver-workpoint', request)
    record = journal.load(hw._science_path())['legacy_operations'][operation]
    assert record['state'] == 'UNKNOWN'
    assert record['rf_workpoints_before']['receiver']['center_hz'] == 200_000_000
    assert record['source_identity_before']['source_epoch'] == source['source_epoch']
    count = len(writes)
    with pytest.raises(hw.HelperError, match='interrupted'): hw._science_dispatch('receiver-workpoint', request)
    assert len(writes) == count == 4
    assert not any(kind == 'dac' for kind, _, _ in writes)


def test_source_configuration_accepts_an_independently_tuned_adc(monkeypatch, tmp_path):
    core, body, writes, source, live, queues = rig(monkeypatch)
    for block in core.rfdc.adc_tiles[0].blocks:block.settings['Freq']=-300.
    source.update(flags=0, status=0)
    queues['source'].update(active=False, session_id='0', errors=0)
    core.regs=SimpleNamespace(BOARD_ID=4)
    registers={0:independent.CORE,4:1}
    core.ctrl=SimpleNamespace(read=lambda address:registers.get(address,0),write=lambda address,value:registers.__setitem__(address,value))
    session=str(int(source['source_epoch'])+1)
    request=dict(owner_id='hub:env',owner_generation='1',operation_id='configure-source',observation_id='env',
                 expected_board_id=1,session_id=session,kind='tone',rf_center_hz=200_000_000,rf_frequency_hz=220_000_000,
                 amplitude_percent=25,wiring_id='physical-wiring',expected_source_epoch=source['source_epoch'])
    monkeypatch.setattr(journal,'source_command',lambda *args:None)
    monkeypatch.setattr(journal,'require_source_prewarm',lambda *args:dict(source,output_enabled=False,baseband_frequency_hz=20_000_000,peak_adu=journal.PEAK_ADU))
    result=independent.execute(core,tmp_path/'source.json','source','configure',request)
    assert result['source']['baseband_frequency_hz']==20_000_000
    assert not writes
    assert rf.centers(core.read_rfdc_mixer_frequencies())['receiver']['center_hz']==300_000_000
