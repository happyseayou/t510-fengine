import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from python import t510_control, t510_core_contract as contract, t510_correction, t510_gain
from python.t510_fengine import T510FEngine, RegisterMap
from python.t510_scaling import scaling_identity, qmc_settings
from scripts import t510_runtime_identity as gate

ROOT = Path(__file__).resolve().parents[1]


def test_current_artifact_matches_isolated_python_and_watchdog_defaults():
    meta = json.loads((ROOT / 'config/t510/current_release.json').read_text())
    candidate = json.loads((ROOT / 'config/t510/current_build.json').read_text())
    if meta['core_version'] != candidate['target_core_version']:
        with pytest.raises(ValueError, match='current identity'):
            gate.check(ROOT, meta)
    elif meta['spec_header_version'] != candidate['spec_header_version']:
        with pytest.raises(ValueError, match="SPEC header"):
            gate.check(ROOT, meta)
    meta = dict(candidate, core_version=candidate['target_core_version'])
    result = gate.check(ROOT, meta)
    assert result['status'] == 'PASS'
    assert set(result['versions'].values()) == {0x1003b}
    assert result['spec'] == {'version': 8, 'header_bytes': 256}
    for key, value in (('core_version', '0x00010039'), ('spec_header_bytes', 192)):
        with pytest.raises(ValueError):
            gate.check(ROOT, dict(meta, **{key: value}))


@pytest.mark.parametrize('version,packet_version,header', [(0x10038,4,160),(0x10039,5,192),(0x1003a,7,256),(0x1003b,8,256)])
def test_supported_header_and_gain_identities_preserve_exact_scale(version, packet_version, header):
    assert contract.spec_contract(version) == {'version': packet_version, 'header_bytes': header}
    rows = [dict(tile=t, block=b, qmc=qmc_settings()) for t in range(4) for b in range(2)]
    gains = {'valid':True,'channels':[dict(adc=a,time_code=4096,spec_code=4096,dsa={'Attenuation':6.0,'DisableRTS':1}) for a in range(8)]}
    actual = scaling_identity(version, 0x556, rows, gains)
    current = scaling_identity(contract.CURRENT_CORE_VERSION, 0x556, rows, gains)
    assert actual['ok'] and current['ok']
    assert {k:v for k,v in actual.items() if k!='core_version'} == {k:v for k,v in current.items() if k!='core_version'}
    core = object.__new__(T510FEngine);core.regs=RegisterMap();core.ctrl=Mock()
    core.ctrl.read.side_effect=lambda address:version if address==core.regs.CORE_VERSION else 0
    core.rfdc=SimpleNamespace(adc_tiles=[SimpleNamespace(blocks=[SimpleNamespace(DSA=gains['channels'][2*t+b]['dsa']) for b in range(2)]) for t in range(4)])
    if version == contract.CURRENT_CORE_VERSION:
        assert len(core.read_gain_settings()['channels'])==8
    else:
        with pytest.raises(RuntimeError, match='GAIN_UNSUPPORTED_CORE'):
            core.read_gain_settings()


@pytest.mark.parametrize('version', [0,0x1003c,0x10040])
def test_unknown_current_header_never_defaults_to_an_old_format(version):
    with pytest.raises(ValueError):contract.spec_contract(version)


def test_controller_default_connects_new_core_and_rejects_wrong_identity():
    core=Mock();core.read_status.return_value={'core_version':0x1003b}
    with patch.object(t510_control,'T510FEngine',return_value=core):
        controller=t510_control.FEngineController('/not-loaded.bit')
        assert controller.connect(download=False)['core_version']==0x1003b
        core.read_status.return_value={'core_version':0x10039}
        with pytest.raises(RuntimeError,match='CORE_VERSION mismatch'):
            controller.connect(download=False)


def test_only_current_gain_and_correction_writes_are_supported():
    assert contract.GAIN_CORE_VERSIONS == contract.CORRECTION_CORE_VERSIONS == (contract.CURRENT_CORE_VERSION,)
    assert t510_gain.CORE_VERSION==t510_correction.CORE_VERSION==contract.CURRENT_CORE_VERSION


def test_packaged_internal_imports_must_be_closed(tmp_path):
    p = tmp_path / "python"
    p.mkdir()
    for n in ("t510_independent_control", "t510_session", "t510_time_contract", "t510_routing"):
        (p / (n + ".py")).write_text("")
    (p / "t510_hw.py").write_text("from python import t510_independent_control\n")
    (tmp_path/'config/contracts').mkdir(parents=True)
    (tmp_path/'config/contracts/current.json').write_text('{}')
    gate.validate_python_package(tmp_path)
    (p / "t510_session.py").write_text("from .missing import FORMAT\n")
    with pytest.raises(ValueError, match="requires missing"):
        gate.validate_python_package(tmp_path)
