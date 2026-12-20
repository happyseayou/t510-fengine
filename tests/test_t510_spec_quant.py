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
        assert status['packet_rate_est']==1250000*rate/320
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
