#!/usr/bin/env python3
"""Check source delay protection against integer mathematics, in RTL or mapped gates."""
import argparse,hashlib,json,os,random,subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
LIMIT=4095<<48
RATE=1<<34
MASK=(1<<64)-1

def vectors():
    cases=[(d,r) for d in (0,1,-1,LIMIT-1,LIMIT,LIMIT+1,-LIMIT+1,-LIMIT,-LIMIT-1,
                           (1<<63)-1,-(1<<63))
                 for r in (0,1,-1,RATE-1,RATE,RATE+1,-RATE+1,-RATE,-RATE-1,(1<<63)-1,-(1<<63))]
    rng=random.Random(0x39D1)
    for _ in range(2048):
        r=rng.randint(-RATE-4,RATE+4)
        d=rng.choice((0,LIMIT,-LIMIT))+rng.randint(-4*RATE,4*RATE)
        cases.append((d,r))
    return [(d,r,int(abs(r)>RATE or any(abs(d+n*r)>LIMIT for n in range(4)))) for d,r in cases]

def run(a):
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    tool=ROOT/'build/science-source-tools/iverilog/usr'
    if not (tool/'bin/iverilog').is_file():tool=Path('/tmp/science-rtl-tools/root/usr')
    compiler=a.iverilog or str(tool/'bin/iverilog')
    vvp=a.vvp or str(tool/'bin/vvp')
    base=a.iverilog_base or str(tool/'lib/x86_64-linux-gnu/ivl')
    rows=vectors();path=out/'vectors.mem'
    path.write_text(''.join(f'{((d&MASK)<<65)|((r&MASK)<<1)|bad:033x}\n' for d,r,bad in rows))
    name='science_source_delay_guard' if a.rtl else 'science_source_delay_guard_mapped'
    tb=out/'tb_guard.sv'
    tb.write_text(f'''`timescale 1ns/1ps
module tb_guard;
reg [63:0] delay_q48,rate_q48; wire invalid; reg [128:0] vectors[0:{len(rows)-1}]; integer n;
{name} dut(.*);
initial begin
 $readmemh("{path}",vectors);
 for(n=0;n<{len(rows)};n=n+1) begin
  delay_q48=vectors[n][128:65];rate_q48=vectors[n][64:1];#10;
  if(invalid!==vectors[n][0]) $fatal(1,"guard vector %0d delay=%h rate=%h expected=%b got=%b",n,delay_q48,rate_q48,vectors[n][0],invalid);
 end
 $display("PASS source delay guard {len(rows)} integer-reference cases");$finish;
end
endmodule
''')
    source=ROOT/'rtl/science_dac_source.sv' if a.rtl else a.netlist.resolve()
    args=[compiler,'-B',base,'-g2012','-s','tb_guard','-o',str(out/'guard.vvp'),str(source),str(tb)]
    if not a.rtl:
        vendor=a.vivado or os.environ.get('XILINX_VIVADO')
        if not vendor:raise RuntimeError('Vivado library root required for mapped test')
        lib=Path(vendor)/'data/verilog/src/unisims'
        args += ['-y',str(lib),'-Y','.v']
    with (out/'compile.log').open('w') as log:subprocess.run(args,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    with (out/'simulation.log').open('w') as log:subprocess.run([vvp,str(out/'guard.vvp')],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=60)
    result={'status':'PASS','mode':'rtl' if a.rtl else 'mapped','cases':len(rows),'zero_model_expected_invalid':False,
            'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'vectors_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    (out/'result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))

def main():
    p=argparse.ArgumentParser(description=__doc__);m=p.add_mutually_exclusive_group(required=True)
    m.add_argument('--rtl',action='store_true');m.add_argument('--netlist',type=Path)
    p.add_argument('--vivado');p.add_argument('--iverilog');p.add_argument('--vvp');p.add_argument('--iverilog-base')
    p.add_argument('--output',type=Path,required=True);run(p.parse_args())
if __name__=='__main__':main()
