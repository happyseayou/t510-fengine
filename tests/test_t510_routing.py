"""Routing changes preserve a running source and never replay unknown writes."""
from copy import deepcopy
from types import SimpleNamespace
import pytest

from python import t510_hw as hw, t510_routing as routing
from python import t510_science_control as science


class Core:
    def __init__(self):
        self.live = dict(core_version=routing.independent.CORE, board_id=1, streaming=0, armed=0)
        self.sync = {}
        self.queue = dict(armed=False, active=False, publishing=False)
        self.context = dict(valid=True, busy=False, errors=0, receive_session_id='9', time_mapping_id='8')
        self.source = dict(supported=True, **{key: '42' for key in routing.SOURCE_KEYS}, raw_sample0='100')
        self.network = dict(ip='192.168.100.117', mac='02:00:00:00:00:01', src_port=4100)
        self.endpoints = [dict(id=i, enable=True, ip='192.168.100.162', mac='02:00:00:00:00:02', src_port=4100, dst_port=5000+i) for i in routing.IDS]
        self.routes = [dict(id=i, enable=1, endpoint_id=8+i, chan0=256*i, chan_count=256, hit_count=0) for i in range(16)]
        self.ctrl = SimpleNamespace(read=lambda address: 0)
        self.regs = SimpleNamespace(CONTROL=4)
        self.writes = []
        self.fail = False
        self.change_epoch = False

    def read_status(self): return deepcopy(self.live)
    def read_scheduled_sync_status(self): return deepcopy(self.sync)
    def read_tx_source_identity(self): return deepcopy(self.network)
    def read_tx_endpoints(self, ids): return deepcopy(self.endpoints)
    def read_spec_route_table(self, count): return deepcopy(self.routes)

    def configure_tx_endpoints(self, rows):
        for row in rows:
            self.writes.append(deepcopy(row))
            self.endpoints[row['id']-8] = deepcopy(row)
            if self.fail: raise OSError('lost MMIO after first endpoint write')
        # A running source counter/segment advances naturally; no reset occurs.
        self.source['raw_sample0'] = '200'
        if self.change_epoch: self.source['source_epoch'] = '43'


@pytest.fixture
def core(monkeypatch, tmp_path):
    core = Core()
    monkeypatch.setattr(routing.independent, 'status', lambda c, kind: deepcopy(c.queue))
    monkeypatch.setattr(routing.independent, 'time_context', lambda c: deepcopy(c.context))
    monkeypatch.setattr(routing.science, 'source_status', lambda c: deepcopy(c.source))
    monkeypatch.setattr(hw, '_controller', lambda request: SimpleNamespace(require_core=lambda: core))
    monkeypatch.setattr(hw, 'CORRECTION_STATE_PATH', tmp_path/'correction.json')
    return core


def body(core):
    rows = routing.read(core)['endpoints']
    for i, row in enumerate(rows):
        row['destination_ip'] = '192.168.100.163' if i % 2 else '192.168.100.162'
        row['destination_port'] = 20000 + 17*i  # Non-contiguous ports are valid.
    return dict(expected_board_id=1, receiver_stream_accepting=False, endpoints=rows)


def request(core):
    return {'request': body(core), 'science_context': {
        'owner_id': 'hub:environment', 'owner_generation': '1', 'observation_id': 'environment',
        'operation_id': '00000000-0000-0000-0000-000000000001'}}


def test_full_readback_preserves_running_source_and_time_bindings(core):
    result = hw._science_dispatch('routing-configure', request(core))
    assert result['applied'] is True and result['science_qualified'] is False
    assert len(core.writes) == 16 and all(row['enable'] for row in core.writes)
    assert result['preserved_identity']['before'] == result['preserved_identity']['after']
    assert core.source['raw_sample0'] == '200'
    assert result['endpoints'] == body(core)['endpoints']


@pytest.mark.parametrize('state', ['streaming', 'armed', 'queue_active', 'queue_armed', 'queue_publishing', 'scheduled'])
def test_quiescence_is_hardware_checked(core, state):
    if state.startswith('queue_'): core.queue[state[6:]] = True
    elif state == 'scheduled': core.sync['armed'] = True
    else: core.live[state] = 1
    with pytest.raises(RuntimeError, match='stopped'): routing.apply(core, body(core))
    assert core.writes == []


@pytest.mark.parametrize('fault', ['disabled', 'missing', 'duplicate', 'source_mutation', 'receiver_accepting'])
def test_invalid_topology_never_writes(core, fault):
    req = request(core)
    value = req['request']
    if fault == 'disabled': value['endpoints'][0]['enabled'] = False
    elif fault == 'missing': value['endpoints'].pop()
    elif fault == 'duplicate': value['endpoints'][0]['endpoint_id'] = 9
    elif fault == 'source_mutation': value['source'] = core.network
    else: value['receiver_stream_accepting'] = True
    with pytest.raises(ValueError): hw._science_dispatch('routing-configure', req)
    assert core.writes == []
    assert not hw._science_path().exists()


def test_owner_required_even_without_existing_session(core):
    with pytest.raises(hw.HelperError, match='headers'):
        hw._science_dispatch('routing-configure', {'request': body(core)})
    assert core.writes == []


def test_independent_source_owner_fences_routing(core):
    science.save(hw._independent_path('source'), {'state': 'ACTIVE', 'owner': {
        'owner_id': 'other', 'owner_generation': '1', 'observation_id': 'other'}, 'operations': {}})
    with pytest.raises(hw.HelperError, match='another controller'):
        hw._science_dispatch('routing-configure', request(core))
    assert core.writes == []


def test_unknown_independent_write_blocks_new_routing_even_for_same_owner(core):
    req=request(core)
    science.save(hw._independent_path('source'),{'state':'UNKNOWN','owner':{k:v for k,v in req['science_context'].items() if k!='operation_id'},'operations':{}})
    with pytest.raises(hw.HelperError,match='unresolved operation'):
        hw._science_dispatch('routing-configure',req)
    assert core.writes==[]


def test_routing_operation_must_be_retrievable_by_canonical_uuid(core):
    req=request(core);req['science_context']['operation_id']='not-a-uuid'
    with pytest.raises(ValueError):hw._science_dispatch('routing-configure',req)
    assert core.writes==[]


def test_done_receipt_is_immutable_and_not_reapplied(core):
    req = request(core)
    first = hw._science_dispatch('routing-configure', req)
    core.live['streaming'] = 1
    assert hw._science_dispatch('routing-configure', req) == first
    assert len(core.writes) == 16
    req['request']['endpoints'][0]['destination_port'] += 1
    with pytest.raises(hw.HelperError, match='different request'):
        hw._science_dispatch('routing-configure', req)
    assert len(core.writes) == 16


def test_unknown_receipt_never_replays_partial_writes(core):
    core.fail = True
    req = request(core)
    with pytest.raises(OSError): hw._science_dispatch('routing-configure', req)
    core.fail = False
    with pytest.raises(hw.HelperError, match='interrupted'):
        hw._science_dispatch('routing-configure', req)
    assert len(core.writes) == 1
    receipt = hw._science_operation_status({'request': {'operation_id': req['science_context']['operation_id']}})
    assert receipt['state'] == 'UNKNOWN' and 'result' not in receipt


def test_epoch_change_cannot_receive_success_receipt(core):
    core.change_epoch = True
    with pytest.raises(RuntimeError, match='identity changed'):
        hw._science_dispatch('routing-configure', request(core))
    assert science.load(hw._science_path())['state'] == 'UNKNOWN'


def test_time_evidence_never_promotes_pps_lock_to_common_time(core, monkeypatch):
    monkeypatch.setattr(routing.independent, 'pps_status', lambda c: {'recent': True, 'reference_locked': True, 'utc_second_qualified': False})
    evidence = routing.independent.time_evidence(core)
    assert evidence['qualification_state'] == 'UNQUALIFIED'
    assert evidence['common_time_proof'] is None
    assert evidence['real_multiboard_qualified'] is False
    assert evidence['output_identity']['effective_sample0'] is None


@pytest.mark.parametrize('kind', ['receiver', 'source', 'timing', 'old_timing'])
def test_unified_receipt_finds_exact_independent_and_timing_results(core, kind):
    operation='00000000-0000-0000-0000-000000000002'
    path=hw._science_path() if kind=='old_timing' else hw._independent_path('source' if kind=='timing' else kind)
    record={'state':'DONE','sha256':'ab'*32,'action':'timing-qualify' if 'timing' in kind else 'load', 'result':{'actual':'9007199254740993'}}
    if kind in ('receiver','source'):record['command']=kind
    science.save(path,{'operations':{operation:record}})
    receipt=hw._science_operation_status({'request':{'operation_id':operation}})
    assert receipt['result']==record['result'] and receipt['request_sha256']=='ab'*32
    assert receipt['request_hash_kind']==('timing' if 'timing' in kind else 'independent')
    assert core.writes==[]


def test_unified_receipt_rejects_cross_journal_uuid_collision(core):
    operation='00000000-0000-0000-0000-000000000002'
    for kind in ('receiver','source'):
        science.save(hw._independent_path(kind),{'operations':{operation:{'state':'UNKNOWN','sha256':'ab'*32,'command':kind,'action':'load'}}})
    with pytest.raises(hw.HelperError,match='multiple journals'):
        hw._science_operation_status({'request':{'operation_id':operation}})
