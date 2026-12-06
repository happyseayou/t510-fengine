"""Board-wide, stopped routing transactions under the Agent's hardware lock."""
import hashlib
from ipaddress import IPv4Address
import re
import time

from . import t510_independent_control as independent
from . import t510_science_control as science

SCHEMA = 't510.routing.v1'
FLOW_SCHEMA = 't510.flow-routing.v1'
IDS = tuple(range(8, 24))
TIME_IDS = tuple(range(8))
ALL_IDS = TIME_IDS + IDS
PROFILE_ENDPOINTS = {'spec_only': IDS, 'time_only': TIME_IDS, 'time_spec': ALL_IDS}
FIELDS = {'endpoint_id', 'stream', 'enabled', 'destination_ip',
          'destination_mac', 'source_port', 'destination_port'}
SOURCE_KEYS = ('source_epoch', 'time_mapping_id', 'sky_time_mapping_id',
               'dac_origin', 'adc_origin', 'source_to_adc_ticks',
               'baseband_frequency_hz')


def capabilities():
    return {'schema': SCHEMA, 'endpoint_ids': list(IDS), 'all_spec_blocks_required': True,
            'frequency_selection': 'receiver_only', 'requires_stopped_unarmed': True,
            'requires_receiver_stream_accepting_false': True,
            'preserves_source_epoch_and_time_mappings': True,
            'source_may_remain_running': True, 'operation_receipts': True}


def validate(body, *, flows=False):
    fields = {'expected_board_id', 'receiver_stream_accepting', 'endpoints'}
    if flows:
        fields.add('expected_route_sha256')
    if not isinstance(body, dict) or set(body) != fields:
        raise ValueError('invalid routing request fields')
    if flows and (not isinstance(body['expected_route_sha256'], str) or
                  not re.fullmatch('[0-9a-f]{64}', body['expected_route_sha256'])):
        raise ValueError('expected_route_sha256 must be the SHA256 from the flow readback')
    if type(body['expected_board_id']) is not int or not 0 <= body['expected_board_id'] <= 65535:
        raise ValueError('invalid board id')
    if body['receiver_stream_accepting'] is not False:
        raise ValueError('receiver_stream_accepting must be false')
    endpoints = body['endpoints']
    allowed_lengths = (8, 16, 24) if flows else (16,)
    allowed_ids = ALL_IDS if flows else IDS
    if not isinstance(endpoints, list) or len(endpoints) not in allowed_lengths:
        raise ValueError('complete enabled endpoint table required')
    seen = set()
    for row in endpoints:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError('routing endpoint fields')
        eid = row['endpoint_id']
        if type(eid) is not int or eid not in allowed_ids or eid in seen:
            raise ValueError('duplicate or invalid endpoint ID')
        seen.add(eid)
        if row['stream'] != ('TIME' if eid < 8 else 'SPEC') or row['enabled'] is not True:
            raise ValueError('enabled endpoint with matching TIME/SPEC identity required')
        ip = IPv4Address(row['destination_ip'])
        if str(ip) != row['destination_ip'] or ip.is_multicast or ip.is_unspecified or int(ip) == 0xffffffff:
            raise ValueError('canonical unicast destination IPv4 required')
        mac = row['destination_mac']
        if not isinstance(mac, str) or not re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', mac):
            raise ValueError('canonical lower-case destination MAC required')
        if int(mac[:2], 16) & 1 or mac == '00:00:00:00:00:00':
            raise ValueError('unicast destination MAC required')
        for field in ('source_port', 'destination_port'):
            if type(row[field]) is not int or not 1 <= row[field] <= 65535:
                raise ValueError('UDP ports must be integers in 1..65535')
    if flows and tuple(sorted(seen)) not in PROFILE_ENDPOINTS.values():
        raise ValueError('supply all eight TIME, all sixteen SPEC, or both complete groups')
    return sorted(endpoints, key=lambda row: row['endpoint_id'])


def _endpoint(row):
    return {'endpoint_id': row['id'], 'stream': 'TIME' if row['id'] < 8 else 'SPEC', 'enabled': bool(row['enable']),
            'destination_ip': row['ip'], 'destination_mac': row['mac'],
            'source_port': row['src_port'], 'destination_port': row['dst_port']}


def read(core):
    state = core.read_status()
    if state['core_version'] != independent.CORE:
        raise RuntimeError('routing requires core3a')
    return {'schema': SCHEMA, 'board_id': state['board_id'],
            'source': core.read_tx_source_identity(),
            'endpoints': [_endpoint(row) for row in core.read_tx_endpoints(IDS)],
            'spec_routes': core.read_spec_route_table(16), 'capabilities': capabilities()}


class RoutingConflict(RuntimeError):
    """A board state or plan conflicts with routing requirements."""


def _quiescent(core):
    live = core.read_status()
    queue = independent.status(core, 'receiver')
    sync = core.read_scheduled_sync_status()
    if (live.get('streaming') or live.get('armed') or live.get('waiting_for_epoch') or
            int(core.ctrl.read(core.regs.CONTROL)) & 1 or
            any(sync.get(key) for key in ('prepared', 'armed', 'selected', 'streaming')) or
            any(queue.get(key) for key in ('armed', 'active', 'publishing'))):
        raise RoutingConflict('routing requires stopped, unarmed board and receiver queue')
    return live, queue


def _identity(core):
    source = science.source_status(core)
    if not source.get('supported'):
        raise RuntimeError('source identity readback unavailable')
    return {'source': {key: source[key] for key in SOURCE_KEYS},
            'receiver_time_context': independent.time_context(core),
            'network_source': core.read_tx_source_identity()}


def _write_endpoints(core, rows):
    core.configure_tx_endpoints([
        {'id': row['endpoint_id'], 'enable': True, 'ip': row['destination_ip'],
         'mac': row['destination_mac'], 'src_port': row['source_port'],
         'dst_port': row['destination_port']} for row in rows])


def _spec_layout_complete(routes):
    return len(routes) == 16 and all(
        (r['id'], r['enable'], r['endpoint_id'], r['chan0'], r['chan_count'])
        == (i, 1, 8 + i, 256 * i, 256) for i, r in enumerate(routes))


def _routing_revision(snapshot):
    config = {k: snapshot[k] for k in (
        'board_id', 'profile', 'source', 'endpoints', 'time_input_mask', 'time_multiflow')}
    for key in ('time_routes', 'spec_routes'):
        config[key] = [{k: v for k, v in r.items() if k != 'hit_count'} for r in snapshot[key]]
    return hashlib.sha256(science.canonical(config).encode()).hexdigest()


def read_flows(core, *, state=None):
    if state is None:
        state = core.read_status()
    if state['core_version'] != independent.CORE:
        raise RuntimeError('flow routing requires core3a')
    rate_code = state['science_sample_rate_mode']
    mode_code = state['science_output_mode']
    multiflow = state['science_time_multiflow_control']
    snapshot = {
        'schema': FLOW_SCHEMA, 'board_id': state['board_id'],
        'streaming': bool(state['streaming']), 'armed': bool(state['armed']),
        'profile': {
            'sample_rate_code': rate_code, 'sample_rate_msps': {1: 160, 2: 320}.get(rate_code),
            'mode_code': mode_code, 'mode': {1: 'time_only', 2: 'spec_only', 3: 'time_spec'}.get(mode_code),
        },
        'source': core.read_tx_source_identity(),
        'endpoints': [_endpoint(r) for r in core.read_tx_endpoints(ALL_IDS)],
        'time_input_mask': state['rfdc_active_mask'] & 0xff,
        'time_multiflow': {'enabled': bool(multiflow & 1), 'base_endpoint': (multiflow >> 8) & 7,
                           'count': (multiflow >> 16) & 15},
        'time_routes': core.read_time_route_table(8), 'spec_routes': core.read_spec_route_table(16),
        'observed_at_unix_ns': str(time.time_ns()), 'evidence': 'board_register_readback',
        'hit_count_scope': 'board_route', 'receiver_evidence': 'not_assessed',
        'science_qualified': False,
    }
    if (tuple(r['endpoint_id'] for r in snapshot['endpoints']) != ALL_IDS
            or tuple(r['id'] for r in snapshot['time_routes']) != TIME_IDS
            or tuple(r['id'] for r in snapshot['spec_routes']) != tuple(range(16))):
        raise RuntimeError('incomplete hardware routing readback')
    snapshot['route_sha256'] = _routing_revision(snapshot)
    return snapshot


def prepare_flows(core, body):
    """Check the complete plan under the existing lock before any endpoint write."""
    requested = validate(body, flows=True)
    live, queue = _quiescent(core)
    before = read_flows(core, state=live)
    if before['board_id'] != body['expected_board_id']:
        raise RoutingConflict('routing expected board identity mismatch')
    if before['route_sha256'] != body['expected_route_sha256']:
        raise RoutingConflict('route revision changed since the flow readback')
    mode, rate = before['profile']['mode'], before['profile']['sample_rate_msps']
    if mode not in PROFILE_ENDPOINTS or rate is None or (rate == 320 and mode == 'time_spec'):
        raise RoutingConflict('unsupported current board workpoint')
    if queue['staged'] and not queue['cancelled']:
        raise RoutingConflict('routing requires an empty or cancelled receiver model queue')
    active = PROFILE_ENDPOINTS[mode]
    if (tuple(r['endpoint_id'] for r in requested) != active or
            tuple(r['endpoint_id'] for r in before['endpoints'] if r['enabled']) != active):
        raise RoutingConflict('endpoint enable mask and requested routes must match the configured workpoint')
    spec = before['spec_routes']
    if mode != 'time_only' and not _spec_layout_complete(spec):
        raise RoutingConflict('current workpoint requires sixteen complete SPEC blocks')
    if mode == 'time_only' and any(r['enable'] for r in spec):
        raise RoutingConflict('unexpected active SPEC route in TIME-only workpoint')
    time_routes = [r for r in before['time_routes'] if r['enable']]
    if mode == 'spec_only' and time_routes:
        raise RoutingConflict('unexpected active TIME route in SPEC-only workpoint')
    if mode != 'spec_only':
        standard_multiflow = {'enabled': True, 'base_endpoint': 0, 'count': 8}
        if (before['time_input_mask'] != 0xff or before['time_multiflow'] != standard_multiflow
                or not any(r['input_mask'] == before['time_input_mask'] for r in time_routes)):
            raise RoutingConflict('expected eight sequenced TIME endpoints for the full input mask')
    return before, requested, dict(_identity(core), receiver_queue=queue)


def apply_flows(core, before, requested, identity_before):
    """Apply the prechecked plan under the same lock; any failure here is uncertain."""
    rows = {r['endpoint_id']: r for r in requested}
    expected = dict(before, endpoints=[rows.get(r['endpoint_id'], r) for r in before['endpoints']])
    changed = [r for r in requested if before['endpoints'][r['endpoint_id']] != r]
    if changed:
        _write_endpoints(core, changed)
    live, queue = _quiescent(core)
    actual = read_flows(core, state=live)
    identity_after = dict(_identity(core), receiver_queue=queue)
    if actual['route_sha256'] != _routing_revision(expected):
        raise RuntimeError('flow routing readback mismatch; reconcile original operation')
    if identity_before != identity_after:
        raise RuntimeError('source or receiver identity changed; reconcile original operation')
    return dict(actual, applied=True, previous_route_sha256=before['route_sha256'],
                changed_endpoint_ids=[r['endpoint_id'] for r in changed],
                preserved_identity={'before': identity_before, 'after': identity_after, 'unchanged': True})


def apply(core, body):
    requested = validate(body)
    live, _ = _quiescent(core)
    if live['board_id'] != body['expected_board_id']:
        raise RuntimeError('routing expected board identity mismatch')
    before = read(core)
    if not _spec_layout_complete(before['spec_routes']):
        raise RuntimeError('routing requires the current complete sixteen-block SPEC route table')
    identity_before = _identity(core)
    _write_endpoints(core, requested)
    actual = read(core)
    identity_after = _identity(core)
    _quiescent(core)
    if actual['board_id'] != body['expected_board_id'] or actual['endpoints'] != requested:
        raise RuntimeError('routing destination readback mismatch; reconcile operation before further writes')
    if identity_before != identity_after:
        raise RuntimeError('routing source or time identity changed; reconcile operation before further writes')
    if actual['spec_routes'] != before['spec_routes']:
        raise RuntimeError('SPEC route table changed during stopped routing update')
    return {**actual, 'applied': True,
            'preserved_identity': {'unchanged': True, 'before': identity_before, 'after': identity_after},
            'science_qualified': False}
