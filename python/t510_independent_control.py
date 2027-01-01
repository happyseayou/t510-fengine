"""Core3b queue transactions. Caller holds the exclusive hardware worker lock.

Owner is an environment; session is independently fenced for each queue. Intent
is durable before MMIO. The existing current journal encoder retains immutable
per-operation receipts and never replays an interrupted write.
"""
import errno
import hashlib
import json
import time
import uuid
from pathlib import Path
from . import t510_science_control as journal, t510_runtime_store as store
from . import t510_spec_quant as quant
from .t510_session import FORMAT, MAGIC, encode
from .t510_science_wire import uint

CORE=0x0001003b
BASE={'receiver':0xe600,'source':0xec00}
INPUT_BASE=0xea00
PPS_BASE=0xe900
TIME_BASE=0xeb00
ENVELOPE={'owner_id','owner_generation','operation_id','observation_id','expected_board_id','session_id'}
MAINTENANCE = 't510.model-maintenance.v1'

def receipt(path,operation_id):
    """Read under the same exclusive worker lock as execute; never replay MMIO."""
    import uuid
    if str(uuid.UUID(operation_id))!=operation_id:raise ValueError('canonical operation UUID required')
    record=store.lookup(path, journal.load(path), 'operations', operation_id)
    if record is None:return {'state':'NOT_FOUND','operation_id':operation_id}
    result={'state':record['state'],'operation_id':operation_id,'sha256':record['sha256']}
    if record['state']=='DONE':result['result']=journal.operation_result(path,record)
    return result

def capability(core):
    from .t510_integrity import capability as integrity_capability
    contract=(Path(__file__).resolve().parents[1]/'config/contracts/current.json').read_bytes()
    contracts_sha256=hashlib.sha256(contract).hexdigest()
    data=json.loads(contract)['data']
    return {'supported':int(core.ctrl.read(0))==CORE and quant.supported(core.ctrl),'data_origin':'hardware','component_contracts_sha256':contracts_sha256,'format':FORMAT,'queue_capacity':32,'segment_ticks':'640000000','descriptor_words':80,'independent_consumers':True,'operation_receipts':True,'lifecycle_receipts':True,'http_disconnect_preserves_execution':True,
        'spec_quantization':{'bits':list(quant.BITS) if quant.supported(core.ctrl) else [],
            'spectra_per_packet_by_bits':{'16':1,'8':2,'4':4},'header_bytes_by_bits':{'16':256,'8':384,'4':640},
            'shift_range':[0,15],'default_bits':16,'path':'/api/v2/receiver/configuration'},
        'protocol_version':data['spec_version'],
        'spectrum_quality':data['spectrum_quality'],
        'header_bytes':256,'time_kinds':['relative','simulated'],'real_utc_qualified':False,
        'online_dsa':dict(path='/api/v2/gain/dsa', method='POST', supported=int(core.ctrl.read(0))==CORE,
            schema='t510.dsa.v1', requires_receiver_isolation=True, requires_science_headers=True,
            requires_scheduled_stream=True, sample0_rate_hz=320000000,
            hardware_quality_marker=False, settling_verified=False),
        'rf_workpoints':__import__('python.t510_rf_workpoints',fromlist=['capability']).capability(),
        'source_output_gate':{'supported':int(core.ctrl.read(0))==CORE and int(core.ctrl.read(journal.SOURCE))==journal.SOURCE_FORMAT,
            'path':'/api/v2/source/output','default_enabled':False,'scope':'all_8_dac'},
        'source_clock':__import__('python.t510_source_clock',fromlist=['capability']).capability(),
        'model_maintenance':{'schema':MAINTENANCE,'path':'/api/v2/model-maintenance'},
        'pps_scheduler_snapshot':{'schema':'t510.pps-scheduler-snapshot.v1','path':'/api/v2/time/pps'},
        'integrity_diagnostics':integrity_capability(core),
        'common_time':{'schema':'t510.time-evidence.v1','path':'/api/v2/time/evidence','real_multiboard_qualified':False,'qualification_state':'UNQUALIFIED','tai_mapping_write_supported':False},
        'routing':{'path':'/api/v2/routing','schema':'t510.routing.v1','all_spec_blocks_required':True,'frequency_selection':'receiver_only'},
        'flow_routing':{'path':'/api/v2/routing/flows','schema':'t510.flow-routing.v1'},
        'actual_output_identity':{'transport':'SPEC_V7','effective_sample0_available_before_output':False,'register_context_is_output_proof':False,
            'configuration_readback_path':'/api/v2/status','configuration_readback_field':'spec_output_configuration'}}

def time_evidence(core):
    """Raw evidence only: counter/PPS observations do not qualify common UTC."""
    return {'schema':'t510.time-evidence.v1','board_id':core.read_status()['board_id'],
        'qualification_state':'UNQUALIFIED','real_utc_qualified':False,
        'real_multiboard_qualified':False,'common_time_proof':None,
        'reason':'board-local PPS has no qualified UTC label or inter-board offset bound',
        'receiver_time_context':time_context(core),'pps':pps_status(core),
        'output_identity':{'authority':'observed_SPEC_V7_header','register_context_is_output_proof':False,
            'effective_sample0':None,'spectrum_origin_sample0':None,
            'requires_actual_output_observation':True}}

def time_context(core):
    if int(core.ctrl.read(0))!=CORE:raise RuntimeError('time context requires core3b')
    c=core.ctrl
    if int(c.read(TIME_BASE+12))!=0x54494d32:raise RuntimeError('time context aperture identity mismatch')
    flags=int(c.read(TIME_BASE));names=('receive_session_id','time_mapping_id','anchor_sample0','anchor_tai_seconds','anchor_tai_fraction_ns','time_flags','source_session_id')
    values={name:str(int(c.read(TIME_BASE+128+8*i))|(int(c.read(TIME_BASE+132+8*i))<<32)) for i,name in enumerate(names)} if flags&2 else {}
    return {'busy':bool(flags&1),'valid':bool(flags&2),'errors':int(c.read(TIME_BASE+8)),**values}

def context_words(body):
    mapping=body['time_mapping']
    if not isinstance(mapping,dict) or set(mapping)!={'mapping_id','anchor_sample0','anchor_tai_seconds','anchor_tai_fraction_ns'}:raise ValueError('time mapping fields')
    if body['time_kind']=='tai':raise ValueError('real UTC requires board-local PPS qualification, which is not yet released')
    for value in mapping.values():
        if not isinstance(value,str) or not value.isascii() or not value.isdecimal():raise ValueError('time mapping uses decimal uint64 strings')
    mid,anchor,sec,frac=[uint(mapping[k]) for k in ('mapping_id','anchor_sample0','anchor_tai_seconds','anchor_tai_fraction_ns')]
    if mid==0 or frac>=1_000_000_000 or (body['time_kind']=='relative' and (sec or frac)) or (body['time_kind']=='simulated' and not sec):raise ValueError('time anchor convention')
    source=uint(body['source_session_id']) if body['input_kind']=='dac_loopback' else 0
    if (body['input_kind']=='dac_loopback' and not source) or (body['input_kind']=='external' and body['source_session_id'] is not None):raise ValueError('explicit source binding')
    values=[uint(body['session_id']),mid,anchor,sec,frac,{'relative':4,'simulated':2}[body['time_kind']]|(256 if source else 0),source]
    return [part for value in values for part in (value&0xffffffff,value>>32)]

def wait_context(core,valid):
    deadline=time.monotonic()+.5
    while True:
        state=time_context(core)
        if not state['busy'] and state['valid']==valid:return state
        if time.monotonic()>deadline:raise RuntimeError('receiver time binding acknowledgement unknown')
        time.sleep(.001)

def receiver_configuration(core, snapshot=False):
    if int(core.ctrl.read(0))!=CORE:raise RuntimeError('independent queues require core3b')
    c=core.ctrl
    if int(c.read(INPUT_BASE+0x24))!=0x494e5032:raise RuntimeError('receiver input aperture identity mismatch')
    flags=int(c.read(INPUT_BASE));applied=int(c.read(INPUT_BASE+8))
    return {'spec_quantization':quant.read(c, snapshot),'input_kind':'dac_loopback' if flags&1 else 'external','requires_pps':bool(flags&2),
        'flags':flags,'applied_flags':applied,'applied':flags==applied,
        'writable':bool(c.read(INPUT_BASE+12)),'errors':int(c.read(INPUT_BASE+4)),
        'tai_mapping_qualified':False,'time_context':time_context(core)}

def pps_status(core):
    """Fresh hardware capture; no claim that its pulse has a qualified UTC label."""
    if int(core.ctrl.read(0))!=CORE:raise RuntimeError('PPS capture requires core3b')
    c=core.ctrl
    if int(c.read(PPS_BASE+0x24))!=0x50505332:raise RuntimeError('PPS aperture identity mismatch')
    # The monitor sequence and scheduled-sync PPS counter have independent reset
    # histories. Bridge them at this capture instead of assuming equal values.
    scheduler_before=core._read64(core.regs.SYNC_CURRENT_PPS_LO)
    errors=int(c.read(PPS_BASE+32));before=time.time_ns();mono=time.monotonic_ns()
    c.write(PPS_BASE+4,1);deadline=time.monotonic()+.5
    while int(c.read(PPS_BASE))&1:
        if time.monotonic()>deadline:raise RuntimeError('PPS snapshot acknowledgement timeout')
    after=time.time_ns();mono_after=time.monotonic_ns();flags=int(c.read(PPS_BASE))
    scheduler_after=core._read64(core.regs.SYNC_CURRENT_PPS_LO)
    if not flags&2 or int(c.read(PPS_BASE+32))!=errors:raise RuntimeError('PPS snapshot was not accepted')
    def u64(offset):return str(int(c.read(PPS_BASE+offset))|(int(c.read(PPS_BASE+offset+4))<<32))
    return {'sample0':u64(8),'adc_sample0':u64(40),'pps_sequence':u64(16),'recent':bool(flags&4),'reference_locked':bool(flags&8),
        'scheduler_snapshot_schema':'t510.pps-scheduler-snapshot.v1',
        'scheduler_pps_count':str(scheduler_after),'scheduler_pps_coherent':scheduler_before==scheduler_after,
        'quantization_uncertainty_ticks':int(c.read(PPS_BASE+24)),'sample0_rate_hz':int(c.read(PPS_BASE+28)),
        'snapshot_before_ns':str(before),'snapshot_after_ns':str(after),
        'snapshot_monotonic_before_ns':str(mono),'snapshot_monotonic_after_ns':str(mono_after),
        'pps_edge_bracketed':False,'utc_second_qualified':False,'errors':errors}

def status(core,kind):
    if kind not in BASE:raise ValueError('model queue kind')
    if int(core.ctrl.read(0))!=CORE:raise RuntimeError('independent queues require core3b')
    b=BASE[kind];c=core.ctrl
    if int(c.read(b+0x24))!=MAGIC[kind]:raise RuntimeError('queue aperture identity mismatch')
    def u64(offset):
        # These are producer-side committed constants, changed only under the
        # same worker lock, not unlatched data-domain sample counters.
        return str(int(c.read(b+offset))|(int(c.read(b+offset+4))<<32))
    flags=int(c.read(b));published=int(c.read(b+0x18));consumed=int(c.read(b+0x1c))
    return {'kind':kind,'armed':bool(flags&1),'active':bool(flags&2),'expired':bool(flags&4),'time_invalid':bool(flags&8),'cancelled':bool(flags&16),
        'publishing':bool(flags&32),'full':bool(flags&64),'errors':int(c.read(b+0x20)),
        'published':published,'consumed':consumed,'staged':int(c.read(b+0x48)),
        'initial_count':int(c.read(b+0x4c)),'first_reference_sample0':u64(0x28),'queued_until_sample0':u64(0x30),
        'session_id':u64(0x38),'time_mapping_id':u64(0x40)}

class AppendRejected(ValueError):
    """The board can prove that no descriptor writes were started."""


def operation_path(path, operation):
    if str(uuid.UUID(operation)) != operation:
        raise ValueError('canonical operation UUID required')
    return Path(path).parent / 't510-model-operations' / (operation + '.json')


def pending_path(path):
    return Path(path).with_suffix('.append.json')


def unresolved_append(path):
    pending = journal.load(pending_path(path)).get('operation_id')
    if pending is None:
        return False
    return journal.load(operation_path(path, pending)).get('state') not in ('DONE', 'REJECTED')


def maintenance_clock(core, kind, path):
    state = journal.load(path) if kind == 'source' else {}
    if kind == 'source' and state.get('source_clock'):
        sample = journal.source_status(core)['raw_sample0']
        domain = 'dac_raw'
    else:
        sample = pps_status(core)['adc_sample0']
        domain = 'adc_raw'
    return {'clock_domain':domain, 'sample0':sample,
            'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip()}


def maintenance_status(core, path, kind):
    # Queue flags and the clock are sampled in one exclusive helper request.
    queue = status(core, kind)
    result = {'schema':MAINTENANCE, 'board_id':int(core.ctrl.read(core.regs.BOARD_ID)),
              'runtime_storage':store.health(Path(path).parent),
              'queue':queue, **maintenance_clock(core, kind, path)}
    if kind == 'receiver':
        counters = {
            'time_packets':'TIME_PACKET_COUNT', 'time_dropped':'TIME_DROPPED_COUNT',
            'spec_packets':'SPEC_PACKET_COUNT', 'spec_dropped':'SPEC_DROPPED_COUNT',
            'tx_frames_built':'TX_FRAME_BUILT_COUNT', 'tx_frames_sent':'TX_FRAME_SENT_COUNT',
            'tx_frames_dropped':'TX_FRAME_DROPPED_COUNT', 'tx_route_miss':'TX_ROUTE_MISS_COUNT',
            'tx_route_error':'TX_ROUTE_ERROR_COUNT', 'rfdc_dropped':'RFDC_DROPPED_COUNT',
            'science_dropped_beats':'SCIENCE_DROPPED_BEAT_COUNT',
        }
        read = lambda key: int(core.ctrl.read(getattr(core.regs, key)))
        flags = read('TX_LINK_STATUS_FLAGS')
        result['transmit'] = {
            'streaming': bool(read('STATUS') & 2),
            'qsfp': {'raw_flags':flags, 'link_up':bool(flags & 1)},
            'counters': {name:read(register) for name, register in counters.items()},
        }
    return result


def check_append_window(core, path, kind, window, queue, body):
    clock = maintenance_clock(core, kind, path)
    if (clock['boot_id'] != window['boot_id'] or clock['clock_domain'] != window['clock_domain']
            or uint(clock['sample0']) >= uint(window['not_after_sample0'])
            or queue['queued_until_sample0'] != window['expected_tail_sample0']
            or queue['session_id'] != body['session_id']
            or queue['time_mapping_id'] != body['time_mapping_id']
            or queue['errors'] or queue['expired'] or queue['cancelled'] or queue['time_invalid']):
        raise AppendRejected('append window, board epoch or queue tail changed')


def guarded_append(core, path, kind, body):
    operation = body['operation_id']
    record_path = operation_path(path, operation)
    intent = {'kind':kind, 'action':'append', 'body':body}
    digest = hashlib.sha256(journal.canonical(intent).encode()).hexdigest()
    prior = journal.load(record_path)
    if 'operation_id' in prior:
        if prior['request_sha256'] != digest:
            raise ValueError('operation ID conflict')
        return prior
    store.admit_receipt(record_path)
    window = body['admission']
    if len(journal.canonical(window)) > 512:
        raise ValueError('oversize append admission')
    receipt = {'operation_id':operation,'request_sha256':digest,
               'request_hash_kind':'maintenance','kind':kind,'action':'append',
               'admission':window}
    try:
        if not isinstance(window, dict) or set(window) != {'boot_id','clock_domain','not_after_sample0','expected_tail_sample0'}:
            raise ValueError('invalid append admission')
        execute(core, path, kind, 'load',
                {key:value for key,value in body.items() if key != 'admission'},
                append=(window, record_path, receipt))
    except (AppendRejected, KeyError, TypeError, ValueError) as error:
        # A failure after staging is handled by execute and leaves UNKNOWN.
        started = journal.load(record_path).get('state')
        if started in ('STARTED', 'UNKNOWN'):
            raise
        receipt.update(state='REJECTED', result={'code':'APPEND_NOT_ADMITTED','error':str(error)})
        journal.save(record_path, receipt)
        return receipt
    return journal.load(record_path)


def execute(core,path,kind,action,body,*,append=None):
    if kind not in BASE or action not in ('configure','output','prepare','load','commit','cancel','reset'):raise ValueError('queue operation')
    if not ENVELOPE<=set(body):raise ValueError('owner/session envelope missing')
    for key in ('owner_id','operation_id','observation_id'):
        if not isinstance(body[key],str) or not 1<=len(body[key])<=160:raise ValueError(key)
    for key in ('owner_generation','session_id'):
        if uint(body[key])==0:raise ValueError(key)
    if int(core.ctrl.read(0))!=CORE:raise RuntimeError('independent queues require core3b')
    if type(body['expected_board_id']) is not int or body['expected_board_id']!=int(core.ctrl.read(core.regs.BOARD_ID)):raise ValueError('board identity')
    encoded=[]
    packed_context=None
    source_frequency_word=None
    native_clock=None
    if action=='load':
        if set(body)!=ENVELOPE|{'format','time_mapping_id','sample_rate_msps','configuration_crc32','segments'} or body['format']!=FORMAT:raise ValueError('load contract')
        segments=body['segments']
        if not 1<=len(segments)<=32:raise ValueError('batch count')
        for i,s in enumerate(segments):
            encoded.append(encode(s,kind,body['session_id'],body['time_mapping_id'],body['sample_rate_msps'],body['configuration_crc32']))
            if i and (s['reference_sample0']!=segments[i-1]['valid_until_sample0'] or uint(s['segment_id'])<=uint(segments[i-1]['segment_id'])):raise ValueError('batch sequence')
    elif action=='output':
        if kind!='source' or set(body)!=ENVELOPE|{'expected_source_epoch','enabled'} or type(body['enabled']) is not bool:
            raise ValueError('source output contract')
        if body['expected_source_epoch']!=body['session_id']:
            raise ValueError('source output epoch differs from session')
    elif action=='configure':
        if kind=='receiver':
            if set(body)-{'spec_quantization'}!=ENVELOPE|{'input_kind','time_kind','time_mapping','source_session_id'} or body['input_kind'] not in ('external','dac_loopback') or body['time_kind'] not in ('relative','simulated','tai'):raise ValueError('receiver configuration')
            packed_context=context_words(body)
        else:
            expected=ENVELOPE|{'kind','rf_center_hz','rf_frequency_hz','amplitude_percent','wiring_id','expected_source_epoch'}
            from .t510_rf_workpoints import capability
            contract=capability()
            if set(body)!=expected or body['kind']!='tone' or not isinstance(body['wiring_id'],str) or not body['wiring_id']:
                raise ValueError('independent source configuration')
            center,rf,percent=(body[k] for k in ('rf_center_hz','rf_frequency_hz','amplitude_percent'))
            if (any(type(v) not in (int,float) for v in (center,rf,percent))
                    or rf-center not in contract['source_baseband_hz'] or not 0<percent<=100):
                raise ValueError('invalid source configuration: DAC center, baseband offset or amplitude')
            rate=core.read_status().get('science_sample_rate_msps',0)*1_000_000
            profile=next((p for p in contract['profiles'] if p['sample_rate_hz']==rate),None)
            if not profile or not profile['center_min_hz']<=center<=profile['center_max_hz']:
                raise ValueError('invalid source configuration: DAC center outside profile')
            uint(body['expected_source_epoch'])
            scale=contract['source_peak_adu']
            source_peak=max(scale['min'],int(percent*scale['full_scale']/100+0.5))
            source_frequency_word=int(rf-center)&0xffffffff
    elif action=='prepare':
        native=body.get('clock_domain')=='dac_native'
        fields={'clock_domain','sky_time_mapping_id','first_reference_sample0'} if native else {'physical_mapping_id','sky_time_mapping_id','first_reference_sample0'}
        if kind!='source' or set(body)!=ENVELOPE|fields:raise ValueError('source schedule contract')
        if uint(body['sky_time_mapping_id'])==0 or (not native and uint(body['physical_mapping_id'])==0):raise ValueError('nonzero schedule identities required')
        uint(body['first_reference_sample0'])
    elif set(body)!=ENVELOPE:raise ValueError('unexpected fields')
    owner={k:body[k] for k in ('owner_id','owner_generation','observation_id','session_id')}
    state=journal.load(path);op=body['operation_id'];digest=hashlib.sha256(journal.canonical({'kind':kind,'action':action,'body':body}).encode()).hexdigest()
    if unresolved_append(path) and action not in ('cancel', 'reset'):
        raise RuntimeError('original model append is unresolved')
    prior = store.lookup(path, state, 'operations', op)
    if append is not None and (state.get('owner') != owner or prior):
        raise AppendRejected('append requires the original active queue owner and a new operation UUID')
    if prior:
        if prior['sha256']!=digest:raise ValueError('operation ID conflict')
        if prior['state']=='DONE':return journal.operation_result(path,prior)
        raise RuntimeError('unknown operation; reconcile before another write')
    if state.get('owner') not in (None,owner):raise RuntimeError('queue owned by another session')
    if state.get('state') in ('MUTATING','UNKNOWN','FAULT') and action!='cancel':raise RuntimeError('queue requires reconciliation')
    hw=status(core,kind)
    if hw['session_id'] not in ('0',body['session_id']):raise RuntimeError('hardware session differs; cancel/reconcile previous session')
    if action=='output':
        if state.get('owner')!=owner or state.get('state') not in ('READY','VERIFIED'):
            raise RuntimeError('source output requires the current source owner')
        source=journal.source_status(core)
        if source['source_epoch']!=body['expected_source_epoch']:
            raise ValueError('stale source output epoch')
        if body['enabled'] and (not source['status']&1 or source['status']&(8|16|256)):
            raise ValueError('source unavailable for output')
    input_before=None
    if action=='configure' and kind=='receiver':
        qcfg=quant.validate(core.ctrl,body)
        input_before=receiver_configuration(core)
        if not input_before['writable']:raise ValueError('receiver configuration requires an empty, inactive queue')
    if action=='configure' and kind=='source':
        if hw['staged'] or hw['armed'] or hw['active']:raise ValueError('source configuration requires an empty, inactive source queue')
        source=journal.source_status(core)
        if source['source_epoch']!=body['expected_source_epoch'] or uint(body['session_id'])<=int(source['source_epoch']):raise ValueError('new source identity or expected epoch is stale')
        if source['status']&(2|4):raise ValueError('source still scheduled or active')
        if core.read_status().get('streaming',False) and receiver_configuration(core)['input_kind']=='dac_loopback':raise ValueError('stop linked loopback receiver before source reconfiguration')
        from .t510_rf_workpoints import centers
        actual=centers(core.read_rfdc_mixer_frequencies())['source']['center_hz']
        if actual is None or abs(actual-body['rf_center_hz'])>.001:raise ValueError('DAC RFDC center differs from source configuration')
    if action=='prepare' and body.get('clock_domain')=='dac_native':
        from . import t510_source_clock
        native_clock=t510_source_clock.precheck(core,body,hw)
    elif action=='prepare':
        source=journal.source_status(core)
        if source['source_epoch']!=body['session_id'] or source['time_mapping_id']!=body['physical_mapping_id'] or not source['status']&32 or source['status']&(2|4|8|16|256|512):raise ValueError('source physical time mapping is not ready')
        if state.get('active_time_mapping_id')!=body['physical_mapping_id'] or body['physical_mapping_id'] not in state.get('time_mappings',{}):raise ValueError('physical timing qualification receipt required')
        mapping=state['time_mappings'][body['physical_mapping_id']]
        if mapping.get('format')!=journal.MAPPING_FORMAT or mapping.get('correlation_basis')!=journal.CORRELATION_BASIS or mapping.get('source_clock_anchor',{}).get('format')!=journal.SOURCE_CLOCK_ANCHOR:
            raise ValueError('physical timing qualification contract changed')
        if mapping.get('chain_identity')!=journal.chain_identity(core,state):raise ValueError('physical signal chain changed; requalify timing')
        sampled,anchor=journal.source_clock_snapshot(core)
        if sampled['source_epoch']!=body['session_id']:raise ValueError('source epoch changed during timing verification')
        counter_continuity=journal.verify_source_clock_continuity(mapping,anchor)
        if hw['time_mapping_id']!=body['sky_time_mapping_id'] or hw['first_reference_sample0']!=body['first_reference_sample0'] or hw['initial_count']!=32:raise ValueError('source schedule differs from loaded sky model')
        if int(body['first_reference_sample0'])-int(source['source_to_adc_ticks'])-int(source['raw_sample0'])<320000000:raise ValueError('source start needs at least one second data-time lead')
    if action=='load':
        if hw['expired'] or hw['time_invalid'] or hw['cancelled']:raise ValueError('model queue is terminal; cancel/reset and reconcile before loading')
        if kind=='source' and not hw['initial_count'] and state.get('last_session_id')==body['session_id']:raise ValueError('a reset source requires a new source identity')
        used=(hw['staged']-hw['consumed'])&63
        if len(encoded)>32-used:raise ValueError('queue capacity')
        if hw['initial_count'] and body['segments'][0]['reference_sample0']!=hw['queued_until_sample0']:raise ValueError('hardware tail mismatch')
    if action=='commit' and (hw['initial_count']!=32 or hw['publishing'] or hw['armed'] or hw['active']):raise ValueError('commit requires full initial 64 seconds')
    if action=='commit' and kind=='receiver':
        binding=receiver_configuration(core);t=binding['time_context']
        if not binding['applied'] or not t['valid'] or t.get('receive_session_id')!=body['session_id'] or t.get('time_mapping_id')!=hw['time_mapping_id']:raise ValueError('receiver time binding differs from loaded model')
    if action=='commit' and kind=='source':
        source=journal.source_status(core)
        if source['source_epoch']!=body['session_id'] or source.get('sky_time_mapping_id')!=hw['time_mapping_id'] or source['adc_origin']!=hw['first_reference_sample0']:raise ValueError('prepare the independent source schedule before commit')
    if action=='reset' and (hw['active'] or not hw['cancelled']):raise ValueError('reset requires confirmed cancelled and inactive consumer')
    if append is None:
        state = store.prepare(path, state, action)
        record={'sha256':digest,'state':'STARTED','action':action,'command':kind,'request':body}
        state['operations'][op]=record;state.update(owner=owner,state='MUTATING');journal.save(path,state)
    else:
        window, record_path, receipt = append
        # The producer pointer wraps every 64 descriptors. initial_count
        # remains latched after arm and clears only on queue reset.
        if (hw['session_id'] != body['session_id'] or hw['time_mapping_id'] != body['time_mapping_id']
                or not hw['initial_count']):
            raise AppendRejected('append queue identity differs')
        check_append_window(core, path, kind, window, hw, body)
        try:
            journal.save(pending_path(path), {'operation_id':op})
            journal.save(record_path, dict(receipt, state='STARTED'))
        except OSError as error:
            if error.errno != errno.ENOSPC:
                raise
            # No descriptor writes yet. Record a definite rejection if the
            # reserve can still be used. Never turn a post-MMIO error into one.
            store.release(record_path.parent.parent, 'append')
            journal.save(record_path, dict(receipt, state='REJECTED',
                         result={'code':'ENOSPC_BEFORE_DESCRIPTOR_WRITE'}))
            return None
        try:
            check_append_window(core, path, kind, window, status(core, kind), body)
        except AppendRejected as error:
            journal.save(record_path, dict(receipt, state='REJECTED',
                         result={'code':'APPEND_NOT_ADMITTED','error':str(error)}))
            return None
    c=core.ctrl;b=BASE[kind]
    try:
        errors=hw['errors']
        if action=='configure' and kind=='receiver':
            flags=int(body['input_kind']=='dac_loopback')|2*int(body['time_kind']=='tai')
            context_errors=time_context(core)['errors'];c.write(TIME_BASE+4,2);wait_context(core,False)
            quant.apply(c,qcfg)
            c.write(INPUT_BASE,flags);deadline=time.monotonic()+.5
            while int(c.read(INPUT_BASE+8))!=flags:
                if time.monotonic()>deadline:raise RuntimeError('receiver input binding acknowledgement unknown')
            applied=receiver_configuration(core)
            if applied['errors']!=input_before['errors'] or not applied['applied']:raise RuntimeError('receiver input binding rejected')
            for i,word in enumerate(packed_context):c.write(TIME_BASE+16+4*i,word)
            c.write(TIME_BASE+4,1);t=wait_context(core,True)
            actual=[int(c.read(TIME_BASE+128+4*i)) for i in range(14)]
            if actual!=packed_context or t['errors']!=context_errors:raise RuntimeError('receiver time binding rejected or differs from request')
            applied=receiver_configuration(core)
            after={**status(core,kind),'receiver_configuration':applied,'time_kind':body['time_kind']}
        elif action=='output':
            source=journal.source_command(core,128 if body['enabled'] else 256)
            if source['source_epoch']!=body['expected_source_epoch'] or source['output_enabled'] is not body['enabled']:
                raise RuntimeError('source output readback mismatch')
            after={**status(core,kind),'source':source}
        elif action=='configure':
            c.write(journal.SOURCE+16,9);c.write(journal.SOURCE+60,source_frequency_word)
            c.write(journal.SOURCE+20,source_peak);journal.write64(c,journal.SOURCE+24,uint(body['session_id']))
            journal.source_command(core,1);source=journal.require_source_prewarm(core,uint(body['session_id']))
            if source['output_enabled'] or source['baseband_frequency_hz']!=body['rf_frequency_hz']-body['rf_center_hz'] or source['peak_adu']!=source_peak:raise RuntimeError('source configuration readback differs')
            state['source_configuration']=body;after={**status(core,kind),'source':source}
        elif action=='prepare':
            if native_clock is not None:
                t510_source_clock.install(core,native_clock)
            journal.write64(c,journal.SOURCE+0xf8,uint(body['sky_time_mapping_id']))
            journal.write64(c,journal.SOURCE+32,uint(body['first_reference_sample0']))
            source=journal.source_command(core,8)
            if source['sky_time_mapping_id']!=body['sky_time_mapping_id'] or source['adc_origin']!=body['first_reference_sample0'] or source['source_epoch']!=body['session_id'] or source.get('errors',0):raise RuntimeError('source scheduled identity differs from request')
            if native_clock is not None and source['dac_origin']!=body['first_reference_sample0']:
                raise RuntimeError('DAC-native schedule origin differs from loaded descriptor time')
            if native_clock is not None:
                state['source_clock']=native_clock
                state['active_time_mapping_id']=None
                after={**status(core,kind),'source':source,'source_clock':native_clock,'output_applied':False}
            else:
                after={**status(core,kind),'source':source,'counter_continuity':counter_continuity,'output_applied':False}
        elif action=='load':
            for e in encoded:
                c.write(b+4,1)
                for word in e['words']:c.write(b+8,word)
                c.write(b+20,e['crc32']);c.write(b+4,2)
                if int(c.read(b+0x20))!=errors:raise RuntimeError('descriptor rejected; unpublished batch retained')
            if append is not None:
                # Staging updates the producer tail. Check the clock and the
                # staged tail again before making the descriptors visible.
                check_append_window(core, path, kind,
                    dict(window, expected_tail_sample0=body['segments'][-1]['valid_until_sample0']),
                    status(core, kind), body)
            c.write(b+4,3)
            deadline=time.monotonic()+1
            while int(c.read(b))&32:
                if time.monotonic()>deadline:raise RuntimeError('publish result unknown')
            after=status(core,kind)
            if after['published']!=((hw['staged']+len(encoded))&63):raise RuntimeError('publish pointer mismatch')
        else:
            if action=='commit':
                deadline=time.monotonic()+.5
                while not int(c.read(b+0x1c)):
                    if time.monotonic()>deadline:raise RuntimeError('initial model prefetch not acknowledged')
                    time.sleep(.001)
            c.write(b+4,{'commit':4,'cancel':8,'reset':16}[action]);after=status(core,kind)
            if action=='reset':
                deadline=time.monotonic()+.5
                while after['consumed'] or after['staged'] or after['active']:
                    if time.monotonic()>deadline:raise RuntimeError('consumer reset acknowledgement unknown')
                    time.sleep(.001);after=status(core,kind)
                if kind=='source':
                    # Reset clears TIME_INVALID in the DAC executor. Leaving
                    # its source select enabled would revive the calibration
                    # tone after STOP. Explicitly disable only this producer;
                    # receiver resets must never touch the independent source.
                    source=journal.source_command(core,2)
                    if source['status'] & 7 or source['flags'] & 1:
                        raise RuntimeError('source disable acknowledgement unknown')
                    after['source']=source
        if after['errors']!=(0 if action=='reset' else errors):raise RuntimeError('queue operation rejected')
        if append is not None:
            journal.save(record_path, dict(receipt, state='DONE', result=after))
            return after
        record.update(state='DONE',result=after);state['state']='CANCELLED' if action=='cancel' else 'READY'
        if action=='reset':state.update(owner=None,state='IDLE',last_session_id=body['session_id'])
        journal.save(path,state)
        if action=='reset' and pending_path(path).exists():
            journal.save(pending_path(path), {})
        return after
    except Exception as e:
        if append is not None:
            journal.save(record_path, dict(receipt, state='UNKNOWN', result={'error':str(e)}))
            raise
        record.update(state='UNKNOWN',error=str(e));state['state']='UNKNOWN';journal.save(path,state);raise
