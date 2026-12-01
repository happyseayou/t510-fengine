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

from . import t510_tracking as tr
from .t510_science_source import WAVEFORM_ID, MARKER_ID, PEAK_ADU
from .t510_science_wire import make_load, encode_segment, uint
from .t510_time_mapping import MAPPING_FORMAT, CORRELATION_BASIS

ENVELOPE = {'owner_id', 'owner_generation', 'operation_id', 'observation_id', 'expected_board_id'}
SOURCE = 0xE700
CAPTURE = 0xE800
SOURCE_CLOCK_ANCHOR = 'T510_SOURCE_CLOCK_ANCHOR_V1'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _atomic_save(path, raw):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.pending')
    with temp.open('w') as out:
        out.write(raw); out.flush(); os.fsync(out.fileno())
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def _record_path(journal_path, digest):
    if (not isinstance(digest, str) or len(digest) != 64 or
            any(c not in '0123456789abcdef' for c in digest)):
        raise RuntimeError('invalid science operation evidence digest')
    journal = Path(journal_path)
    return journal.with_name(journal.name + '.records') / (digest + '.json')


def operation_result(journal_path, record):
    """Replay the original result, verifying any separately sealed evidence."""
    reference = record.get('record_ref')
    if reference is None:
        return record['result']  # Existing inline journals remain readable.
    path = _record_path(journal_path, reference['sha256'])
    raw = path.read_bytes()
    if (len(raw) != reference['bytes'] or
            hashlib.sha256(raw).hexdigest() != reference['sha256']):
        raise RuntimeError('science operation evidence checksum mismatch')
    actual = json.loads(raw)
    if (actual.get('state') != 'DONE' or actual.get('sha256') != record['sha256'] or
            any(actual.get(k) != record.get(k) for k in ('action', 'command'))):
        raise RuntimeError('science operation evidence identity mismatch')
    return actual['result']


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


def tracking_status(core, journal_path):
    hardware = tr.status(core)
    journal = load(journal_path)
    if hardware['capabilities']['supported']:
        current = tr.read_u64(core.ctrl, tr.BASE + 0x68)
        origin = int(hardware['origin_sample0'])
        offset = max(0, current - origin) if origin else 0
        hardware.update(current_offset=str(offset), remaining_ticks=str(max(0, int(hardware['queued_until_offset'])-offset)),
                        queue_depth_remaining=max((hardware['published']-hardware['f_consumed']) & 63, (hardware['published']-hardware['source_consumed']) & 63))
        if journal.get('state') in ('MUTATING', 'UNKNOWN'):
            # A helper interruption must not be reported as success just because
            # one register happened to change. Keep identity and evidence visible.
            hardware['reconciliation_required'] = True
        elif journal.get('plan_tag') and journal['plan_tag'] != hardware['plan_tag']:
            hardware['state'] = 'FAULT'
            hardware['reconciliation_required'] = True
    return dict(hardware, owner=journal.get('owner'), operation=journal.get('last_operation'),
                transaction_state=journal.get('state'))


def source_status(core):
    version=int(core.ctrl.read(0))
    if version not in (tr.CORE_VERSION,0x0001003a):
        return dict(state='UNSUPPORTED', supported=False)
    c = core.ctrl
    if int(c.read(SOURCE)) != 0x53524331: raise RuntimeError('source aperture identity mismatch')
    # Finish an interrupted command before requesting a fresh coherent view.
    handshake=source_wait(core)
    c.write(SOURCE+4, 4)
    source_wait(core, expected_ack=(handshake^2)&2)
    if int(c.read(SOURCE+124))!=WAVEFORM_ID: raise RuntimeError('tone waveform identity mismatch')
    return dict(supported=True, kind='tone', marker_active=bool(c.read(SOURCE+8)&512), marker_id=MARKER_ID, amplitude_percent=((int(c.read(SOURCE+0xd8))>>4)&65535)*100/8192, peak_adu=(int(c.read(SOURCE+0xd8))>>4)&65535, status=int(c.read(SOURCE+8)), errors=int(c.read(SOURCE+12)),
                core_version=f'0x{version:08x}',flags=int(c.read(SOURCE+0xd8))&15, rms_adu=(int(c.read(SOURCE+0xd8))>>4)&65535,
                sky_time_mapping_id=str(tr.read_u64(c,SOURCE+0xf8)) if version==0x0001003a else None,
                source_epoch=str(tr.read_u64(c, SOURCE+0xb4)),
                dac_origin=str(tr.read_u64(c, SOURCE+0xac)), adc_origin=str(tr.read_u64(c, SOURCE+0xbc)),
                source_to_adc_ticks=str((tr.read_u64(c,SOURCE+0xc4)+(1<<63))%(1<<64)-(1<<63)),
                time_mapping_id=str(tr.read_u64(c, SOURCE+0xcc)), uncertainty_ticks=int(c.read(SOURCE+0xd4)),
                baseband_frequency_hz=((int(c.read(SOURCE+60))+(1<<31))%(1<<32))-(1<<31), raw_sample0=str(tr.read_u64(c,SOURCE+80)),
                active_segment_id=str(tr.read_u64(c,SOURCE+88)), plan_tag=str(tr.read_u64(c,SOURCE+96)),
                invalid_sample_count=str(tr.read_u64(c,SOURCE+104)), sink_refusal_count=str(tr.read_u64(c,SOURCE+112)),
                pipeline_ticks=int(c.read(SOURCE+120)), waveform_id=int(c.read(SOURCE+124)),
                invalid_start_adc=str(tr.read_u64(c,SOURCE+0xe4)),invalid_until_adc=str(tr.read_u64(c,SOURCE+0xec)),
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
    for adc in body['channels']:
        if int(c.read(CAPTURE+8))&1: raise RuntimeError('previous diagnostic capture still busy; reconcile it first')
        capture_errors=int(c.read(CAPTURE+12))
        c.write(CAPTURE+16,adc);c.write(CAPTURE+20,adc);c.write(CAPTURE+24,body['samples']//4)
        c.write(CAPTURE+4,1)
        deadline=time.monotonic()+2
        while int(c.read(CAPTURE+8))&1:
            if time.monotonic()>deadline: raise RuntimeError('timing capture timeout; hardware evidence retained')
            time.sleep(.001)
        if int(c.read(CAPTURE+8))&12: raise RuntimeError('DAC/ADC capture data-time discontinuity')
        if (int(c.read(CAPTURE+12))!=capture_errors or int(c.read(CAPTURE+16))!=adc or
                int(c.read(CAPTURE+20))!=adc or int(c.read(CAPTURE+24))*4!=body['samples']):
            raise RuntimeError('capture command rejected or readback belongs to another capture')
        if int(c.read(CAPTURE+56))*4!=body['samples'] or int(c.read(CAPTURE+60))*4!=body['samples']:
            raise RuntimeError('short timing capture')
        row=dict(adc=adc,dac_sample0=str(tr.read_u64(c,CAPTURE+40)),adc_sample0=str(tr.read_u64(c,CAPTURE+48)),dac_iq=[],adc_iq=[])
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
    write64(c,SOURCE+40,int(mapping['source_to_adc_ticks'])&tr.MASK64)
    write64(c,SOURCE+48,int(mapping['time_mapping_id']))
    c.write(SOURCE+56,mapping['uncertainty_ticks'])
    after=source_command(core,16)
    if after['time_mapping_id']!=mapping['time_mapping_id'] or after['source_to_adc_ticks']!=mapping['source_to_adc_ticks']:
        raise RuntimeError('time mapping readback mismatch')
    return after


def execute(core, journal_path, action, body):
    version=int(core.ctrl.read(0))
    envelope=ENVELOPE|({'session_id'} if version==0x0001003a else set())
    if set(body) < envelope or not envelope <= set(body): raise ValueError('missing science owner/operation envelope')
    for key in ('owner_id', 'operation_id', 'observation_id'):
        if not isinstance(body[key],str) or not 1<=len(body[key])<=160: raise ValueError('invalid '+key)
    if uint(body['owner_generation'])==0: raise ValueError('owner generation must be nonzero')
    if type(body['expected_board_id']) is not int or body['expected_board_id'] != int(core.ctrl.read(core.regs.BOARD_ID)):
        raise ValueError('science board identity mismatch')
    if version!=tr.CORE_VERSION and not (version==0x0001003a and action in ('timing-marker','timing-capture','timing-qualify','timing-reuse')): raise RuntimeError('legacy joint model operations require core39; core3a uses independent endpoints')
    if version==0x0001003a and uint(body['session_id'])==0:raise ValueError('source session identity')
    if version==0x0001003a and body['session_id']!=source_status(core)['source_epoch']:
        raise RuntimeError('timing operation source session differs from actual epoch')
    owner = {key: body[key] for key in ('owner_id','owner_generation','observation_id')}
    if version==0x0001003a:owner['session_id']=body['session_id']
    state = load(journal_path)
    digest = hashlib.sha256(canonical({'action':action,'body':body}).encode()).hexdigest()
    prior = state['operations'].get(body['operation_id'])
    if prior:
        if prior['sha256'] != digest: raise ValueError('operation ID reused with different request')
        if prior['state']=='DONE': return operation_result(journal_path, prior)
        raise RuntimeError('operation outcome unknown; read hardware state and reconcile before new write')
    if state.get('owner') not in (None, owner): raise RuntimeError('science observation owned by another controller')
    if state.get('state') in ('MUTATING','UNKNOWN','FAULT') and action != 'tracking-cancel':
        raise RuntimeError('science transaction requires reconciliation')
    # Validate complete requests before acquiring ownership or mutating hardware.
    encoded = None
    if action=='tracking-load':
        expected = envelope | {'format','plan_tag','configuration_crc32','sample_rate_msps','segments'}
        if set(body)!=expected or body['format']!=tr.FORMAT: raise ValueError('invalid tracking load fields/format')
        make_load(body['segments'],body['plan_tag'],body['configuration_crc32'],body['sample_rate_msps'],{})
        encoded=[encode_segment(s,body['plan_tag'],body['configuration_crc32'],body['sample_rate_msps']) for s in body['segments']]
        # A dead source makes the joint queue terminal. Refuse before the first
        # model write instead of later misreporting zero accepted words as CRC.
        require_source_prewarm(core)
        hw=tr.status(core)
        f_used=(hw['published']-hw['f_consumed'])&63
        s_used=(hw['published']-hw['source_consumed'])&63
        if len(encoded)>32-max(f_used,s_used): raise RuntimeError('insufficient model queue capacity')
        if int(body['segments'][0]['model_reference_sample0']) != int(hw['queued_until_offset']):
            raise ValueError('load is not consecutive with hardware queue')
    elif action=='tracking-commit':
        if set(body)!=envelope|{'plan_tag','apply'} or body['apply']!='next_frame':
            raise ValueError('only next future common frame apply is supported')
        uint(body['plan_tag'])
    elif action=='tracking-cancel':
        if set(body)!=envelope|{'plan_tag'}: raise ValueError('invalid cancel fields')
        uint(body['plan_tag'])
    elif action=='source-configure':
        expected=envelope|{'kind','rf_center_hz','rf_frequency_hz','amplitude_percent','wiring_id','expected_source_epoch'}
        if set(body)!=expected: raise ValueError('invalid source configuration fields')
        if not isinstance(body['wiring_id'],str) or not body['wiring_id']: raise ValueError('declared wiring identity required')
        if body['kind']!='tone': raise ValueError('current hardware supports tone only; broadband is not implemented')
        if body['rf_center_hz']!=200000000 or body['rf_frequency_hz'] not in (180000000,220000000,240000000):
            raise ValueError('supported RF tones are 180/220/240 MHz at centre 200 MHz')
        if type(body['amplitude_percent']) not in (int,float) or body['amplitude_percent']!=25:
            raise ValueError('current qualified tone amplitude is 25 percent')
        if core.read_status().get('streaming',False): raise RuntimeError('stop F stream before source reconfiguration')
        before=source_status(core)
        if uint(body['expected_source_epoch'])!=int(before['source_epoch']): raise RuntimeError('stale source epoch')
        if before['status']&(2|4): raise RuntimeError('stop observation before source reconfiguration')
        mixers=core.read_rfdc_mixer_frequencies()
        used=[v for v in mixers.get('mixers',[]) if abs(v['frequency_mhz'])>1e-6]
        if (not mixers.get('available') or any(abs(abs(v['frequency_mhz'])-200)>.001 for v in used)
                or any(sum(v['kind']==kind for v in used)<8 for kind in ('adc','dac'))):
            raise RuntimeError('RFDC readback does not establish the required eight-input 200 MHz centre')
    elif action=='timing-marker':
        if set(body)!=envelope|{'enabled','expected_source_epoch'} or type(body['enabled']) is not bool: raise ValueError('invalid marker request')
        if source_status(core)['source_epoch']!=body['expected_source_epoch']: raise RuntimeError('stale source epoch')
        if version==0x0001003a:
            from .t510_independent_control import status as independent_status
            queue=independent_status(core,'source')
            if queue['armed'] or queue['active']:raise RuntimeError('marker requires source model stopped')
        elif tr.status(core)['state'] in ('QUEUED','ACTIVE'): raise RuntimeError('marker requires observation stopped')
    elif action=='timing-capture':
        if set(body)!=envelope|{'channels','samples'}: raise ValueError('invalid timing capture fields')
        if not isinstance(body['channels'],list) or not 1<=len(body['channels'])<=8 or len(set(body['channels']))!=len(body['channels']) or any(type(v)is not int or not 0<=v<8 for v in body['channels']):
            raise ValueError('capture channels must be 1..8 distinct ADC indices')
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
    record=dict(sha256=digest,state='MUTATING',action=action,request=body)
    state.update(owner=owner,state='MUTATING',last_operation=body['operation_id'])
    state['operations'][body['operation_id']]=record
    save(journal_path,state)
    c=core.ctrl
    try:
        result=None
        if action=='source-configure':
            before=source_status(core)
            epoch=int(before['source_epoch'])+1
            if epoch>tr.MASK64: raise RuntimeError('source epoch exhausted')
            c.write(tr.COMMAND,16) # explicit new-observation queue reset
            deadline=time.monotonic()+1
            while int(c.read(tr.F_CONSUMED))!=0 or int(c.read(tr.SOURCE_CONSUMED))!=0:
                if time.monotonic()>deadline: raise RuntimeError('model reader reset did not acknowledge')
                time.sleep(.001)
            # Mode2 is the qualified physical DAC Q advance/inversion convention.
            c.write(SOURCE+16,1|(2<<2))
            c.write(SOURCE+60,(body['rf_frequency_hz']-body['rf_center_hz'])&0xffffffff)
            c.write(SOURCE+20,PEAK_ADU);write64(c,SOURCE+24,epoch)
            result=source_command(core,1)
            if result['source_epoch']!=str(epoch) or result['peak_adu']!=PEAK_ADU or result['baseband_frequency_hz']!=body['rf_frequency_hz']-body['rf_center_hz']:
                raise RuntimeError('source epoch/frequency/amplitude did not apply')
            result=require_source_prewarm(core,epoch)
            state.pop('plan_tag',None);state['source_configuration']=body
        elif action=='timing-marker':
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
                mapping=qualify(captures,chain_identity(core,state))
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
        elif action=='tracking-load':
            errors=int(c.read(tr.ERRORS))
            for model in encoded:
                c.write(tr.COMMAND,1)
                for word in model['words']: c.write(tr.DATA,word)
                loaded=int(c.read(tr.LOADED));actual_crc=int(c.read(tr.ACTUAL_CRC))
                if loaded!=144 or actual_crc!=model['crc32']:
                    diagnostics=dict(loaded_words=loaded,expected_words=144,actual_crc32=actual_crc,
                        expected_crc32=model['crc32'],hardware_errors=int(c.read(tr.ERRORS)),source=source_status(core))
                    raise ScienceVerificationError(f'hardware model rejected/incomplete: words={loaded}/144, CRC=0x{actual_crc:08x}/0x{model["crc32"]:08x}',diagnostics)
                c.write(tr.EXPECTED_CRC,model['crc32']); c.write(tr.COMMAND,2)
                if int(c.read(tr.ERRORS))!=errors: raise RuntimeError('hardware rejected model segment')
            c.write(tr.COMMAND,3)
            deadline=time.monotonic()+1
            while int(c.read(tr.STATUS))&256 or int(c.read(tr.PUBLISHED))!=int(c.read(tr.BASE+0x54)):
                if time.monotonic()>deadline: raise RuntimeError('model publication did not finish')
                time.sleep(.001)
            if int(c.read(tr.ERRORS))!=errors: raise RuntimeError('hardware rejected model publish')
            state['plan_tag']=body['plan_tag']; state['sample_rate_msps']=body['sample_rate_msps']
        elif action=='tracking-commit':
            src=source_status(core)
            if src['marker_active']: raise RuntimeError('disable timing marker before commit')
            if int(src['time_mapping_id'])==0: raise RuntimeError('qualified DAC/ADC time mapping required')
            hw=tr.status(core)
            if hw['plan_tag']!=body['plan_tag'] or hw['state']!='LOADED': raise RuntimeError('model plan not ready')
            deadline=time.monotonic()+1
            while hw['f_consumed']<1 or hw['source_consumed']<1:
                if time.monotonic()>deadline: raise RuntimeError('model readers did not prefetch the initial segment')
                time.sleep(.001);hw=tr.status(core)
            raw=tr.read_u64(c,tr.BASE+0x70); last=tr.read_u64(c,tr.BASE+0x68)
            stride=8192 if state['sample_rate_msps']==160 else 4096
            origin=last+max(1,(raw+640000000-last+stride-1)//stride)*stride
            offset=int(src['source_to_adc_ticks'])
            dac_origin=origin-offset
            if not 0<=dac_origin<=tr.MASK64: raise RuntimeError('DAC origin outside counter domain')
            write64(c,SOURCE+32,origin)
            source_command(core,8)  # retime only, same epoch and waveform
            write64(c,tr.BASE+0x60,origin)
            errors=int(c.read(tr.ERRORS)); c.write(tr.COMMAND,4)
            if int(c.read(tr.ERRORS))!=errors: raise RuntimeError('hardware arm rejected')
            armed_source=source_status(core)
            if (armed_source['status']&(8|16|256) or not armed_source['status']&2 or
                    armed_source['adc_origin']!=str(origin) or armed_source['dac_origin']!=str(dac_origin)):
                raise RuntimeError('source/F scheduled activation could not be reconciled')
        elif action=='tracking-cancel':
            c.write(tr.COMMAND,8)
            core.stop()
            # CANCEL crosses both execution clocks. A queued register write
            # alone does not prove either reader has stopped using the model.
            deadline=time.monotonic()+1
            while True:
                result=tr.status(core)
                source=source_status(core)
                stopped=core.read_status()
                if (result['state']=='CANCELLED' and result['snapshot_f_state']&4 and
                        not result['snapshot_f_state']&1 and source['status']&16 and
                        not source['status']&(2|4) and not stopped.get('streaming',False) and
                        not stopped.get('armed',False)):
                    break
                if time.monotonic()>deadline:
                    raise RuntimeError('tracking cancellation did not acknowledge on both execution clocks')
                time.sleep(.001)
            state['owner']=None
        if result is None: result=source_status(core) if version==0x0001003a else tr.status(core)
        state['state']='CANCELLED' if action=='tracking-cancel' else 'VERIFIED'
        response=dict(result,operation_id=body['operation_id'],owner=owner)
        record.update(state='DONE',result=response)
        save(journal_path,state)
        return response
    except Exception as exc:
        state['state']='UNKNOWN'; record.update(state='UNKNOWN',error=str(exc))
        if isinstance(exc,ScienceVerificationError):record['diagnostics']=exc.diagnostics
        save(journal_path,state)
        # No automatic reconfiguration or old-component fallback. The partial
        # transaction and checksum are retained for a controlled recovery.
        raise
