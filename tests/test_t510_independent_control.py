import json
from types import SimpleNamespace
import pytest
from python.t510_independent_control import execute,CORE,BASE,INPUT_BASE,PPS_BASE,TIME_BASE,receiver_configuration,pps_status,context_words
from python.t510_session import FORMAT,SEGMENT_TICKS

class Control:
    def __init__(self):self.reg={0:CORE,4:1};self.writes=[];self.fail_at=None;self.words={};self.expected={}
    def read(self,a):return self.reg.get(a,0)
    def write(self,a,v):
        if self.fail_at is not None and len(self.writes)==self.fail_at:raise OSError('lost MMIO transaction')
        self.writes.append((a,v));base=a&~255;offset=a&255
        if a==0xd10c:
            self.reg[a]^=4
            if v==1:
                self.reg[0xd110]=self.read(0xd104)
                self.reg[0xd114]=self.read(0xd108)
            return
        if a==INPUT_BASE:
            self.reg[INPUT_BASE]=v;self.reg[INPUT_BASE+8]=v
            return
        if base==TIME_BASE:
            self.reg[a]=v
            if offset==4:
                self.reg[base]=2 if v==1 else 0
                if v==1:
                    for i in range(14):self.reg[base+128+i*4]=self.read(base+16+i*4)
            return
        if offset==8:self.words.setdefault(base,[]).append(v)
        elif offset==20:self.expected[base]=v
        elif offset==4:
            if v==1:self.words[base]=[]
            elif v==2:
                import zlib,struct
                w=self.words[base]
                if len(w)!=80 or zlib.crc32(struct.pack('<80I',*w))&0xffffffff!=self.expected[base]:self.reg[base+32]=self.read(base+32)+1;return
                first=self.read(base+76)==0
                self.reg[base+72]=(self.read(base+72)+1)&63
                if not self.read(base)&1:self.reg[base+76]=self.read(base+76)+1
                for dest,i in [(48,8),(56,10),(64,12)]:self.reg[base+dest]=w[i];self.reg[base+dest+4]=w[i+1]
                if first:self.reg[base+40]=w[6];self.reg[base+44]=w[7]
            elif v==3:self.reg[base+24]=self.read(base+72)
            elif v==4:self.reg[base]=1
            elif v==8:self.reg[base]=16
            elif v==16:self.reg[base]=0;self.reg[base+24]=0;self.reg[base+72]=0;self.reg[base+76]=0

def setup():
    c=Control()
    from python.t510_spec_quant import BASE as q, MAGIC as magic
    c.reg.update({q:magic,q+12:2})
    from python.t510_session import MAGIC
    for kind,b in BASE.items():c.reg[b+36]=MAGIC[kind]
    c.reg.update({INPUT_BASE+36:0x494e5032,INPUT_BASE+12:1,TIME_BASE+12:0x54494d32})
    return SimpleNamespace(ctrl=c,regs=SimpleNamespace(BOARD_ID=4))

def request(session='20'):
    return dict(owner_id='hub:environment',owner_generation='1',operation_id='op-1',observation_id='environment',expected_board_id=1,session_id=session,
       format=FORMAT,time_mapping_id='7',sample_rate_msps=320,configuration_crc32=42,
       segments=[dict(revision_id='1',segment_id='1',reference_sample0='400',valid_until_sample0=str(400+SEGMENT_TICKS),channels=[dict(adc=i,delay_q48='0',delay_rate_q48='0',phase_u64='0',phase_rate_i64='0') for i in range(8)])])

def test_independent_transactions_replay_exact_receipts_without_reexecution(tmp_path):
    core=setup();body=request();path=tmp_path/'receiver.json'
    result=execute(core,path,'receiver','load',body);count=len(core.ctrl.writes)
    assert result['session_id']=='20' and result['published']==1
    assert execute(core,path,'receiver','load',body)==result and len(core.ctrl.writes)==count
    body['segments'][0]['channels'][0]['phase_u64']='9'
    with pytest.raises(ValueError,match='conflict'):execute(core,path,'receiver','load',body)
    assert len(core.ctrl.writes)==count

def test_unconfirmed_write_is_durable_and_never_replayed(tmp_path):
    core=setup();core.ctrl.fail_at=10;body=request();path=tmp_path/'receiver.json'
    with pytest.raises(OSError):execute(core,path,'receiver','load',body)
    assert json.loads(path.read_text())['state']=='UNKNOWN'
    count=len(core.ctrl.writes);core.ctrl.fail_at=None
    with pytest.raises(RuntimeError,match='unknown'):execute(core,path,'receiver','load',body)
    assert len(core.ctrl.writes)==count

def test_old_core_and_invalid_batch_rejected_before_any_mmio_mutation(tmp_path):
    core=setup();body=request();body['segments'][0]['channels'][7]['adc']=0
    with pytest.raises(ValueError):execute(core,tmp_path/'queue.json','receiver','load',body)
    assert not core.ctrl.writes
    core.ctrl.reg[0]=0x10039
    with pytest.raises(RuntimeError,match='core3a'):execute(core,tmp_path/'queue.json','receiver','load',request())
    assert not core.ctrl.writes

def test_different_queue_session_and_cancel_do_not_share_lifetime(tmp_path):
    core=setup();f=request('20');s=request('21')
    execute(core,tmp_path/'receiver.json','receiver','load',f)
    execute(core,tmp_path/'source.json','source','load',s)
    cancel={k:v for k,v in f.items() if k in {'owner_id','owner_generation','operation_id','observation_id','expected_board_id','session_id'}}
    cancel['operation_id']='cancel'
    execute(core,tmp_path/'receiver.json','receiver','cancel',cancel)
    from python.t510_independent_control import status
    assert status(core,'receiver')['cancelled'] and not status(core,'source')['cancelled']


@pytest.mark.parametrize('samples, expected, writes_started', [
    ([100], 'REJECTED', False),
    ([90, 100], 'REJECTED', False),
    ([90, 95, 100], 'UNKNOWN', True),
    ([90, 95, 99], 'DONE', True),
])
def test_guarded_append_checks_deadline_before_writes_and_publication(
        tmp_path, monkeypatch, samples, expected, writes_started):
    import hashlib
    from uuid import uuid4
    from python import t510_independent_control as control

    core = setup()
    path = tmp_path / 'receiver.json'
    body = request()
    first = execute(core, path, 'receiver', 'load', body)
    prior_count = len(core.ctrl.writes)
    boot_id = str(uuid4())
    readings = iter(samples)
    monkeypatch.setattr(control, 'maintenance_clock', lambda *_: {
        'sample0':str(next(readings)), 'boot_id':boot_id, 'clock_domain':'adc_raw',
    })
    operation = str(uuid4())
    tail = first['queued_until_sample0']
    body['operation_id'] = operation
    body['segments'][0].update(segment_id='2', reference_sample0=tail,
                               valid_until_sample0=str(int(tail)+SEGMENT_TICKS))
    body['admission'] = {'boot_id':boot_id, 'clock_domain':'adc_raw',
                         'not_after_sample0':'100', 'expected_tail_sample0':tail}
    if expected == 'UNKNOWN':
        with pytest.raises(control.AppendRejected):
            control.guarded_append(core, path, 'receiver', body)
    else:
        assert control.guarded_append(core, path, 'receiver', body)['state'] == expected
    receipt = json.loads(control.operation_path(path, operation).read_text())
    assert receipt['state'] == expected
    expected_hash = hashlib.sha256(control.journal.canonical({
        'kind':'receiver','action':'append','body':body,
    }).encode()).hexdigest()
    assert receipt['request_sha256'] == expected_hash
    assert (len(core.ctrl.writes) > prior_count) == writes_started
    assert core.ctrl.read(BASE['receiver'] + 24) == (2 if expected == 'DONE' else 1)
    assert control.guarded_append(core, path, 'receiver', body) == receipt
    assert control.unresolved_append(path) == (expected == 'UNKNOWN')
    body['admission']['not_after_sample0'] = '200'
    with pytest.raises(ValueError, match='operation ID conflict'):
        control.guarded_append(core, path, 'receiver', body)


def test_guarded_append_preserves_active_queue_identity_after_producer_wrap(tmp_path, monkeypatch):
    from copy import deepcopy
    from uuid import uuid4
    from python import t510_independent_control as control

    core = setup()
    path = tmp_path / 'receiver.json'
    base = BASE['receiver']
    body = request()
    prototype = body['segments'][0]

    def descriptors(begin, count):
        return [dict(deepcopy(prototype), segment_id=str(i+1),
                     reference_sample0=str(400+i*SEGMENT_TICKS),
                     valid_until_sample0=str(400+(i+1)*SEGMENT_TICKS))
                for i in range(begin, begin+count)]

    first = execute(core, path, 'receiver', 'load', dict(body, segments=descriptors(0, 32)))
    assert first['staged'] == first['initial_count'] == 32
    core.ctrl.reg[base] = 3  # armed and active
    boot = str(uuid4())
    monkeypatch.setattr(control, 'maintenance_clock', lambda *_: {
        'boot_id':boot, 'clock_domain':'adc_raw', 'sample0':'10',
    })
    last = first
    for begin, consumed, expected in [(32, 18, 48), (48, 34, 0), (64, 50, 16)]:
        core.ctrl.reg[base+0x1c] = consumed
        windows = {'boot_id':boot, 'clock_domain':'adc_raw', 'not_after_sample0':'100',
                   'expected_tail_sample0':last['queued_until_sample0']}
        append = dict(body, operation_id=str(uuid4()), admission=windows,
                      segments=descriptors(begin, 16))
        receipt = control.guarded_append(core, path, 'receiver', append)
        assert receipt['state'] == 'DONE'
        last = receipt['result']
        assert last['staged'] == last['published'] == expected
        assert last['initial_count'] == 32
        for key in ('first_reference_sample0', 'session_id', 'time_mapping_id'):
            assert last[key] == first[key]

def configuration_request(kind='external',time_kind='relative'):
    return {**{k:v for k,v in request().items() if k in {'owner_id','owner_generation','operation_id','observation_id','expected_board_id','session_id'}},
        'input_kind':kind,'time_kind':time_kind,'source_session_id':'19' if kind=='dac_loopback' else None,
        'time_mapping':{'mapping_id':'7','anchor_sample0':'9223372036854775820','anchor_tai_seconds':'1790000000' if time_kind!='relative' else '0','anchor_tai_fraction_ns':'0'}}

def test_receiver_input_configuration_is_durable_and_has_no_source_write(tmp_path):
    core=setup();body=configuration_request('dac_loopback','simulated');path=tmp_path/'receiver.json'
    result=execute(core,path,'receiver','configure',body)
    assert result['receiver_configuration']['input_kind']=='dac_loopback'
    assert result['receiver_configuration']['applied'] and not result['receiver_configuration']['tai_mapping_qualified']
    writes=list(core.ctrl.writes)
    assert writes[0]==(TIME_BASE+4,2) and writes[-1]==(TIME_BASE+4,1)
    assert all((a&~255) in (TIME_BASE,INPUT_BASE,0xd100) for a,v in writes)
    assert result['receiver_configuration']['time_context']['anchor_sample0']=='9223372036854775820'
    assert execute(core,path,'receiver','configure',body)==result
    assert core.ctrl.writes==writes

def test_receiver_configuration_rejected_after_queue_activation(tmp_path):
    core=setup();core.ctrl.reg[INPUT_BASE+12]=0
    with pytest.raises(ValueError,match='empty, inactive'):
        execute(core,tmp_path/'receiver.json','receiver','configure',configuration_request())
    assert core.ctrl.writes==[]

def test_receiver_unknown_configuration_write_is_not_replayed(tmp_path):
    core=setup();original=core.ctrl.write
    def lost_ack(a,v):
        original(a,v)
        if a==INPUT_BASE:raise OSError('write acknowledgement lost')
    core.ctrl.write=lost_ack;path=tmp_path/'receiver.json';body=configuration_request('dac_loopback')
    with pytest.raises(OSError):execute(core,path,'receiver','configure',body)
    core.ctrl.write=original
    assert receiver_configuration(core)['input_kind']=='dac_loopback'
    with pytest.raises(RuntimeError,match='unknown'):
        execute(core,path,'receiver','configure',body)
    assert core.ctrl.writes==[(TIME_BASE+4,2),(0xd104,0),(0xd108,0),(0xd10c,1),(INPUT_BASE,1)]

def test_pps_snapshot_has_precise_identity_but_does_not_claim_utc_qualification():
    core=setup();core.ctrl.reg.update({PPS_BASE+36:0x50505332,PPS_BASE:14,PPS_BASE+8:17,PPS_BASE+12:0x80000000,
        PPS_BASE+16:29,PPS_BASE+20:0x80000000,PPS_BASE+24:4,PPS_BASE+28:320000000})
    core.regs.SYNC_CURRENT_PPS_LO=0xac6c
    core._read64=lambda offset:(1<<63)+37
    result=pps_status(core)
    assert result['sample0']==str((1<<63)+17) and result['pps_sequence']==str((1<<63)+29)
    assert result['recent'] and result['reference_locked']
    assert not result['pps_edge_bracketed'] and not result['utc_second_qualified']
    assert result['scheduler_snapshot_schema']=='t510.pps-scheduler-snapshot.v1'
    assert result['scheduler_pps_count']==str((1<<63)+37) and result['scheduler_pps_coherent']
    assert core.ctrl.writes==[(PPS_BASE+4,1)]
    core.ctrl.reg[0]=0x10039;before=len(core.ctrl.writes)
    with pytest.raises(RuntimeError,match='core3a'):pps_status(core)
    assert len(core.ctrl.writes)==before

def test_pps_scheduler_bridge_rejects_a_counter_crossing_during_capture():
    core=setup();core.ctrl.reg.update({PPS_BASE+36:0x50505332,PPS_BASE:14,PPS_BASE+16:29})
    core.regs.SYNC_CURRENT_PPS_LO=0xac6c
    counts=iter([37,38]);core._read64=lambda offset:next(counts)
    result=pps_status(core)
    assert result['pps_sequence']=='29' and result['scheduler_pps_count']=='38'
    assert not result['scheduler_pps_coherent']

@pytest.mark.parametrize('change',[
    {'time_kind':'tai'},
    {'time_mapping':{'mapping_id':'7','anchor_sample0':'0','anchor_tai_seconds':'0','anchor_tai_fraction_ns':'1000000000'}},
    {'time_mapping':{'mapping_id':7,'anchor_sample0':'0','anchor_tai_seconds':'0','anchor_tai_fraction_ns':'0'}},
    {'source_session_id':'19'},
])
def test_invalid_or_unqualified_receiver_time_is_rejected_before_mutation(tmp_path,change):
    core=setup();body=configuration_request();body.update(change)
    with pytest.raises(ValueError):execute(core,tmp_path/'receiver.json','receiver','configure',body)
    assert core.ctrl.writes==[]

def source_request():
    return {**{k:v for k,v in request('20').items() if k in {'owner_id','owner_generation','operation_id','observation_id','expected_board_id','session_id'}},
       'kind':'tone','rf_center_hz':200000000,'rf_frequency_hz':220000000,'amplitude_percent':25,'wiring_id':'eight-loopback','expected_source_epoch':'19'}

@pytest.mark.parametrize('frequency',[180000000,220000000,240000000])
@pytest.mark.parametrize('center,percent,peak',[(200000000,25,2048),(202000000,12.5,1024),(202000000,100,8192),(202000000,0.001,1)])
@pytest.mark.parametrize('number_type',[int,float])
def test_source_configuration_keeps_receiver_clock_and_control_untouched(tmp_path,monkeypatch,frequency,number_type,center,percent,peak):
    frequency+=center-200000000
    from python import t510_science_control as j
    core=setup();core.read_status=lambda:{'streaming':False,'science_sample_rate_msps':320}
    core.read_rfdc_mixer_frequencies=lambda:{'available':True,'mixers':[{'kind':k,'frequency_mhz':center/1e6 if k=='dac' else 200} for k in ('adc','dac') for _ in range(8)]}
    source={'source_epoch':'19','output_enabled':False,'status':65,'baseband_frequency_hz':frequency-center,'peak_adu':peak}
    monkeypatch.setattr(j,'source_status',lambda c:dict(source))
    def command(c,cmd):
        assert cmd==1;source['source_epoch']='20';return dict(source)
    monkeypatch.setattr(j,'source_command',command)
    monkeypatch.setattr(j,'require_source_prewarm',lambda c,epoch:dict(source))
    path=tmp_path/'source.json';body=source_request()
    body.update(rf_center_hz=number_type(center),amplitude_percent=percent,rf_frequency_hz=number_type(frequency))
    result=execute(core,path,'source','configure',body)
    assert result['source']['source_epoch']=='20'
    assert all((a&~255)==j.SOURCE for a,v in core.ctrl.writes)
    assert (j.SOURCE+60,(frequency-center)&0xffffffff) in core.ctrl.writes
    assert (j.SOURCE+20,peak) in core.ctrl.writes
    assert all(type(value) is int for _,value in core.ctrl.writes)
    count=len(core.ctrl.writes);assert execute(core,path,'source','configure',body)==result
    assert len(core.ctrl.writes)==count
    assert json.loads(path.read_text())['source_configuration']['wiring_id']=='eight-loopback'

@pytest.mark.parametrize('frequency',[220000000.5,float('nan'),float('inf')])
def test_invalid_source_frequency_never_reaches_mmio(tmp_path,frequency):
    core=setup();body=source_request();body['rf_frequency_hz']=frequency
    with pytest.raises(ValueError,match='source configuration'):
        execute(core,tmp_path/'source.json','source','configure',body)
    assert not core.ctrl.writes
    assert not (tmp_path/'source.json').exists()

@pytest.mark.parametrize('lead,receipt',[(319999999,True),(640000000,False),(640000000,True)])
def test_source_prepare_keeps_physical_and_sky_mappings_distinct(tmp_path,monkeypatch,lead,receipt):
    from python import t510_science_control as j
    from python import t510_independent_control as independent
    core=setup();path=tmp_path/'source.json';body={k:v for k,v in request().items() if k in independent.ENVELOPE}
    body.update(physical_mapping_id='1234',sky_time_mapping_id='5678',first_reference_sample0=str(400+128+lead))
    source={'source_epoch':'20','time_mapping_id':'1234','sky_time_mapping_id':'0','source_to_adc_ticks':'128','raw_sample0':'400','status':97}
    mapping={'format':j.MAPPING_FORMAT,'correlation_basis':j.CORRELATION_BASIS,'source_clock_anchor':{'format':j.SOURCE_CLOCK_ANCHOR},'chain_identity':{'actual':'chain'}}
    if receipt:j.save(path,{'operations':{},'active_time_mapping_id':'1234','time_mappings':{'1234':mapping}})
    queue={'session_id':'20','time_mapping_id':'5678','first_reference_sample0':body['first_reference_sample0'],'initial_count':32,'errors':0}
    monkeypatch.setattr(independent,'status',lambda c,k:dict(queue))
    monkeypatch.setattr(j,'source_status',lambda c:dict(source))
    monkeypatch.setattr(j,'chain_identity',lambda c,s:{'actual':'chain'})
    monkeypatch.setattr(j,'source_clock_snapshot',lambda c:(dict(source),{'actual':'anchor'}))
    continuity=[]
    def verify_clock(m,a):
        continuity.append((m,a));return {'anchor':m['source_clock_anchor'],'current':a,'counter_elapsed_ticks':'640000000'}
    monkeypatch.setattr(j,'verify_source_clock_continuity',verify_clock)
    def command(c,cmd):
        assert cmd==8;source.update(sky_time_mapping_id='5678',adc_origin=body['first_reference_sample0']);return dict(source)
    monkeypatch.setattr(j,'source_command',command)
    if lead<320000000 or not receipt:
        with pytest.raises(ValueError):execute(core,path,'source','prepare',body)
        assert not core.ctrl.writes
    else:
        result=execute(core,path,'source','prepare',body)
        assert result['source']['time_mapping_id']=='1234' and result['source']['sky_time_mapping_id']=='5678'
        assert continuity and not result['output_applied']
        assert result['counter_continuity']['counter_elapsed_ticks']=='640000000'
        assert execute(core,path,'source','prepare',body)==result
        assert core.ctrl.writes==[(j.SOURCE+0xf8,5678),(j.SOURCE+0xfc,0),(j.SOURCE+32,int(body['first_reference_sample0'])),(j.SOURCE+36,0)]


@pytest.mark.parametrize('fault',[None,'stale_epoch','near_deadline','lost_install'])
def test_dac_native_source_has_no_adc_or_loopback_dependency(tmp_path,monkeypatch,fault):
    from python import t510_science_control as j
    from python import t510_independent_control as independent
    core=setup();path=tmp_path/'source.json'
    original_write=core.ctrl.write
    def write(address,value):
        original_write(address,value)
        if j.SOURCE<=address<j.SOURCE+256:core.ctrl.reg[address]=value
    core.ctrl.write=write
    body={k:v for k,v in request().items() if k in independent.ENVELOPE}
    body.update(clock_domain='dac_native',sky_time_mapping_id='5678',first_reference_sample0='960000400')
    source={'source_epoch':'20','time_mapping_id':'0','source_to_adc_ticks':'0','raw_sample0':'400',
            'status':97,'errors':0,'marker_active':False,'sky_time_mapping_id':'0'}
    if fault=='stale_epoch':source['source_epoch']='19'
    if fault=='near_deadline':source['raw_sample0']='960000396'
    queue={'session_id':'20','time_mapping_id':'5678','first_reference_sample0':body['first_reference_sample0'],
           'initial_count':32,'errors':0,'armed':False,'active':False}
    monkeypatch.setattr(independent,'status',lambda c,k:dict(queue))
    monkeypatch.setattr(j,'source_status',lambda c:dict(source))
    monkeypatch.setattr(j,'chain_identity',lambda *a:pytest.fail('native source read the ADC signal chain'))
    monkeypatch.setattr(independent,'pps_status',lambda *a:pytest.fail('native source read ADC PPS'))
    calls=[]
    def command(c,cmd):
        calls.append(cmd)
        if cmd==16:
            if fault=='lost_install':raise OSError('lost native coordinate ACK')
            source.update(time_mapping_id=str(j.read_u64(c.ctrl,j.SOURCE+48)),source_to_adc_ticks='0',status=97)
        elif cmd==8:
            source.update(sky_time_mapping_id='5678',adc_origin=body['first_reference_sample0'],dac_origin=body['first_reference_sample0'])
        else:pytest.fail(f'unexpected command {cmd}')
        return dict(source)
    monkeypatch.setattr(j,'source_command',command)
    if fault in ('stale_epoch','near_deadline'):
        with pytest.raises(ValueError):execute(core,path,'source','prepare',body)
        assert not core.ctrl.writes and not calls
        return
    if fault=='lost_install':
        with pytest.raises(OSError):execute(core,path,'source','prepare',body)
        assert j.load(path)['operations'][body['operation_id']]['state']=='UNKNOWN'
        count=len(core.ctrl.writes)
        with pytest.raises(RuntimeError,match='unknown'):execute(core,path,'source','prepare',body)
        assert len(core.ctrl.writes)==count and calls==[16]
        return
    result=execute(core,path,'source','prepare',body)
    assert result['source_clock']['clock_domain']=='dac_native'
    assert result['source_clock']['physical_mapping_id'] is None
    assert result['source_clock']['loopback_calibrated'] is False
    assert not j.load(path).get('time_mappings') and not j.load(path).get('active_time_mapping_id')
    assert calls==[16,8] and not result['output_applied']
    assert all(j.SOURCE<=address<j.SOURCE+256 for address,value in core.ctrl.writes)
    writes=list(core.ctrl.writes)
    assert execute(core,path,'source','prepare',body)==result and core.ctrl.writes==writes

@pytest.mark.parametrize('kind',['source','receiver'])
def test_reset_disables_only_the_source_producer_and_replays_the_receipt(tmp_path,monkeypatch,kind):
    from python import t510_science_control as journal
    core=setup();core.ctrl.reg[BASE[kind]]=16
    core.ctrl.reg[BASE[kind]+48]=20
    calls=[]
    def disable(c,command):
        calls.append(command);return {'status':0,'flags':0,'source_epoch':'20','raw_sample0':'9007199254741999'}
    monkeypatch.setattr(journal,'source_command',disable)
    body={k:v for k,v in request().items() if k in {'owner_id','owner_generation','operation_id','observation_id','expected_board_id','session_id'}}
    result=execute(core,tmp_path/'queue.json',kind,'reset',body)
    assert calls==([2] if kind=='source' else [])
    assert not result['active'] and result['staged']==0
    assert execute(core,tmp_path/'queue.json',kind,'reset',body)==result
    assert calls==([2] if kind=='source' else [])


def test_dac_clock_snapshot_excludes_later_journal_and_http_wait(monkeypatch):
    from python import t510_source_clock as native
    from python import t510_science_control as journal
    now=[1000000000000]
    def snapshot(core):
        now[0]+=10000
        return {'source_epoch':'20','raw_sample0':'9007199254741999','time_mapping_id':'0'},{}
    def slow_load(path):
        now[0]+=2000000000
        return {}
    monkeypatch.setattr(native,'system_clock',lambda:{'synchronized':True,'uncertainty_ns':'1000'})
    monkeypatch.setattr(native.time,'time_ns',lambda:now[0])
    monkeypatch.setattr(native.time,'monotonic_ns',lambda:now[0])
    monkeypatch.setattr(journal,'source_clock_snapshot',snapshot)
    monkeypatch.setattr(journal,'load',slow_load)
    result=native.configuration(None,None)['clock_snapshot']
    assert int(result['after_unix_ns'])-int(result['before_unix_ns'])==10000
    assert result['wall_clock_continuous'] and result['raw_sample0']=='9007199254741999'


def test_source_disable_lost_acknowledgement_is_not_retried(tmp_path,monkeypatch):
    from python import t510_science_control as journal
    core=setup();core.ctrl.reg[BASE['source']]=16;core.ctrl.reg[BASE['source']+48]=20
    calls=[]
    def lost(c,command):calls.append(command);raise OSError('source disable response lost')
    monkeypatch.setattr(journal,'source_command',lost)
    body={k:v for k,v in request().items() if k in {'owner_id','owner_generation','operation_id','observation_id','expected_board_id','session_id'}}
    with pytest.raises(OSError):execute(core,tmp_path/'queue.json','source','reset',body)
    assert json.loads((tmp_path/'queue.json').read_text())['state']=='UNKNOWN'
    with pytest.raises(RuntimeError,match='unknown'):execute(core,tmp_path/'queue.json','source','reset',body)
    assert calls==[2]


def test_receipt_lookup_proves_absent_done_and_interrupted_without_mmio(tmp_path):
    import uuid
    from python.t510_independent_control import receipt
    path=tmp_path/'receiver.json';core=setup();body=request();body['operation_id']=str(uuid.uuid4())
    assert receipt(path,body['operation_id'])['state']=='NOT_FOUND'
    expected=execute(core,path,'receiver','load',body);count=len(core.ctrl.writes)
    assert receipt(path,body['operation_id'])['result']==expected
    assert len(core.ctrl.writes)==count
    other=tmp_path/'other.json';core=setup();core.ctrl.fail_at=10
    with pytest.raises(OSError):execute(core,other,'receiver','load',body)
    count=len(core.ctrl.writes)
    assert receipt(other,body['operation_id'])['state']=='UNKNOWN'
    assert len(core.ctrl.writes)==count
    with pytest.raises(ValueError):receipt(path,'../invalid')


def test_append_enospc_before_pending_is_definitive_and_never_stages(tmp_path,monkeypatch):
    import errno
    from uuid import uuid4
    from python import t510_independent_control as control
    core=setup()
    path=tmp_path/'receiver-models.json'
    body=request()
    first=execute(core,path,'receiver','load',body)
    tail=first['queued_until_sample0']
    body['operation_id']=str(uuid4())
    body['segments'][0].update(segment_id='2',reference_sample0=tail,
        valid_until_sample0=str(int(tail)+SEGMENT_TICKS))
    body['admission']=dict(boot_id='test',clock_domain='adc_raw',not_after_sample0='10',
                           expected_tail_sample0=tail)
    monkeypatch.setattr(control,'maintenance_clock',lambda *_:dict(boot_id='test',clock_domain='adc_raw',sample0='1'))
    save=control.journal.save
    def full(target,value):
        if target==control.pending_path(path):
            raise OSError(errno.ENOSPC,'full')
        save(target,value)
    monkeypatch.setattr(control.journal,'save',full)
    before=list(core.ctrl.writes)
    for _ in range(2):
        result=control.guarded_append(core,path,'receiver',body)
        assert result['state']=='REJECTED'
        assert result['result']['code']=='ENOSPC_BEFORE_DESCRIPTOR_WRITE'
    assert core.ctrl.writes==before

@pytest.mark.parametrize('percent',[0,-1,100.1,True,None,float('nan'),float('inf')])
def test_source_amplitude_rejected_before_mmio(tmp_path,percent):
    core=setup()
    body=dict(source_request(),amplitude_percent=percent)
    with pytest.raises(ValueError,match='source configuration'):
        execute(core,tmp_path/'source.json','source','configure',body)
    assert not core.ctrl.writes
    assert not (tmp_path/'source.json').exists()

@pytest.mark.parametrize('bits,fmt', [(4,2),(8,1),(16,0)])
def test_spec_quantization_fenced_commit_and_replay(tmp_path,bits,fmt):
    from python.t510_spec_quant import BASE as q, MAGIC
    core=setup()
    c=core.ctrl
    c.reg.update({q:MAGIC,q+12:2,q+16:1,q+20:0xffffffff})
    write=c.write
    def mmio(a,v):
        if a & ~255 != q:
            return write(a,v)
        c.writes.append((a,v))
        if a==q+12:
            c.reg[a]^=4
            if v==1:
                c.reg[q+16]=c.reg[q+4]
                c.reg[q+20]=c.reg[q+8]
        else:
            c.reg[a]=v
    c.write=mmio
    body=configuration_request('external','relative')
    if fmt:
        body['spec_quantization']=dict(bits=bits,shift_bits=list(range(8)))
    path=tmp_path/'receiver.json'
    result=execute(core,path,'receiver','configure',body)
    actual=result['receiver_configuration']['spec_quantization']
    assert actual['bits']==bits and actual['payload_bytes']==8192
    assert actual['spectra_per_packet']==1<<fmt
    assert c.reg[q+20]==(0x76543210 if fmt else 0)
    before=c.writes.copy()
    assert execute(core,path,'receiver','configure',body)==result and c.writes==before
    assert receiver_configuration(core,snapshot=True)['spec_quantization']['clipped_complex']==['0']*8


@pytest.mark.parametrize('bits,shifts', [(8,[0]*8),(16,[1]*8),(4,[True]*8),(4,[16]*8),(4,[0]*7),(12,[0]*8)])
def test_spec_reject_legacy_or_bad_shift_before_write(tmp_path,bits,shifts):
    core=setup()
    core.ctrl.reg[0xd100]=0x53515131
    body=configuration_request('external','relative')
    body['spec_quantization']=dict(bits=bits,shift_bits=shifts)
    with pytest.raises(ValueError):
        execute(core,tmp_path/'receiver.json','receiver','configure',body)
    assert not core.ctrl.writes
