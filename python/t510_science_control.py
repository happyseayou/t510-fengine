"""Board-side science transactions. Hardware is authoritative; journals explain it.

Called under the existing exclusive board helper lock. Every mutation records
intent before MMIO. Interrupted writes are reconciled, never blindly repeated.
"""
from __future__ import annotations

import hashlib
import json
import os
import math
from pathlib import Path
import time

from . import t510_runtime_store as store
from .t510_core_contract import CURRENT_CORE_VERSION
from .t510_science_source import WAVEFORM_ID, MARKER_ID, PEAK_ADU
from .t510_science_wire import FORMAT, SEGMENT_TICKS, uint
from .t510_time_mapping import MAPPING_FORMAT, CORRELATION_BASIS

ENVELOPE = {'owner_id', 'owner_generation', 'operation_id', 'observation_id', 'expected_board_id'}
SOURCE = 0xE700
SOURCE_FORMAT = 0x53524332  # SRC2, muted on configure
CAPTURE = 0xE800
SOURCE_CLOCK_ANCHOR = 'T510_SOURCE_CLOCK_ANCHOR_V1'
MASK64 = (1 << 64) - 1
TIMING_ACTIONS = {'timing-marker', 'timing-capture', 'timing-qualify', 'timing-reuse'}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _atomic_save(path, raw):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.pending')
    try:
        with temp.open('w') as out:
            out.write(raw); out.flush(); os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def _record_path(journal_path, digest):
    if (not isinstance(digest, str) or len(digest) != 64 or
            any(c not in '0123456789abcdef' for c in digest)):
        raise RuntimeError('invalid science operation evidence digest')
    journal = Path(journal_path)
    return journal.with_name(journal.name + '.records') / (digest + '.json')


def _result(record):
    result = record['result']
    if record.get('capture_ref'):
        raw = Path(result['evidence_path']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != result['sha256']:
            raise RuntimeError('capture checksum mismatch')
        return dict(json.loads(raw), **result)
    return result


def operation_result(journal_path, record):
    """Replay the original result, verifying any separately sealed evidence."""
    reference = record.get('record_ref')
    if reference is None:
        return _result(record)  # Existing inline journals remain readable.
    path = _record_path(journal_path, reference['sha256'])
    raw = path.read_bytes()
    if (len(raw) != reference['bytes'] or
            hashlib.sha256(raw).hexdigest() != reference['sha256']):
        raise RuntimeError('science operation evidence checksum mismatch')
    actual = json.loads(raw)
    if (actual.get('state') != 'DONE' or actual.get('sha256') != record['sha256'] or
            any(actual.get(k) != record.get(k) for k in ('action', 'command'))):
        raise RuntimeError('science operation evidence identity mismatch')
    return _result(actual)


def save(path, value):
    """Publish small transaction indices after immutable DONE evidence is durable.

    Rewriting every historical hardware snapshot on each model load/STOP makes
    control latency grow with uptime. Keep all exact requests/results in sealed
    files instead. Unknown/in-progress operations stay inline and never replay.
    Migration occurs only on a guarded write; reads do not change old journals.
    """
    index = dict(value)
    for table in ('operations', 'legacy_operations'):
        if table not in value:
            continue
        index[table] = dict(value[table])
        for operation, record in value[table].items():
            if record.get('state') != 'DONE' or 'record_ref' in record:
                continue
            raw = canonical(record)
            encoded = raw.encode()
            digest = hashlib.sha256(encoded).hexdigest()
            evidence = _record_path(path, digest)
            if not evidence.exists():
                _atomic_save(evidence, raw)
            elif evidence.read_bytes() != encoded:
                raise RuntimeError('science operation evidence checksum mismatch')
            index[table][operation] = {
                k: record[k] for k in ('sha256', 'state', 'action', 'command') if k in record
            }
            index[table][operation]['record_ref'] = {'sha256': digest, 'bytes': len(encoded)}
    _atomic_save(path, canonical(index))


def load(path):
    try: return json.loads(Path(path).read_text())
    except FileNotFoundError: return {'owner': None, 'operations': {}, 'state': 'EMPTY'}


def write64(ctrl, address, value):
    ctrl.write(address, value & 0xffffffff); ctrl.write(address + 4, (value >> 32) & 0xffffffff)


def read_u64(ctrl, address):
    for _ in range(4):
        hi = int(ctrl.read(address + 4)); lo = int(ctrl.read(address))
        if int(ctrl.read(address + 4)) == hi: return (hi << 32) | lo
    raise RuntimeError('unstable 64-bit register snapshot')

def tracking_status(core, journal_path):
    """Read-only retired joint-queue status retained for Hub maintenance."""
    journal = load(journal_path)
    capability = dict(supported=False, format=FORMAT, queue_capacity=32,
        segment_ticks=str(SEGMENT_TICKS), raw_sample_rate_hz=320000000,
        phase_budget_deg=0.1, requires_time_mapping=True, source_kinds=['tone'],
        source_rf_hz=[180000000,220000000,240000000], marker_calibration=True)
    return dict(capabilities=capability, state='UNSUPPORTED', core_version=hex(int(core.ctrl.read(0))),
                owner=journal.get('owner'), operation=journal.get('last_operation'),
                transaction_state=journal.get('state'))


def source_status(core):
    version=int(core.ctrl.read(0))
    if version != CURRENT_CORE_VERSION:
        return dict(state='UNSUPPORTED', supported=False)
    c = core.ctrl
    if int(c.read(SOURCE)) != SOURCE_FORMAT: raise RuntimeError('source aperture identity mismatch')
    # Finish an interrupted command before requesting a fresh coherent view.
    handshake=source_wait(core)
    c.write(SOURCE+4, 4)
    source_wait(core, expected_ack=(handshake^2)&2)
    if int(c.read(SOURCE+124))!=WAVEFORM_ID: raise RuntimeError('tone waveform identity mismatch')
    return dict(supported=True, kind='tone', output_enabled=bool(c.read(SOURCE+8)&1024), marker_active=bool(c.read(SOURCE+8)&512), marker_id=MARKER_ID, amplitude_percent=((int(c.read(SOURCE+0xd8))>>4)&65535)*100/8192, peak_adu=(int(c.read(SOURCE+0xd8))>>4)&65535, status=int(c.read(SOURCE+8)), errors=int(c.read(SOURCE+12)),
                core_version=f'0x{version:08x}',flags=int(c.read(SOURCE+0xd8))&15, rms_adu=(int(c.read(SOURCE+0xd8))>>4)&65535,
                sky_time_mapping_id=str(read_u64(c,SOURCE+0xf8)),
                source_epoch=str(read_u64(c, SOURCE+0xb4)),
                dac_origin=str(read_u64(c, SOURCE+0xac)), adc_origin=str(read_u64(c, SOURCE+0xbc)),
                source_to_adc_ticks=str((read_u64(c,SOURCE+0xc4)+(1<<63))%(1<<64)-(1<<63)),
                time_mapping_id=str(read_u64(c, SOURCE+0xcc)), uncertainty_ticks=int(c.read(SOURCE+0xd4)),
                baseband_frequency_hz=((int(c.read(SOURCE+60))+(1<<31))%(1<<32))-(1<<31), raw_sample0=str(read_u64(c,SOURCE+80)),
                active_segment_id=str(read_u64(c,SOURCE+88)), plan_tag=str(read_u64(c,SOURCE+96)),
                invalid_sample_count=str(read_u64(c,SOURCE+104)), sink_refusal_count=str(read_u64(c,SOURCE+112)),
                pipeline_ticks=int(c.read(SOURCE+120)), waveform_id=int(c.read(SOURCE+124)),
                invalid_start_adc=str(read_u64(c,SOURCE+0xe4)),invalid_until_adc=str(read_u64(c,SOURCE+0xec)),
                saturated=bool(c.read(SOURCE+0xf4)),
                saturation_counts=[int(c.read(SOURCE+128+4*i)) for i in range(8)])


def source_wait(core,expected_ack=None):
    deadline=time.monotonic()+1
    while True:
        value=int(core.ctrl.read(SOURCE+4))
        if not value&1 and (expected_ack is None or value&2==expected_ack): return value
        if time.monotonic()>deadline: raise RuntimeError('source command/snapshot acknowledgment timeout')
        time.sleep(.001)


def source_command(core, command):
    before=source_status(core)['errors']
    handshake=source_wait(core)
    core.ctrl.write(SOURCE+4,command)
    source_wait(core,expected_ack=(handshake^2)&2)
    result=source_status(core)
    if result['errors']!=before: raise RuntimeError('source hardware rejected command')
    return result


class ScienceVerificationError(RuntimeError):
    def __init__(self, message, diagnostics):
        super().__init__(message)
        self.diagnostics=diagnostics


class TimingQualificationRejected(ValueError):
    """Pure fit rejected before attempting to install a hardware mapping."""


def source_clock_snapshot(core):
    # The hardware counter is latched somewhere inside this bounded call.
    # Never pair an old snapshot with a timestamp taken after model fitting,
    # RFDC readback or hashing: those operations may take seconds.
    start=time.monotonic_ns()
    source=source_status(core)
    end=time.monotonic_ns()
    if not 0 <= end-start <= 100_000_000:
        raise ScienceVerificationError('source clock snapshot acquisition is unbounded',
                                       dict(start_ns=str(start),end_ns=str(end)))
    return source,dict(format=SOURCE_CLOCK_ANCHOR,host_start_ns=str(start),host_end_ns=str(end),
                       raw_sample0=source['raw_sample0'])


def verify_source_clock_continuity(mapping, current):
    anchor=mapping.get('source_clock_anchor',{})
    if anchor.get('format')!=SOURCE_CLOCK_ANCHOR:
        raise RuntimeError('source clock anchor contract changed; requalify time mapping')
    old_start=int(anchor['host_start_ns']);old_end=int(anchor['host_end_ns'])
    start=int(current['host_start_ns']);end=int(current['host_end_ns'])
    ticks=int(current['raw_sample0'])-int(anchor['raw_sample0'])
    lower=(start-old_end)/1e9;upper=(end-old_start)/1e9
    elapsed=(lower+upper)/2
    # Retain the existing 100ms / 100ppm clock-continuity allowance, accounting
    # separately for the measured uncertainty of the two snapshot acquisitions.
    allowance=max(.1,elapsed*1e-4)
    evidence=dict(counter_elapsed_ticks=str(ticks),counter_elapsed_seconds=ticks/320e6,
                  host_elapsed_min_seconds=lower,host_elapsed_max_seconds=upper,
                  allowance_seconds=allowance,anchor=anchor,current=current)
    if (not 0<=old_end-old_start<=100_000_000 or not 0<=end-start<=100_000_000 or
            start<old_end or ticks<0 or not lower-allowance<=ticks/320e6<=upper+allowance):
        raise ScienceVerificationError('DAC counter continuity could not be verified',evidence)
    return evidence


def require_source_prewarm(core, expected_epoch=None):
    """Config acknowledgement is distinct from healthy output; never retry a fault."""
    deadline=time.monotonic()+1
    while True:
        actual=source_status(core)
        flags=actual['status']
        if expected_epoch is not None and actual['source_epoch']!=str(expected_epoch):
            raise ScienceVerificationError('source epoch changed during prewarm',actual)
        if flags & (8|16|256):
            raise ScienceVerificationError(f'source prewarm invalid: status=0x{flags:x}',actual)
        if flags&1 and flags&64 and not flags&128:
            return actual
        if time.monotonic()>deadline:
            raise ScienceVerificationError('source prewarm did not produce valid history',actual)
        time.sleep(.001)


def chain_identity(core, journal_state=None):
    live=core.read_status()
    names=('core_version','board_id','sync_config','sysref_pl_edge_count','sysref_adc_edge_count',
           'sysref_dac_edge_count','rfdc_active_mask','dac_phase_epoch','science_sample_rate_mode')
    result={key:live[key] for key in names}
    result['mts_result_id']=core.read_scheduled_sync_status()['mts_result_id']
    result['mixer_frequencies']=core.read_rfdc_mixer_frequencies()
    src=source_status(core)
    result.update(source_pipeline_ticks=40,waveform_id=src['waveform_id'],baseband_frequency_hz=src['baseband_frequency_hz'],marker_id=MARKER_ID,boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    bitfile=getattr(getattr(core,'overlay',None),'bitfile_name',None)
    release_sha=hashlib.sha256(Path(bitfile).read_bytes()).hexdigest() if bitfile and Path(bitfile).is_file() else getattr(core,'bitstream_identity',None)
    wiring=((journal_state or {}).get('source_configuration',{}).get('wiring_id') or getattr(core,'wiring_id',None))
    if not release_sha or not wiring: raise RuntimeError('bitstream SHA and declared wiring identity required for time mapping')
    result.update(bitstream_sha256=release_sha,wiring_id=wiring)
    return result


def timing_status(core, journal_path):
    state=load(journal_path)
    return dict(source=source_status(core),captures=state.get('captures',{}),time_mappings=state.get('time_mappings',{}),
                active_time_mapping_id=state.get('active_time_mapping_id'),
                note='Time mapping calibrates slow geometry time; RF phase and visibility baseline remain separate.')


def capture(core, body, state, journal_path):
    c=core.ctrl
    if int(c.read(CAPTURE))!=0x43415031: raise RuntimeError('timing capture aperture identity mismatch')
    source=source_status(core)
    if not source['status']&1 or source['status']&(2|4): raise RuntimeError('capture requires source prewarm outside an armed observation')
    if source['marker_active'] and state.get('marker_started_raw') is not None:
        deadline=time.monotonic()+2
        while int(source['raw_sample0'])-int(state['marker_started_raw'])<2048:
            if time.monotonic()>deadline: raise RuntimeError('marker prewarm time did not advance')
            time.sleep(.001);source=source_status(core)
    identity=chain_identity(core,state)
    result=dict(format='T510_TIMING_CAPTURE_V1',capture_id=body['operation_id'],source_epoch=source['source_epoch'],
                kind='phase_coded_tone' if source['marker_active'] else 'tone',marker_id=MARKER_ID,iq_mode=(source['flags']>>2)&3,
                chain_identity=identity,source=source,channels=[])
    for dac,adc in zip(body.get('dac_channels',body['channels']),body['channels']):
        if int(c.read(CAPTURE+8))&1: raise RuntimeError('previous diagnostic capture still busy; reconcile it first')
        capture_errors=int(c.read(CAPTURE+12))
        c.write(CAPTURE+16,dac);c.write(CAPTURE+20,adc);c.write(CAPTURE+24,body['samples']//4)
        c.write(CAPTURE+4,1)
        deadline=time.monotonic()+2
        while int(c.read(CAPTURE+8))&1:
            if time.monotonic()>deadline: raise RuntimeError('timing capture timeout; hardware evidence retained')
            time.sleep(.001)
        if int(c.read(CAPTURE+8))&12: raise RuntimeError('DAC/ADC capture data-time discontinuity')
        if (int(c.read(CAPTURE+12))!=capture_errors or int(c.read(CAPTURE+16))!=dac or
                int(c.read(CAPTURE+20))!=adc or int(c.read(CAPTURE+24))*4!=body['samples']):
            raise RuntimeError('capture command rejected or readback belongs to another capture')
        if int(c.read(CAPTURE+56))*4!=body['samples'] or int(c.read(CAPTURE+60))*4!=body['samples']:
            raise RuntimeError('short timing capture')
        row=dict(adc=adc,dac=dac,dac_sample0=str(read_u64(c,CAPTURE+40)),adc_sample0=str(read_u64(c,CAPTURE+48)),dac_iq=[],adc_iq=[])
        for i in range(body['samples']):
            c.write(CAPTURE+28,i)
            for field,address in [('dac_iq',CAPTURE+32),('adc_iq',CAPTURE+36)]:
                word=int(c.read(address))
                row[field].append([((word&65535)^32768)-32768,((word>>16)^32768)-32768])
        result['channels'].append(row)
    after=source_status(core)
    if after['source_epoch']!=source['source_epoch'] or identity!=chain_identity(core,state):
        raise RuntimeError('signal chain changed during timing capture')
    result['completed_source_raw_sample0']=after['raw_sample0']
    digest=hashlib.sha256(canonical(result).encode()).hexdigest()
    path=Path(journal_path).parent/'science-captures'/(digest+'.json')
    save(path,result)
    state.setdefault('captures',{})[body['operation_id']]=dict(path=str(path),sha256=digest,source_epoch=source['source_epoch'])
    return dict(result,sha256=digest,evidence_path=str(path))


def install_mapping(core,mapping):
    c=core.ctrl
    c.write(SOURCE+16,int(c.read(SOURCE+16))|16)
    write64(c,SOURCE+40,int(mapping['source_to_adc_ticks'])&MASK64)
    write64(c,SOURCE+48,int(mapping['time_mapping_id']))
    c.write(SOURCE+56,mapping['uncertainty_ticks'])
    after=source_command(core,16)
    if after['time_mapping_id']!=mapping['time_mapping_id'] or after['source_to_adc_ticks']!=mapping['source_to_adc_ticks']:
        raise RuntimeError('time mapping readback mismatch')
    return after


def execute(core, journal_path, action, body):
    if action not in TIMING_ACTIONS:
        raise RuntimeError('retired joint control; use independent source/receiver endpoints')
    version=int(core.ctrl.read(0))
    if version != CURRENT_CORE_VERSION:
        raise RuntimeError('timing control requires current core3a')
    envelope=ENVELOPE|{'session_id'}
    if set(body) < envelope or not envelope <= set(body): raise ValueError('missing science owner/operation envelope')
    for key in ('owner_id', 'operation_id', 'observation_id'):
        if not isinstance(body[key],str) or not 1<=len(body[key])<=160: raise ValueError('invalid '+key)
    if uint(body['owner_generation'])==0: raise ValueError('owner generation must be nonzero')
    if type(body['expected_board_id']) is not int or body['expected_board_id'] != int(core.ctrl.read(core.regs.BOARD_ID)):
        raise ValueError('science board identity mismatch')
    if uint(body['session_id'])==0:raise ValueError('source session identity')
    if body['session_id']!=source_status(core)['source_epoch']:
        raise RuntimeError('timing operation source session differs from actual epoch')
    owner = {key: body[key] for key in ('owner_id','owner_generation','observation_id')}
    owner['session_id']=body['session_id']
    state = load(journal_path)
    digest = hashlib.sha256(canonical({'action':action,'body':body}).encode()).hexdigest()
    prior = store.lookup(journal_path, state, 'operations', body['operation_id'])
    if prior:
        if prior['sha256'] != digest: raise ValueError('operation ID reused with different request')
        if prior['state']=='DONE': return operation_result(journal_path, prior)
        if prior['state']=='REJECTED' and prior.get('result',{}).get('code')=='TIMING_QUALIFICATION_REJECTED':
            raise TimingQualificationRejected(prior['error'])
        raise RuntimeError('operation outcome unknown; read hardware state and reconcile before new write')
    if state.get('owner') not in (None, owner): raise RuntimeError('science observation owned by another controller')
    if state.get('state') in ('MUTATING','UNKNOWN','FAULT'):
        raise RuntimeError('science transaction requires reconciliation')
    # Validate complete requests before acquiring ownership or mutating hardware.
    if action=='timing-marker':
        if set(body)!=envelope|{'enabled','expected_source_epoch'} or type(body['enabled']) is not bool: raise ValueError('invalid marker request')
        if source_status(core)['source_epoch']!=body['expected_source_epoch']: raise RuntimeError('stale source epoch')
        from .t510_independent_control import status as independent_status
        queue=independent_status(core,'source')
        if queue['armed'] or queue['active']:raise RuntimeError('marker requires source model stopped')
    elif action=='timing-capture':
        if set(body) not in (envelope|{'channels','samples'},envelope|{'channels','dac_channels','samples'}): raise ValueError('invalid timing capture fields')
        if not isinstance(body['channels'],list) or not 1<=len(body['channels'])<=8 or len(set(body['channels']))!=len(body['channels']) or any(type(v)is not int or not 0<=v<8 for v in body['channels']):
            raise ValueError('capture channels must be 1..8 distinct ADC indices')
        dacs=body.get('dac_channels',body['channels'])
        if not isinstance(dacs,list) or len(dacs)!=len(body['channels']) or any(type(v)is not int or not 0<=v<8 for v in dacs):
            raise ValueError('one valid DAC index per captured ADC required')
        if type(body['samples'])is not int or not 4<=body['samples']<=4096 or body['samples']%4: raise ValueError('capture size must be 4..4096, multiple of four')
    elif action=='timing-qualify':
        if set(body)!=envelope|{'capture_ids','expected_source_epoch'}: raise ValueError('invalid timing qualification fields')
        if not isinstance(body['capture_ids'],list) or len(body['capture_ids'])!=2 or len(set(body['capture_ids']))!=2: raise ValueError('two distinct captures required')
        if any(v not in state.get('captures',{}) for v in body['capture_ids']): raise ValueError('capture identity not found')
        uint(body['expected_source_epoch'])
    elif action=='timing-reuse':
        if set(body)!=envelope|{'time_mapping_id','expected_source_epoch'}: raise ValueError('invalid mapping reuse fields')
        uint(body['time_mapping_id']);uint(body['expected_source_epoch'])
        if body['time_mapping_id'] not in state.get('time_mappings',{}): raise ValueError('qualified time mapping not found')
        previous_mapping=state['time_mappings'][body['time_mapping_id']]
        if previous_mapping.get('format')!=MAPPING_FORMAT or previous_mapping.get('correlation_basis')!=CORRELATION_BASIS:
            raise RuntimeError('time mapping estimator basis changed; requalify time mapping')
        if previous_mapping.get('source_clock_anchor',{}).get('format')!=SOURCE_CLOCK_ANCHOR:
            raise RuntimeError('source clock anchor contract changed; requalify time mapping')
    else:
        raise ValueError('unknown science operation')
    previous_state=state.get('state','EMPTY')
    state = store.prepare(journal_path, state, action)
    record=dict(sha256=digest,state='MUTATING',action=action,request=body)
    state.update(owner=owner,state='MUTATING',last_operation=body['operation_id'])
    state['operations'][body['operation_id']]=record
    save(journal_path,state)
    c=core.ctrl
    try:
        result=None
        if action=='timing-marker':
            result=source_command(core,32 if body['enabled'] else 64)
            if result['marker_active']!=body['enabled']: raise RuntimeError('marker readback mismatch')
            if body['enabled']: state['marker_started_raw']=result['raw_sample0']
        elif action=='timing-capture':
            result=capture(core,body,state,journal_path)
        elif action in ('timing-qualify','timing-reuse'):
            before=source_status(core)
            if before['source_epoch']!=body['expected_source_epoch']: raise RuntimeError('source epoch changed')
            if action=='timing-qualify':
                from .t510_time_mapping import qualify
                captures=[]
                for identifier in body['capture_ids']:
                    evidence=state['captures'][identifier]
                    raw=Path(evidence['path']).read_text()
                    if hashlib.sha256(raw.encode()).hexdigest()!=evidence['sha256']: raise RuntimeError('capture SHA256 mismatch')
                    captures.append(json.loads(raw))
                if any(v['source_epoch']!=before['source_epoch'] for v in captures): raise RuntimeError('capture source epoch does not match live source')
                identity=chain_identity(core,state)
                try:
                    mapping=qualify(captures,identity)
                except ValueError as exc:
                    # Only the pure estimator is in this boundary. Snapshot,
                    # mailbox, mapping install and durability failures remain
                    # UNKNOWN and keep their existing reconciliation fence.
                    raise TimingQualificationRejected(str(exc)) from exc
                sampled,anchor=source_clock_snapshot(core)
                if sampled['source_epoch']!=body['expected_source_epoch']:
                    raise RuntimeError('source epoch changed while qualifying time mapping')
                mapping['source_clock_anchor']=anchor
                mapping['qualified_source_raw_sample0']=anchor['raw_sample0']
                mapping['qualified_monotonic_ns']=str((int(anchor['host_start_ns'])+int(anchor['host_end_ns']))//2)
                mapping['boot_id']=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
                state.setdefault('time_mappings',{})[mapping['time_mapping_id']]=mapping
            else:
                mapping=state['time_mappings'][body['time_mapping_id']]
                if mapping['chain_identity']!=chain_identity(core,state) or mapping['boot_id']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip():
                    raise RuntimeError('physical signal chain or boot identity changed; requalify time mapping')
                sampled,anchor=source_clock_snapshot(core)
                if sampled['source_epoch']!=body['expected_source_epoch']:
                    raise RuntimeError('source epoch changed while reusing time mapping')
                continuity=verify_source_clock_continuity(mapping,anchor)
            actual=install_mapping(core,mapping)
            state['active_time_mapping_id']=mapping['time_mapping_id']
            result=dict(mapping=mapping,source=actual,visibility_baseline_transferred=False)
            if action=='timing-reuse': result['counter_continuity']=continuity
        if result is None: result=source_status(core)
        state['state']='VERIFIED'
        response=dict(result,operation_id=body['operation_id'],owner=owner)
        record.update(state='DONE',result=response)
        if action == 'timing-capture':
            record.update(capture_ref=True, result={k:response[k] for k in
                          ('owner','operation_id','sha256','evidence_path')})
        save(journal_path,state)
        return response
    except TimingQualificationRejected as exc:
        state['state']=previous_state
        record.update(state='REJECTED',error=str(exc),result={
            'code':'TIMING_QUALIFICATION_REJECTED','error':str(exc),
            'mapping_install_started':False,'source_epoch':body['expected_source_epoch']})
        save(journal_path,state)
        raise
    except Exception as exc:
        state['state']='UNKNOWN'; record.update(state='UNKNOWN',error=str(exc))
        if isinstance(exc,ScienceVerificationError):record['diagnostics']=exc.diagnostics
        save(journal_path,state)
        # No automatic reconfiguration or old-component fallback. The partial
        # transaction and checksum are retained for a controlled recovery.
        raise
