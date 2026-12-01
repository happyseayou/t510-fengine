#!/usr/bin/env python3
"""Independent three-frequency/four-sample carrier phase check after synthesis."""
import argparse
import json
from pathlib import Path
import re
if __package__:
    from .t510_source_prewarm_netlist_check import evaluate_outputs
else:
    from t510_source_prewarm_netlist_check import evaluate_outputs

def check(directory):
    cells={row['name']:row for row in map(json.loads,(directory/'cone.jsonl').read_text().splitlines())}
    targets=json.loads((directory/'target.json').read_text())['drivers']
    required={f'{channel}/{sample}/{bit}' for channel in range(8) for sample in range(4) for bit in range(60,64)}
    if set(targets)!=required:
        raise RuntimeError('incomplete eight-channel carrier phase bindings')
    controls={name:int(match[1]) for name in cells
              if (match:=re.search(r'/frequency_reg\[(\d+)\]',name))}
    if set(controls.values())!={0,1}:
        raise RuntimeError('source frequency register bindings missing')
    failures=[]
    checked=0
    for frequency,multiplier in enumerate((1,-1,2)):
        for name,bit in controls.items():
            cells[name]=dict(cells[name],init="1'b"+str((frequency>>bit)&1))
        for raw in (0,4,8,12,1<<32,3655743072796):
            actual=evaluate_outputs(cells,targets,raw)
            for name,value in actual.items():
                channel,sample,bit=map(int,name.split('/'))
                expected=(((raw+sample)*multiplier<<60)%(1<<64)>>bit)&1
                checked+=1
                if value!=expected:
                    failures.append(dict(channel=channel,sample=sample,bit=bit,raw_sample0=str(raw),
                                         frequency_select=frequency,actual=value,expected=expected))
    result=dict(status='FAIL' if failures else 'PASS',checks=checked,cells=len(cells),
                scope='zero-model carrier bits 60..63; all inputs, subsamples, supported frequencies',
                mismatches=len(failures),failures=failures)
    (directory/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    if failures:
        raise RuntimeError(f'mapped source carrier phase differs from integer reference: {len(failures)} bits')
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,required=True)
    result=check(parser.parse_args().directory)
    print(json.dumps({key:result[key] for key in ('status','checks','mismatches')}))
