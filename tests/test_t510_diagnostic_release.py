import hashlib
import json
import pytest
from scripts.t510_current_release import validate_current_release


def fixture(tmp_path):
    from tests.test_t510_catalog import _catalog
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    bit=tmp_path/'current.bit';bit.write_bytes(b'diagnostic-test')
    digest=hashlib.sha256(bit.read_bytes()).hexdigest()
    metadata=json.loads((root/'config/t510/current_release.json').read_text())
    metadata.update(bitstream_sha256=digest,publication_scope='diagnostic_only')
    catalog=_catalog();catalog['diagnostic_only']=True;entry=catalog['bitstreams'][0];entry['sha256']=digest
    metadata.update(core_version=entry["core_version"],spec_header_version=8)
    cycle={'rfdc_reset':2,'overlay_reload':2,'lmk_reload':2,'passed':6}
    entry['mts_qualifications']['external_10mhz']={
        'status':'commissioning','mts_adc_target_latency':492,'mts_dac_target_latency':-1,
        'campaign':{'discovery':dict(cycle),'fixed':dict(cycle),'frozen_fixed_targets':{'adc':492,'dac':-1},'evidence_sha256':'1'*64}}
    review={'status':'PHYSICAL_REVIEW_PASS','physical_sources_match_submission':True,
        'bitstream_sha256':digest,'structural_checks':11,'numeric_qualified':False,'science_qualified':False,'release_qualified':False}
    paths=[tmp_path/name for name in ('metadata.json','catalog.json','review.json')]
    return bit,paths,[metadata,catalog,review]


def validate(bit,paths,objects,diagnostic=True):
    for path,value in zip(paths,objects):path.write_text(json.dumps(value))
    return validate_current_release(paths[0],paths[1],bit,diagnostic_review=paths[2] if diagnostic else None)


def test_diagnostic_install_is_explicit_and_does_not_grant_qualification(tmp_path):
    bit,paths,objects=fixture(tmp_path)
    result=validate(bit,paths,objects)
    assert result['diagnostic_only'] and result['qualifications']=={'onboard_tcxo':'pending','external_10mhz':'commissioning'}
    with pytest.raises(ValueError,match='qualified release'):validate(bit,paths,objects,False)


@pytest.mark.parametrize('damage',('sha','scope','catalog','sources','checks','science','onboard','external','counts','target','proof-hash'))
def test_diagnostic_install_rejects_missing_stale_or_promoted_evidence(tmp_path,damage):
    bit,paths,objects=fixture(tmp_path);meta,catalog,review=objects;q=catalog['bitstreams'][0]['mts_qualifications']
    if damage=='sha':review['bitstream_sha256']='f'*64
    if damage=='scope':meta.pop('publication_scope')
    if damage=='catalog':catalog['diagnostic_only']=False
    if damage=='sources':review['physical_sources_match_submission']=False
    if damage=='checks':review['structural_checks']=1
    if damage=='science':review['science_qualified']=True
    if damage=='onboard':q['onboard_tcxo']['status']='qualified'
    if damage=='external':q['external_10mhz']['status']='pending';q['external_10mhz'].pop('campaign')
    if damage=='counts':q['external_10mhz']['campaign']['fixed']['passed']=5
    if damage=='target':q['external_10mhz']['campaign']['frozen_fixed_targets']['adc']=504
    if damage=='proof-hash':q['external_10mhz']['campaign']['evidence_sha256']='0'*64
    with pytest.raises(ValueError):validate(bit,paths,objects)
