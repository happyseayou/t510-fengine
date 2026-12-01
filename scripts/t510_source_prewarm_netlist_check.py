#!/usr/bin/env python3
"""Evaluate the actual mapped fault cone at steady zero-model source states.

LUT INIT and CARRY8 truth tables are interpreted independently of RTL arithmetic.
The source's reset delay/rate state is zero, with enabled/have_raw asserted and
consecutive raw counters. Boundary/fault vectors are checked separately against
the mapped combinational guard, without assumptions about retimed registers.
"""
import argparse,functools,json,re
from pathlib import Path

def initial(value):
    if not value:return 0
    text=value.split("'")[-1]
    return int(text[1:].replace('_',''),{'b':2,'h':16,'d':10}[text[0]])

def evaluate(cells,target,raw,delay=0,rate=0):
    return evaluate_outputs(cells,{'value':target},raw,delay,rate)['value']

def evaluate_outputs(cells,targets,raw,delay=0,rate=0):
    @functools.lru_cache(None)
    def pin(driver):
        if not driver:return 0 # unused high CARRY bits only
        if driver.endswith('/G'):return 0
        if driver.endswith('/P'):return 1
        name,port=driver.rsplit('/',1);c=cells[name]
        if c['sequential']:
            match=re.search(r'/(raw_counter_reg|prior_raw_reg)\[(\d+)\]',name)
            if match:
                value=raw if match[1]=='raw_counter_reg' else raw-4
                return ((value%(1<<64))>>int(match[2]))&1
            if name.endswith('/have_raw_reg') or '/enabled_reg' in name:return 1
            match=re.search(r'/producer/(delay_now_reg|delay_rate_reg)\[0\]\[(\d+)\]',name)
            if match:return ((delay if match[1]=='delay_now_reg' else rate)%(1<<64)>>int(match[2]))&1
            return initial(c['init'])
        inputs=c['inputs'];ref=c['ref']
        if ref.startswith('LUT'):
            width=(5 if port=='O5' else 6) if ref=='LUT6_2' else int(ref[3:])
            index=sum(pin(inputs['I'+str(k)])<<k for k in range(width))
            return (initial(c['init'])>>index)&1
        if ref.startswith('MUXF'):
            return pin(inputs['I1'] if pin(inputs['S']) else inputs['I0'])
        if ref=='INV':return 1-pin(inputs['I'])
        if ref in ('CARRY8','CARRY4'):
            co,out=carry(name);bit=int(re.search(r'\[(\d+)\]',port)[1])
            return (out if port.startswith('O[') else co)[bit]
        raise ValueError('unhandled mapped primitive '+ref)
    @functools.lru_cache(None)
    def carry(name):
        c=cells[name];inputs=c['inputs'];value=pin(inputs.get('CI',''));co=[];out=[]
        if c['ref']=='CARRY4':value|=pin(inputs.get('CYINIT',''))
        for bit in range(8 if c['ref']=='CARRY8' else 4):
            if bit==4 and c.get('carry_type')=='DUAL_CY4':value=pin(inputs.get('CI_TOP',''))
            s=pin(inputs.get(f'S[{bit}]',''));d=pin(inputs.get(f'DI[{bit}]',''))
            out.append(s^value);value=value if s else d;co.append(value)
        return co,out
    return {name:pin(target) for name,target in targets.items()}

def check(directory):
    cells={c['name']:c for c in map(json.loads,(directory/'cone.jsonl').read_text().splitlines())}
    target=json.loads((directory/'target.json').read_text())['driver'];rows=[]
    bindings={key:sum(bool(re.search(pattern,name)) for name in cells) for key,pattern in {
        'raw_counter':r'/raw_counter_reg\[', 'prior_raw':r'/prior_raw_reg\[',
        'delay':r'/producer/delay_now_reg\[', 'rate':r'/producer/delay_rate_reg\[',
        'have_raw':r'/producer/have_raw_reg$'}.items()}
    if any(bindings[k]<n for k,n in {'raw_counter':60,'prior_raw':60,'delay':64,'rate':64,'have_raw':1}.items()):
        raise RuntimeError('production source register binding incomplete: '+str(bindings))
    for raw in (4,1024,1<<32,3655743072796,1<<48):
        cases=[('zero',0,0,0)]
        for name,delay,rate,expected in cases:
            actual=evaluate(cells,target,raw,delay,rate)
            rows.append(dict(case=name,raw_sample0=str(raw),expected_fault=expected,actual_fault=actual))
    result={'status':'PASS' if all(r['actual_fault']==r['expected_fault'] for r in rows) else 'FAIL',
            'cells':len(cells),'register_bindings':bindings,'cases':rows,'model':'mapped LUT/CARRY truth tables; reset model state plus exact raw-counter relation'}
    (directory/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    if result['status']!='PASS':raise RuntimeError('production source prewarm guard differs from integer model; implementation blocked')
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True)
    args=p.parse_args();r=check(args.directory);print(json.dumps({'status':r['status'],'cells':r['cells'],'cases':len(r['cases'])}))
