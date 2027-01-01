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


    def test_stopped_dsa_does_not_commit_digital_gain(self):
        self.request['request']['channels'] = [dict(adc=3, dsa_db=7)]
        self.assertEqual(hw._gain_apply(self.request)['channels'][3]['dsa_db'], 7)
        self.assertEqual([c.args for c in self.core.ctrl.write.call_args_list],
                         [(self.core.regs.GAIN_COMMAND, 2)])

    def test_noop_gain_and_scheduled_fence(self):
        self.request['request']['channels'] = [dict(adc=1, spec_gain=1, dsa_db=0)]
        before = hw.GAIN_STATE_PATH.read_bytes()
        self.assertFalse(hw._gain_apply(self.request)['changed'])
        self.assertEqual(hw.GAIN_STATE_PATH.read_bytes(), before)
        # The counters can still be snapshotted, but never commit a bank.
        self.assertEqual([c.args for c in self.core.ctrl.write.call_args_list],
                         [(self.core.regs.GAIN_COMMAND, 2)])
        self.core.read_scheduled_sync_status.return_value = dict(prepared=True)
        with self.assertRaises(hw.HelperError):
            hw._gain_apply(self.request)

    def online(self):
        from python import t510_independent_control as independent
        from python import t510_science_control as journal
        from uuid import uuid4
        def patched(obj, key, **kwargs):
            p = patch.object(obj, key, **kwargs)
            self.addCleanup(p.stop)
            return p.start()
        patched(hw, 'CORRECTION_STATE_PATH', new=Path(self.temp.name)/'correction.json')
        self.owner = dict(owner_id='hub', owner_generation='1', observation_id='obs')
        self.op = str(uuid4())
        journal.save(hw._science_path(), dict(owner=self.owner, state='VERIFIED'))
        journal.save(hw._independent_path('receiver'), dict(
            owner=dict(self.owner, session_id='83'), state='READY'))
        self.core.read_status.return_value.update(streaming=True, rfdc_adc_valid=True)
        epoch = 2**60
        self.core.read_scheduled_sync_status.return_value = dict(
            selected=True, streaming=True, epoch_valid=True, error=False, ref_locked=True,
            pps_recent=True, rfdc_ready=True, mts_result_valid=True, active_generation=2,
            actual_epoch_raw_sample0=epoch)
        self.rx = patched(independent, 'status', return_value=dict(
            active=True, expired=False, time_invalid=False, cancelled=False, errors=0,
            session_id='83', time_mapping_id='74'))
        patched(independent, 'time_context', return_value=dict(
            valid=True, busy=False, errors=0, receive_session_id='83', time_mapping_id='74'))
        self.ticks = patched(independent, 'pps_status', side_effect=[
            dict(adc_sample0=str(epoch+t), sample0_rate_hz=320000000, recent=True,
                 reference_locked=True) for t in (100, 800)])
        self.write = patched(self.core, 'write_dsa_changes', wraps=self.core.write_dsa_changes)
        return dict(science_context=dict(self.owner, operation_id=self.op), request=dict(
            expected_board_id=0, session_id='83', receiver_isolated=True,
            expected_configuration_sha256=gain.configuration_hash(settings()),
            channels=[dict(adc=7, dsa_db=13), dict(adc=1, dsa_db=0)]))

    def test_dsa_uses_raw_clock_and_exact_receipt(self):
        request = self.online()
        result = hw._science_dispatch('dsa-apply', request)
        self.assertEqual(result['changed_adc_mask'], 128)
        self.assertEqual(result['channels'][7]['dsa_db'], 13)
        self.assertEqual((result['before_sample0'], result['after_sample0']), ('100','800'))
        self.assertIsNone(result['effective_sample0'])
        self.assertFalse(result['settling_verified'])
        self.assertTrue(result['valid'])
        self.assertEqual([c.args for c in self.core.ctrl.write.call_args_list],
                         [(self.core.regs.GAIN_COMMAND, 2)])
        self.assertEqual(hw._science_dispatch('dsa-apply', request), result)
        self.write.assert_called_once()
        receipt = hw._science_operation_status(dict(request=dict(operation_id=self.op)))
        self.assertEqual(receipt['state'], 'DONE')
        self.assertEqual(receipt['result'], result)
        self.assertEqual(result['configuration_sha256'], hw._gain_status({})['configuration_sha256'])
        request['request']['channels'][0]['dsa_db'] = 1
        with self.assertRaises(hw.HelperError):
            hw._science_dispatch('dsa-apply', request)
        self.write.assert_called_once()

    def test_dsa_rejects_unsafe_updates_before_mutation(self):
        request = self.online()
        invalid = [
            dict(receiver_isolated=False), dict(session_id='084'), dict(session_id='84'),
            dict(expected_configuration_sha256='stale'), dict(expected_board_id=1),
            dict(channels=[dict(adc=0, dsa_db=1, time_gain=1)]),
            dict(channels=[dict(adc=0, spec_gain=2)]),
            dict(channels=[dict(adc=0, dsa_db=28)]),
        ]
        for changes in invalid:
            with self.subTest(changes=changes), self.assertRaises((hw.HelperError, ValueError)):
                hw._science_dispatch('dsa-apply', dict(request, request=dict(request['request'], **changes)))
        for ctx in (None, dict(request['science_context'], owner_generation='2')):
            with self.assertRaises(hw.HelperError):
                hw._science_dispatch('dsa-apply', dict(request, science_context=ctx))
        self.rx.return_value['expired'] = True
        with self.assertRaises(hw.HelperError):
            hw._science_dispatch('dsa-apply', request)
        self.core.read_status.return_value.update(streaming=False)
        with self.assertRaises(hw.HelperError):
            hw._science_dispatch('dsa-apply', request)
        self.write.assert_not_called()
        self.assertEqual(json.loads(hw._science_path().read_text())['state'], 'VERIFIED')

    def test_dsa_noop_skips_writes(self):
        request = self.online()
        request['request']['channels'][0]['dsa_db'] = 0
        self.assertEqual(hw._science_dispatch('dsa-apply', request)['changed_adc_mask'], 0)
        self.write.assert_not_called()

    def test_dsa_partial_write_is_never_replayed(self):
        request = self.online()
        def partial(before, target):
            self.assertEqual(hw._load_gain_state()['state'], 'APPLYING')
            self.core.rfdc.adc_tiles[3].blocks[1].DSA = target['channels'][7]['dsa']
            raise OSError('injected driver failure')
        self.write.side_effect = partial
        for _ in range(2):
            with self.assertRaises(hw.HelperError):
                hw._science_dispatch('dsa-apply', request)
        self.write.assert_called_once()
        self.assertEqual(hw._load_gain_state()['state'], 'FAULT')
        self.assertFalse(hw._gain_status({})['valid'])
        self.assertEqual(self.core.read_gain_settings()['channels'][7]['dsa']['Attenuation'], 13)

    def test_dsa_latches_unknown_on_time_change(self):
        request = self.online()
        sync = self.core.read_scheduled_sync_status
        sync.side_effect = [sync.return_value, dict(sync.return_value, active_generation=3)]
        with self.assertRaisesRegex(hw.HelperError, 'isolated'):
            hw._science_dispatch('dsa-apply', request)
        self.assertEqual(hw._load_gain_state()['state'], 'FAULT')
        self.assertEqual(hw._science_operation_status(dict(request=dict(operation_id=self.op)))['state'], 'UNKNOWN')
        with self.assertRaises(hw.HelperError):
            hw._science_dispatch('dsa-apply', request)
        self.write.assert_called_once()


class GainDispatchTests(unittest.TestCase):
    def test_agent_helper_dispatches_gain_commands(self):
        self.assertIs(hw.COMMANDS['gain-status'], hw._gain_status)
        self.assertIs(hw.COMMANDS['gain-apply'], hw._gain_apply)

if __name__=='__main__':unittest.main()
