import hashlib
import json
from pathlib import Path
import pytest
from scripts import t510_integrity_diagnostic_check as gate


def proof(tmp_path,monkeypatch):
    root=tmp_path/'repo';out=tmp_path/'proof';out.mkdir();monkeypatch.setattr(gate,'ROOT',root)
    files={'rtl/test.sv','rtl/test.v','sim/tb_axis_correction_descriptor_fifo.sv','sim/tb_common.svh','python/t510_task_status.py',
           'scripts/t510_timing_integrity_check.py'}|{'sim/'+n+'.sv' for n in gate.CASES}
    manifest={}
    for name in files:
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('// frozen '+name+'\n')
        manifest[name]=hashlib.sha256(p.read_bytes()).hexdigest()
    steps=[{'name':'compile','returncode':0}]
    (out/'compile.log').write_text('compile completed\n')
    for name,marker in gate.CASES.items():
        for suffix in ('-elaborate','-simulate'):
            step=name+suffix;steps.append({'name':step,'returncode':0})
            (out/(step+'.log')).write_text(marker+'\n' if suffix=='-simulate' else 'elaborated\n')
    (out/'sources.json').write_text(json.dumps(manifest))
    result={'status':'PASS','science_qualified':False,'steps':steps}
    (out/'result.json').write_text(json.dumps(result))
    return root,out,result


def test_complete_structural_proof_remains_diagnostic_only(tmp_path,monkeypatch):
    _,out,_=proof(tmp_path,monkeypatch);result=gate.check(out)
    assert result['structural_checks']==len(gate.CASES)
    for key in ('real_xfft_executed','numeric_qualified','science_qualified','release_qualified'):
        assert result[key] is False


@pytest.mark.parametrize('damage',('missing-step','step-failed','wrong-marker','source-change','new-rtl','source-omitted','false-science','bad-status'))
def test_incomplete_stale_or_mislabelled_proof_is_rejected(tmp_path,monkeypatch,damage):
    root,out,result=proof(tmp_path,monkeypatch)
    if damage=='missing-step':result['steps'].pop()
    if damage=='step-failed':result['steps'][-1]['returncode']=1
    if damage=='wrong-marker':(out/(next(iter(gate.CASES))+'-simulate.log')).write_text('PASS another test\n')
    if damage=='source-change':(root/'rtl/test.sv').write_text('// changed\n')
    if damage=='new-rtl':(root/'rtl/unverified.sv').write_text('// new\n')
    if damage=='source-omitted':
        p=out/'sources.json';data=json.loads(p.read_text());data.pop('rtl/test.sv');p.write_text(json.dumps(data))
    if damage=='false-science':result['science_qualified']=True
    if damage=='bad-status':result['status']='CANCELLED'
    (out/'result.json').write_text(json.dumps(result))
    with pytest.raises(ValueError):gate.check(out)
