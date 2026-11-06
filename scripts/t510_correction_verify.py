#!/usr/bin/env python3
"""Complete fail-stop single-board 320/160 MS/s fixed-correction tone campaign.

Requires current receiver, qualified current hardware, DAC0->ADC0/DAC1->ADC1,
and a PASS digital RTL results.json. --plan is read-only and needs no hardware.
"""
from __future__ import annotations
import argparse
import copy
import csv
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from python.t510_correction import theoretical_phase
from scripts.t510_correction_real_ip_check import PROOF_CHECKS

ERROR_COUNTERS = ('parse_errors', 'ring_drops', 'worker_ring_drops', 'kernel_drops',
                  'app_drops', 'seq_gaps', 'frame_gaps', 'sample0_gaps',
                  'spec_seq_gaps', 'spec_frame_gaps')


def circular(value):
    return (value + 180) % 360 - 180


def bucket_limits(sample0, step):
    """Bounds of a 100 ms bucket on the observed FFT sample-time grid."""
    phase = sample0 % step
    start = (sample0 // 32_000_000) * 32_000_000
    end = start + 32_000_000 - 1
    return start + (phase-start) % step, end - (end-phase) % step


def steps(rate):
    sample_ns = 1000 / rate
    return [('phase_plus90', 0, 90), ('phase_minus90', 0, -90),
            ('delay_plus_sample', sample_ns, 0), ('delay_minus_sample', -sample_ns, 0),
            ('delay_plus1ns', 1, 0), ('zero', 0, 0)]


def summarize(rows):
    if not rows or any(r['n_valid'] <= 0 for r in rows):
        raise ValueError('missing valid samples')
    n = sum(r['n_valid'] for r in rows)
    re = sum(r['cross_re'] * r['n_valid'] for r in rows) / n
    im = sum(r['cross_im'] * r['n_valid'] for r in rows) / n
    pa = sum(r['power_reference'] * r['n_valid'] for r in rows) / n
    pb = sum(r['power_target'] * r['n_valid'] for r in rows) / n
    if min(pa, pb, math.hypot(re, im)) <= 0:
        raise ValueError('zero signal power/coherence')
    phase = math.degrees(math.atan2(im, re))
    return dict(n_valid=n, phase_deg=phase, power_reference=pa, power_target=pb,
                coherence_amplitude=math.hypot(re, im) / math.sqrt(pa * pb),
                snr_db=min(r['snr_db'] if r['snr_db'] is not None else -math.inf for r in rows),
                phase_span_deg=max(abs(circular(r['phase_deg'] - phase)) for r in rows),
                power_span_db=max(10 * math.log10(max(r[k] for r in rows) / min(r[k] for r in rows))
                                  for k in ('power_reference', 'power_target')),
                gaps=sum(r['gaps'] for r in rows), n_invalid=sum(r['n_invalid'] for r in rows))


def assess(actual, baseline, predicted):
    measured = circular(actual['phase_deg'] - baseline['phase_deg'])
    error = circular(measured - predicted)
    powers = {k: 10 * math.log10(actual[k] / baseline[k]) for k in ('power_reference', 'power_target')}
    reasons = []
    if actual['snr_db'] < 30: reasons.append('SNR_BELOW_30_DB')
    if abs(error) > 1: reasons.append('PHASE_ERROR_OVER_1_DEG')
    if max(abs(v) for v in powers.values()) > 0.2 or actual['power_span_db'] > 0.2:
        reasons.append('POWER_CHANGE_OVER_0_2_DB')
    if actual['phase_span_deg'] > 1: reasons.append('PHASE_NOT_STABLE')
    if actual['gaps'] or actual['n_invalid']: reasons.append('INVALID_OR_GAP_IN_STABLE_WINDOW')
    return dict(theory_deg=predicted, measured_delta_deg=measured, phase_error_deg=error,
                power_change_db=powers, errors=reasons, status='FAIL' if reasons else 'PASS')


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')
    temporary.replace(path)


class Campaign:
    def __init__(self, args):
        self.args = args
        self.output = args.output.resolve()
        self.sequence = 0
        self.hardware_owned = False
        self.state = dict(format='T510_CORRECTION_ACCEPTANCE_V1', status='RUNNING',
                          pid=os.getpid(), rates=[320,160], automatic_continuation_armed=True,
                          completed=[], results=[], references={'onboard_tcxo':'pending', 'external_10mhz':'pending'})

    def http(self, base, method, path, body=None):
        req = urllib.request.Request(base.rstrip('/') + path,
            data=None if body is None else json.dumps(body).encode(), method=method,
            headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=190) as response:
                raw = json.load(response)
        except urllib.error.HTTPError as error:
            payload = error.read().decode('utf-8',errors='replace')
            with (self.output/'api.jsonl').open('a') as f:
                f.write(json.dumps(dict(unix_ns=time.time_ns(),method=method,path=path,request=body,
                                       http_status=error.code,response_body=payload))+'\n')
            raise RuntimeError(f'{method} {path}: HTTP {error.code}: {payload}') from error
        value = raw.get('result', raw)
        with (self.output/'api.jsonl').open('a') as f:
            f.write(json.dumps(dict(unix_ns=time.time_ns(), method=method, path=path, request=body, response=raw))+'\n')
        return value

    def board(self, method, path, body=None):
        return self.http(self.args.agent_url, method, '/api/v2/'+path, body)

    def rx(self, method, path, body=None):
        return self.http(self.args.receiver_url, method, path, body)

    def checkpoint(self, phase):
        self.state.update(phase=phase, updated_unix_ns=time.time_ns())
        save(self.output/'queue-state.json', self.state)
        print(phase, flush=True)

    def hardware(self):
        # The same same-origin proxy is used by the manual panel.
        value = self.rx('GET', '/api/correction')
        if not value.get('valid') or value['state'] == 'FAULT':
            raise RuntimeError('hardware correction is not verified')
        return value

    def apply(self, delay, phase, zero_all=False):
        before = self.hardware()
        channels = [dict(adc=adc, delay_ns=delay if adc == 1 else 0,
                         phase_deg=phase if adc == 1 else 0) for adc in range(8)] if zero_all else [dict(adc=1, delay_ns=delay, phase_deg=phase)]
        result = self.rx('POST', '/api/correction', dict(expected_board_id=self.args.board_id,
            expected_correction_id=before['correction_id'], model_tag=str(int(before['correction_id'])+1), channels=channels))
        identifier = result['correction_id']
        deadline = time.monotonic()+30
        while True:
            actual = self.hardware()
            if actual['correction_id'] != identifier: raise RuntimeError('external client changed correction identity')
            if actual['output_applied']: return actual
            if time.monotonic() > deadline: raise TimeoutError('FFT output correction ACK timed out')
            time.sleep(0.1)

    def collect(self, hardware):
        rows = []
        grid_phase = None
        deadline = time.monotonic()+15
        while len(rows) < 20:
            data = self.rx('GET', f'/api/correction/data?since_seq={self.sequence}')
            if data['log_errors']: raise RuntimeError('receiver experiment journal lost records')
            for row in data['rows']:
                self.sequence = max(self.sequence, row['sequence'])
                if row['correction_id'] != hardware['correction_id']: continue
                # Reset model 0 deliberately transmits CRC 0. The calculated
                # unity-table CRC in identity is not the active packet CRC.
                if (row['model_tag'] != hardware['model_tag'] or
                    row['configuration_crc32'] != hardware['configuration_crc32'] or
                    row['board_id'] != hardware['board_id'] or
                    row['effective_sample0'] != hardware['effective_sample0'] or
                    row['sample_rate_hz'] != hardware['sample_rate_msps']*1_000_000):
                    raise RuntimeError('packet correction provenance mismatch')
                if (row['reference'],row['target'],row['bin']) != (0,1,self.bin_index):
                    raise RuntimeError('receiver monitor selection changed')
                # Use 20 complete 100 ms buckets. A first partial model bucket is
                # retained in raw records but explicitly excluded from steady state.
                first, last = int(row['sample0_start']), int(row['sample0_end'])
                step = 8192 if row['sample_rate_hz'] == 160_000_000 else 4096
                bucket = first // 32_000_000
                phase = first % step
                if grid_phase is not None and phase != grid_phase:
                    raise RuntimeError('sample0 frame grid changed within model')
                grid_phase = phase
                expected_first, expected_last = bucket_limits(first,step)
                if first != expected_first or last != expected_last: continue
                if row['n_valid']+row['n_invalid'] != (expected_last-expected_first)//step+1:
                    raise RuntimeError('missing samples inside monitor bucket')
                if rows and first//32_000_000 != int(rows[-1]['sample0_start'])//32_000_000+1:
                    raise RuntimeError('missing 100 ms bucket')
                rows.append(row)
                if len(rows) == 20: break
            if time.monotonic() > deadline: raise TimeoutError('did not receive two complete data seconds of new model')
            time.sleep(0.1)
        if self.hardware()['correction_id'] != hardware['correction_id']:
            raise RuntimeError('external client changed correction during measurement')
        return rows

    def transport(self):
        stats = self.rx('GET','/api/state')['stats']
        missing = [k for k in ERROR_COUNTERS if k not in stats]
        if missing: raise RuntimeError(f'receiver is missing required transport counters: {missing}')
        return {k:int(stats[k]) for k in ERROR_COUNTERS}

    def run_rate(self, rate, template):
        self.checkpoint(f'{rate}_configure')
        self.hardware_owned = True
        self.board('POST', 'stop')
        body = copy.deepcopy(template)
        body.update(board_id=self.args.board_id, clock_reference='onboard_tcxo')
        # The standard qualification has already established this live clock.
        # Reload the current PL without interrupting the RFDC clock tree.
        body.update(update_mode='clock_preserving',receiver_stream_accepting=False)
        body['profile'] = dict(sample_rate_msps=rate, mode='spec_only', center_mhz=200.0)
        for endpoint in body['endpoints']: endpoint['enabled'] = endpoint['stream'].upper() == 'SPEC'
        self.board('POST', 'configure', body)
        self.board('POST', 'gain', dict(expected_board_id=self.args.board_id, receiver_stream_accepting=False,
            channels=[dict(adc=i,time_gain=1,spec_gain=1,dsa_db=0) for i in range(8)]))
        self.board('PUT', 'dac', dict(expected_board_id=self.args.board_id,center_mhz=200,
            channels=[dict(channel=i, enabled=i<2, rf_frequency_mhz=220, amplitude_percent=25 if i<2 else 0, phase_deg=0) for i in range(8)]))
        status = self.board('GET', 'status')
        if status['core_version'] != '0x00010038': raise RuntimeError('wrong current core')
        actual = self.hardware()
        if actual['sample_rate_msps'] != rate or any(r['delay_code'] or r['phase_code'] for r in actual['channels']):
            raise RuntimeError('CONFIGURE did not reset correction to unity')
        dac = status['dac']
        if dac['enable_mask'] != 3: raise RuntimeError('expected only DAC0 and DAC1 enabled')
        frequencies = [x['rf_frequency_mhz']*1e6 for x in dac['channels'][:2]]
        center = status['profile']['center_mhz']*1e6
        if abs(frequencies[0]-frequencies[1]) > 0.01: raise RuntimeError('DAC frequencies differ')
        fbb = frequencies[0]-center
        bin_index = round(fbb / (rate*1e6) * 4096) % 4096
        self.bin_index = bin_index
        if abs((bin_index if bin_index<2048 else bin_index-4096)*rate*1e6/4096-fbb) > 1:
            raise RuntimeError('actual tone is not on selected FFT bin')
        self.rx('POST', '/api/config', dict(sample_rate_msps=rate,output_mode='spec_only',center_mhz=center/1e6))
        self.rx('POST', '/api/correction/monitor',dict(reference=0,target=1,bins=[bin_index],enabled=True))
        self.sequence = 0
        self.board('POST', 'start',dict(expected_board_id=self.args.board_id))
        # Model 0 has no commit transaction. Its initial effective sample time
        # is published by the first valid FFT output after START, so the
        # stopped readback above is not the identity of the running stream.
        actual = self.hardware()
        self.checkpoint(f'{rate}_baseline')
        transport0 = self.transport()
        baseline_rows = self.collect(actual)
        baseline = summarize(baseline_rows)
        if baseline['snr_db']<30 or baseline['phase_span_deg']>1 or baseline['power_span_db']>0.2 or baseline['gaps'] or baseline['n_invalid']:
            raise RuntimeError('TEST_CONDITIONS_NOT_MET: zero-correction baseline is unstable or SNR <30 dB')
        if self.transport() != transport0:
            raise RuntimeError('TEST_CONDITIONS_NOT_MET: transport loss during baseline')
        initial_clips = self.hardware()['saturation_by_adc']
        if any(initial_clips):
            raise RuntimeError('TEST_CONDITIONS_NOT_MET: rotation saturation is nonzero')
        save(self.output/f'{rate}_baseline.json',dict(hardware=actual,rows=baseline_rows,
            measurement=baseline,transport=transport0,saturation_by_adc=initial_clips))
        for repetition in range(1,4):
            for name, delay, phase in steps(rate):
                self.checkpoint(f'{rate}_repeat{repetition}_{name}')
                actual = self.apply(delay,phase,zero_all=name=='zero')
                rows = self.collect(actual)
                measured = summarize(rows)
                a,b = actual['channels'][0],actual['channels'][1]
                theory = theoretical_phase(b['delay_ns']-a['delay_ns'],b['phase_deg']-a['phase_deg'],fbb)
                result = dict(rate_msps=rate,repetition=repetition,operation=name,hardware=actual,
                    actual_baseband_hz=fbb,baseline=baseline,measurement=measured,rows=rows,**assess(measured,baseline,theory))
                transport1 = self.transport()
                if any(transport1[k] != transport0[k] for k in ERROR_COUNTERS):result['errors'].append('TRANSPORT_GAP_OR_DROP')
                clips = self.hardware()['saturation_by_adc']
                if any(clips):result['errors'].append('ROTATION_SATURATION')
                result.update(transport_before=transport0,transport_after=transport1,saturation_by_adc=clips)
                current = self.board('GET','status')
                if current['dac']['dac_phase_epoch'] != dac['dac_phase_epoch']:result['errors'].append('DAC_PHASE_EPOCH_CHANGED')
                if current['profile'] != status['profile']:result['errors'].append('PROFILE_CHANGED')
                result['status'] = 'FAIL' if result['errors'] else 'PASS'
                self.state['results'].append(result)
                self.checkpoint(f'{rate}_repeat{repetition}_{name}_{result["status"]}')
                if result['errors']:raise RuntimeError(','.join(result['errors']))
        export = self.rx('GET','/api/correction/export.json')
        if export.get('log_errors',0):raise RuntimeError('receiver experiment journal reported errors')
        save(self.output/f'{rate}_receiver-experiment.json',export)
        self.board('POST','stop')
        self.state['completed'].append(rate)

    def run(self):
        self.output.mkdir(parents=True,exist_ok=False)
        self.checkpoint('digital_proof')
        try:
            proof=json.loads(self.args.digital_results.read_text())
            if any(proof.get(k) != 'PASS' for k in PROOF_CHECKS):raise RuntimeError('digital sample/protocol gates have not all passed')
            save(self.output/'digital-results.json',proof)
            template=json.loads(self.args.configure.read_text())
            for rate in (320,160):self.run_rate(rate,template)
            self.state.update(status='PASS',automatic_continuation_armed=False,
                              references={'onboard_tcxo':'PASS','external_10mhz':'pending'})
            self.checkpoint('complete')
        except Exception as error:
            self.state.update(status='FAIL',automatic_continuation_armed=False,
                              error=str(error),traceback=traceback.format_exc())
            if self.hardware_owned:
                try:self.board('POST','stop')
                except Exception as stop_error:self.state['stop_error']=str(stop_error)
                try:
                    self.board('PUT','dac',dict(expected_board_id=self.args.board_id,center_mhz=200,
                        channels=[dict(channel=i,enabled=False,rf_frequency_mhz=220,
                                       amplitude_percent=0,phase_deg=0) for i in range(8)]))
                except Exception as mute_error:self.state['mute_error']=str(mute_error)
            self.checkpoint('failed_preserved')
            raise
        finally:
            with (self.output/'results.csv').open('w',newline='') as f:
                columns=['rate_msps','repetition','operation','status','theory_deg','measured_delta_deg','phase_error_deg',
                         'hardware','baseline','measurement','transport_before','transport_after','saturation_by_adc','errors']
                writer=csv.DictWriter(f,fieldnames=columns)
                writer.writeheader()
                writer.writerows({k:json.dumps(r[k],allow_nan=False) if isinstance(r[k],(dict,list)) else r[k]
                                  for k in columns} for r in self.state['results'])


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--agent-url',default='http://192.168.100.117:8010')
    p.add_argument('--receiver-url',default='http://192.168.100.162:8089')
    p.add_argument('--board-id',type=int,default=1)
    p.add_argument('--configure',type=Path,default=ROOT/'config/t510/configure_320_time_only.example.json')
    p.add_argument('--digital-results',type=Path,default=ROOT/'build/correction-rtl/results.json')
    p.add_argument('--output',type=Path,default=ROOT/'build/correction-acceptance')
    p.add_argument('--plan',action='store_true')
    a=p.parse_args()
    if a.plan:
        print(json.dumps(dict(rates=[dict(rate_msps=r,baseline_seconds=2,repetitions=3,steps=steps(r)) for r in (320,160)],
                             thresholds=dict(snr_db=30,phase_error_deg=1,power_change_db=0.2,gaps=0,drops=0,saturation=0)),indent=2))
    else:Campaign(a).run()
