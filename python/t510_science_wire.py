"""Canonical integer fields shared by current independent model contracts."""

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
