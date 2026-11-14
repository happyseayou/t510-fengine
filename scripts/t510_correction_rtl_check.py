#!/usr/bin/env python3
"""Correction, protocol, control and simplified-PFB RTL regression queue.

Only invokes HDL simulation tools; never invokes Vivado synthesis/build commands.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BENCHES = ['tb_fengine_correction', 'tb_fengine_rotate_vectors',
           'tb_fengine_correction_registers', 'tb_spec_udp_cmac512', 'tb_time_udp_cmac512',
           'tb_feng_ctrl_axi', 'tb_axi4_to_axil_bridge', 'tb_pfb_channelizer',
           'tb_t510_fengine_top_smoke', 'tb_fengine_correction_startup',
           'tb_science_aa_dsp','tb_science_aa_exact','tb_science_rate_selector',
           'tb_axis_sideband_async_fifo_banked','tb_axis_spec_descriptor_fifo',
                'tb_cmac_reset_tree','tb_coarse_metadata_pipeline','tb_axis_correction_descriptor_fifo','tb_receive_domain_crossing']


def run(vivado, output, selected=None):
    output.mkdir(parents=True, exist_ok=False)
    result_path = output/'results.json'
    state = dict(status='RUNNING', phase='prepare', pid=os.getpid(), results={},
                 started_unix_s=time.time(), benches=selected or BENCHES)
    def save(**fields):
        state.update(fields, updated_unix_s=time.time())
        temporary=output/'queue-state.tmp'
        temporary.write_text(json.dumps(state,indent=2)+'\n')
        temporary.replace(output/'queue-state.json')
    source_files=[*sorted((ROOT/'rtl').glob('*.*')), *sorted((ROOT/'sim').glob('*.*')),
                  Path(__file__).resolve()]
    fingerprint={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in source_files if p.is_file()}
    (output/'sources.json').write_text(json.dumps(fingerprint,indent=2)+'\n')
    save()
    from scripts.t510_science_gate import aa_vectors
    aa_vectors(output)
    env = os.environ.copy()
    env['LD_LIBRARY_PATH'] = ':'.join(str(vivado/p) for p in ('lib/lnx64.o/SuSE', 'lib/lnx64.o'))
    env['LOCPATH'] = str(output)
    if not (output/'en_US.UTF-8').exists():
        subprocess.run(['localedef', '-i', 'en_US', '-f', 'UTF-8', str(output/'en_US.UTF-8')], check=True)
    def execute(name, args):
        save(phase=name)
        for relative,digest in fingerprint.items():
            if hashlib.sha256((ROOT/relative).read_bytes()).hexdigest()!=digest:
                save(status='FAIL',error='source changed after submission: '+relative)
                raise RuntimeError(state['error'])
        log_path = output/(name+'.log')
        with log_path.open('w') as log:
            p = subprocess.run([str(vivado/'bin'/args[0]), *args[1:]], cwd=output, env=env,
                               stdout=log, stderr=subprocess.STDOUT)
        text = log_path.read_text()
        if p.returncode or any(s in text for s in ('ERROR:', 'CHECK FAILED', 'Fatal:')):
            save(status='FAIL', error=name+': see '+log_path.name)
            raise RuntimeError(name+': '+text[-5000:])
        return text
    files = [str(p) for p in sorted((ROOT/'rtl').glob('*.sv'))]
    benches = ['tb_fengine_correction', *[b for b in BENCHES if b not in
               ('tb_fengine_correction', 'tb_fengine_rotate_vectors',
                'tb_fengine_correction_registers', 'tb_fengine_correction_startup')]]
    execute('compile', ['xvlog', '--sv', '-i', str(ROOT/'sim'), '-d', 'T510_SIM_FFT_MODEL',
                       *files, str(vivado/'data/verilog/src/glbl.v'),
                       *[str(ROOT/'sim'/(b+'.sv')) for b in benches]])
    results = {}
    for bench in selected or BENCHES:
        execute(bench+'-elaborate', ['xelab', 'work.'+bench, 'work.glbl', '-s', bench,
                                   '-O0', '-mt', 'off', '--timescale', '1ns/1ps', '-L', 'xpm', '-L', 'unisims_ver'])
        text = execute(bench+'-simulate', ['xsim', bench, '-runall'])
        if 'PASS' not in text:
            save(status='FAIL', error=bench+' did not reach PASS')
            raise RuntimeError(bench+' did not reach PASS')
        results[bench] = 'PASS'
        save(results=results)
        print(bench+' PASS', flush=True)
        if bench == 'tb_pfb_channelizer':
            text = execute('pfb-live-correction', ['xsim', bench, '-runall', '-testplusarg', 'GAIN_CASE=1', '-testplusarg', 'CORRECTION_CASE=1'])
            if 'PASS' not in text:
                save(status='FAIL', error='PFB correction metadata test did not pass')
                raise RuntimeError(state['error'])
            results['pfb-live-correction'] = 'PASS'
            save(results=results)
            print('pfb-live-correction PASS', flush=True)
    result_path.write_text(json.dumps(results, indent=2)+'\n')
    save(status='PASS', phase='complete', finished_unix_s=time.time())

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vivado', type=Path, default=Path('/run/media/astrolab/data/xilinx-ep/Vivado/2022.2'))
    p.add_argument('--output', type=Path, default=ROOT/'build/correction-rtl')
    p.add_argument('--bench', action='append', choices=BENCHES,
                   help='select unit benches; omit to submit the complete queue')
    a = p.parse_args()
    run(a.vivado.resolve(), a.output.resolve(), a.bench)
