"""Shared T510_TRACKING_V1 144-word encoder; integer-only wire contract."""
import struct
import zlib

FORMAT = 'T510_TRACKING_V1'
SEGMENT_TICKS = 640000000
FIELDS = ('delay_q48','delay_rate_q48','phase_u64','phase_rate_i64')


def uint(value,bits=64):
    if not isinstance(value,str) or not value.isascii() or not value.isdecimal() or str(int(value))!=value:
        raise ValueError('canonical unsigned decimal string required')
    n=int(value)
    if not 0<=n<1<<bits: raise ValueError('unsigned integer overflow')
    return n


def sint(value):
    if not isinstance(value,str): raise ValueError('canonical signed decimal string required')
    n=int(value)
    if str(n)!=value or not -(1<<63)<=n<1<<63: raise ValueError('signed integer overflow/noncanonical')
    return n


def encode_segment(segment,plan_tag,configuration_crc32,sample_rate_msps):
    required={'segment_id','model_reference_sample0','valid_until_sample0','source_epoch','source_model_id','channels','source_channels'}
    if set(segment)!=required: raise ValueError('unexpected/missing segment fields')
    if sample_rate_msps not in (160,320): raise ValueError('unsupported rate')
    if not isinstance(configuration_crc32,int) or not 0<=configuration_crc32<1<<32: raise ValueError('invalid configuration CRC')
    ref=uint(segment['model_reference_sample0']);until=uint(segment['valid_until_sample0'])
    if until-ref!=SEGMENT_TICKS: raise ValueError('segment must cover exactly two seconds')
    if uint(segment['segment_id'])==0 or uint(segment['source_epoch'])==0: raise ValueError('segment/source identities must be nonzero')
    words=[0x53434d31,1]
    for v in [plan_tag,segment['segment_id'],segment['model_reference_sample0'],segment['valid_until_sample0'],segment['source_epoch'],segment['source_model_id']]:
        n=uint(v);words.extend([n&0xffffffff,n>>32])
    words.extend([configuration_crc32,sample_rate_msps])
    for group in ['channels','source_channels']:
        rows=segment[group]
        if len(rows)!=8: raise ValueError('eight channels required')
        for i,row in enumerate(rows):
            if set(row)!={'adc',*FIELDS} or row['adc']!=i: raise ValueError('channels must be ordered adc0..7')
            for name in FIELDS:
                n=uint(row[name]) if name=='phase_u64' else sint(row[name])
                if name=='delay_q48':
                    # Check both ends of each effective interval against hardware buffer bounds.
                    final=n+sint(row['delay_rate_q48'])*(SEGMENT_TICKS-1)
                    if max(abs(n),abs(final))>4095*(1<<48): raise ValueError('delay range exceeded')
                n&=(1<<64)-1;words.extend([n&0xffffffff,n>>32])
    data=struct.pack('<144I',*words)
    return {'words':words,'word_count':len(words),'crc32':zlib.crc32(data)&0xffffffff}


def make_load(segments,plan_tag,configuration_crc32,sample_rate_msps,envelope):
    if not 1<=len(segments)<=32: raise ValueError('queue batch must contain 1..32 segments')
    previous=None
    for segment in segments:
        encode_segment(segment,plan_tag,configuration_crc32,sample_rate_msps)
        if previous and (uint(segment['segment_id'])<=uint(previous['segment_id']) or segment['model_reference_sample0']!=previous['valid_until_sample0']):
            raise ValueError('segments must be consecutive with increasing IDs')
        previous=segment
    return {**envelope,'format':FORMAT,'plan_tag':plan_tag,'configuration_crc32':configuration_crc32,'sample_rate_msps':sample_rate_msps,'segments':segments}
