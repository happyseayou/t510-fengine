"""Routing changes preserve a running source and never replay unknown writes."""
from copy import deepcopy
from hashlib import sha256
import pytest

from python import t510_hw as hw, t510_routing as routing
from python import t510_science_control as science
from t510_routing_fixture import RoutingCore, routing_hardware


@pytest.fixture
def core(tmp_path):
    board = RoutingCore()
    with routing_hardware(board, tmp_path):
        yield board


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


@pytest.mark.parametrize('state',['REJECTED','UNKNOWN'])
def test_timing_failure_receipt_exposes_the_exact_error_and_phase(core,state):
    operation='00000000-0000-4000-8000-000000000123'
    result={'code':'TIMING_QUALIFICATION_REJECTED','error':'weak peak','mapping_install_started':False}
    record={'state':state,'sha256':'ab'*32,'action':'timing-qualify','error':'weak peak','result':result}
    science.save(hw._independent_path('source'),{'state':'VERIFIED','operations':{operation:record}})
    receipt=hw._science_operation_status({'request':{'operation_id':operation}})
    assert receipt['state']==state and receipt['error']=='weak peak' and receipt['result']==result
    assert receipt['request_sha256']==record['sha256'] and receipt['request_hash_kind']=='timing'
    assert core.writes==[]


FLOW_WRITE = 'flow-routing-configure'


def flow_request(snapshot, sequence=1):
    return {
        'request': {
            'expected_board_id': snapshot['board_id'],
            'expected_route_sha256': snapshot['route_sha256'],
            'receiver_stream_accepting': False,
            'endpoints': [deepcopy(row) for row in snapshot['endpoints'] if row['enabled']],
        },
        'science_context': {
            'owner_id': 'hub:environment', 'owner_generation': '9007199254740993',
            'observation_id': 'environment',
            'operation_id': f'00000000-0000-0000-0000-{sequence:012d}',
        },
    }


def operation_receipt(req):
    return hw._science_operation_status({'request': {'operation_id': req['science_context']['operation_id']}})


@pytest.mark.parametrize(('rate', 'mode', 'endpoint_ids'), [
    (160, 'time_only', range(8)),
    (160, 'spec_only', range(8, 24)),
    (160, 'time_spec', range(24)),
    (320, 'time_only', range(8)),
    (320, 'spec_only', range(8, 24)),
])
def test_flow_routing_respects_live_profiles_and_keeps_other_endpoints(core, rate, mode, endpoint_ids):
    core.set_profile(rate, mode)
    before = routing.read_flows(core)
    req = flow_request(before)
    rows = req['request']['endpoints']
    assert [row['endpoint_id'] for row in rows] == list(endpoint_ids)
    assert (before['profile']['sample_rate_msps'], before['profile']['mode']) == (rate, mode)

    changed = [rows[0]]
    if mode == 'time_spec':
        changed.extend([rows[8], rows[16]])
    for i, row in enumerate(changed):
        row.update(destination_ip=f'192.0.2.{20 + i}', destination_mac=f'02:00:00:00:00:{20+i:02x}',
                   destination_port=7901 + i * 17, source_port=9901 + i * 11)
    # The request order is arbitrary; evidence and hardware writes stay in endpoint order.
    rows.reverse()
    core.source['source_epoch'] = '9007199254740995'
    owner = {k: v for k, v in req['science_context'].items() if k != 'operation_id'}
    source_journal = {'state': 'ACTIVE', 'owner': dict(owner, session_id=core.source['source_epoch']),
                      'operations': {}}
    source_path = hw._independent_path('source')
    science.save(source_path, source_journal)
    core.queue.update(staged=32, cancelled=True)
    result = hw._science_dispatch(FLOW_WRITE, req)

    ids = [row['endpoint_id'] for row in changed]
    assert [row['id'] for row in core.writes] == ids
    expected = deepcopy(before['endpoints'])
    for row in changed:
        expected[row['endpoint_id']] = row
    assert result['endpoints'] == expected
    assert result['applied'] is True
    assert result['changed_endpoint_ids'] == ids
    assert result['previous_route_sha256'] == before['route_sha256'] != result['route_sha256']
    assert result['time_routes'] == before['time_routes']
    assert result['spec_routes'] == before['spec_routes']
    assert result['source'] == before['source']
    preserved = result['preserved_identity']
    assert preserved['unchanged'] and preserved['before'] == preserved['after']
    assert preserved['after']['source']['source_epoch'] == '9007199254740995'
    assert preserved['after']['receiver_queue'] == core.queue
    assert core.source['raw_sample0'] == '200'
    assert science.load(source_path) == source_journal
    assert result['receiver_evidence'] == 'not_assessed' and result['science_qualified'] is False
    receipt = operation_receipt(req)
    hashed = science.canonical({'command': FLOW_WRITE, 'body': req['request'], 'owner': owner})
    assert receipt['request_sha256'] == sha256(hashed.encode()).hexdigest()
    assert receipt['request_hash_kind'] == 'legacy'
    assert receipt['state'] == 'DONE' and receipt['result'] == result


def test_flow_readback_reports_route_counters_and_time_stripes(core):
    core.set_profile(160, 'time_spec')
    before = routing.read_flows(core)
    core.live['streaming'] = 1
    core.time_routes[0]['hit_count'] = 0xffffffff
    core.routes[8]['hit_count'] = 50
    observed = routing.read_flows(core)
    assert observed['route_sha256'] == before['route_sha256']
    assert observed['streaming'] is True
    assert observed['observed_at_unix_ns'].isdigit()
    assert observed['time_input_mask'] == 0xff
    assert observed['time_multiflow'] == {'enabled': True, 'base_endpoint': 0, 'count': 8}
    assert [row['endpoint_id'] for row in observed['endpoints'] if row['stream'] == 'TIME'] == list(range(8))
    assert observed['time_routes'][0]['input_mask'] == 0xff
    assert observed['time_routes'][0]['hit_count'] == 0xffffffff
    assert observed['spec_routes'][8]['endpoint_id'] == 16
    assert observed['spec_routes'][8]['hit_count'] == 50
    assert observed['hit_count_scope'] == 'board_route'
    assert 'hit_count' not in observed['endpoints'][0] and not core.writes


@pytest.mark.parametrize('board_id', [117, 130])
def test_rerouting_one_spec_block_preserves_the_other_receivers_ranges(core, board_id):
    core.live['board_id'] = board_id
    split = flow_request(routing.read_flows(core))
    for row in split['request']['endpoints'][:8]:
        row.update(destination_ip='192.0.2.31', destination_mac='02:00:00:00:00:31')
    assigned = hw._science_dispatch(FLOW_WRITE, split)

    core.writes.clear()
    update = flow_request(assigned, sequence=2)
    update['request']['endpoints'][8]['destination_port'] = 12345
    result = hw._science_dispatch(FLOW_WRITE, update)
    assert [row['id'] for row in core.writes] == [16]
    for row in result['endpoints'][8:16]:
        assert row['destination_ip'] == '192.0.2.31'
    assert result['endpoints'][17:] == assigned['endpoints'][17:]
    assert result['preserved_identity'] == assigned['preserved_identity']


def test_stale_plan_rejected_under_same_owner_without_poisoning_journal(core):
    before = routing.read_flows(core)
    first = flow_request(before)
    stale = flow_request(before, sequence=2)
    first['request']['endpoints'][0]['destination_port'] = 12345
    latest = hw._science_dispatch(FLOW_WRITE, first)
    original_uuid = science.load(hw._science_path())['last_operation']
    with pytest.raises(hw.FlowRoutingRejected, match='revision changed'):
        hw._science_dispatch(FLOW_WRITE, stale)
    rejected = operation_receipt(stale)
    assert rejected['state'] == 'REJECTED' and rejected['request'] == stale['request']
    assert science.load(hw._science_path())['last_operation'] == original_uuid
    assert science.load(hw._science_path())['state'] == 'VERIFIED'

    refreshed = flow_request(latest, sequence=3)
    accepted = hw._science_dispatch(FLOW_WRITE, refreshed)
    assert accepted['changed_endpoint_ids'] == [] and len(core.writes) == 1
    with pytest.raises(hw.FlowRoutingRejected, match='revision changed'):
        hw._science_dispatch(FLOW_WRITE, stale)
    assert operation_receipt(stale) == rejected


@pytest.mark.parametrize(('reason', 'message'), [
    ('320_mixed', 'workpoint'),
    ('streaming', 'stopped'),
    ('armed', 'stopped'),
    ('control', 'stopped'),
    ('pps', 'stopped'),
    ('publishing', 'stopped'),
    ('staged', 'empty or cancelled'),
    ('board', 'identity mismatch'),
    ('spec_geometry', 'sixteen complete'),
    ('time_layout', 'eight sequenced'),
    ('enabled_mask', 'enable mask'),
    ('wrong_group', 'enable mask'),
])
def test_invalid_live_state_rejects_before_first_endpoint_write(core, reason, message):
    if reason == '320_mixed':
        core.set_profile(320, 'time_spec')
    elif reason == 'pps':
        core.sync['prepared'] = True
    elif reason == 'control':
        core.ctrl.read = lambda address: 1
    elif reason in ('streaming', 'armed'):
        core.live[reason] = 1
    elif reason in ('publishing', 'staged'):
        core.queue[reason] = 1
    elif reason == 'spec_geometry':
        core.routes[2]['chan0'] = 0
    elif reason == 'time_layout':
        core.set_profile(160, 'time_spec')
        core.live['rfdc_active_mask'] = 0xfffe
    elif reason == 'enabled_mask':
        core.endpoints[8]['enable'] = False

    snapshot = routing.read_flows(core)
    req = flow_request(snapshot)
    if reason == 'board':
        req['request']['expected_board_id'] += 1
    elif reason == 'enabled_mask':
        rows = req['request']['endpoints']
        rows.insert(0, dict(snapshot['endpoints'][8], enabled=True))
    elif reason == 'wrong_group':
        req['request']['endpoints'] = [dict(row, enabled=True) for row in snapshot['endpoints'][:8]]
    with pytest.raises(hw.FlowRoutingRejected, match=message):
        hw._science_dispatch(FLOW_WRITE, req)
    assert core.writes == []
    assert operation_receipt(req)['state'] == 'REJECTED'
    assert science.load(hw._science_path())['owner'] is None


def test_incomplete_group_and_foreign_controller_cannot_write(core):
    req = flow_request(routing.read_flows(core))
    partial = deepcopy(req)
    partial['request']['endpoints'].pop()
    with pytest.raises(ValueError, match='complete'):
        hw._science_dispatch(FLOW_WRITE, partial)
    science.save(hw._independent_path('source'), {'state': 'ACTIVE', 'owner': {
        'owner_id': 'other', 'owner_generation': '1', 'observation_id': 'other'}, 'operations': {}})
    with pytest.raises(hw.HelperError, match='another controller'):
        hw._science_dispatch(FLOW_WRITE, req)
    assert operation_receipt(req)['state'] == 'NOT_FOUND'
    assert core.writes == []


def test_flow_receipt_repeats_exact_result_after_handover(core):
    req = flow_request(routing.read_flows(core))
    req['request']['endpoints'][0]['destination_port'] = 12345
    first = hw._science_dispatch(FLOW_WRITE, req)
    state = science.load(hw._science_path())
    state['owner'] = {'owner_id': 'new', 'owner_generation': '1', 'observation_id': 'new'}
    science.save(hw._science_path(), state)
    core.live['streaming'] = 1
    assert hw._science_dispatch(FLOW_WRITE, req) == first
    req['request']['endpoints'][0]['destination_port'] += 1
    with pytest.raises(hw.HelperError, match='different request'):
        hw._science_dispatch(FLOW_WRITE, req)
    assert len(core.writes) == 1


@pytest.mark.parametrize(('failure', 'message'), [
    ('partial', 'lost MMIO'),
    ('readback', 'readback mismatch'),
    ('source', 'identity changed'),
    ('receiver', 'identity changed'),
    ('helper_error', 'malformed readback'),
])
def test_postwrite_errors_hold_original_receipt_and_fence_new_writes(core, monkeypatch, failure, message):
    req = flow_request(routing.read_flows(core))
    for row in req['request']['endpoints'][:2]:
        row['destination_port'] += 400
    original = core.configure_tx_endpoints

    def faulty_write(rows):
        core.fail = failure == 'partial'
        original(rows)
        if failure == 'readback':
            core.endpoints[0]['dst_port'] = 65535
        elif failure == 'source':
            core.source['source_epoch'] = '123'
        elif failure == 'receiver':
            core.queue['session_id'] = '123'
        elif failure == 'helper_error':
            raise ValueError('malformed readback')

    monkeypatch.setattr(core, 'configure_tx_endpoints', faulty_write)
    with pytest.raises(hw.HelperError, match=message) as error:
        hw._science_dispatch(FLOW_WRITE, req)
    assert error.value.code == 'FLOW_ROUTING_OUTCOME_UNKNOWN'
    assert error.value.exit_code == hw.EXIT_HARDWARE_UNAVAILABLE
    writes = deepcopy(core.writes)
    assert len(writes) == (1 if failure == 'partial' else 2)
    receipt = operation_receipt(req)
    assert receipt['state'] == 'UNKNOWN' and receipt['request'] == req['request']
    assert 'result' not in receipt

    with pytest.raises(hw.HelperError, match='interrupted'):
        hw._science_dispatch(FLOW_WRITE, req)
    fresh = flow_request(routing.read_flows(core), sequence=2)
    with pytest.raises(hw.HelperError, match='read back and stop'):
        hw._science_dispatch(FLOW_WRITE, fresh)
    independent = fresh['science_context']
    with pytest.raises(hw.HelperError, match='original flow routing'):
        hw._science_dispatch('independent-receiver-configure', {'request': independent})
    assert core.writes == writes


def test_worker_exit_leaves_a_durable_intent_and_no_replay(core, monkeypatch):
    req = flow_request(routing.read_flows(core))
    req['request']['endpoints'][0]['destination_port'] += 500
    original = core.configure_tx_endpoints

    def interrupted_write(rows):
        op = req['science_context']['operation_id']
        intent = science.load(hw._science_path())['legacy_operations'][op]
        assert intent['state'] == 'MUTATING' and intent['request'] == req['request']
        original(rows)
        raise SystemExit(99)

    monkeypatch.setattr(core, 'configure_tx_endpoints', interrupted_write)
    with pytest.raises(SystemExit):
        hw._science_dispatch(FLOW_WRITE, req)
    assert science.load(hw._science_path())['state'] == 'MUTATING'
    assert operation_receipt(req)['state'] == 'UNKNOWN'
    with pytest.raises(hw.HelperError, match='interrupted'):
        hw._science_dispatch(FLOW_WRITE, req)
    assert len(core.writes) == 1


def test_failed_stop_keeps_flow_owner_and_original_unknown_receipt(core, monkeypatch):
    req = flow_request(routing.read_flows(core))
    req['request']['endpoints'][0]['destination_port'] += 500
    core.fail = True
    with pytest.raises(hw.HelperError, match='lost MMIO'):
        hw._science_dispatch(FLOW_WRITE, req)
    original_receipt = operation_receipt(req)

    stop = flow_request(routing.read_flows(core), sequence=2)
    stop['request'] = {}

    def failed_stop(request):
        raise OSError('stop readback lost')

    monkeypatch.setitem(hw.COMMANDS, 'stop', failed_stop)
    with pytest.raises(OSError, match='stop readback lost'):
        hw._science_dispatch('stop', stop)
    configure = flow_request(routing.read_flows(core), sequence=3)['science_context']
    with pytest.raises(hw.HelperError, match='original flow routing'):
        hw._science_dispatch('independent-receiver-configure', {'request': configure})
    assert operation_receipt(req) == original_receipt
    assert operation_receipt(stop)['state'] == 'UNKNOWN'

    monkeypatch.setitem(hw.COMMANDS, 'stop', lambda request: {'stopped': True})
    stop['science_context']['operation_id'] = '00000000-0000-0000-0000-000000000004'
    hw._science_dispatch('stop', stop)
    assert science.load(hw._science_path())['owner'] is None
    assert operation_receipt(req) == original_receipt
    assert len(core.writes) == 1


def test_flow_request_cannot_collide_with_independent_journal(core):
    req = flow_request(routing.read_flows(core))
    op = req['science_context']['operation_id']
    science.save(hw._independent_path('receiver'), {'operations': {
        op: {'state': 'UNKNOWN', 'sha256': 'ab' * 32, 'command': 'receiver', 'action': 'load'},
    }})
    with pytest.raises(hw.HelperError, match='already belongs') as error:
        hw._science_dispatch(FLOW_WRITE, req)
    assert error.value.code == 'OPERATION_ID_COLLISION'
    assert operation_receipt(req)['kind'] == 'receiver'
    assert not core.writes
