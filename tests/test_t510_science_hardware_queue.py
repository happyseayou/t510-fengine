import contextlib
import io
import json
from pathlib import Path
import tempfile
import tarfile
import hashlib
import unittest
from unittest.mock import Mock, patch

from scripts import t510_science_hardware_queue as queue


class HardwareHandoffTests(unittest.TestCase):
    def test_science_recovery_only_accepts_the_explicit_approved_signal_change(self):
        old={'collector_id':'c','wiring_id':'w','science_configuration':{'mode':'snapshot'}}
        new=dict(old,signal_condition={'adc_dsa_db':6,'time_gain':1,'spec_gain':1})
        self.assertTrue(queue.science_configuration_compatible(old,new))
        self.assertTrue(queue.science_configuration_compatible(new,new))
        self.assertFalse(queue.science_configuration_compatible(old,old))
        self.assertFalse(queue.science_configuration_compatible(old,dict(new,wiring_id='other')))
        self.assertFalse(queue.science_configuration_compatible(old,dict(new,signal_condition={'adc_dsa_db':0,'time_gain':1,'spec_gain':1})))

    def test_preinstall_science_failure_can_retain_the_verified_maintenance_lease(self):
        prior={'state':'FAIL','previous_failure':'/original/qualified-queue','phase':'board_storage',
               'completed':['preflight','reserve_resources','maintenance_begin','build_qualified_agent']}
        self.assertTrue(queue.science_maintenance_recovery(prior))
        for changes in ({'state':'RUNNING'},{'phase':'install_qualified_agent'},
                        {'previous_failure':None},{'completed':prior['completed']+['stage_qualified_agent']}):
            with self.subTest(changes=changes):
                self.assertFalse(queue.science_maintenance_recovery(dict(prior,**changes)))

    def test_verified_unchanged_hub_is_not_republished_for_x_receipt_repair(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary));task.science_from=Path(temporary)/'gate-failure';task.reuse_hub_install=True
            task.plan=[n for n in queue.queue_plan(None,science=True) if n not in ('stage_hub','install_hub')]
            with patch.object(queue,'password',return_value='test-only'):
                task.run()
            self.assertEqual(task.state['completed'],task.plan)
            self.assertNotIn('science_hub_install',[c.args[0] for c in task.remote.call_args_list])
            self.assertIn('science_xengine_build',[c.args[0] for c in task.remote.call_args_list])
            self.assertEqual(task.state['state'],'AUTOMATIC_PASS')

    def test_control_size_gate_reads_compact_snapshot_and_retained_result_without_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary));task.out.mkdir();task.failed_science_evidence='/old/evidence'
            snapshot={'history_view':'operation_references','events':[{'status':'DONE','action':'read','operation_id':'op','result_ref':'/api/v1/science/observations/obs/operations/op'}]}
            task.client.call.side_effect=[snapshot,{'operation_id':'op','result':{'source_epoch':'12'}}]
            with patch.object(queue.subprocess,'check_output',return_value='obs\n'):
                task.verify_control_size()
            proof=json.loads((task.out/'control-size-proof.json').read_text())
            self.assertEqual(proof['status'],'PASS');self.assertLess(proof['runtime_bytes'],4096)
            self.assertTrue(all(len(call.args)==1 for call in task.client.call.call_args_list))

    def test_control_size_gate_refuses_implicit_full_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary));task.failed_science_evidence='/old/evidence'
            task.client.call.return_value={'history_view':'full','events':[]}
            with patch.object(queue.subprocess,'check_output',return_value='obs\n'):
                with self.assertRaisesRegex(RuntimeError,'excessive operation history'):
                    task.verify_control_size()

    def test_science_build_recovery_retains_verified_maintenance_without_repeating_begin(self):
        with tempfile.TemporaryDirectory() as temporary:
            task = self.candidate(Path(temporary))
            task.science_from = Path(temporary) / 'failed-repair'
            task.science_maintenance = 'retained-maintenance'
            task.obs = task.science_maintenance
            task.plan = queue.queue_plan(None, science=True)
            with patch.object(queue, 'password', return_value='test-only'), patch.object(queue, 'HubClient', return_value=task.client):
                task.run()
            self.assertEqual([c.args[0] for c in task.action.call_args_list], ['maintenance_end', 'read'])
            self.assertEqual(task.state['state'], 'AUTOMATIC_PASS')
            task.action.reset_mock()
            queue.Queue.reserve(task)
            task.action.assert_not_called()

    def test_science_repair_keeps_firmware_and_restarts_complete_science_queue(self):
        with tempfile.TemporaryDirectory() as temporary:
            task = self.candidate(Path(temporary))
            task.science_from = Path(temporary) / 'failed-science'
            task.plan = queue.queue_plan(None, science=True)
            with patch.object(queue, 'password', return_value='test-only'), patch.object(queue, 'HubClient', return_value=task.client):
                task.run()
            self.assertEqual(task.state['completed'], task.plan)
            self.assertEqual(task.state['state'], 'AUTOMATIC_PASS')
            self.assertEqual([c.args[0] for c in task.action.call_args_list],
                             ['maintenance_begin', 'maintenance_end', 'read'])
            names = [c.args[0] for c in task.command.call_args_list]
            self.assertNotIn('receiver_install', names)
            self.assertNotIn('onboard_tcxo', names)
            calls = task.remote.call_args_list
            self.assertLess([c.args[0] for c in calls].index('science_xengine_build'),
                            [c.args[0] for c in calls].index('science_xengine_install'))
            science = next(c for c in calls if c.args[0] == 'tone_science')
            self.assertIn('tone_science', science.args[2])
            self.assertNotIn('--resume', science.args[2])
            install = next(c for c in calls if c.args[0] == 'science_xengine_install')
            self.assertIn('/qualification/installations/', install.args[2])

    def test_science_repair_build_failure_retains_maintenance_without_install_or_retry(self):
        with tempfile.TemporaryDirectory() as temporary:
            task = self.candidate(Path(temporary))
            task.science_from = Path(temporary) / 'failed-science'
            task.plan = queue.queue_plan(None, science=True)
            def fail_build(name, *args, **kwargs):
                if name == 'science_xengine_build':
                    raise RuntimeError('candidate build failed')
            task.remote.side_effect = fail_build
            with patch.object(queue.subprocess, 'run'), patch.object(queue, 'HubClient', return_value=task.client):
                with self.assertRaisesRegex(RuntimeError, 'candidate build failed'):
                    task.run()
            self.assertEqual(task.state['state'], 'FAIL')
            self.assertNotIn('maintenance_end', task.state['completed'])
            self.assertNotIn('tone_science', task.state['completed'])
            self.assertEqual([c.args[0] for c in task.action.call_args_list], ['maintenance_begin'])
            self.assertNotIn('science_xengine_install', [c.args[0] for c in task.remote.call_args_list])

    def test_science_repair_refreshes_agent_with_qualified_identity_before_xengine(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary));task.science_from=Path(temporary)/'failed-science'
            task.plan=queue.queue_plan(None,science=True)
            with patch.object(queue,'password',return_value='test-only'),patch.object(queue,'HubClient',return_value=task.client):task.run()
            task.board_storage.assert_called_once()
            commands={c.args[0]:c.args[1] for c in task.command.call_args_list}
            self.assertIn('--build-only',commands['qualified_agent_build'])
            self.assertIn('--require-reference',commands['qualified_agent_identity'])
            self.assertIn('onboard_tcxo',commands['qualified_agent_identity'])
            remote=[c.args[0] for c in task.remote.call_args_list]
            self.assertLess(remote.index('install_qualified_agent'),remote.index('science_xengine_build'))
            self.assertNotIn('onboard_tcxo',commands)
            self.assertNotIn('configure',commands)

    def test_agent_package_failure_stops_before_installing_any_new_component(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary));task.science_from=Path(temporary)/'failed-science'
            task.plan=queue.queue_plan(None,science=True)
            def reject(name,*args,**kwargs):
                if name=='qualified_agent_build':raise RuntimeError('package build rejected')
            task.command.side_effect=reject
            with patch.object(queue.subprocess,'run'),patch.object(queue,'HubClient',return_value=task.client):
                with self.assertRaisesRegex(RuntimeError,'package build rejected'):task.run()
            self.assertEqual(task.state['state'],'FAIL')
            self.assertNotIn('install_qualified_agent',[c.args[0] for c in task.remote.call_args_list])
            self.assertNotIn('tone_science',task.state['completed'])

    def candidate(self, root):
        config = root / 'configuration.json'
        config.write_text(json.dumps({'qualification_profile': 'fixed_bridge',
                                      'collector_id': 'test-collector'}))
        task = queue.Queue(root / 'evidence', config)
        task.freeze = Mock(return_value={'firmware': 'frozen'})
        task.client = Mock()
        task.preflight = Mock()
        task.board_storage = Mock()
        task.reserve = Mock()
        task.agent_ready = Mock()
        task.startup_signal_gate = Mock()
        task.command = Mock()
        task.remote = Mock()
        task.action = Mock(return_value={'result': {'hardware': {'source': {
            'core_version': '0x00010039'}}}})
        return task

    def test_complete_automatic_handoff_keeps_receiver_stages_serial(self):
        with tempfile.TemporaryDirectory() as temporary:
            task = self.candidate(Path(temporary))
            order = []
            original = task.step
            def step(name, operation):
                order.append(name)
                return original(name, operation)
            task.step = step
            with patch.object(queue, 'HubClient', return_value=task.client), \
                    patch.object(queue, 'password', return_value='test-only'):
                task.run()
            self.assertEqual(order, queue.PLAN)
            self.assertEqual(task.state['state'], 'AUTOMATIC_PASS')
            self.assertEqual(task.state['human_signoff'], 'pending')
            self.assertEqual(task.state['external_reference'], 'pending')
            self.assertEqual([c.args[0] for c in task.action.call_args_list],
                             ['maintenance_begin', 'maintenance_end', 'read'])
            self.assertEqual(task.cfg['expected_core_version'], '0x00010039')
            self.assertEqual(task.cfg['qualification_profile'], 'tone_science')

    def test_receiver_failure_keeps_maintenance_and_never_starts_science(self):
        with tempfile.TemporaryDirectory() as temporary:
            task = self.candidate(Path(temporary))
            def command(name, *args, **kwargs):
                if name == 'receiver_install':
                    raise RuntimeError('injected install failure')
            task.command.side_effect = command
            with patch.object(queue, 'HubClient', return_value=task.client), \
                    patch.object(queue.subprocess, 'run') as cleanup, \
                    self.assertRaisesRegex(RuntimeError, 'injected install'):
                task.run()
            self.assertEqual(task.state['state'], 'FAIL')
            self.assertEqual([c.args[0] for c in task.action.call_args_list],
                             ['maintenance_begin'])
            self.assertNotIn('tone_science', task.state['completed'])
            self.assertEqual(cleanup.call_count, 1)
            self.assertIn('stop t510-time-rx.service', cleanup.call_args.args[0][-1])
            self.assertNotIn('start', cleanup.call_args.args[0][-1])

    def test_storage_failure_stops_before_reserving_or_installing(self):
        with tempfile.TemporaryDirectory() as temporary:
            task = self.candidate(Path(temporary))
            task.board_storage.side_effect = RuntimeError('insufficient board space')
            with self.assertRaisesRegex(RuntimeError, 'insufficient board space'):
                task.run()
            self.assertEqual(task.state['state'], 'FAIL')
            self.assertEqual(task.state['phase'], 'board_storage')
            task.reserve.assert_not_called()
            task.action.assert_not_called()

    def test_hub_install_recovery_keeps_lease_and_arms_full_board_qualification(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task = self.candidate(root)
            origin = root / 'failed-install'
            origin.mkdir()
            task.hub_from = origin
            task.plan = queue.queue_plan(None, hub=True)
            digest = json.loads((queue.ROOT/'config/t510/current_release.json').read_text())['bitstream_sha256']
            observation = '9bbb562d-4664-4c40-8919-8a31191073db'
            (origin/'queue.json').write_text(json.dumps({
                'state':'FAIL', 'phase':'install_hub', 'pid':12, 'child_pid':13,
                'completed':queue.PLAN[:queue.PLAN.index('install_hub')], 'finished_at':1,
                'maintenance_observation':observation,
            }))
            (origin/'package_identity.log').write_text(json.dumps({'status':'PASS', 'bitstream_sha256':digest}))
            (origin/'requested-config.json').write_text(json.dumps(task.cfg))
            with patch.object(queue.os, 'kill', return_value=None):
                with self.assertRaisesRegex(RuntimeError, 'original Hub install process'):
                    task.check_hub_recovery()
            task.remote.assert_not_called()
            with patch.object(queue.os, 'kill', side_effect=ProcessLookupError), \
                    patch.object(queue, 'password', return_value='test-only'):
                task.run()
            self.assertEqual(task.state['completed'], task.plan)
            self.assertEqual(task.state['maintenance_observation'], observation)
            task.reserve.assert_not_called()
            self.assertEqual([call.args[0] for call in task.action.call_args_list],
                             ['maintenance_begin', 'maintenance_end', 'read'])
            tcxo = next(call.args[1] for call in task.command.call_args_list if call.args[0]=='onboard_tcxo')
            self.assertNotIn('--reuse-discovery', tcxo)
            self.assertNotIn('--reuse-fixed', tcxo)

    def test_uncertain_write_result_is_not_retried(self):
        client = object.__new__(queue.HubClient)
        client.cfg = {'hub_url': 'http://unused.invalid'}
        client.csrf = 'test-only'
        client.event = Mock()
        client.opener = Mock()
        client.opener.open.side_effect = TimeoutError('unknown result')
        with self.assertRaises(TimeoutError):
            client.call('/actions/maintenance_begin', {'operation_id': 'one'})
        self.assertEqual(client.opener.open.call_count, 1)
        self.assertEqual(client.event.call_count, 1)
        self.assertEqual(client.event.call_args.args[0]['state'], 'submitted')

    def test_recovery_accepts_only_the_latest_definite_schema_rejection(self):
        failure={'error':'SCIENCE_UPSTREAM','message':json.dumps({'code':'SCHEMA_VALIDATION_FAILED'})}
        obs={'state':'FAULT','last_result':failure,'events':[{
            'action':'maintenance_begin','status':'FAILED','operation_id':'rejected',
            'result':failure}]}
        self.assertEqual(queue.maintenance_rejection(obs),'rejected')
        obs['events'][0]['status']='STARTED'
        with self.assertRaisesRegex(RuntimeError,'not a definite'):
            queue.maintenance_rejection(obs)
        obs['events'][0]['status']='FAILED'
        failure['message']='upstream connection closed; execution unknown'
        with self.assertRaisesRegex(RuntimeError,'not a definite'):
            queue.maintenance_rejection(obs)

    def test_recovery_does_not_restart_x_or_replace_the_existing_lease(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary))
            task.resume_from=Path(temporary)/'failed-original'
            task.obs='retained-observation'
            queue.Queue.reserve(task)
            task.action.assert_not_called()
            self.assertEqual(task.obs,'retained-observation')
            plan=queue.queue_plan(task.resume_from)
            self.assertLess(plan.index('maintenance_reconcile'),plan.index('maintenance_begin'))

    def test_http_rejection_is_recorded_without_repeating_the_write(self):
        client=object.__new__(queue.HubClient)
        client.cfg={'hub_url':'http://unused.invalid'};client.csrf='test-only'
        client.event=Mock();client.opener=Mock()
        error={'code':'SCHEMA_VALIDATION_FAILED','message':'rejected before execution'}
        client.opener.open.side_effect=queue.urllib.error.HTTPError(
            'http://unused.invalid',400,'rejected',None,io.BytesIO(json.dumps(error).encode()))
        with self.assertRaises(queue.urllib.error.HTTPError):
            client.call('/actions/maintenance_begin',{'operation_id':'one'})
        self.assertEqual(client.opener.open.call_count,1)
        self.assertEqual(client.event.call_args.args[0]['state'],'rejected')
        self.assertEqual(client.event.call_args.args[0]['result'],error)

    def test_plan_has_no_hardware_or_filesystem_effect(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / 'unused'
            with patch.object(queue.sys, 'argv', ['queue', '--plan', '--output', str(output)]), \
                    patch.object(queue.subprocess, 'Popen') as popen, \
                    contextlib.redirect_stdout(io.StringIO()) as text:
                queue.main()
            self.assertFalse(output.exists())
            popen.assert_not_called()
            self.assertFalse(json.loads(text.getvalue())['hardware_access'])

    def test_tcxo_resume_runs_the_full_remaining_chain_with_matching_proof(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary))
            task.tcxo_from=Path(temporary)/'completed-mts'
            task.resume_from=task.tcxo_from
            task.qualified_stage='/home/xilinx/.cache/t510/qualified-source'
            task.plan=queue.queue_plan(None,True)
            task.state['plan']=task.plan
            task.board_storage=Mock();task.install_qualified_agent=Mock()
            with patch.object(queue,'password',return_value='test-only'):
                task.run()
            self.assertEqual(task.state['completed'],task.plan)
            self.assertEqual(task.state['state'],'AUTOMATIC_PASS')
            calls={call.args[0]:call for call in task.command.call_args_list}
            args=calls['onboard_tcxo'].args[1]
            self.assertIn('--reuse-discovery',args)
            self.assertIn(task.tcxo_from/'onboard_tcxo/mts_fixed.json',args)
            self.assertNotIn('hub_install',calls)
            self.assertEqual([call.args[0] for call in task.action.call_args_list],['maintenance_end','read'])

    def test_matrix_resume_keeps_existing_hub_agent_and_complete_continuation(self):
        with tempfile.TemporaryDirectory() as temporary:
            task=self.candidate(Path(temporary))
            task.matrix_from=Path(temporary)/'failed-matrix'
            task.tcxo_from=task.matrix_from;task.resume_from=task.matrix_from
            task.plan=queue.queue_plan(None,matrix=True);task.state['plan']=task.plan
            task.board_storage=Mock();task.install_qualified_agent=Mock()
            with patch.object(queue,'password',return_value='test-only'):
                task.run()
            self.assertEqual(task.state['completed'],task.plan)
            task.board_storage.assert_called_once();task.install_qualified_agent.assert_not_called()
            commands={call.args[0] for call in task.command.call_args_list}
            self.assertNotIn('hub_install',commands);self.assertNotIn('processor_update',commands)
            self.assertEqual([call.args[0] for call in task.action.call_args_list],['maintenance_end','read'])

    def test_only_backed_up_regenerable_apt_files_can_be_cleaned(self):
        with tempfile.TemporaryDirectory() as temporary:
            archive=Path(temporary)/'apt.tar.gz';data=b'regenerable metadata'
            with tarfile.open(archive,'w:gz') as bundle:
                member=tarfile.TarInfo('var/cache/apt/pkgcache.bin');member.size=len(data)
                bundle.addfile(member,io.BytesIO(data))
            files=[{'path':'/var/cache/apt/pkgcache.bin','size':len(data),
                    'sha256':hashlib.sha256(data).hexdigest()}]
            queue.verify_cache_archive(archive,files)
            files[0]['sha256']='0'*64
            with self.assertRaisesRegex(RuntimeError,'checksum'):
                queue.verify_cache_archive(archive,files)
            self.assertFalse(queue.apt_cache_allowed('/var/lib/xengine/measurements/experiment.h5'))
            self.assertFalse(queue.apt_cache_allowed('/var/lib/apt/lists/../../t510/experiment'))
            self.assertFalse(queue.apt_cache_allowed('/var/lib/apt/lists/lock'))


if __name__ == '__main__':
    unittest.main()


def test_connection_retry_tolerates_ssh_transport_but_not_bad_credentials():
 import io,subprocess,urllib.error,pytest
 from scripts.t510_science_hardware_queue import connection_retry
 now=[0.];calls=[]
 def read():
  calls.append(1)
  if len(calls)<3:raise subprocess.CalledProcessError(255,['ssh','read-only'])
  return 'connected'
 assert connection_retry(read,clock=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n))=='connected'
 assert len(calls)==3
 def denied():raise urllib.error.HTTPError('auth',401,'Unauthorized',{},io.BytesIO())
 with pytest.raises(urllib.error.HTTPError):connection_retry(denied,sleep=lambda _:pytest.fail('must not retry credentials'))
