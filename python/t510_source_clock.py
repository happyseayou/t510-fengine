"""DAC-native descriptor coordinates, independent of analog ADC loopback.

The current FPGA exposes an affine descriptor-to-DAC scheduling transform.
Its identity transform is a coordinate definition, never a measured delay or
an ADC calibration. Keep this contract and its receipt separate from timing
qualification records.
"""
import hashlib
import json
import time
from pathlib import Path

CONTRACT = Path(__file__).resolve().parents[1] / 'config/contracts/source-clock-v1.json'


def capability():
    raw = CONTRACT.read_bytes()
    return {**json.loads(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def precheck(core, body, queue):
    from . import t510_science_control as journal
    from .t510_science_wire import uint
    source = journal.source_status(core)
    if (body['clock_domain'] != 'dac_native' or source['source_epoch'] != body['session_id']
            or not source['status'] & 1 or source['status'] & (2|4|8|16|256|512)
            or source['errors'] or source['marker_active']):
        raise ValueError('DAC-native schedule requires this healthy inactive source epoch')
    first = uint(body['first_reference_sample0'])
    if (queue['time_mapping_id'] != body['sky_time_mapping_id']
            or queue['first_reference_sample0'] != body['first_reference_sample0']
            or queue['initial_count'] != 32 or queue['armed'] or queue['active']):
        raise ValueError('DAC-native schedule differs from the loaded source model')
    if first % 4 or first - uint(source['raw_sample0']) < 320_000_000:
        raise ValueError('DAC-native start needs one second of future DAC time')
    identity = {'schema': 't510.source-clock.v1', 'clock_domain': 'dac_native',
                'source_epoch': body['session_id'], 'board_id': body['expected_board_id'],
                'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
    digest = hashlib.sha256(journal.canonical(identity).encode()).hexdigest()
    return {**identity, 'descriptor_clock_id': str(int(digest[:16], 16) or 1),
            'descriptor_to_dac_ticks': '0', 'loopback_calibrated': False,
            'physical_mapping_id': None, 'hardware_common_time_qualified': False}


def install(core, context):
    from . import t510_science_control as journal
    c = core.ctrl
    c.write(journal.SOURCE + 16, int(c.read(journal.SOURCE + 16)) | 16)
    journal.write64(c, journal.SOURCE + 40, 0)
    journal.write64(c, journal.SOURCE + 48, int(context['descriptor_clock_id']))
    c.write(journal.SOURCE + 56, 0)  # Exact coordinate identity, not cable uncertainty.
    actual = journal.source_command(core, 16)
    if (actual['source_epoch'] != context['source_epoch']
            or actual['time_mapping_id'] != context['descriptor_clock_id']
            or actual['source_to_adc_ticks'] != '0' or not actual['status'] & 32):
        raise RuntimeError('DAC-native scheduling coordinate acknowledgement differs')


def configuration(core, path):
    from . import t510_science_control as journal
    clock = system_clock()
    before = time.time_ns()
    mono_before = time.monotonic_ns()
    source, anchor = journal.source_clock_snapshot(core)
    mono_after = time.monotonic_ns()
    after = time.time_ns()
    source['clock_snapshot'] = {**clock, 'schema': 't510.source-clock-snapshot.v1',
        'source_epoch': source['source_epoch'], 'raw_sample0': source['raw_sample0'],
        'before_unix_ns': str(before), 'after_unix_ns': str(after),
        'monotonic_elapsed_ns': str(mono_after-mono_before), 'counter_anchor': anchor,
        'wall_clock_continuous': abs((after-before)-(mono_after-mono_before)) <= 1_000_000}
    context = journal.load(path).get('source_clock')
    if (context and context['source_epoch'] == source['source_epoch']
            and context['descriptor_clock_id'] == source['time_mapping_id']):
        source['source_clock'] = context
    return source


def system_clock():
    """Read Linux NTP state and its error bound; modes=0 never adjusts time."""
    import ctypes
    class TimexPrefix(ctypes.Structure):
        _fields_ = [('modes',ctypes.c_uint),('offset',ctypes.c_long),('freq',ctypes.c_long),
                    ('maxerror',ctypes.c_long),('esterror',ctypes.c_long),('status',ctypes.c_int)]
    storage=ctypes.create_string_buffer(512)
    libc=ctypes.CDLL(None,use_errno=True)
    result=libc.adjtimex(ctypes.byref(storage))
    if result < 0:raise OSError(ctypes.get_errno(),'read Linux NTP clock state')
    value=TimexPrefix.from_buffer(storage)
    return {'synchronized':result==0 and not value.status&0x40,
            'uncertainty_ns':str(max(0,value.maxerror,value.esterror)*1000),
            'clock_state':result,'status_bits':value.status,'basis':'Linux_adjtimex_read_only'}
