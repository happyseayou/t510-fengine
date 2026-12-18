"""Science transaction tests with an asynchronous, fault-injectable MMIO peer.

The fake implements mailbox acknowledgments and queue CRCs independently; it
does not stub the functions under test or require PYNQ, services or hardware.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from python import t510_science_control as control
from python.t510_core_contract import CURRENT_CORE_VERSION

S, C = control.SOURCE, control.CAPTURE


class FakeMMIO:
    def __init__(self):
        self.values = {0: CURRENT_CORE_VERSION, 0x10: 7, S: 0x53524332, C: 0x43415031,
                       0xec24: 0x534d4432, S+0x14: 777, S+0x10: 3}
        self.live = {S+8: 65, S+12: 0, S+0xd8: (512<<4)|3, S+0xb4: 1,
                     S+0x3c: 20_000_000, S+0x50: 1_000_000, S+0x78: 40, S+0x7c: 0x544f4e31}
        self.snapshot = dict(self.live)
        self.writes = []
        self.events = []
        self.pending = None
        self.busy_reads = 0
        self.ack = 0
        self.ack_stuck = False
        self.reject_commands = set()
        self.capture_reject = False
        self.capture_number = 0
        self.prewarm_fault = 0
        self.prewarm_history_snapshots = 0
        self.prewarm_history_active = False

    def put64(self, mapping, address, value):
        value &= (1<<64)-1
        mapping[address] = value & 0xffffffff
        mapping[address+4] = value >> 32

    def get64(self, mapping, address):
        return mapping.get(address, 0) | mapping.get(address+4, 0)<<32

    def _finish_source(self):
        command = self.pending
        self.snapshot = dict(self.live)  # hardware snapshots pre-command state
        self.pending = None
        if command in self.reject_commands:
            self.live[S+12] += 1
        elif command == 1:
            flags = self.values.get(S+0x10, 0)
            self.prewarm_history_active = bool(self.prewarm_history_snapshots)
            self.live[S+8] = (flags & 1)|self.prewarm_fault|(0 if self.prewarm_fault else 128 if self.prewarm_history_snapshots else 64)
            self.live[S+0xd8] = (self.values.get(S+0x14, 0)<<4)|(flags&15)
            self.put64(self.live, S+0xb4, self.get64(self.values, S+0x18))
            self.put64(self.live, S+0xcc, 0)
            self.live[S+0x3c]=self.values.get(S+0x3c,20000000)
        elif command == 2:
            self.live[S+8] = 0
        elif command == 128:
            self.live[S+8] |= 1024
        elif command == 256:
            self.live[S+8] &= ~1024
        elif command == 8:
            target = self.get64(self.values, S+0x20)
            self.put64(self.live, S+0xbc, target)
            self.put64(self.live, S+0xac, target-self.get64(self.live, S+0xc4))
        elif command == 32:
            self.live[S+8] |= 512
        elif command == 64:
            self.live[S+8] &= ~512
        elif command == 16:
            self.put64(self.live, S+0xc4, self.get64(self.values, S+0x28))
            self.put64(self.live, S+0xcc, self.get64(self.values, S+0x30))
            self.live[S+0xd4] = self.values.get(S+0x38, 0)
            self.live[S+8] |= 32
        elif command == 4 and self.prewarm_history_active:
            self.prewarm_history_snapshots -= 1
            if not self.prewarm_history_snapshots:
                self.live[S+8]=(self.live[S+8]&~128)|64
                self.prewarm_history_active=False
        if not self.ack_stuck:
            self.ack ^= 2
        self.events.append(("source-complete", command))

    def read(self, address):
        if address == S+4:
            if self.busy_reads:
                self.busy_reads -= 1
                answer = self.ack|1
                if not self.busy_reads:
                    self._finish_source()
                return answer
            return self.ack
        if address in self.snapshot:
            return self.snapshot[address]
        if address in (C+32, C+36):
            index = self.values.get(C+28, 0)
            iq = [(-32768,32767),(-7,9),(0,-1),(13,-17)][index%4]
            return (iq[0]&65535)|((iq[1]&65535)<<16)
        return self.values.get(address, 0)

    def write(self, address, value):
        value = int(value)&0xffffffff
        self.writes.append((address,value))
        if address == S+4:
            if self.busy_reads:
                self.live[S+12] += 1
                self.events.append(("write-while-busy", value))
                return
            self.pending = value
            self.busy_reads = 2
            return
        if address == C+4 and value == 1:
            if self.capture_reject:
                self.values[C+12] = self.values.get(C+12,0)+1
                return
            self.capture_number += 1
            self.values[C+8] = 2
            self.values[C+56] = self.values[C+60] = self.values[C+24]
            self.put64(self.values,C+40,10000+5000*self.capture_number)
            self.put64(self.values,C+48,10128+5000*self.capture_number)
            return
        self.values[address] = value


class FakeCore:
    regs = SimpleNamespace(BOARD_ID=0x10)

    def __init__(self):
        self.ctrl = FakeMMIO()
        self.legacy_epoch = 3
        self.stopped = False
        self.bitstream_identity="a"*64
        self.wiring_id="fixture-wiring"

    def read_status(self):
        return dict(core_version=CURRENT_CORE_VERSION,board_id=7,sync_config=1,
                    sysref_pl_edge_count=1,sysref_adc_edge_count=1,sysref_dac_edge_count=1,
                    rfdc_active_mask=255,dac_phase_epoch=self.legacy_epoch,science_sample_rate_mode=0)

    def read_scheduled_sync_status(self):
        return {"mts_result_id":"44"}

    def read_rfdc_mixer_frequencies(self):
        return dict(available=True,mixers=[dict(kind=k,tile=tile,block=block,frequency_mhz=-200.0 if k=='adc' else 200.0)
                    for k in ('adc','dac') for tile in range(4) for block in ((0,1) if k=='adc' else (0,2))])

    def stop(self):
        self.stopped = True


def envelope(operation="op-1"):
    return dict(owner_id="test-controller",owner_generation="1",operation_id=operation,
                observation_id="observation-1",expected_board_id=7,session_id="1")


class ScienceControlTransactions(unittest.TestCase):
    def test_retired_joint_writes_never_touch_hardware_or_create_journals(self):
        for version in (0x10038, 0x10039, CURRENT_CORE_VERSION):
            self.mmio.values[0] = version
            for action in ('tracking-load', 'tracking-commit', 'tracking-cancel', 'source-configure'):
                with self.assertRaisesRegex(RuntimeError, 'retired joint control'):
                    control.execute(self.core, self.journal, action, {})
                self.assertFalse(self.mmio.writes)
                self.assertFalse(self.journal.exists())

    def test_old_core_cannot_execute_timing_writes(self):
        self.mmio.values[0] = 0x10039
        with self.assertRaisesRegex(RuntimeError, 'requires current core3a'):
            control.execute(self.core, self.journal, 'timing-marker', envelope())
        self.assertFalse(self.mmio.writes)
        self.assertFalse(self.journal.exists())

    def test_prewarm_fault_preserves_diagnostics_without_reconfiguration(self):
        self.mmio.live[S+8] = 273
        with self.assertRaises(control.ScienceVerificationError) as failure:
            control.require_source_prewarm(self.core, '1')
        self.assertEqual(failure.exception.diagnostics['status'], 273)
        self.assert_no_source_mutation()

    def test_prewarm_waits_for_actual_history_without_reconfiguration(self):
        self.mmio.prewarm_history_active = True
        self.mmio.prewarm_history_snapshots = 3
        self.mmio.live[S+8] = 129
        self.assertEqual(control.require_source_prewarm(self.core, '1')['status'], 65)
        self.assert_no_source_mutation()

    def test_output_gate_requires_owner_epoch_and_post_ack_readback(self):
        from python import t510_independent_control as independent
        owner = dict(owner_id='hub', owner_generation='1', observation_id='obs', session_id='1')
        body = dict(owner, operation_id='open', expected_board_id=7, expected_source_epoch='1', enabled=True)
        def switch(**changes):
            return independent.execute(self.core, self.journal, 'source', 'output', dict(body, **changes))
        with self.assertRaises(RuntimeError):
            switch()
        control.save(self.journal, dict(owner=owner, state='READY', operations={}))
        with self.assertRaises(ValueError):
            switch(expected_source_epoch='2')
        with self.assertRaises(ValueError):
            switch(enabled=1)
        with self.assertRaises(RuntimeError):
            switch(owner_id='other')
        self.assertFalse(self.mmio.writes)
        self.mmio.values[S] = 0x53524331
        with self.assertRaisesRegex(RuntimeError, 'aperture'):
            switch()
        self.assertFalse(self.mmio.writes)
        self.mmio.values[S] = control.SOURCE_FORMAT
        opened = switch()
        self.assertTrue(opened['source']['output_enabled'])
        # Successful timing captures share this source journal.
        control.save(self.journal, dict(control.load(self.journal), state='VERIFIED'))
        self.assertFalse(switch(operation_id='close', enabled=False)['source']['output_enabled'])
        self.assertEqual(switch(), opened)
        self.assertFalse(control.source_status(self.core)['output_enabled'])
        self.assertEqual([v for a,v in self.mmio.writes if v!=4], [128,256])
        with patch.object(control, 'source_command', return_value=control.source_status(self.core)):
            with self.assertRaisesRegex(RuntimeError, 'readback mismatch'):
                switch(operation_id='unconfirmed')
        self.assertEqual(control.load(self.journal)['state'], 'UNKNOWN')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Path(self.temp.name)/"transactions.json"
        self.core = FakeCore()
        self.mmio = self.core.ctrl
        self.sleep = patch.object(control.time,"sleep",return_value=None)
        self.sleep.start()
        self.addCleanup(self.sleep.stop)


    def test_marker_commands_are_epoch_checked_and_idempotent(self):
        body=dict(envelope(),enabled=True,expected_source_epoch="1")
        result=control.execute(self.core,self.journal,'timing-marker',body)
        self.assertTrue(result['marker_active'])
        mutations=[w for w in self.mmio.writes if w != (S+4,4)]
        control.execute(self.core,self.journal,'timing-marker',body)
        self.assertEqual(mutations,[w for w in self.mmio.writes if w != (S+4,4)])
        off=dict(body,operation_id='off',enabled=False)
        self.assertFalse(control.execute(self.core,self.journal,'timing-marker',off)['marker_active'])

    def assert_no_source_mutation(self):
        self.assertFalse([(a,v) for a,v in self.mmio.writes if a==S+4 and v!=4])

    def assert_unknown(self):
        state=control.load(self.journal)
        self.assertEqual(state["state"],"UNKNOWN")
        self.assertEqual(state["operations"]["op-1"]["state"],"UNKNOWN")

    def test_snapshot_drains_existing_busy_and_reads_actual_not_shadow(self):
        self.mmio.pending=4;self.mmio.busy_reads=3
        self.mmio.put64(self.mmio.live,S+0xc4,-128)
        result=control.source_status(self.core)
        self.assertEqual(result["rms_adu"],512)
        self.assertEqual(result["flags"],3)
        self.assertEqual(result["source_to_adc_ticks"],"-128")
        self.assertEqual(result["errors"],0)
        self.assertNotIn("write-while-busy",[kind for kind,_ in self.mmio.events])
        self.assertEqual(self.mmio.writes,[(S+4,4)])

    def test_snapshot_requires_new_ack_even_when_busy_clears(self):
        self.mmio.ack_stuck=True
        ticks=iter(i*.25 for i in range(100))
        with patch.object(control.time,"monotonic",side_effect=lambda:next(ticks)):
            with self.assertRaisesRegex(RuntimeError,"acknowledgment timeout"):
                control.source_status(self.core)

    def test_source_command_rejection_survives_precommand_snapshot(self):
        self.mmio.reject_commands.add(16)
        with self.assertRaisesRegex(RuntimeError,"rejected command"):
            control.source_command(self.core,16)
        self.assertEqual(control.source_status(self.core)["errors"],1)


    def test_capture_busy_cannot_be_renamed_as_a_new_capture(self):
        self.mmio.values[C+8]=1
        with self.assertRaisesRegex(RuntimeError,"capture still busy"):
            control.execute(self.core,self.journal,"timing-capture",dict(envelope(),channels=[0],samples=4))
        self.assertFalse([(a,v) for a,v in self.mmio.writes if C<=a<C+256])
        self.assertFalse(control.load(self.journal).get("captures"))
        self.assert_unknown()

    def test_capture_rejected_command_cannot_save_old_memory(self):
        self.mmio.capture_reject=True
        with self.assertRaisesRegex(RuntimeError,"capture command rejected"):
            control.execute(self.core,self.journal,"timing-capture",dict(envelope(),channels=[1],samples=4))
        self.assertFalse(control.load(self.journal).get("captures"))
        self.assert_unknown()

    def test_capture_signed_iq_and_saved_sha_match(self):
        result=control.execute(self.core,self.journal,"timing-capture",dict(envelope(),channels=[0,7],samples=4))
        self.assertEqual(result["channels"][0]["dac_iq"][0],[-32768,32767])
        self.assertEqual([v["adc"] for v in result["channels"]],[0,7])
        raw=Path(result["evidence_path"]).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),result["sha256"])

    def test_capture_independent_dac_adc_selection(self):
        result=control.execute(self.core,self.journal,"timing-capture",dict(envelope(),channels=[0],dac_channels=[4],samples=4))
        self.assertEqual((result['channels'][0]['dac'],result['channels'][0]['adc']),(4,0))
        self.assertIn((C+16,4),self.mmio.writes)
        self.assertIn((C+20,0),self.mmio.writes)

    def test_capture_bad_dac_selection_rejected_before_mmio(self):
        for dacs in ([],[8],[True],[4,5]):
            with self.assertRaises(ValueError):
                control.execute(self.core,self.journal,"timing-capture",dict(envelope(),channels=[0],dac_channels=dacs,samples=4))
        self.assertFalse([(a,v) for a,v in self.mmio.writes if C<=a<C+256])


    def fixtures(self):
        from python.t510_science_source import prbs15
        bits,_=prbs15(2000);n=np.arange(14000)
        z=(2*np.asarray(bits)[n//8]-1)*1000*np.exp(2j*np.pi*n/16)
        signal=np.rint(np.column_stack((z.real,z.imag))).astype(np.int16).tolist()
        identity=control.chain_identity(self.core)
        captures=[]
        for number,start in enumerate((512,4096)):
            row=dict(adc=0,dac_sample0=str(10000+start),adc_sample0=str(10100+start),
                     dac_iq=signal[start:start+4096],adc_iq=signal[start-28:start-28+4096])
            captures.append(dict(capture_id=f"capture-{number}",kind="phase_coded_tone",marker_id=control.MARKER_ID,iq_mode=0,
                                 source_epoch="1",chain_identity=identity,channels=[row]))
        return captures

    def save_captures(self,captures):
        state=dict(owner=None,operations={},state="VERIFIED",captures={})
        for capture in captures:
            path=Path(self.temp.name)/(capture["capture_id"]+".json")
            control.save(path,capture)
            state["captures"][capture["capture_id"]]=dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        control.save(self.journal,state)
        return dict(envelope(),capture_ids=[c["capture_id"] for c in captures],expected_source_epoch="1")

    def test_time_mapping_rejects_pure_tone_and_short_marker_windows(self):
        from python.t510_time_mapping import qualify
        for short in (False,True):
            captures=self.fixtures()
            if short:
                for c in captures:
                    c['channels'][0]['dac_iq']=c['channels'][0]['dac_iq'][:1024]
                    c['channels'][0]['adc_iq']=c['channels'][0]['adc_iq'][:1024]
            else:
                for c in captures:c['kind']='tone'
            with self.assertRaises(ValueError):qualify(captures,control.chain_identity(self.core))

    def test_time_mapping_rejects_repeated_windows_despite_distinct_ids(self):
        captures=self.fixtures()
        captures[1]["channels"]=deepcopy(captures[0]["channels"])
        body=self.save_captures(captures)
        with self.assertRaisesRegex(ValueError,"distinct DAC and ADC"):
            control.execute(self.core,self.journal,"timing-qualify",body)
        self.assert_no_source_mutation()
        state=control.load(self.journal)
        self.assertEqual(state['state'],'VERIFIED')
        self.assertEqual(state['operations']['op-1']['state'],'REJECTED')
        self.assertFalse(state['operations']['op-1']['result']['mapping_install_started'])

    def test_weak_timing_fit_is_rejected_without_poisoning_the_source_or_replaying(self):
        captures=self.fixtures()
        rng=np.random.default_rng(510)
        for capture in captures:
            capture['channels'][0]['adc_iq']=rng.integers(-1000,1000,(4096,2)).tolist()
        body=self.save_captures(captures)
        before=control.source_status(self.core)
        with self.assertRaisesRegex(control.TimingQualificationRejected,'weak or ambiguous'):
            control.execute(self.core,self.journal,'timing-qualify',body)
        record=control.load(self.journal)['operations']['op-1']
        self.assertEqual(record['state'],'REJECTED')
        self.assertEqual(record['result']['code'],'TIMING_QUALIFICATION_REJECTED')
        self.assertEqual(control.load(self.journal)['state'],'VERIFIED')
        self.assertEqual(control.source_status(self.core)['time_mapping_id'],before['time_mapping_id'])
        self.assert_no_source_mutation()
        saved=self.journal.read_bytes();writes=list(self.mmio.writes)
        with self.assertRaises(control.TimingQualificationRejected):
            control.execute(self.core,self.journal,'timing-qualify',body)
        self.assertEqual(self.journal.read_bytes(),saved)
        self.assert_no_source_mutation()
        self.assertFalse([w for w in self.mmio.writes[len(writes):] if w!=(S+4,4)])
        # A new, explicitly requested diagnostic is admitted after rejection.
        control.execute(self.core,self.journal,'timing-marker',dict(envelope('next'),enabled=True,expected_source_epoch='1'))

    def test_mapping_install_rejection_and_snapshot_failure_still_require_reconciliation(self):
        for stage in ('install','snapshot'):
            with self.subTest(stage=stage):
                self.mmio.reject_commands.clear()
                body=self.save_captures(self.fixtures())
                if stage=='install':
                    self.mmio.reject_commands.add(16)
                    with self.assertRaisesRegex(RuntimeError,'rejected command'):
                        control.execute(self.core,self.journal,'timing-qualify',body)
                else:
                    with patch.object(control,'source_clock_snapshot',side_effect=RuntimeError('snapshot acknowledgement timeout')):
                        with self.assertRaisesRegex(RuntimeError,'snapshot acknowledgement timeout'):
                            control.execute(self.core,self.journal,'timing-qualify',body)
                self.assert_unknown()

    def test_time_mapping_corrupted_capture_sha_is_rejected_before_install(self):
        body=self.save_captures(self.fixtures())
        state=control.load(self.journal)
        Path(state["captures"]["capture-0"]["path"]).write_text("{}")
        with self.assertRaisesRegex(RuntimeError,"SHA256 mismatch"):
            control.execute(self.core,self.journal,"timing-qualify",body)
        self.assert_no_source_mutation()
        self.assert_unknown()

    def test_distinct_capture_windows_qualify_and_install_without_epoch_reset(self):
        body=self.save_captures(self.fixtures())
        result=control.execute(self.core,self.journal,"timing-qualify",body)
        self.assertEqual(result["mapping"]["source_to_adc_ticks"],"128")
        self.assertEqual(result["source"]["source_epoch"],"1")
        self.assertFalse(result["visibility_baseline_transferred"])
        self.assertEqual([v for a,v in self.mmio.writes if a==S+4 and v!=4],[16])

    def mapping_state(self):
        mapping=dict(time_mapping_id="123",source_to_adc_ticks="128",uncertainty_ticks=2,
                     format=control.MAPPING_FORMAT,correlation_basis=control.CORRELATION_BASIS,
                     chain_identity=control.chain_identity(self.core),source_epoch="1",
                     boot_id=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                     source_clock_anchor=dict(format=control.SOURCE_CLOCK_ANCHOR,
                                              raw_sample0="1000",host_start_ns="100000000",
                                              host_end_ns="100000000"),
                     qualified_source_raw_sample0="1000",qualified_monotonic_ns="100000000")
        state=dict(owner=None,operations={},state="VERIFIED",time_mappings={"123":mapping})
        return state,mapping,dict(envelope(),time_mapping_id="123",expected_source_epoch="1")

    def test_time_map_cannot_be_reused_across_boot_chain_or_counter_reset(self):
        for reason in ("boot","chain","counter","basis"):
            with self.subTest(reason=reason):
                self.mmio.writes.clear()
                state,mapping,body=self.mapping_state()
                if reason=="boot":mapping["boot_id"]="old-boot"
                if reason=="chain":mapping["chain_identity"]["dac_phase_epoch"]-=1
                if reason=="basis":mapping["format"]="T510_TIME_MAPPING_V2"
                self.mmio.put64(self.mmio.live,S+0x50,500 if reason=="counter" else 320001000)
                control.save(self.journal,state)
                with patch.object(control.time,"monotonic_ns",return_value=1100000000):
                    with self.assertRaisesRegex(RuntimeError,"changed|continuity"):
                        control.execute(self.core,self.journal,"timing-reuse",body)
                self.assert_no_source_mutation()

    def test_qualifying_anchors_the_counter_after_expensive_independent_work(self):
        body=self.save_captures(self.fixtures())
        original=control.chain_identity
        def slow_chain(*args):
            # Emulate fitting/readback work consuming 2 s of data time.
            self.mmio.put64(self.mmio.live,S+0x50,641000000)
            return original(*args)
        with patch.object(control,'chain_identity',side_effect=slow_chain),patch.object(control.time,'monotonic_ns',side_effect=[3000000000,3001000000]):
            result=control.execute(self.core,self.journal,'timing-qualify',body)
        anchor=result['mapping']['source_clock_anchor']
        self.assertEqual(anchor['raw_sample0'],'641000000')
        self.assertEqual(anchor['host_start_ns'],'3000000000')
        self.assertEqual(anchor['host_end_ns'],'3001000000')

    def test_reuse_samples_counter_and_host_time_together_after_slow_readback(self):
        state,mapping,body=self.mapping_state()
        control.save(self.journal,state)
        original=control.chain_identity
        def slow_chain(*args):
            self.mmio.put64(self.mmio.live,S+0x50,960001000)
            return original(*args)
        with patch.object(control,'chain_identity',side_effect=slow_chain),patch.object(control.time,'monotonic_ns',side_effect=[3100000000,3100000000]):
            result=control.execute(self.core,self.journal,'timing-reuse',body)
        self.assertEqual(result['counter_continuity']['counter_elapsed_seconds'],3.)
        self.assertEqual(result['counter_continuity']['host_elapsed_min_seconds'],3.)
        self.assertFalse(result['visibility_baseline_transferred'])

    def test_clock_contract_rejects_old_unpaired_anchors_and_unbounded_samples(self):
        state,mapping,body=self.mapping_state()
        mapping.pop('source_clock_anchor');control.save(self.journal,state)
        with self.assertRaisesRegex(RuntimeError,'anchor contract changed'):
            control.execute(self.core,self.journal,'timing-reuse',body)
        self.assert_no_source_mutation()
        with patch.object(control.time,'monotonic_ns',side_effect=[0,100000001]):
            with self.assertRaisesRegex(control.ScienceVerificationError,'unbounded'):
                control.source_clock_snapshot(self.core)

    def test_real_counter_rate_or_reset_errors_are_still_rejected(self):
        _,mapping,_=self.mapping_state()
        for ticks,start,end in [(500,1100000000,1100000000),
                                (160001000,1100000000,1100000000),
                                (320001000,0,0),
                                (320001000,1100000000,1300000000)]:
            with self.assertRaises(control.ScienceVerificationError):
                control.verify_source_clock_continuity(mapping,dict(
                    raw_sample0=str(ticks),host_start_ns=str(start),host_end_ns=str(end)))


if __name__=="__main__":
    unittest.main()
