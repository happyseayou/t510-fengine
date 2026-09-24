import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from python import t510_gain as gain, t510_hw as hw
from python.t510_fengine import RegisterMap, T510FEngine
from python.t510_scaling import scaling_identity, qmc_settings, manifest_metadata, historical_unit_divisor


def settings():
    return dict(valid=True,channels=[dict(adc=a,time_code=4096,spec_code=4096,
                dsa=dict(Attenuation=0.0,DisableRTS=1)) for a in range(8)])


def core_fixture():
    core = object.__new__(T510FEngine)
    core.regs = r = RegisterMap()
    registers = {r.CORE_VERSION:gain.CORE_VERSION,r.PFB_FFT_SHIFT:0x556}
    for a in range(8):
        registers[r.GAIN_TIME_ACTIVE+4*a] = 4096
        registers[r.GAIN_SPEC_ACTIVE+4*a] = 4096
    def write(address, value):
        registers[address] = value
        if address == r.GAIN_COMMAND and value == 1:
            for a in range(8):
                registers[r.GAIN_TIME_ACTIVE+4*a] = registers[r.GAIN_TIME_SHADOW+4*a]
                registers[r.GAIN_SPEC_ACTIVE+4*a] = registers[r.GAIN_SPEC_SHADOW+4*a]
    core.ctrl = Mock()
    core.ctrl.read.side_effect = lambda a: registers.get(a,0)
    core.ctrl.write.side_effect = write
    core.rfdc = SimpleNamespace(adc_tiles=[SimpleNamespace(blocks=[SimpleNamespace(
        DSA=dict(Attenuation=0.0,DisableRTS=1),QMCSettings=qmc_settings(),UpdateEvent=Mock()) for _ in range(2)]) for _ in range(4)])
    core.read_status = Mock(return_value=dict(core_version=gain.CORE_VERSION,board_id=0,streaming=False,armed=False))
    core.read_scheduled_sync_status = Mock(return_value=dict(armed=False))
    return core, registers


class GainTests(unittest.TestCase):
    def test_quantization_and_validation(self):
        self.assertEqual([gain.gain_code(v) for v in (1/16,1,1.2,16)], [256,4096,4915,65536])
        self.assertEqual(gain.gain_code(1+0.5/4096),4097)
        for value in (True,None,'1',float('nan'),float('inf'),0,16.01):
            with self.assertRaises(ValueError): gain.gain_code(value)
        for rows in ([],[dict(adc=0)],[dict(adc=8,time_gain=1)],
                     [dict(adc=0,time_gain=1)]*2,[dict(adc=0,dsa_db=0.5)],
                     [dict(adc=0,time_gain=1,bad=0)]):
            with self.assertRaises(ValueError): gain.validate_channels(rows)

    def test_rounding_saturation_and_unity(self):
        for sample in range(-32768,32768):
            self.assertEqual(gain.round_saturate(sample,4096),(sample,False))
        for sample,expected in [(1,1),(-1,-1),(3,2),(-3,-2)]:
            self.assertEqual(gain.round_saturate(sample,2048),(expected,False))
        self.assertEqual(gain.round_saturate(-32768,4096),(-32768,False))
        self.assertEqual(gain.round_saturate(-32768,8192),(-32768,True))
        self.assertEqual(gain.round_saturate(32767,8192),(32767,True))
        for acc in (0,32767,32768,-32768,65536,-65536,(1<<38)-1,-(1<<38)):
            expected = (abs(acc)+32768)//65536
            expected = -expected if acc < 0 else expected
            self.assertEqual(gain.round_saturate(acc,4096,16)[0],max(-32768,min(32767,expected)))

    def test_apply_preserves_other_channels_and_paths(self):
        core, _ = core_fixture()
        actual = core.apply_gain_settings([dict(adc=2,spec_gain=1.2,dsa_db=10)])
        self.assertEqual(actual['channels'][2],dict(adc=2,time_code=4096,spec_code=4915,dsa=dict(Attenuation=10.0,DisableRTS=1)))
        self.assertEqual(actual['channels'][:2],settings()['channels'][:2])
        self.assertEqual(actual['channels'][3:],settings()['channels'][3:])
        with patch.dict('sys.modules', {'xrfdc':SimpleNamespace(EVENT_QMC=4)}):
            core.configure_digital_scaling()
        self.assertEqual(core.read_gain_settings(),settings())

    def test_stopped_armed_readback_and_timeout(self):
        core, regs = core_fixture()
        for status in (dict(streaming=True),dict(streaming=False,armed=True)):
            core.read_status.return_value = status
            with self.assertRaisesRegex(RuntimeError,'STOPPED'): core.apply_gain_settings([dict(adc=0,time_gain=2)])
        core.ctrl.write.assert_not_called()
        core.read_status.return_value=dict(streaming=False)
        core.read_scheduled_sync_status.return_value=dict(armed=True)
        with self.assertRaisesRegex(RuntimeError,'STOPPED'): core.apply_gain_settings([dict(adc=0,time_gain=2)])
        core.read_scheduled_sync_status.return_value=dict(armed=False)
        core.ctrl.write.side_effect = None
        with self.assertRaisesRegex(RuntimeError,'READBACK'): core.apply_gain_settings([dict(adc=0,time_gain=2)])
        regs[core.regs.GAIN_STATUS]=1
        with self.assertRaisesRegex(RuntimeError,'TIMEOUT'): core._wait_gain(1,timeout_s=0)

    def test_v2_identity_and_background_hash(self):
        rows=[dict(tile=a//2,block=a%2,qmc=qmc_settings()) for a in range(8)]
        values=settings(); values['channels'][0]['time_code']=8192
        values['channels'][1]['spec_code']=16384
        identity=scaling_identity(gain.CORE_VERSION,0x556,rows,values)
        self.assertTrue(identity['ok']); manifest_metadata(identity)
        self.assertEqual(identity['time_voltage_gain_by_adc'][0],2*16383/8192)
        self.assertEqual(identity['spec_voltage_gain_by_adc'][1],8*16383/8192)
        self.assertEqual(historical_unit_divisor(identity,'visibility',stream='spec',adc=0,other_adc=1),16*(16383/8192)**2)
        previous=identity['gain_configuration_sha256']
        values['channels'][0]['dsa']['Attenuation']=10
        new=scaling_identity(gain.CORE_VERSION,0x556,rows,values)
        self.assertNotEqual(previous,new['gain_configuration_sha256'])
        self.assertEqual(identity['time_voltage_gain_by_adc'],new['time_voltage_gain_by_adc'])
        bad=copy.deepcopy(new); bad['gain']['channels'][0]['time_code']=0
        with self.assertRaises(ValueError): manifest_metadata(bad)


class GainJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.core,_=core_fixture()
        self.controller=SimpleNamespace(require_core=lambda:self.core)
        for name in ('GAIN_STATE_PATH','OCB1_STATE_PATH','OUTPUT_LOAD_STATE_PATH','RFDC_POWER_STATE_PATH','CLOCK_DIAGNOSTIC_STATE_PATH'):
            p=patch.object(hw,name,Path(self.temp.name)/name);p.start();self.addCleanup(p.stop)
        p=patch.object(hw,'_controller',return_value=self.controller);p.start();self.addCleanup(p.stop)
        hw._write_json_atomic(hw.GAIN_STATE_PATH,dict(state='VALID',settings=settings()))
        self.request=dict(request=dict(expected_board_id=0,receiver_stream_accepting=False,channels=[dict(adc=0,time_gain=2)]))

    def test_success_and_restart_readback_drift(self):
        result=hw._gain_apply(self.request)
        self.assertTrue(result['valid']);self.assertEqual(result['channels'][0]['time_gain'],2)
        self.assertTrue(hw._gain_status({})['valid']) # separate stateless helper/Agent restart
        self.core.rfdc.adc_tiles[0].blocks[0].DSA['Attenuation']=1
        with self.assertRaisesRegex(hw.HelperError,'drifted'): hw._require_gain_start(self.controller)
        self.assertFalse(hw._gain_status({})['valid'])

    def test_failure_latches_and_no_automatic_recovery(self):
        def broken(channels):
            self.assertEqual(json.loads(hw.GAIN_STATE_PATH.read_text())['state'],'APPLYING')
            self.core.rfdc.adc_tiles[0].blocks[0].DSA['Attenuation']=10
            raise RuntimeError('readback failed')
        self.core.apply_gain_settings=broken; self.core.stop=Mock()
        with self.assertRaisesRegex(RuntimeError,'readback'):hw._gain_apply(self.request)
        self.core.stop.assert_called_once()
        self.assertEqual(hw._load_gain_state()['state'],'FAULT')
        with self.assertRaises(hw.HelperError):hw._require_gain_start(self.controller)
        self.assertEqual(self.core.rfdc.adc_tiles[0].blocks[0].DSA['Attenuation'],10)

    def test_killed_helper_journal_and_quiescence(self):
        hw._write_json_atomic(hw.GAIN_STATE_PATH,dict(state='APPLYING',settings=settings()))
        with self.assertRaises(hw.HelperError):hw._require_gain_start(self.controller)
        self.request['request']['receiver_stream_accepting']=True
        with self.assertRaisesRegex(hw.HelperError,'stop and disarm'):hw._gain_apply(self.request)
        self.core.ctrl.write.assert_not_called()


class GainDispatchTests(unittest.TestCase):
    def test_agent_helper_dispatches_gain_commands(self):
        self.assertIs(hw.COMMANDS['gain-status'], hw._gain_status)
        self.assertIs(hw.COMMANDS['gain-apply'], hw._gain_apply)

if __name__=='__main__':unittest.main()
