"""Versioned single-bank RFDC tuning. Caller holds the fenced hardware lock."""
import hashlib
import json
import math
from pathlib import Path

CONTRACT_PATH = Path(__file__).resolve().parents[1] / 'config/contracts/rf-workpoints-v1.json'


def capability():
    data = CONTRACT_PATH.read_bytes()
    return {**json.loads(data), 'sha256': hashlib.sha256(data).hexdigest()}


def centers(mixers):
    result = {}
    for role, kind, sign in [('receiver', 'adc', -1), ('source', 'dac', 1)]:
        rows = [r for r in mixers.get('mixers', []) if r['kind'] == kind and abs(r['frequency_mhz']) > 1e-6]
        values = [sign * r['frequency_mhz'] * 1e6 for r in rows]
        valid = len(values) == 8 and all(math.isfinite(v) and v > 0 for v in values) and max(values) - min(values) < .001
        result[role] = {'center_hz': sum(values) / len(values) if valid else None, 'mixers': rows}
    return result


class Rejected(ValueError):
    """Precheck rejected before writing any mixer setting."""


def prepare(core, kind, body):
    from . import t510_independent_control as independent
    from . import t510_science_control as journal
    if kind not in ('receiver', 'source') or set(body) != {
        'expected_board_id', 'receiver_stream_accepting', 'sample_rate_hz', 'center_hz', 'expected_other_center_hz'
    }:
        raise Rejected('RF workpoint request fields')
    live = core.read_status()
    rate, center = body['sample_rate_hz'], body['center_hz']
    profile = next((p for p in capability()['profiles'] if p['sample_rate_hz'] == rate), None)
    if not profile or not isinstance(center, (int, float)) or not math.isfinite(center) or not profile['center_min_hz'] <= center <= profile['center_max_hz']:
        raise Rejected('RF center outside the declared sample-rate profile')
    if body['expected_board_id'] != live['board_id'] or live.get('science_sample_rate_msps') != rate // 1_000_000:
        raise Rejected('board identity or shared sample rate differs')
    sync = core.read_scheduled_sync_status() if hasattr(core, 'read_scheduled_sync_status') else {}
    if body['receiver_stream_accepting'] is not False or live.get('streaming') or live.get('armed') or sync.get('armed'):
        raise Rejected('stop and disarm receiver before RF tuning')
    queue = independent.status(core, kind)
    if queue['armed'] or queue['active'] or queue['staged'] or queue['publishing']:
        raise Rejected('selected converter model queue must be inactive and empty')
    source = journal.source_status(core)
    if kind == 'source' and source['flags'] & 1:
        raise Rejected('stop source before changing DAC center')
    mixers = core.read_rfdc_mixer_frequencies()
    before = centers(mixers)
    other = 'source' if kind == 'receiver' else 'receiver'
    expected = body['expected_other_center_hz']
    if not isinstance(expected, (int, float)) or not math.isfinite(expected) or before[other]['center_hz'] is None or abs(before[other]['center_hz'] - expected) > .001 or before[kind]['center_hz'] is None:
        raise Rejected('incomplete mixer readback or other converter center changed')
    bank = 'adc' if kind == 'receiver' else 'dac'
    tiles = getattr(core.rfdc, bank + '_tiles')
    blocks = []
    for row in before[kind]['mixers']:
        tile = tiles[row['tile']]
        blocks_in_tile = core._iter_rfdc_blocks(tile) if hasattr(core, '_iter_rfdc_blocks') else tile.blocks
        block = list(blocks_in_tile)[row['block']]
        settings = dict(block.MixerSettings)
        blocks.append((block, settings))
    return dict(kind=kind, bank=bank, before=before, other=other, source=source, live=live, blocks=blocks, center_hz=center)


def apply(core, plan):
    from . import t510_science_control as journal
    try:
        import xrfdc
    except ImportError:
        xrfdc = None
    # Tile mixer events are supported by the 4 GSPS ADC and touch only this
    # converter bank. Immediate events are rejected by that ADC's driver.
    # Do not pulse SYSREF, reset
    # tiles/NCOs, mute DACs, reload PL, or modify either executor queue.
    event = getattr(xrfdc, 'EVNT_SRC_TILE', 2)
    mixer_event = getattr(xrfdc, 'EVENT_MIXER', 1)
    frequency = plan['center_hz'] / 1e6 * (-1 if plan['bank'] == 'adc' else 1)
    for block, old in plan['blocks']:
        settings = {**old, 'Freq': frequency, 'EventSource': event}
        block.MixerSettings = settings
        block.UpdateEvent(mixer_event)
    after = centers(core.read_rfdc_mixer_frequencies())
    other = plan['other']
    if after[other] != plan['before'][other] or after[plan['kind']]['center_hz'] is None or abs(after[plan['kind']]['center_hz'] - plan['center_hz']) > .001:
        raise RuntimeError('RF mixer readback or untouched converter changed; reconcile original operation')
    source = journal.source_status(core)
    preserved = ('source_epoch', 'time_mapping_id', 'sky_time_mapping_id', 'baseband_frequency_hz', 'peak_adu', 'flags')
    if any(source[k] != plan['source'][k] for k in preserved):
        raise RuntimeError('independent source identity changed during RF tuning')
    live = core.read_status()
    if live.get('science_sample_rate_msps') != plan['live'].get('science_sample_rate_msps') or live.get('streaming'):
        raise RuntimeError('shared rate or stream state changed during RF tuning')
    for current, previous, key in [(source, plan['source'], 'raw_sample0'), (live, plan['live'], 'rfdc_sample_count')]:
        if key in previous and (key not in current or int(current[key]) < int(previous[key])):
            raise RuntimeError('data-time counter regressed during RF tuning')
    return dict(schema='t510.rf-workpoints.v1', applied=True, kind=plan['kind'], before=plan['before'], after=after,
                preserved_source={k: source[k] for k in preserved}, other_converter_unchanged=True,
                receiver_epoch_required=True, rf_phase_qualified=False)
