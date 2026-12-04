#!/usr/bin/env python3
"""Review existing six-cycle measurements without repeating hardware or rewriting raw evidence."""
import argparse,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.pynq_t510_mts_campaign import _fixed_repeatability, _assess_cycle
from scripts.t510_finalize_catalog import _validate_campaign

def review(raw):
    data=json.loads(raw)
    if data.get('required_cycles')!={'rfdc_reset':2,'overlay_reload':2,'lmk_reload':2} or len(data.get('cycles',[]))!=6:
        raise ValueError('exact complete six-cycle matrix required')
    allowed={'ADC_REPEATABILITY_CYCLE_COUNT_6','DAC_REPEATABILITY_CYCLE_COUNT_6'}
    for error in data.get('errors',[]):
        if error.get('campaign')!='FIXED_LATENCY_OR_OFFSET_NOT_REPEATABLE' or set(error.get('errors',[]))!=allowed:
            raise ValueError('only legacy fixed-count summary errors can be reviewed')
    for row in data['cycles']:
        if not row.get('ok') or row.get('errors') or _assess_cycle(row['evidence'],phase='fixed',adc_target=data['targets']['adc'],dac_target=data['targets']['dac']):
            raise ValueError('failed physical cycle')
    data['fixed_repeatability']=_fixed_repeatability(data['cycles'],adc_target=data['targets']['adc'],dac_target=data['targets']['dac'],expected_cycles=6)
    if not data['fixed_repeatability']['ok']:raise ValueError('physical repeatability failure')
    data.update(ok=True,errors=[],classification='T510_MTS_COMMISSIONING_REVIEW_PASS',review={'raw_sha256':hashlib.sha256(raw).hexdigest(),'raw_status_retained':True,'hardware_repeated':False,'full_qualification':False,'scope':'user-authorized six-cycle commissioning; legacy count checker corrected'})
    _validate_campaign(data,phase='fixed',core_version=data['core_version'],reference='external_10mhz',commissioning=True)
    return data

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('raw',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    result=review(a.raw.read_bytes())
    with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
if __name__=='__main__':main()
