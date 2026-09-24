#!/usr/bin/env python3
"""Fast local gain/control/topology regression with the simplified FFT model.

No synthesis, implementation or bitstream commands. Real IP runs are separate.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def run(vivado, output):
    output.mkdir(parents=True,exist_ok=True)
    (output/'results.json').unlink(missing_ok=True)
    env=os.environ.copy()
    env['LD_LIBRARY_PATH']=str(vivado/'lib/lnx64.o/SuSE')+':'+str(vivado/'lib/lnx64.o')
    env['LOCPATH']=str(output)
    if not (output/'en_US.UTF-8').exists():
        subprocess.run(['localedef','-i','en_US','-f','UTF-8',str(output/'en_US.UTF-8')],check=True)
    def execute(name,args):
        with (output/(name+'.log')).open('w') as log:
            p=subprocess.run([str(vivado/'bin'/args[0]),*args[1:]],cwd=output,env=env,stdout=log,stderr=subprocess.STDOUT)
        text=(output/(name+'.log')).read_text()
        if p.returncode or 'ERROR:' in text or 'CHECK FAILED' in text or 'Fatal:' in text:
            raise RuntimeError(name+': '+text[-6000:])
    benches=['tb_adc_gain','tb_feng_ctrl_axi','tb_axi4_to_axil_bridge','tb_pfb_channelizer','tb_t510_fengine_top_smoke']
    sources=[str(p) for p in sorted((ROOT/'rtl').glob('*.sv'))]
    execute('compile',['xvlog','--sv','-i',str(ROOT/'sim'),'-d','T510_SIM_FFT_MODEL',*sources, str(vivado/'data/verilog/src/glbl.v'),
                       *[str(ROOT/'sim'/(b+'.sv')) for b in benches]])
    result={}
    for bench in benches:
        execute(bench+'-elaborate',['xelab','work.'+bench,'work.glbl','-s',bench,'-mt','2','--timescale','1ns/1ps','-L','xpm','-L','unisims_ver'])
        marker=output/(bench+'.pass');marker.unlink(missing_ok=True)
        execute(bench+'-simulate',['xsim',bench,'-runall'])
        if not marker.exists():raise RuntimeError(bench+' did not reach PASS')
        result[bench]='PASS'
        print(bench+' PASS',flush=True)
        if bench == 'tb_pfb_channelizer':
            for case in (1,2):
                name=f'{bench}-gain{case}-delayed-ready'
                marker.unlink(missing_ok=True)
                execute(name,['xsim',bench,'-runall','-testplusarg',f'GAIN_CASE={case}',
                              '-testplusarg','MODEL_READY_DELAY=128'])
                if not marker.exists():raise RuntimeError(name+' did not reach PASS')
                result[name]='PASS'
                print(name+' PASS',flush=True)
    (output/'results.json').write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vivado',type=Path,default=Path('/run/media/astrolab/data/xilinx-ep/Vivado/2022.2'))
    p.add_argument('--output',type=Path,default=ROOT/'build/gain-rtl')
    a=p.parse_args();run(a.vivado.resolve(),a.output.resolve())
