#!/usr/bin/env python3
"""Bounded Hub-owned startup diagnosis; never a scientific qualification.

Capture all selected ADC/DAC inputs before timing markers and tracking commit,
preserve the first F/X fault, and stop exactly once. Existing observations and
unknown writes are never resumed/retried. Requires current Hub capture selection.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import signal
import time
import uuid

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.t510_science_hardware_queue import HubClient, write


def configuration(cfg):
    value = copy.deepcopy(cfg['science_configuration'])
    value.update(mode='continuous', sample_rate_hz=320000000,
                 tone_hz=220000000, source_kind='tone', bandwidth_hz=0,
                 amplitude_percent=25, model_tag=str(time.time_ns()),
                 source_model_id=str(time.time_ns() + 1))
    value.setdefault('metadata', {}).update(
        wiring_id=cfg['wiring_id'], purpose='startup_diagnosis_not_qualification',
        signal_condition=cfg['signal_condition'])
    for antenna in value['array']['antennas']:
        antenna['enu_m'] = [0, 0, 0]
    value['instrument'] = [dict(delay_ns=0, phase_deg=0) for _ in range(8)]
    return value


def validate_capture(capture, channels):
    if capture['kind'] != 'tone' or capture['source']['marker_active']:
        raise RuntimeError('startup probe requires pure unmarked tone')
    if [row['adc'] for row in capture['channels']] != channels:
        raise RuntimeError('Hub did not capture the requested ADC inputs')
    for row in capture['channels']:
        if len(row['adc_iq']) != 4096 or len(row['dac_iq']) != 4096:
            raise RuntimeError('incomplete diagnostic capture')


def run(config, directory, channels):
    cfg = json.loads(config.read_text())
    directory.mkdir(parents=True, exist_ok=False)
    write(directory / 'request.json', dict(channels=channels, config=str(config),
        scientific_qualification=False, tracking_commit=False, marker=False))
    observation = None
    stop_attempted = False

    def event(value):
        value['utc_ns'] = str(time.time_ns())
        with (directory / 'events.jsonl').open('a') as output:
            output.write(json.dumps(value) + '\n')

    client = HubClient(cfg, event)

    def action(name, filename=None, **body):
        result = client.call(f'/api/v1/science/observations/{observation}/actions/{name}',
                             dict(operation_id=str(uuid.uuid4()), **body))
        write(directory / ((filename or name) + '.json'), result)
        print(name, result['state'], flush=True)
        return result

    try:
        collectors = client.call('/api/v1/collectors')['items']
        if next(row for row in collectors if row['id'] == cfg['collector_id']).get('claimed_by'):
            raise RuntimeError('collector is already claimed; do not take over')
        created = client.call('/api/v1/science/observations', dict(
            collector_id=cfg['collector_id'], agent_node_id=cfg['agent_node_id'],
            configuration=configuration(cfg)))
        observation = created['id']
        write(directory / 'observation.json', created)
        action('service_start')
        board=cfg['board_configurations']['320']
        if isinstance(board,str):
            board=json.loads((config.parent / board).read_text())
        if board.get('update_mode')!='clock_preserving' or board.get('receiver_stream_accepting') is not False:
            raise RuntimeError('probe requires explicit stopped clock-preserving configuration')
        action('configure', configuration=board)
        hw = action('read', 'before')['result']['hardware']
        if (hw['source']['core_version'] != '0x00010039' or
                hw['correction']['sample_rate_msps'] != 320 or
                any(row['delay_code'] or row['phase_code'] for row in hw['correction']['channels'])):
            raise RuntimeError('probe needs current core39, 320 MS/s and zero fixed correction')
        action('signal_condition')
        action('dynamic_source')
        action('tracking_load')
        action('prepare')
        start = action('start')['result']
        # The first FFT fault is evidence, not an excuse to clear counters.
        # No scientific recording is started; the capture must remain possible.
        captures = []
        for index in range(2):
            capture = action('timing_capture', f'capture-{index}', channels=channels)['result']
            validate_capture(capture, channels)
            captures.append(capture['capture_id'])
        read = action('read')['result']
        stop_attempted = True
        stopped = action('stop')
        if stopped['state'] != 'STOPPED' or stopped['result']['xengine']['state'] != 'idle':
            raise RuntimeError('stop/drain not confirmed')
        final = client.call(f'/api/v1/science/observations/{observation}')
        write(directory / 'final-observation.json', final)
        if final['state'] != 'STOPPED':
            raise RuntimeError('terminal STOPPED state changed after drain')
        result = dict(state='CAPTURED_AND_STOPPED', observation=observation,
                      scientific_qualification=False, captures=captures,
                      first_channelizer=start['board']['snapshot']['channelizer'],
                      final_channelizer=read['hardware']['source']['channelizer'],
                      correction_saturation=read['hardware']['correction']['saturation_by_adc'],
                      source_saturation=read['hardware']['source_identity']['saturation_counts'],
                      receiver={k: read['xengine'].get(k) for k in ('state', 'error', 'valid_data')})
        write(directory / 'result.json', result)
        return result
    except BaseException as exc:
        write(directory / 'error.json', dict(error=str(exc), observation=observation))
        if observation and not stop_attempted:
            stop_attempted = True
            try:
                action('stop')
            except BaseException as stop_error:
                write(directory / 'stop-error.json', dict(error=str(stop_error), retry_safe=False))
        raise
    finally:
        files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(directory.glob('*')) if p.is_file() and p.name != 'manifest.json'}
        write(directory / 'manifest.json', dict(files=files, scientific_qualification=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--directory', required=True, type=Path)
    parser.add_argument('--channels', type=int, nargs='+', default=list(range(8)))
    args = parser.parse_args()
    if not args.channels or len(set(args.channels)) != len(args.channels) or any(n not in range(8) for n in args.channels):
        parser.error('channels must be distinct ADC indices 0..7')
    def interrupted(signum, frame):
        raise KeyboardInterrupt(f'interrupted by signal {signum}; preserve evidence')
    signal.signal(signal.SIGTERM, interrupted)
    print(json.dumps(run(args.config.resolve(), args.directory.resolve(), args.channels)))
