"""SPEC7 output scale contract and hardware acknowledgement."""
import time

BASE = 0xD100
MAGIC = 0x53515137
BITS = (16, 8, 4)


def encode(value):
    if not isinstance(value, dict) or set(value) != {'bits', 'shift_bits'}:
        raise ValueError('expected bits and shift_bits')
    bits, shifts = value['bits'], value['shift_bits']
    if type(bits) is not int or bits not in BITS:
        raise ValueError('SPEC bits must be 16, 8 or 4')
    if not isinstance(shifts, list) or len(shifts) != 8 or any(
            type(s) is not int or not 0 <= s <= 15 for s in shifts):
        raise ValueError('eight ADC shifts in 0..15 required')
    if bits == 16 and any(shifts):
        raise ValueError('IQ16 is pass-through')
    return BITS.index(bits), sum(s << (4*i) for i, s in enumerate(shifts))


def supported(c):
    return c.read(BASE) == MAGIC


def validate(c, body):
    cfg = encode(body.get('spec_quantization', {'bits': 16, 'shift_bits': [0]*8}))
    if supported(c):
        if c.read(BASE+12) & 3 != 2:
            raise ValueError('stop and disarm receiver before changing SPEC quantization')
    else:
        raise ValueError('SPEC7 firmware required')
    return cfg


def command(c, op):
    before = c.read(BASE+12)
    errors = c.read(BASE+24)
    if before & 1:
        raise RuntimeError('SPEC quantizer acknowledgement pending')
    c.write(BASE+12, op)
    deadline = time.monotonic()+0.5
    while True:
        state = c.read(BASE+12)
        if errors != c.read(BASE+24):
            raise RuntimeError('SPEC quantizer rejected command')
        if not state & 1 and (state ^ before) & 4:
            return
        if time.monotonic() > deadline:
            raise RuntimeError('SPEC quantizer acknowledgement unknown')


def apply(c, cfg):
    if not supported(c):
        raise RuntimeError('SPEC7 quantizer unavailable')
    c.write(BASE+4, cfg[0])
    c.write(BASE+8, cfg[1])
    if (c.read(BASE+4), c.read(BASE+8)) != cfg:
        raise RuntimeError('SPEC quantizer shadow mismatch')
    command(c, 1)
    if (c.read(BASE+16), c.read(BASE+20)) != cfg:
        raise RuntimeError('SPEC quantizer hardware readback mismatch')


def read(c, snapshot=False):
    present = supported(c)
    fmt, shifts = (c.read(BASE+16), c.read(BASE+20)) if present else (0, 0)
    if fmt not in range(3) or (fmt == 0 and shifts):
        raise RuntimeError('invalid SPEC format')
    result = dict(bits=BITS[fmt], shift_bits=[(shifts >> (4*i)) & 15 for i in range(8)],
                  payload_format=fmt, product_id=0xf101+fmt, payload_bytes=8192,
                  protocol_version=7 if present else None, spectra_per_packet=1<<fmt,
                  header_bytes=128+(128<<fmt), udp_payload_bytes=8320+(128<<fmt),
                  configurable=present)
    if fmt:
        result.update(scale_id=shifts, scale_mode=0x101)
    if present and snapshot:
        command(c, 2)
        status, packets, spectra, tail, buffered, clears, errors = [
            c.read(BASE+28+4*i) for i in range(7)]
        result['aggregation'] = dict(occupied=status&3, high_water=(status>>2)&3,
            fault=bool(status&16), packets_committed=packets, spectra_accepted=spectra,
            tail_spectra=tail&3, partial_blocks=(tail>>2)&15, partial_spectrum=bool(tail&1024),
            buffered_packets_discarded=buffered, fifo_clears=clears, errors=errors)
        result['clipped_complex'] = [str(c.read(BASE+64+8*i) | (c.read(BASE+68+8*i)<<32))
                                     for i in range(8)]
    return result
