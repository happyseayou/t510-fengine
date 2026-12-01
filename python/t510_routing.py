"""Stopped-only SPEC destination changes; caller owns the hardware lock.

All sixteen blocks remain enabled. Frequency selection belongs to the receiver;
disabled endpoints are hardware errors, not a supported filtering mechanism.
"""
from ipaddress import IPv4Address
import re

from . import t510_independent_control as independent
from . import t510_science_control as science

SCHEMA = 't510.routing.v1'
IDS = tuple(range(8, 24))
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


def validate(body):
    if not isinstance(body, dict) or set(body) != {'expected_board_id', 'receiver_stream_accepting', 'endpoints'}:
        raise ValueError('routing requires expected_board_id, receiver_stream_accepting and endpoints only')
    if type(body['expected_board_id']) is not int or not 0 <= body['expected_board_id'] <= 65535:
        raise ValueError('invalid board id')
    if body['receiver_stream_accepting'] is not False:
        raise ValueError('receiver_stream_accepting must be false')
    endpoints = body['endpoints']
    if not isinstance(endpoints, list) or len(endpoints) != len(IDS):
        raise ValueError('all sixteen enabled SPEC endpoints are required')
    seen = set()
    for row in endpoints:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError('routing endpoint fields')
        eid = row['endpoint_id']
        if type(eid) is not int or eid not in IDS or eid in seen:
            raise ValueError('SPEC endpoint ids must occur exactly once in 8..23')
        seen.add(eid)
        if row['stream'] != 'SPEC' or row['enabled'] is not True:
            raise ValueError('all sixteen SPEC endpoints must remain enabled')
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
    return sorted(endpoints, key=lambda row: row['endpoint_id'])


def _endpoint(row):
    return {'endpoint_id': row['id'], 'stream': 'SPEC', 'enabled': bool(row['enable']),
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


def _quiescent(core):
    live = core.read_status()
    queue = independent.status(core, 'receiver')
    sync = core.read_scheduled_sync_status()
    if (live.get('streaming') or live.get('armed') or
            int(core.ctrl.read(core.regs.CONTROL)) & 1 or
            any(sync.get(key) for key in ('prepared', 'armed', 'selected')) or
            any(queue.get(key) for key in ('armed', 'active', 'publishing'))):
        raise RuntimeError('routing requires stopped, unarmed board and receiver queue')
    return live


def _identity(core):
    source = science.source_status(core)
    if not source.get('supported'):
        raise RuntimeError('source identity readback unavailable')
    return {'source': {key: source[key] for key in SOURCE_KEYS},
            'receiver_time_context': independent.time_context(core),
            'network_source': core.read_tx_source_identity()}


def apply(core, body):
    requested = validate(body)
    live = _quiescent(core)
    if live['board_id'] != body['expected_board_id']:
        raise RuntimeError('routing expected board identity mismatch')
    before = read(core)
    for block, row in enumerate(before['spec_routes']):
        if (row['id'], row['enable'], row['endpoint_id'], row['chan0'], row['chan_count']) != (block, 1, 8 + block, 256 * block, 256):
            raise RuntimeError('routing requires the current complete sixteen-block SPEC route table')
    if len(before['spec_routes']) != 16:
        raise RuntimeError('incomplete SPEC route table')
    identity_before = _identity(core)
    core.configure_tx_endpoints([
        {'id': row['endpoint_id'], 'enable': True, 'ip': row['destination_ip'],
         'mac': row['destination_mac'], 'src_port': row['source_port'],
         'dst_port': row['destination_port']} for row in requested])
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
