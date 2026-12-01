"""Science transaction tests with an asynchronous, fault-injectable MMIO peer.

The fake implements mailbox acknowledgments and queue CRCs independently; it
does not stub the functions under test or require PYNQ, services or hardware.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

import numpy as np

from python import t510_science_control as control
from python import t510_tracking as tr

S, C = control.SOURCE, control.CAPTURE


class FakeMMIO:
    def __init__(self):
        self.values = {0: tr.CORE_VERSION, 0x10: 7, S: 0x53524331, C: 0x43415031,
                       tr.REGISTER_FORMAT: 0x53434d31, S+0x14: 777, S+0x10: 3}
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
        self.words = []
        self.model_number = 0
        self.staged = 0
        self.partial_model = None
        self.bad_crc_model = None
        self.reject_model = None
        self.capture_reject = False
        self.capture_number = 0
        self.async_arm_fault = False
        self.prefetch_reads = 0
        self.cancel_stuck = False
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
        if address == tr.LOADED:
            return len(self.words)
        if address == tr.ACTUAL_CRC:
            crc = zlib.crc32(struct.pack(f"<{len(self.words)}I", *self.words))&0xffffffff
            return crc ^ int(self.model_number == self.bad_crc_model)
        if address in (tr.F_CONSUMED, tr.SOURCE_CONSUMED) and self.prefetch_reads:
            self.prefetch_reads -= 1
            return 0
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
        if address == tr.DATA:
            if self.model_number != self.partial_model or len(self.words)<143:
                self.words.append(value)
            return
        if address == tr.COMMAND:
            if value == 1:
                self.words = []
                self.model_number += 1
            elif value == 2:
                if self.model_number == self.reject_model:
                    self.values[tr.ERRORS] = self.values.get(tr.ERRORS,0)+1
                else:
                    self.staged += 1
                    self.values[tr.BASE+0x54] = self.staged
                    self.put64(self.values,tr.QUEUED_UNTIL,self.words[8]|self.words[9]<<32)
                    self.put64(self.values,tr.PLAN_TAG,self.words[2]|self.words[3]<<32)
            elif value == 3:
                self.values[tr.PUBLISHED] = self.staged
                self.values[tr.STATUS] = self.values.get(tr.STATUS,0)|1
            elif value == 4:
                self.values[tr.STATUS] = 3
                self.live[S+8] |= 16 if self.async_arm_fault else 2
            elif value == 8:
                self.values[tr.STATUS] = self.values.get(tr.STATUS,0)|32
                if not self.cancel_stuck:
                    self.values[tr.STATUS] &= ~4
                    self.values[tr.BASE+0x78] = 4
                    self.live[S+8] = (self.live[S+8]&~6)|16
            elif value == 16:
                self.values[tr.PUBLISHED] = self.values[tr.F_CONSUMED] = self.values[tr.SOURCE_CONSUMED] = 0
            elif value == 32:
                self.values[tr.BASE+0x7c] = self.values.get(tr.BASE+0x7c,0)+1
                self.values[tr.STATUS] = self.values.get(tr.STATUS,0)|128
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
        return dict(core_version=tr.CORE_VERSION,board_id=7,sync_config=1,
                    sysref_pl_edge_count=1,sysref_adc_edge_count=1,sysref_dac_edge_count=1,
                    rfdc_active_mask=255,dac_phase_epoch=self.legacy_epoch,science_sample_rate_mode=0)

    def read_scheduled_sync_status(self):
        return {"mts_result_id":"44"}

    def read_rfdc_mixer_frequencies(self):
        return dict(available=True,mixers=[dict(kind=k,channel=i,frequency_mhz=200.0)
                                         for k in ("adc","dac") for i in range(8)])

    def stop(self):
        self.stopped = True


def envelope(operation="op-1"):
    return dict(owner_id="test-controller",owner_generation="1",operation_id=operation,
                observation_id="observation-1",expected_board_id=7)


def segment(index=0):
    channels=[dict(adc=i,delay_q48="0",delay_rate_q48="0",phase_u64="0",phase_rate_i64="0") for i in range(8)]
    return dict(segment_id=str(index+1),model_reference_sample0=str(index*tr.SEGMENT_TICKS),
                valid_until_sample0=str((index+1)*tr.SEGMENT_TICKS),source_epoch="1",source_model_id=str(index+1),
                channels=channels,source_channels=deepcopy(channels))


class ScienceControlTransactions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = Path(self.temp.name)/"transactions.json"
        self.core = FakeCore()
        self.mmio = self.core.ctrl
        self.sleep = patch.object(control.time,"sleep",return_value=None)
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def load_body(self, count=1):
        return dict(envelope(),format=tr.FORMAT,plan_tag="77",configuration_crc32=123,
                    sample_rate_msps=320,segments=[segment(i) for i in range(count)])

    def source_body(self):
        return dict(envelope(),kind="tone",rf_center_hz=200000000,rf_frequency_hz=220000000,
                    amplitude_percent=25,wiring_id="fixture-wiring",expected_source_epoch="1")

    def test_marker_commands_are_epoch_checked_and_idempotent(self):
        body=dict(envelope(),enabled=True,expected_source_epoch="1")
        result=control.execute(self.core,self.journal,'timing-marker',body)
        self.assertTrue(result['marker_active'])
        count=len(self.mmio.writes)
        control.execute(self.core,self.journal,'timing-marker',body)
        self.assertEqual(count,len(self.mmio.writes))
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

    def test_successful_load_publishes_once_and_replay_does_not_write(self):
        body=self.load_body(2)
        first=control.execute(self.core,self.journal,"tracking-load",body)
        count=len(self.mmio.writes)
        second=control.execute(self.core,self.journal,"tracking-load",deepcopy(body))
        self.assertEqual(len(self.mmio.writes),count)
        self.assertEqual(self.mmio.values[tr.PUBLISHED],2)
        self.assertEqual(self.mmio.writes.count((tr.COMMAND,3)),1)
        self.assertEqual(first,second,"idempotent operation must return the same public response")

    def test_cancel_releases_owner_after_both_readers_stop_and_replay_is_readonly(self):
        control.execute(self.core,self.journal,'tracking-load',self.load_body())
        body=dict(envelope('cancel'),plan_tag='77')
        result=control.execute(self.core,self.journal,'tracking-cancel',body)
        self.assertEqual(result['state'],'CANCELLED')
        self.assertTrue(self.core.stopped)
        self.assertIsNone(control.load(self.journal)['owner'])
        next_source=dict(self.source_body(),operation_id='next-source',observation_id='observation-2',owner_generation='2')
        control.execute(self.core,self.journal,'source-configure',next_source)
        count=len(self.mmio.writes)
        self.assertEqual(control.execute(self.core,self.journal,'tracking-cancel',body),result)
        self.assertEqual(len(self.mmio.writes),count)
        self.assertEqual(control.load(self.journal)['owner']['observation_id'],'observation-2')

    def test_cancel_missing_cross_clock_ack_keeps_owner_and_unknown_transaction(self):
        control.execute(self.core,self.journal,'tracking-load',self.load_body())
        self.mmio.cancel_stuck=True
        ticks=iter(i*.05 for i in range(1000))
        with patch.object(control.time,'monotonic',side_effect=lambda:next(ticks)):
            with self.assertRaisesRegex(RuntimeError,'both execution clocks'):
                control.execute(self.core,self.journal,'tracking-cancel',dict(envelope('cancel'),plan_tag='77'))
        state=control.load(self.journal)
        self.assertEqual(state['state'],'UNKNOWN')
        self.assertEqual(state['owner']['observation_id'],'observation-1')
        self.assertEqual(state['operations']['cancel']['state'],'UNKNOWN')
        count=len(self.mmio.writes)
        next_source=dict(self.source_body(),operation_id='next-source',observation_id='observation-2')
        with self.assertRaisesRegex(RuntimeError,'another controller'):
            control.execute(self.core,self.journal,'source-configure',next_source)
        self.assertEqual(len(self.mmio.writes),count)

    def test_same_operation_id_with_changed_body_is_rejected_without_write(self):
        body=self.load_body()
        control.execute(self.core,self.journal,"tracking-load",body)
        count=len(self.mmio.writes)
        body["configuration_crc32"]+=1
        with self.assertRaisesRegex(ValueError,"reused"):
            control.execute(self.core,self.journal,"tracking-load",body)
        self.assertEqual(len(self.mmio.writes),count)

    def test_second_partial_model_preserves_staged_evidence_without_publish(self):
        self.mmio.partial_model=2
        with self.assertRaisesRegex(RuntimeError,"rejected/incomplete"):
            control.execute(self.core,self.journal,"tracking-load",self.load_body(2))
        self.assertEqual(self.mmio.staged,1)
        self.assertEqual(len(self.mmio.words),143)
        self.assertNotIn((tr.COMMAND,3),self.mmio.writes)
        self.assert_unknown()
        diagnostics=control.load(self.journal)['operations']['op-1']['diagnostics']
        self.assertEqual(diagnostics['loaded_words'],143)
        self.assertEqual(diagnostics['expected_words'],144)

    def test_crc_error_never_commits_or_publishes_and_unknown_replay_is_readonly(self):
        self.mmio.bad_crc_model=1
        body=self.load_body()
        with self.assertRaisesRegex(RuntimeError,"rejected/incomplete"):
            control.execute(self.core,self.journal,"tracking-load",body)
        self.assertNotIn((tr.COMMAND,2),self.mmio.writes)
        self.assertNotIn((tr.COMMAND,3),self.mmio.writes)
        count=len(self.mmio.writes)
        with self.assertRaisesRegex(RuntimeError,"outcome unknown"):
            control.execute(self.core,self.journal,"tracking-load",body)
        self.assertEqual(len(self.mmio.writes),count)
        self.assert_unknown()

    def test_hardware_rejecting_staged_model_cannot_publish(self):
        self.mmio.reject_model=2
        with self.assertRaisesRegex(RuntimeError,"rejected model segment"):
            control.execute(self.core,self.journal,"tracking-load",self.load_body(2))
        self.assertNotIn((tr.COMMAND,3),self.mmio.writes)
        self.assert_unknown()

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

    def test_unsupported_source_frequency_and_seed_reject_before_mutation(self):
        for field,value in [("rf_frequency_hz",221000000),("rf_center_hz",201000000),
                            ("kind","common_broadband"),("amplitude_percent",50),("bandwidth_hz",100000000)]:
            with self.subTest(field=field):
                body=self.source_body();body[field]=value
                with self.assertRaises(ValueError):
                    control.execute(self.core,self.journal,"source-configure",body)
                self.assertFalse(self.mmio.writes)
                self.assertFalse(self.journal.exists())

    def test_new_source_configuration_uses_new_epoch_and_zeroes_queue(self):
        result=control.execute(self.core,self.journal,"source-configure",self.source_body())
        self.assertEqual(result["source_epoch"],"2")
        self.assertEqual(result["peak_adu"],2048)
        self.assertEqual(result["flags"],9)
        self.assertIn((tr.COMMAND,16),self.mmio.writes)
        self.assertEqual([v for a,v in self.mmio.writes if a==S+4 and v!=4],[1])

    def test_prewarm_fault_never_reports_source_ready_and_keeps_readback(self):
        self.mmio.prewarm_fault=16|256
        with self.assertRaisesRegex(RuntimeError,'prewarm invalid'):
            control.execute(self.core,self.journal,'source-configure',self.source_body())
        self.assert_unknown()
        diagnostic=control.load(self.journal)['operations']['op-1']['diagnostics']
        self.assertEqual(diagnostic['status'],273)
        self.assertEqual(diagnostic['source_epoch'],'2')
        self.assertFalse([v for a,v in self.mmio.writes if a==tr.DATA])

    def test_dead_source_is_rejected_before_first_model_word(self):
        self.mmio.live[S+8]=273
        with self.assertRaisesRegex(RuntimeError,'prewarm invalid'):
            control.execute(self.core,self.journal,'tracking-load',self.load_body())
        self.assertNotIn((tr.COMMAND,1),self.mmio.writes)
        self.assertFalse([v for a,v in self.mmio.writes if a==tr.DATA])
        self.assert_no_source_mutation()

    def test_prewarm_waits_for_valid_output_without_reconfiguring(self):
        self.mmio.prewarm_history_snapshots=3
        result=control.execute(self.core,self.journal,'source-configure',self.source_body())
        self.assertEqual(result['status'],65)
        self.assertFalse(self.mmio.prewarm_history_active)
        self.assertEqual([v for a,v in self.mmio.writes if a==S+4 and v!=4],[1])

    def test_source_reconfiguration_cannot_reset_a_running_science_stream(self):
        with patch.object(self.core,'read_status',return_value={'streaming':True}):
            with self.assertRaisesRegex(RuntimeError,'stop F stream'):
                control.execute(self.core,self.journal,'source-configure',self.source_body())
        self.assertFalse(self.mmio.writes)
        self.assertFalse(self.journal.exists())

    def prepare_commit(self):
        control.save(self.journal,dict(owner=None,operations={},state="VERIFIED",plan_tag="77",sample_rate_msps=320))
        self.mmio.values.update({tr.STATUS:1,tr.PUBLISHED:32,tr.F_CONSUMED:1,tr.SOURCE_CONSUMED:1})
        self.mmio.put64(self.mmio.values,tr.PLAN_TAG,77)
        self.mmio.put64(self.mmio.values,tr.QUEUED_UNTIL,32*tr.SEGMENT_TICKS)
        self.mmio.put64(self.mmio.values,tr.BASE+0x68,999428)  # nonzero frame lattice remainder
        self.mmio.put64(self.mmio.values,tr.BASE+0x70,1000000)
        self.mmio.put64(self.mmio.live,S+0xc4,128)
        self.mmio.put64(self.mmio.live,S+0xcc,9)
        self.mmio.live[S+8]|=32
        return dict(envelope(),plan_tag="77",apply="next_frame")

    def test_commit_waits_for_prefetch_and_uses_future_common_frame_without_reset(self):
        body=self.prepare_commit()
        self.mmio.prefetch_reads=6
        result=control.execute(self.core,self.journal,"tracking-commit",body)
        self.assertEqual(result["state"],"QUEUED")
        origin=self.mmio.get64(self.mmio.values,tr.BASE+0x60)
        self.assertGreaterEqual(origin,1000000+640000000)
        self.assertEqual((origin-999428)%4096,0)
        self.assertEqual(self.mmio.get64(self.mmio.live,S+0xbc),origin)
        self.assertEqual(self.mmio.get64(self.mmio.live,S+0xac),origin-128)
        self.assertEqual(self.mmio.get64(self.mmio.live,S+0xb4),1)
        self.assertEqual([v for a,v in self.mmio.writes if a==S+4 and v!=4],[8])
        self.assertNotIn((tr.COMMAND,16),self.mmio.writes)

    def test_commit_cannot_report_success_after_asynchronous_source_arm_fault(self):
        body=self.prepare_commit()
        self.mmio.async_arm_fault=True
        with self.assertRaisesRegex(RuntimeError,"could not be reconciled"):
            control.execute(self.core,self.journal,"tracking-commit",body)
        self.assert_unknown()

    def test_commit_missing_prefetch_never_arms_hardware(self):
        body=self.prepare_commit()
        self.mmio.prefetch_reads=10000
        ticks=iter(i*.01 for i in range(10000))
        with patch.object(control.time,"monotonic",side_effect=lambda:next(ticks)):
            with self.assertRaisesRegex(RuntimeError,"prefetch"):
                control.execute(self.core,self.journal,"tracking-commit",body)
        self.assertNotIn((tr.COMMAND,4),self.mmio.writes)
        self.assert_no_source_mutation()
        self.assert_unknown()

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
