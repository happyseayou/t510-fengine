#!/usr/bin/env python3
"""Complete offline science gate, fail-stop with immutable evidence.

No board access, service operation or Vivado synthesis. The attached GUI build
queue invokes this before its production XFFT/official-model/build chain.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
HUB=ROOT.parent/'Center-HUB'
XENGINE=ROOT.parent/'X-engine'
sys.path.insert(0,str(ROOT))


def fingerprint(rtl_only=False):
    result={}
    selections=[(ROOT,('rtl','sim','python','tests','scripts','config/t510','rust/t510_board_agent/src','rust/t510_board_agent/assets','rust/t510_board_agent/Cargo.toml','rust/t510_board_agent/Cargo.lock','rust/t510_time_rx/src','rust/t510_time_rx/cuda','rust/t510_time_rx/Cargo.toml','rust/t510_time_rx/Cargo.lock')),
                (HUB,('science','crates','web/src','scripts','deploy','compose.yaml','.dockerignore','web/Dockerfile','docs/science-wire-contract-v1.json','Cargo.toml','Cargo.lock','web/package.json','web/package-lock.json')),
                (XENGINE,('apps','crates','src','scripts','tests','configs','Cargo.lock','Cargo.toml','proto'))]
    for root,folders in selections:
        if rtl_only and root != ROOT:
            continue
        for relative in folders:
            path=root/relative
            for item in ([path] if path.is_file() else path.rglob('*') if path.exists() else []):
                if item.is_file() and '__pycache__' not in item.parts and item.suffix not in ('.pyc','.vvp'):
                    result[str(item)]=hashlib.sha256(item.read_bytes()).hexdigest()
    return result


def coefficient_vectors(output):
    from python.t510_tracking import cordic
    rng=random.Random(39);stimuli=[];expected=[]
    for row in range(128):
        k=(0,256,2047,2048,3840,4095)[row%6];signed=k if k<2048 else k-4096
        side=row|(1<<1344);re=im=0
        for channel in range(8):
            phase=0 if row==0 else rng.getrandbits(64)
            fine=0 if row==0 else rng.randint(-32768,32768)
            side|=(fine&0xffffffff)<<(64+512+channel*32)
            side|=phase<<(64+768+channel*64)
            x,y=cordic((phase-(fine*signed<<36))&((1<<64)-1))
            re|=(x&0x3ffff)<<(18*channel);im|=(y&0x3ffff)<<(18*channel)
        data=rng.getrandbits(256)
        stimuli.append(f'{(side<<272)|(data<<16)|k:0420x}')
        expected.append(f'{(im<<144)|re:072x}')
    (output/'science_coeff_stimulus.mem').write_text('\n'.join(stimuli)+'\n')
    (output/'science_coeff_expected.mem').write_text('\n'.join(expected)+'\n')


def cordic_vectors(output):
    """Independent scalar oracle, including quantized quadrant boundaries."""
    from python.t510_tracking import cordic
    rng=random.Random(0xC039)
    phases=[]
    for quadrant in range(4):
        for offset in (-2**32-1,-2**32,-1,0,1,2**32-1,2**32,2**32+1):
            phases.append(((quadrant<<62)+offset)&((1<<64)-1))
    phases += [rng.getrandbits(64) for _ in range(16384-len(phases))]
    rows=[]
    for phase in phases:
        x,y=cordic(phase)
        rows.append(f'{(phase<<36)|((y&0x3ffff)<<18)|(x&0x3ffff):025x}')
    (output/'science_cordic_vectors.mem').write_text('\n'.join(rows)+'\n')


def aa_vectors(output):
    """Independent causal 55-tap oracle; no RTL helper or symmetric tree."""
    h=[-8,0,27,0,-67,0,144,0,-277,0,490,0,-817,0,1301,0,-2006,0,3043,0,-4631,0,
       7343,0,-13284,0,41510,65536,41510,0,-13284,0,7343,0,-4631,0,3043,0,-2006,0,
       1301,0,-817,0,490,0,-277,0,144,0,-67,0,27,0,-8]
    assert len(h)==55 and h==h[::-1]
    bound=32768*sum(abs(c) for c in h)
    assert bound==7059275776 and bound<(1<<33)
    rng=random.Random(0xAA160055)
    samples=[]
    for n in range(2048):
        row=[]
        for comp in range(16):
            if n<64: value=(-32768,32767,0,-1)[(n+comp)%4]
            elif n<256: value=-32768 if rng.randrange(2) else 32767
            else: value=rng.randint(-32768,32767)
            row.append(value)
        samples.append(row)
    # Force near-bound positive/negative accumulators independently on every
    # component; these detect any premature 32/33-bit partial-sum truncation.
    for comp in range(16):
        target=1024+comp*64
        for tap,c in enumerate(h):
            if c: samples[target-tap][comp]=32767 if (c>0)==(comp%2==0) else -32768
    def pack(rows):
        return f'{sum((v&0xffff)<<(16*(r*16+c)) for r,row in enumerate(rows) for c,v in enumerate(row)):0256x}'
    inputs=[pack(samples[n:n+4]) for n in range(0,len(samples),4)]
    result=[];clipped=0;peak=0
    for n in range(60,60+248*8,8):
        rows=[]
        for offset in range(0,8,2):
            row=[]
            for comp in range(16):
                acc=sum(c*samples[n+offset-tap][comp] for tap,c in enumerate(h))
                assert abs(acc)<=bound
                peak=max(peak,abs(acc))
                rounded=(abs(acc)+65536)//131072
                if acc<0:rounded=-rounded
                clipped+=int(rounded<-32768 or rounded>32767)
                row.append(min(32767,max(-32768,rounded)))
            rows.append(row)
        result.append(pack(rows))
    assert clipped>0
    (output/'aa_input.mem').write_text('\n'.join(inputs)+'\n')
    (output/'aa_expected.mem').write_text('\n'.join(result)+'\n')
    (output/'aa_oracle.json').write_text(json.dumps(dict(taps=h,absolute_accumulator_bound=bound,
        minimum_signed_bits=34,input_beats=len(inputs),output_beats=len(result),
        clipped_components=clipped,peak_accumulator=peak,
        sha256={name:hashlib.sha256((output/name).read_bytes()).hexdigest() for name in ('aa_input.mem','aa_expected.mem')}),indent=2)+'\n')


def run(output,rtl_only=False):
    output.mkdir(parents=True,exist_ok=False)
    frozen=fingerprint(rtl_only)
    (output/'sources.json').write_text(json.dumps(frozen,indent=2)+'\n')
    state=dict(status='RUNNING',phase='preflight',pid=os.getpid(),steps=[],started_unix_s=time.time())
    def save():
        temp=output/'queue-state.tmp';temp.write_text(json.dumps(state,indent=2)+'\n');temp.replace(output/'queue-state.json')
    def execute(name,cmd,cwd=ROOT,requires_pass=False,extra_env=None):
        if fingerprint(rtl_only)!=frozen: raise RuntimeError('source changed during complete science gate')
        state['phase']=name;step=dict(name=name,state='RUNNING',command=[str(v) for v in cmd]);state['steps'].append(step);save()
        env=os.environ.copy();env['CARGO_BUILD_JOBS']='4';env.update(extra_env or {})
        with (output/(name+'.log')).open('w') as log:
            done=subprocess.run(step['command'],cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT)
        text=(output/(name+'.log')).read_text()
        failed=done.returncode!=0 or (requires_pass and ('PASS' not in text or 'FATAL' in text or 'CHECK FAILED' in text))
        step.update(state='FAIL' if failed else 'PASS',returncode=done.returncode);save()
        if failed: raise RuntimeError(name+' failed; see '+str(output/(name+'.log')))
        print(name+' PASS',flush=True)
    save()
    try:
        python=ROOT/'build/test-venv/bin/python';hub_python=HUB/'.venv-science/bin/python'
        tool=ROOT/'build/science-source-tools/iverilog/usr'
        compiler=tool/'bin/iverilog';vvp=tool/'bin/vvp';base=tool/'lib/x86_64-linux-gnu/ivl'
        for path in ((compiler,vvp) if rtl_only else (python,hub_python,compiler,vvp)):
            if not path.is_file(): raise RuntimeError('required local offline tool absent: '+str(path))
        if not rtl_only:
            execute('f-python',[python,'-m','unittest',
                'tests.test_t510_science_bridge','tests.test_t510_correction','tests.test_t510_correction_hardware',
                'tests.test_t510_correction_packets','tests.test_t510_gain','tests.test_t510_scaling',
                'tests.test_t510_control','tests.test_t510_release_qualification','tests.test_t510_correction_build_queue',
                'tests.test_t510_timing_gate','tests.test_t510_artifacts','tests.test_t510_correction_memory','tests.test_t510_cascade','tests.test_t510_time_mapping_axis','tests.test_t510_science_journal','tests.test_t510_integrity','-v'])
            execute('hub-python',[hub_python,'-m','unittest','discover','-s','science/tests','-v'],HUB)
            execute('hub-rust',['cargo','test','-p','center-hub','-p','center-hub-protocol','-p','processor-agent'],HUB)
            execute('hub-web-tests',['npm','test'],HUB/'web')
            execute('hub-web-build',['npm','run','build'],HUB/'web')
            execute('x-rust',['cargo','test','-p','xengine-live','-p','xengine-protocol','-p','xengine-xdp',
                '-p','xengine-core','-p','xengine-control','-p','xengine-monitor','--no-default-features'],XENGINE)
            execute('x-browser',['node','tests/panel_browser.cjs'],XENGINE,
                extra_env={'XENGINE_TEST_OUTPUT':str(output/'x-browser')})
            execute('f-agent',['cargo','test','--manifest-path','rust/t510_board_agent/Cargo.toml','--lib'])
            execute('f-receiver',['cargo','test','--manifest-path','rust/t510_time_rx/Cargo.toml','--lib','--bin','t510_time_rx'])
        coefficient_vectors(output)
        cordic_vectors(output)
        aa_vectors(output)
        benches={
            'tb_science_aa_dsp':['science_decim2_halfband_aa.sv'],
            'tb_science_aa_exact':['science_decim2_halfband_aa.sv'],
            'tb_science_ingress':['fengine_correction.sv'],
            'tb_science_calibration_validity':['fengine_correction.sv'],
            'tb_science_arithmetic':['science_model_reader.sv'],
            'tb_science_f_model_numeric':['science_model_reader.sv'],
            'tb_science_coefficients':['science_cordic.sv','science_spectral_coefficients.sv'],
            'tb_science_cordic_vectors':['science_cordic.sv'],
            'tb_science_timing_capture':['science_timing_capture.sv'],
            'tb_science_model_contract':['science_model_reader.sv'],
            'tb_science_model_reader_copy':['science_model_reader.sv'],
            'tb_xfft_local_reset':['pfb_channelizer.sv'],
            'tb_pfb_fill_payload':['pfb_channelizer.sv'],
            'tb_pfb_ingress_control':['pfb_channelizer.sv'],
            'tb_frame_metadata_store':['pfb_channelizer.sv'],
            'tb_science_effective':['fengine_correction.sv'],
            'tb_science_pfb_metadata':['pfb_channelizer.sv'],
            'tb_pfb_ring_window':['pfb_channelizer.sv'],
            'tb_pfb_credit_queue':['pfb_channelizer.sv'],
        }
        for top,files in benches.items():
            if any(name in files for name in ('fengine_correction.sv','pfb_channelizer.sv')):
                files=['fengine_integrity.sv',*files]
            # AA primitive-free model is an additional arithmetic check. The
            # complete XSim digital gate also runs the actual DSP48E2 branch.
            execute(top+'-compile',[compiler,'-B',base,'-g2012','-DT510_SIM_AA_MODEL','-s',top,'-o',output/(top+'.vvp'),
                    *[ROOT/'rtl'/name for name in files],ROOT/'sim'/(top+'.sv')])
            execute(top,[vvp,output/(top+'.vvp')],output,requires_pass=True)
        execute('source-complete',[python,ROOT/'scripts/t510_science_source_check.py','--extended',
                '--output',output/'source','--iverilog',compiler,'--iverilog-base',base,'--vvp',vvp])
        if fingerprint(rtl_only)!=frozen: raise RuntimeError('source changed during science gate')
        state.update(status='PASS',phase='complete',finished_unix_s=time.time());save()
    except Exception as error:
        state.update(status='FAIL',error=str(error),finished_unix_s=time.time());save();raise
    finally:
        (output/'results.json').write_text(json.dumps(state,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--fingerprint',action='store_true')
    parser.add_argument('--rtl-only',action='store_true',help='Run FPGA numerical/source gates; software checks are separate')
    args=parser.parse_args()
    if args.fingerprint: print(json.dumps(fingerprint(args.rtl_only),sort_keys=True,separators=(',',':')))
    elif args.output: run(args.output.resolve(),rtl_only=args.rtl_only)
    else: parser.error('--output required')
