#!/usr/bin/env python3
"""Real production XFFT numeric gates for the GUI-owned current build queue.

Uses HDL simulation executables and the installed AMD bit-accurate model only.
Synthesis, implementation and bitstream generation remain in the attached GUI.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import zipfile
import shutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.t510_xfft_gain_verify import GENERICS, verify

PROOF_CHECKS = {'tb_fengine_correction', 'tb_fengine_rotate_vectors',
                'top-time-context','top-coarse-context','top-integrity-control',
                'tb_fengine_correction_registers', 'tb_spec_udp_cmac512', 'tb_time_udp_cmac512',
                'tb_feng_ctrl_axi', 'tb_axi4_to_axil_bridge', 'tb_pfb_channelizer',
                'pfb-live-correction', 'tb_t510_fengine_top_smoke', 'tb_fengine_correction_startup',
                'tb_science_aa_dsp','tb_science_aa_exact','tb_science_rate_selector',
                'tb_axis_sideband_async_fifo_banked','tb_axis_spec_descriptor_fifo',
                'tb_cmac_reset_tree','tb_coarse_metadata_pipeline','tb_axis_correction_descriptor_fifo','tb_receive_domain_crossing',
                'tb_feng_integrity','tb_feng_output_reservation','tb_coarse_data_time_gap','tb_spec_packet_integrity','tb_spec_timing_integrity'}
IP = ROOT/'demo-ant.gen/sources_1/ip/t510_fengine_xfft_4096_lane/sim/t510_fengine_xfft_4096_lane.vhd'
IP_CONFIG = ROOT/'demo-ant.srcs/sources_1/ip/t510_fengine_xfft_4096_lane/t510_fengine_xfft_4096_lane.xci'
LIBRARIES = ('xil_defaultlib', 'xbip_utils_v3_0_10', 'axi_utils_v2_0_6',
             'c_reg_fd_v12_0_6', 'xbip_dsp48_wrapper_v3_0_4', 'xbip_pipe_v3_0_6',
             'xbip_dsp48_addsub_v3_0_6', 'xbip_addsub_v3_0_6', 'c_addsub_v12_0_14',
             'c_mux_bit_v12_0_6', 'c_shift_ram_v12_0_14', 'xbip_bram18k_v3_0_6',
             'mult_gen_v12_0_18', 'cmpy_v6_0_21', 'floating_point_v7_0_20',
             'xfft_v9_1_8', 'unisims_ver', 'unimacro_ver', 'secureip', 'xpm')
BUILD_SCRIPTS = ('setup_project.tcl', 't510_correction_real_ip_check.py',
                 't510_correction_verified_build.tcl', 't510_xfft_gain_verify.py',
                 't510_integrity_diagnostic_check.py', 't510_timing_integrity_check.py', 't510_gui_task_status.py',
                 't510_timing_closure.tcl', 't510_synth_netlist_gate.tcl', 't510_pre_bitstream_gate.tcl', 't510_post_route_gate.tcl', 't510_placed_resource_gate.tcl', 't510_receive_partition_gate.tcl',
                 't510_timing_gate_common.tcl', 'vivado_msg_policy.tcl', 't510_correction_rtl_check.py',
                 't510_correction_sim_benchmark.py', 't510_science_gate.py', 't510_science_source_check.py')
PROFILES = {
    'iteration': (('mixed-gain-phase-switch', 2, 1),),
    'qualification': (('unity', 1, 0), ('mixed-gain-phase-switch', 2, 1)),
}

# These files only orchestrate physical builds and test that orchestration.
# RTL, stimuli, coefficients, clocks/XDC, scientific models and protocol files
# must remain byte-identical before any simulation evidence may be reused.
REUSE_BUILD_ONLY = frozenset({
    'scripts/t510_timing_closure.tcl','scripts/t510_correction_verified_build.tcl',
    'scripts/t510_synth_netlist_gate.tcl',
    'scripts/t510_start_persistent_vivado.py',
    'scripts/t510_correction_real_ip_check.py','tests/test_t510_correction_build_queue.py',
    'scripts/t510_receive_partition_gate.tcl','tests/test_t510_timing_gate.py',
})


def check_reuse_sources(previous,current):
    changed=[]
    for name in sorted(set(previous)|set(current)):
        if previous.get(name)==current.get(name):continue
        path=Path(name)
        relative=str(path.relative_to(ROOT)) if path.is_absolute() and path.is_relative_to(ROOT) else name
        if relative not in REUSE_BUILD_ONLY:
            raise ValueError('numeric evidence source changed: '+name)
        changed.append(name)
    return changed


def check_validation_reuse(directory,profile,reset_clock):
    """Re-audit complete numeric evidence; never reuse physical run results."""
    directory=Path(directory).resolve()
    if read_status(directory,profile)!='PASS':raise ValueError('numeric evidence is not complete PASS')
    old=json.loads((directory/'sources.json').read_text())
    changed=check_reuse_sources(old,fingerprint(profile))
    state=json.loads((directory/'queue-state.json').read_text())
    if state.get('reset_clock')!=reset_clock:raise ValueError('numeric evidence reset clock differs')
    digital=check_proof(directory/'digital',required_top_load='bus' if profile=='qualification' else None)
    from scripts.t510_independent_rtl_check import queue_plan,COMPLETION_MARKERS,validate_simulation_log
    independent=json.loads((directory/'independent/result.json').read_text())
    expected=[step['id'] for step in queue_plan('all')]
    steps=independent.get('steps',[])
    if (independent.get('status')!='PASS' or independent.get('suite')!='all' or
            [s.get('name') for s in steps]!=expected or any(s.get('returncode')!=0 for s in steps)):
        raise ValueError('independent RTL evidence incomplete')
    for top in COMPLETION_MARKERS:
        validate_simulation_log(top,(directory/'independent'/(top+'-simulate.log')).read_text())
    for relative in ('science/results.json','science/source/results.json'):
        record=json.loads((directory/relative).read_text())
        steps=record.get('steps',[])
        if (record.get('status')!='PASS' or not steps or
                any(s.get('state') not in ('PASS','passed') or s.get('returncode',0)!=0 for s in steps)):
            raise ValueError('science evidence incomplete: '+relative)
        for step in steps:
            log=directory/Path(relative).parent/(step['name']+'.log')
            if step.get('command') and not log.is_file():
                raise ValueError('science evidence log missing: '+str(log))
            if log.is_file() and re.search(r'CHECK FAILED|^\s*(?:ERROR|Error|Fatal|FATAL):',log.read_text(),re.M):
                raise ValueError('science evidence contains error: '+str(log))
    result=json.loads((directory/'results.json').read_text())
    for case,_,_ in case_plan(profile):
        report=result['cases'][case]
        for name,digest in report.get('sha256',{}).items():
            if sha(Path(name))!=digest:raise ValueError('numeric artifact changed: '+name)
        for suffix in ('-input.txt','-output.txt'):
            name=str(directory/(case+suffix))
            if name not in report.get('sha256',{}):raise ValueError('numeric artifact hash missing: '+name)
        text=(directory/(case+'.log')).read_text()
        if ('PASS: tb_pfb_channelizer' not in text or
                re.search(r'CHECK FAILED|^\s*(?:ERROR|Error|Fatal|FATAL):',text,re.M)):
            raise ValueError('real-IP simulation evidence invalid: '+case)
        verify_clock_audit(text,reset_clock=='paused')
    return dict(directory=str(directory),profile=profile,changed_build_files=changed,
                digital_checks=len(digital),independent_checks=len(COMPLETION_MARKERS),
                results_sha256=sha(directory/'results.json'),sources_sha256=sha(directory/'sources.json'))


def case_plan(profile):
    if profile not in PROFILES:
        raise ValueError('unknown real-IP verification profile: '+profile)
    return PROFILES[profile]


def verify_clock_audit(text, paused):
    matches=re.findall(r'FAST_IP_CLOCK paused_cycles=(\d+) active_cycles=(\d+) restored=(\d+)', text)
    if len(matches)!=1:
        raise ValueError('missing/duplicate real-IP clock audit')
    idle,active,restored=map(int,matches[0])
    if restored!=1 or active<8192 or (paused and idle<32768) or (not paused and idle!=0):
        raise ValueError('real-IP reset clock audit failed')
    return dict(paused_cycles=idle,active_cycles=active,restored=True)


def compare_fixtures(prefix, baseline):
    # This is an extra deterministic stimulus/output comparison, never a
    # substitute for the fresh official-model and metadata checks.
    checks={}
    for suffix in ('-input.txt','-output.txt'):
        path=Path(str(prefix)+suffix); reference=baseline/(prefix.name+suffix)
        if sha(path)!=sha(reference):
            raise ValueError('optimized simulation changed fixture: '+path.name)
        checks[suffix]=sha(path)
    return checks


def read_status(output, profile):
    state=json.loads((output/'queue-state.json').read_text())
    status=state['status']
    if status=='PASS':
        result=json.loads((output/'results.json').read_text())
        required={c[0] for c in case_plan(profile)}
        if (result.get('profile')!=profile or set(result.get('cases',{}))!=required or
                result.get('release_qualified')!=(profile=='qualification')):
            raise ValueError('real-IP proof profile does not meet requested scope')
        for case in result['cases'].values():
            if any(case.get(k)!=v for k,v in dict(status='PASS',mismatches=0,frames=2,lanes=8,complex_cells=65536).items()):
                raise ValueError('real-IP numeric proof is incomplete')
    return status


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(profile='qualification'):
    files = [p for folder in ('rtl', 'sim', 'xdc') for p in (ROOT/folder).iterdir() if p.is_file()]
    files += [ROOT/'scripts'/name for name in BUILD_SCRIPTS]
    files += [IP, IP_CONFIG, ROOT/'config/t510/current_release.json', ROOT/'python/t510_task_status.py']
    result={str(p.relative_to(ROOT)):sha(p) for p in sorted(files)}
    if (ROOT/'config/t510/current_build.json').exists():
        from scripts.t510_science_gate import fingerprint as science_fingerprint
        result.update(science_fingerprint(rtl_only=profile=='iteration'))
    return result


def await_proof(proof, unchanged):
    """Wait read-only for the original digital worker. Never restart it."""
    path = proof/'queue-state.json'
    pid = None
    while True:
        state = json.loads(path.read_text())
        if state['status']=='PASS':
            return  # caller must validate every source, result and log
        if state['status']!='RUNNING' or (pid is not None and pid!=state['pid']):
            raise RuntimeError('original digital gate failed or changed: '+str(path))
        pid = state['pid']
        proc = Path('/proc')/str(pid)/'cmdline'
        if not proc.exists() or str(proof).encode() not in proc.read_bytes().split(b'\0'):
            if json.loads(path.read_text())['status']=='PASS':
                return
            raise RuntimeError('original digital worker unavailable: '+str(path))
        unchanged()
        time.sleep(10)


def check_proof(proof,required_top_load=None):
    proof = proof.resolve()
    result = json.loads((proof/'results.json').read_text())
    state = json.loads((proof/'queue-state.json').read_text())
    loader=state.get('top_load','bus')
    if loader not in ('bus','stream') or (required_top_load is not None and loader!=required_top_load):
        raise ValueError('digital proof coefficient loader does not meet requested scope')
    if set(result) != PROOF_CHECKS or any(v != 'PASS' for v in result.values()) or state['status'] != 'PASS':
        raise ValueError('all required digital gates must have passed')
    for name, expected in json.loads((proof/'sources.json').read_text()).items():
        if sha(ROOT/name) != expected:
            raise ValueError('digital proof does not match current source: '+name)
    for name in PROOF_CHECKS:
        log = proof/(name+'.log' if name == 'pfb-live-correction' else name+'-simulate.log')
        text = log.read_text()
        if 'PASS' not in text or any(token in text for token in ('CHECK FAILED', 'ERROR:', 'Fatal:')):
            raise ValueError('invalid digital gate log: '+name)
    return result


def check_core_version_contract(target_core):
    """Reject stale current-core expectations before starting long HDL gates."""
    expected=int(target_core,16)
    text=(ROOT/'rtl/feng_ctrl_axi.sv').read_text()
    match=re.search(r"CORE_VERSION\s*=\s*32'h([0-9a-fA-F_]+)",text)
    if not match or int(match.group(1).replace('_',''),16)!=expected:
        raise ValueError('candidate core version does not match production RTL')
    assertions={
        'tb_feng_ctrl_axi.sv':('CORE_VERSION current',),
        'tb_axi4_to_axil_bridge.sv':('version via AXI4 bridge current','burst beat 0 version current'),
    }
    for name,labels in assertions.items():
        text=(ROOT/'sim'/name).read_text()
        for label in labels:
            values=re.findall(r"`TB_CHECK_EQ\([^,\n]+,\s*32'h([0-9a-fA-F_]+),\s*\""+re.escape(label)+r'"\)',text)
            if len(values)!=1 or int(values[0].replace('_',''),16)!=expected:
                raise ValueError('stale current core assertion: '+name+': '+label)


def preflight(vivado, proof, profile='iteration', reset_clock='paused',reuse_verified=None):
    cases=case_plan(profile)
    if reset_clock not in ('paused','continuous'):
        raise ValueError('unknown IP reset clock mode')
    results = check_proof(proof,required_top_load='bus' if profile=='qualification' else None) if proof is not None else {}
    for name in ('xvlog', 'xvhdl', 'xelab', 'xsim'):
        if not (vivado/'bin'/name).is_file():
            raise ValueError('missing simulation executable: '+name)
    parameters = dict(GENERICS, C_OUTPUT_WIDTH=16, C_CHANNELS=1,
                      C_HAS_NATURAL_INPUT=1, C_HAS_NATURAL_OUTPUT=1, C_HAS_XK_INDEX=1)
    text = IP.read_text()
    for name,value in parameters.items():
        if re.findall(r'\b'+name+r'\s*=>\s*(\d+)\b',text,re.I) != [str(value)]:
            raise ValueError('unexpected production XFFT parameter: '+name)
    archive = vivado/'data/ip/xilinx/xfft_v9_1/cmodel/xfft_v9_1_bitacc_cmodel_lin64.zip'
    with zipfile.ZipFile(archive) as z:
        for name in ('libgmp.so.11', 'libIp_xfft_v9_1_bitacc_cmodel.so'):
            if name not in z.namelist():
                raise ValueError('official model archive is incomplete')
    metadata = json.loads((ROOT/'config/t510/current_release.json').read_text())
    candidate_path=ROOT/'config/t510/current_build.json'
    candidate=json.loads(candidate_path.read_text()) if candidate_path.exists() else None
    if candidate is not None:
        if (candidate.get('target_core_version'),candidate.get('spec_header_version'),candidate.get('spec_header_bytes')) not in {('0x00010039',5,192),('0x0001003a',7,256)}:
            raise ValueError('wrong current science candidate identity')
        target_core=candidate['target_core_version']
    else:
        if metadata['core_version'] != '0x00010038' or metadata.get('spec_header_version') != 4:
            raise ValueError('wrong current correction identity')
        target_core=metadata['core_version']
    check_core_version_contract(target_core)
    reused=check_validation_reuse(reuse_verified,profile,reset_clock) if reuse_verified is not None else None
    return dict(status='READY', profile=profile, cases=[c[0] for c in cases],
                reset_clock=reset_clock, release_qualified=False,
                digital_checks=len(results), digital_gate_pending=proof is None, proof=str(proof),
                core_version=target_core, published_core_version=metadata['core_version'], ip_sha256=sha(IP),
                ip_configuration_sha256=sha(IP_CONFIG), model_archive_sha256=sha(archive),reused_validation=reused)


def atomic(path, value):
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value, indent=2)+'\n')
    temporary.replace(path)


def clock_check(vivado, output):
    """Short real-vendor-IP check, including rejected unsafe pause/release."""
    output.mkdir(parents=True,exist_ok=False)
    env=os.environ.copy()
    env['LD_LIBRARY_PATH']=':'.join(str(vivado/p) for p in ('lib/lnx64.o/SuSE','lib/lnx64.o'))
    env['LOCPATH']=str(output)
    state=dict(status='RUNNING',phase='prepare',pid=os.getpid(),results={},started_unix_s=time.time())
    def save():atomic(output/'queue-state.json',state)
    def execute(name,args,expected_error=None):
        state['phase']=name;save()
        log=output/(name+'.log')
        with log.open('w') as f:
            result=subprocess.run([str(vivado/'bin'/args[0]),*args[1:]],cwd=output,env=env,
                                  stdout=f,stderr=subprocess.STDOUT)
        text=log.read_text()
        if expected_error is not None:
            expected=expected_error if isinstance(expected_error,tuple) else (expected_error,)
            if not any(e in text for e in expected) or 'PASS real' in text:raise RuntimeError(name+': unsafe clock operation was not rejected')
        elif result.returncode or any(t in text for t in ('ERROR:','Fatal:')):
            raise RuntimeError(name+': '+text[-4000:])
        return text
    save()
    try:
        subprocess.run(['localedef','-i','en_US','-f','UTF-8',str(output/'en_US.UTF-8')],check=True)
        files=[ROOT/'rtl/adc_gain.sv',ROOT/'rtl/axis512_register_slice.sv',ROOT/'rtl/fengine_integrity.sv',ROOT/'rtl/fengine_correction.sv',ROOT/'rtl/science_cordic.sv',ROOT/'rtl/science_spectral_coefficients.sv',
               ROOT/'rtl/pfb_channelizer.sv',ROOT/'sim/tb_xfft_reset_clock.sv',ROOT/'sim/tb_pfb_channelizer.sv',
               vivado/'data/verilog/src/glbl.v']
        execute('compile-verilog',['xvlog','--sv','-d','T510_SIM_FAST_IP_CLOCK','--work','xil_defaultlib',
                                  '-i',str(ROOT/'sim'),*[str(f) for f in files]])
        execute('compile-vhdl',['xvhdl','--relax','--work','xil_defaultlib',str(IP)])
        libraries=[a for lib in LIBRARIES for a in ('-L',lib)]
        execute('elaborate',['xelab','--relax','-O0','-mt','off','--timescale','1ns/1ps',*libraries,
                             '--snapshot','clock_guard','xil_defaultlib.tb_xfft_reset_clock','xil_defaultlib.glbl'])
        for bad,message in ((0,None),(1,'XFFT reset release requires'),(2,'XFFT reset release requires'),
                            (3,('XFFT simulation pause requires','real XFFT simulation clock may pause only in reset'))):
            name=f'clock-case-{bad}'
            text=execute(name,['xsim','clock_guard','-runall','-testplusarg',f'BAD={bad}'],message)
            if bad==0 and 'PASS real eight-lane' not in text:raise RuntimeError('clock guard did not pass')
            state['results'][name]='PASS';save()
        state.update(status='PASS',phase='complete',finished_unix_s=time.time());save()
        print('PASS real eight-lane clock guard: legal resume, paused release, short reset, active pause')
    except Exception as error:
        state.update(status='FAIL',error=str(error),finished_unix_s=time.time());save();raise


def run(vivado, proof, output, run_digital=False, profile='iteration', reset_clock='paused', baseline=None,reuse_verified=None,await_digital=None):
    if await_digital and (not run_digital or profile!='iteration'):
        raise ValueError('pending digital evidence requires an iteration digital gate')
    if run_digital and reuse_verified is not None:raise ValueError('fresh digital and reused validation are mutually exclusive')
    ready=preflight(vivado,None if run_digital else proof,profile,reset_clock,reuse_verified)
    output.mkdir(parents=True,exist_ok=False)
    atomic(output/'preflight.json',ready)
    frozen=fingerprint(profile)
    atomic(output/'sources.json',frozen)
    state=dict(status='RUNNING',phase='prepare',pid=os.getpid(),results={},started_unix_s=time.time(),
               profile=profile,reset_clock=reset_clock,release_qualified=False,timings_s={})
    def save(**fields):
        state.update(fields,updated_unix_s=time.time())
        atomic(output/'queue-state.json',state)
    def unchanged():
        if fingerprint(profile) != frozen:
            raise RuntimeError('sources changed after real-IP queue submission')
    def execute(phase, args):
        unchanged()
        save(phase=phase)
        started=time.monotonic()
        log_path=output/(phase+'.log')
        with log_path.open('w') as f:
            p=subprocess.run([str(vivado/'bin'/args[0]),*args[1:]],cwd=output,env=env,
                             stdout=f,stderr=subprocess.STDOUT)
        text=log_path.read_text()
        state['timings_s'][phase]=round(time.monotonic()-started,3)
        save()
        if p.returncode or any(token in text for token in ('ERROR:', 'CHECK FAILED', 'Fatal:')):
            raise RuntimeError(phase+': '+text[-5000:])
        return text
    save()
    try:
        if reuse_verified is not None:
            save(phase='revalidate-passed-evidence')
            audit=check_validation_reuse(reuse_verified,profile,reset_clock)
            original=Path(audit['directory'])
            atomic(output/'validation-reuse.json',audit)
            for case,_,correction in case_plan(profile):
                for suffix in ('-input.txt','-output.txt'):
                    shutil.copyfile(original/(case+suffix),output/(case+suffix))
                # Fresh official-model comparison on immutable simulation
                # fixtures, writing only into the new evidence directory.
                verified=verify(output/case,original/'vendor-cmodel',IP,correction)
                text=(original/(case+'.log')).read_text()
                verified.update(clock_audit=verify_clock_audit(text,reset_clock=='paused'),
                                simulation_reused_from=str(original/(case+'.log')))
                if verified['status']!='PASS' or verified['mismatches']!=0:raise RuntimeError('reused fixture model comparison failed')
                state['results'][case]=verified
            unchanged()
            qualified=profile=='qualification'
            atomic(output/'results.json',dict(status='PASS',profile=profile,release_qualified=qualified,
                cases=state['results'],reused_validation=audit))
            save(status='PASS',phase='complete',release_qualified=qualified,reused_validation=audit,
                 digital_proof=str(original/'digital'),finished_unix_s=time.time())
            return
        env=os.environ.copy()
        env['LD_LIBRARY_PATH']=':'.join(str(vivado/p) for p in ('lib/lnx64.o/SuSE','lib/lnx64.o'))
        env['LOCPATH']=str(output)
        subprocess.run(['localedef','-i','en_US','-f','UTF-8',str(output/'en_US.UTF-8')],check=True)
        files=[ROOT/'rtl/adc_gain.sv',ROOT/'rtl/axis512_register_slice.sv',ROOT/'rtl/fengine_integrity.sv',ROOT/'rtl/fengine_correction.sv',ROOT/'rtl/science_cordic.sv',ROOT/'rtl/science_spectral_coefficients.sv',ROOT/'rtl/pfb_channelizer.sv',
               ROOT/'sim/tb_pfb_channelizer.sv',vivado/'data/verilog/src/glbl.v']
        # The real-IP macro branch differs from the digital FFT model branch.
        # Compile it before the digital queue so syntax errors fail promptly.
        execute('compile-verilog',['xvlog','--sv','-d','T510_SIM_FAST_IP_CLOCK',
                                  '--work','xil_defaultlib','-i',str(ROOT/'sim'),*[str(p) for p in files]])
        if run_digital:
            save(phase='digital-rtl')
            unchanged()
            if await_digital:
                proof=await_digital.resolve()
                save(pending_digital=str(proof))
                await_proof(proof, unchanged)
                check_proof(proof)
                local = output/"digital"
                local.mkdir()
                for item in proof.iterdir():
                    if item.is_file() and item.suffix in (".json", ".log"):
                        shutil.copy2(item, local/item.name)
                proof = local
            else:
                proof=output/'digital'
                with (output/'digital-driver.log').open('w') as f:
                    completed=subprocess.run([sys.executable,str(ROOT/'scripts/t510_correction_rtl_check.py'),
                        '--output',str(proof),'--top-load','stream' if profile=='iteration' else 'bus'],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
                if completed.returncode:
                    raise RuntimeError('digital RTL gate failed; see digital/queue-state.json and digital-driver.log')
            unchanged()
            check_proof(proof)
            atomic(output/'preflight.json',preflight(vivado,proof,profile,reset_clock))
            save(digital_proof=str(proof))
        if (ROOT/'config/t510/current_build.json').exists():
            save(phase='science-offline')
            unchanged()
            with (output/'science-driver.log').open('w') as log:
                science_options=['--rtl-only'] if profile=='iteration' else []
                checked=subprocess.run([sys.executable,str(ROOT/'scripts/t510_science_gate.py'),
                    '--output',str(output/'science'),*science_options],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            if checked.returncode:
                raise RuntimeError('science gate failed; see science/queue-state.json')
            unchanged()
        if ready.get('core_version')=='0x0001003a':
            save(phase='independent-spec7-rtl')
            with (output/'independent-driver.log').open('w') as log:
                checked=subprocess.run([sys.executable,str(ROOT/'scripts/t510_independent_rtl_check.py'),
                    '--suite','all','--output',str(output/'independent')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            if checked.returncode:raise RuntimeError('independent SPEC7 gate failed; see independent/result.json')
            unchanged()
        vendor=output/'vendor-cmodel';vendor.mkdir()
        archive=vivado/'data/ip/xilinx/xfft_v9_1/cmodel/xfft_v9_1_bitacc_cmodel_lin64.zip'
        with zipfile.ZipFile(archive) as z:
            for name in ('libgmp.so.11','libIp_xfft_v9_1_bitacc_cmodel.so'):
                (vendor/name).write_bytes(z.read(name))
        execute('compile-vhdl',['xvhdl','--relax','--work','xil_defaultlib',str(IP)])
        libraries=[arg for name in LIBRARIES for arg in ('-L',name)]
        execute('elaborate',['xelab','--relax','-O0','-mt','off','--timescale','1ns/1ps',
                             *libraries,'--snapshot','correction_real',
                             'xil_defaultlib.tb_pfb_channelizer','xil_defaultlib.glbl'])
        for case,gain,correction in case_plan(profile):
            prefix=output/case
            marker=output/'tb_pfb_channelizer.pass';marker.unlink(missing_ok=True)
            text=execute(case,['xsim','correction_real','-runall','-testplusarg',f'GAIN_CASE={gain}',
                               '-testplusarg',f'CORRECTION_CASE={correction}',
                               '-testplusarg',f'IP_RESET_CLOCK_PAUSE={int(reset_clock=="paused")}',
                               '-testplusarg',f'DUMP={prefix}'])
            if not marker.is_file() or 'PASS: tb_pfb_channelizer' not in text:
                raise RuntimeError(case+' did not reach its final PASS gate')
            marker.rename(output/(case+'.pass'))
            clock_audit=verify_clock_audit(text,reset_clock=='paused')
            unchanged();save(phase=case+'-official-model')
            started=time.monotonic()
            verified=verify(prefix,vendor,IP,correction)
            state['timings_s'][case+'-official-model']=round(time.monotonic()-started,3)
            if verified['status'] != 'PASS' or verified['mismatches'] != 0:
                raise RuntimeError('official bit-accurate model mismatch')
            verified.update(clock_audit=clock_audit,simulation_wall_s=state['timings_s'][case])
            if baseline is not None:
                verified['fixture_comparison']=compare_fixtures(prefix,baseline)
            state['results'][case]=verified
            save()
            print(case+' real IP + official model PASS',flush=True)
        unchanged()
        release_qualified=profile=='qualification' and set(state['results'])=={c[0] for c in PROFILES['qualification']}
        elapsed=round(time.time()-state['started_unix_s'],3)
        atomic(output/'results.json',dict(status='PASS',profile=profile,release_qualified=release_qualified,
            cases=state['results'],timings_s=state['timings_s'],elapsed_s=elapsed))
        save(status='PASS',phase='complete',release_qualified=release_qualified,elapsed_s=elapsed,finished_unix_s=time.time())
    except Exception as error:
        save(status='FAIL',error=str(error),traceback=traceback.format_exc(),finished_unix_s=time.time())
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vivado',type=Path,default=Path('/run/media/astrolab/data/xilinx-ep/Vivado/2022.2'))
    p.add_argument('--proof',type=Path,default=ROOT/'build/correction-rtl')
    p.add_argument('--output',type=Path)
    p.add_argument('--await-digital',type=Path)
    p.add_argument('--run-digital',action='store_true',help='run the complete digital gate before real IP')
    p.add_argument('--profile',choices=PROFILES,default='iteration',
                   help='iteration: one combined eight-lane/two-frame case; qualification: both cases required before release')
    p.add_argument('--reset-clock',choices=('paused','continuous'),default='paused',
                   help='pause only the vendor FFT clock during reset-held coefficient loading')
    p.add_argument('--compare-fixtures',type=Path,help='add exact input/output comparison against previous numeric fixtures')
    p.add_argument('--reuse-verified',type=Path,help='re-audit complete unchanged numeric evidence for physical-only build changes')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--preflight',action='store_true')
    group.add_argument('--fingerprint',action='store_true')
    group.add_argument('--status',type=Path)
    group.add_argument('--clock-check',action='store_true',help='short real-IP pause/reset/configuration guard check')
    a=p.parse_args()
    if a.fingerprint:
        print(json.dumps(fingerprint(a.profile),sort_keys=True,separators=(',',':')))
    elif a.status:
        print(read_status(a.status,a.profile))
    elif a.preflight:
        print(json.dumps(preflight(a.vivado.resolve(),None if a.run_digital else a.proof.resolve(),a.profile,a.reset_clock,a.reuse_verified),sort_keys=True))
    elif a.clock_check:
        if a.output is None:p.error('--output is required')
        clock_check(a.vivado.resolve(),a.output.resolve())
    else:
        if a.output is None:p.error('--output is required to start the real-IP queue')
        run(a.vivado.resolve(),a.proof.resolve(),a.output.resolve(),a.run_digital,a.profile,a.reset_clock,
            a.compare_fixtures.resolve() if a.compare_fixtures else None,a.reuse_verified,a.await_digital)

if __name__=='__main__':main()
