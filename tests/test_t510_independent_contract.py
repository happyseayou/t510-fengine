import copy
from fractions import Fraction
from pathlib import Path
import pytest
from python.t510_session import Queue, encode, SEGMENT_TICKS
from python.t510_time_contract import TimeMapping, qualify_pps, pair_utc_second
from python.packet import T510PacketHeader


def segment(n,revision='1'):
    return {'revision_id':revision,'segment_id':str(n+1),'reference_sample0':str(400+SEGMENT_TICKS*n),
        'valid_until_sample0':str(400+SEGMENT_TICKS*(n+1)), 'channels':[{'adc':i,'delay_q48':'0','delay_rate_q48':'0','phase_u64':'0','phase_rate_i64':'0'} for i in range(8)]}

def test_source_continues_when_receiver_cancels_and_cannot_free_its_slots():
    source=Queue('source','1','7',320,23);receiver=Queue('receiver','2','7',320,42)
    for q in [source,receiver]:q.load([segment(n) for n in range(32)]);q.commit();q.tick(400)
    receiver.cancel()
    for n in range(1,17):source.tick(400+n*SEGMENT_TICKS)
    source.load([segment(n) for n in range(32,48)])
    assert source.tick(400+33*SEGMENT_TICKS)['segment_id']=='34'
    assert receiver.tick(400+33*SEGMENT_TICKS) is None
    assert receiver.state=='CANCELLED'

def test_invalid_partial_batch_is_atomic_and_source_revision_is_immutable():
    q=Queue('source','1','7',320,23);q.load([segment(0)])
    with pytest.raises(ValueError):q.load([segment(1),segment(2,'2')])
    assert len(q.pending)==1 and q.last['segment_id']=='1'
    r=Queue('receiver','2','7',320,42);r.load([segment(0),segment(1,'2')]);assert len(r.pending)==2

def test_kind_session_and_time_mapping_are_crc_bound():
    a=encode(segment(0),'receiver','5','7',320,42)
    assert a['word_count']==80
    for kind,session,time in [('source','5','7'),('receiver','6','7'),('receiver','5','8')]:
        assert encode(segment(0),kind,session,time,320,42)['crc32']!=a['crc32']

@pytest.mark.parametrize('kind', ['source', 'receiver'])
def test_wire_signed_endpoints_and_crc(kind):
    import struct
    import zlib
    row = segment(0, revision=str((1 << 64) - 1))
    row['channels'][0]['phase_rate_i64'] = str(-(1 << 63))
    row['channels'][7]['phase_u64'] = str((1 << 64) - 1)
    encoded = encode(row, kind, '5', '7', 320, 0xffffffff)
    words = encoded['words']
    assert len(words) == encoded['word_count'] == 80
    assert words[2:4] == [0xffffffff, 0xffffffff]
    assert words[22:24] == [0, 0x80000000]
    assert words[76:78] == [0xffffffff, 0xffffffff]
    assert encoded['crc32'] == zlib.crc32(struct.pack('<80I', *words)) & 0xffffffff
    duplicate = copy.deepcopy(row)
    duplicate['channels'][2]['adc'] = 1
    with pytest.raises(ValueError):
        encode(duplicate, kind, '5', '7', 320, 0xffffffff)

def test_data_time_precision_above_javascript_integer_limit():
    t=TimeMapping('1','boot',2**63,1790000000000000123,'tai',50)
    assert t.at(2**63+1)==Fraction(1790000000000000123)+Fraction(25,8)
    with pytest.raises(ValueError):TimeMapping('1','boot',0,0,'tai',1_000_001)

def captures():
    rows=[]
    for i in range(8):
        ns=(1790000000+i)*10**9
        rows.append(dict(before_ns=ns-10_000_000,after_ns=ns+10_000_000,clock_uncertainty_ns=20_000_000,
            synchronized=True,leap_normal=True,monotonic_before_ns=i*10**9,monotonic_after_ns=i*10**9+20_000_000,
            pps_sequence=100+i,sample0=2**62+i*320_000_000))
    return rows

@pytest.mark.parametrize('fault',['duplicate','utc_step','missing','bad_frequency','uncertain'])
def test_pps_qualification_rejects_uncertain_or_discontinuous_time(fault):
    rows=captures();assert len(qualify_pps(rows))==8
    if fault=='duplicate':rows[4]['pps_sequence']-=1
    if fault=='utc_step':rows[4]['after_ns']+=2_000_000
    if fault=='missing':rows.pop(4)
    if fault=='bad_frequency':rows[4]['sample0']+=12
    if fault=='uncertain':rows[4]['clock_uncertainty_ns']=200_000_000
    with pytest.raises(ValueError):qualify_pps(rows)

def test_python_v6_round_trip_and_external_source_independence():
    h=T510PacketHeader(version=6,header_bytes=256,stream_type=0,receive_session_id=2**63+1,time_mapping_id=2**63+9,
       independent_quality=4<<32,sample0=20,model_valid_until_sample0=100)
    decoded=T510PacketHeader.from_bytes(h.to_bytes())
    assert decoded.receive_session_id==2**63+1 and decoded.correction_valid()
    decoded.source_epoch=1
    assert not decoded.correction_valid()
    decoded.independent_quality=(0x104<<32)|1
    decoded.source_model_id=9;decoded.source_reference_sample0=10;decoded.source_valid_until_sample0=30
    assert decoded.correction_valid()
    decoded.sample0=30;assert not decoded.correction_valid()
    with pytest.raises(ValueError):T510PacketHeader.from_bytes(h.to_bytes()[:255])

def test_axis_v6_golden_fixture_keeps_large_integers_and_nonzero_residue():
    import json
    fixture=json.loads((Path(__file__).parent/'data/spec_v6_external.json').read_text())
    h=T510PacketHeader.from_axis_words([int(w,16) for w in fixture['words_hex']])
    assert h.receive_session_id==2**63+99 and h.time_mapping_id==2**63+101
    assert h.sample0==2**63+12 and h.correction_valid()
