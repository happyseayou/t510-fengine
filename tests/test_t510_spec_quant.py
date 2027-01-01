import struct

import pytest

from python.packet import MAGIC, T510PacketHeader
from python.t510_fengine import T510FEngine
from python.t510_scaling import CURRENT_CORE_VERSION, qmc_settings, scaling_identity, manifest_metadata


@pytest.mark.parametrize('fmt,vector,iq', [(0,'0080ff7f',(-32768,32767)),(1,'807f',(-128,127)),(2,'78',(-8,7))])
def test_wire_vector(fmt, vector, iq):
    words = [0]*32
    words[0] = MAGIC<<32 | 6<<16 | 256
    words[7] = 256<<48 | 1<<32 | 8<<16 | fmt
    words[8] = (0x76543210<<32 if fmt else 0) | (8192>>fmt)
    words[9] = (0xf101+fmt)<<48 | 4096<<32 | 16
    words[11] = 320000000<<32 | (0x101<<16 | 0x8100 if fmt else 0)
    header = T510PacketHeader.from_bytes(struct.pack('<32Q', *words))
    assert header.quant_clip_mask == (129 if fmt else 0)
    assert header.decode_spec_iq(bytes.fromhex(vector)*2048) == [iq]*2048
    for i, bit in [(8,1),(9,1<<48)]:
        bad=words.copy()
        bad[i]^=bit
        with pytest.raises(ValueError):
            T510PacketHeader.from_axis_words(bad)


@pytest.mark.parametrize('bits',[16,8,4])
def test_cadence(bits):
    estimate=T510FEngine.estimate_science_payload_rate
    for rate in (160,320):
        status=estimate(rate,'spec_only',iq_bits=bits)
        assert status['packet_rate_est']==1250000*rate/320*bits/16
        assert status['payload_mbps']==5120*bits*rate/320
    assert estimate(160,'time_spec',iq_bits=bits)['payload_mbps']==40960+2560*bits
    assert not estimate(320,'time_spec',iq_bits=bits)['allowed']


def test_gain_readback():
    blocks=[dict(tile=i//2,block=i%2,qmc=qmc_settings()) for i in range(8)]
    gain=dict(valid=True,channels=[dict(adc=i,time_code=4096,spec_code=4096,
              dsa=dict(Attenuation=0,DisableRTS=1)) for i in range(8)])
    identity=scaling_identity(CURRENT_CORE_VERSION,0x556,blocks,gain,dict(bits=8,shift_bits=list(range(8))))
    assert identity['spec_voltage_gain_by_adc'][7]==identity['spec_voltage_gain_by_adc'][0]/128
    assert identity['time_voltage_gain_by_adc'][7]==identity['time_voltage_gain_by_adc'][0]
    manifest_metadata(identity)


@pytest.mark.parametrize("fmt", range(3))
def test_spec7_rtl_udp_vector(fmt):
    from pathlib import Path
    from python.packet import decode_spec7
    bits = 16 >> fmt
    raw = (Path(__file__).parent / 'data' / f'spec7-iq{bits}.bin').read_bytes()
    slots = decode_spec7(raw)
    assert len(slots) == 1 << fmt
    assert len(raw) == 8320 + 128*len(slots)
    for t, (h, iq) in enumerate(slots):
        assert h.sample0 == (1 << 37) + t*4096
        assert h.correction_id == 7+t and h.receive_session_id == 20
        assert h.quant_clip_mask == (0, 1, 31)[fmt]
        expected = []
        for i in range(4096):
            lo = (t*32+i*2) % 256
            x = int.from_bytes(bytes([lo, lo+1]), 'little', signed=True)
            s = (0xfecba980 >> (i//2%8*4)) & 15 if fmt else 0
            y = (abs(x)+(1<<s)//2) >> s
            limit = 1 << (bits-1)
            expected.append(max(-limit, min(limit-1, -y if x < 0 else y)))
        assert iq == list(zip(expected[::2], expected[1::2]))
    with pytest.raises(ValueError):
        decode_spec7(raw[:-1])
    for idx in (0, 2, 56, 60, 64, 78):
        broken = bytearray(raw)
        broken[idx] ^= 1
        with pytest.raises(ValueError):
            decode_spec7(broken)
    # Mark a single transition at a 160 MS/s working point.
    updated = bytearray(raw)
    struct.pack_into('<I', updated, 92, 160000000)
    for j in range(1, len(slots)):
        struct.pack_into('<I', updated, 128*(1+j)+36, 160000000)
    if fmt:
        struct.pack_into('<I', updated, 256+8*8, 2)
    for j, (h, _) in enumerate(decode_spec7(updated)):
        assert h.sample0 == (1 << 37) + 8192*j
        assert h.correction_flags == (2 if j == 1 else 1)


@pytest.mark.parametrize('bits', [16, 8, 4])
def test_spec8_quality_slots(bits):
    from pathlib import Path
    from python.packet import decode_spec7, decode_spec8
    root = Path(__file__).parent / 'data'
    raw = (root / f'spec8-iq{bits}.bin').read_bytes()
    old = (root / f'spec7-iq{bits}.bin').read_bytes()
    assert len(raw) == len(old) == 8320 + 128*(16//bits)
    slots = decode_spec8(raw)
    assert len(slots) == 16//bits
    for i, ((h, data), (prev, samples)) in enumerate(zip(slots, decode_spec7(old))):
        assert data == samples and h.sample0 == prev.sample0 and h.correction_id == prev.correction_id
        assert h.quant_clip_mask == prev.quant_clip_mask
        assert h.quality_valid and not h.structural_fault and not prev.quality_valid
        assert (h.fir_clip_mask, h.fft_overflow_mask) == (1 << i, 128 >> i)
        offset = 80 if i == 0 else 128*(i+1)+24
        for flag in (3, 7, 27, 28, 29, 31):
            bad = bytearray(raw)
            bad[offset + flag//8] ^= 1 << (flag%8)
            with pytest.raises(ValueError, match='quality'):
                decode_spec8(bad)
        fault = bytearray(raw)
        struct.pack_into('<I', fault, offset, (1 << 28) | 0x408)
        result = decode_spec8(fault)
        assert [x.structural_fault for x, _ in result] == [j == i for j in range(len(slots))]
        assert not result[i][0].quality_valid
    with pytest.raises(ValueError):
        decode_spec8(old)
    with pytest.raises(ValueError):
        decode_spec7(raw)
