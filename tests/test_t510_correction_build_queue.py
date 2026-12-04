"""Build gates must preserve old runs on numeric failure and arm every stage."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from scripts.t510_correction_real_ip_check import (ROOT, PROOF_CHECKS, check_proof, sha, run,
    case_plan, verify_clock_audit, compare_fixtures, read_status, check_core_version_contract,
    check_reuse_sources,check_validation_reuse)


class DigitalProofTests(unittest.TestCase):
    def test_reuse_rejects_incomplete_or_modified_evidence(self):
        from scripts.t510_independent_rtl_check import queue_plan,COMPLETION_MARKERS
        for damage in (None,'science','missing-log','independent','completion','fixture','clock'):
            with self.subTest(damage=damage),tempfile.TemporaryDirectory() as directory:
                out=Path(directory);sources={'rtl/example.sv':'unchanged'}
                def write(name,value):
                    p=out/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value))
                write('sources.json',sources);write('queue-state.json',{'reset_clock':'paused'})
                for folder in ('science','science/source'):
                    write(folder+'/results.json',{'status':'PASS','steps':[{'name':'numeric','state':'PASS',
                        'returncode':0,'command':['numeric-check']}]})
                    (out/folder/'numeric.log').write_text('PASS\n')
                write('independent/result.json',{'status':'PASS','suite':'all','steps':[
                    {'name':s['id'],'returncode':0} for s in queue_plan('all')]})
                for top,marker in COMPLETION_MARKERS.items():
                    (out/'independent'/(top+'-simulate.log')).write_text(marker+'\n')
                hashes={}
                for suffix in ('-input.txt','-output.txt'):
                    p=out/('mixed-gain-phase-switch'+suffix);p.write_text('immutable-fixture');hashes[str(p)]=sha(p)
                write('results.json',{'cases':{'mixed-gain-phase-switch':{'sha256':hashes}}})
                (out/'mixed-gain-phase-switch.log').write_text('PASS: tb_pfb_channelizer\nFAST_IP_CLOCK paused_cycles=98304 active_cycles=45000 restored=1\n')
                if damage=='science':write('science/results.json',{'status':'FAIL','steps':[]})
                if damage=='missing-log':(out/'science/numeric.log').unlink()
                if damage=='independent':write('independent/result.json',{'status':'PASS','suite':'all','steps':[]})
                if damage=='completion':(out/'independent'/(next(iter(COMPLETION_MARKERS))+'-simulate.log')).write_text('PASS checksum only\n')
                if damage=='fixture':(out/'mixed-gain-phase-switch-input.txt').write_text('modified')
                if damage=='clock':write('queue-state.json',{'reset_clock':'continuous'})
                with patch('scripts.t510_correction_real_ip_check.fingerprint',return_value=sources), \
                     patch('scripts.t510_correction_real_ip_check.read_status',return_value='PASS'), \
                     patch('scripts.t510_correction_real_ip_check.check_proof',return_value={'gate':'PASS'}):
                    if damage is None:
                        audit=check_validation_reuse(out,'iteration','paused')
                        self.assertEqual(audit['independent_checks'],len(COMPLETION_MARKERS))
                    else:
                        with self.assertRaises((ValueError,RuntimeError)):
                            check_validation_reuse(out,'iteration','paused')

    def test_reuse_is_limited_to_physical_build_orchestration(self):
        for name in ('rtl/fengine_correction.sv','sim/tb_pfb_channelizer.sv',
                     'python/t510_tracking.py','xdc/base_clocks.xdc','config/t510/current_build.json',
                     '/home/astrolab/Center-HUB/science/model.py'):
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'source changed'):
                check_reuse_sources({name:'old'},{name:'new'})
        for current in ({},{'rtl/new_module.sv':'new'}):
            with self.assertRaisesRegex(ValueError,'source changed'):
                check_reuse_sources({'rtl/current.sv':'old'},current)
        for name in ('scripts/t510_timing_closure.tcl','scripts/t510_synth_netlist_gate.tcl',
                     'scripts/t510_start_persistent_vivado.py',str(ROOT/'scripts/t510_correction_verified_build.tcl')):
            self.assertEqual(check_reuse_sources({name:'old'},{name:'new'}),[name])

    def test_reused_simulation_still_gets_fresh_official_model_comparison(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);old=base/'old';old.mkdir();out=base/'new'
            for suffix in ('-input.txt','-output.txt'):(old/('mixed-gain-phase-switch'+suffix)).write_text('fixture')
            audit={'directory':str(old)}
            verified=dict(status='PASS',frames=2,lanes=8,complex_cells=65536,mismatches=0)
            with patch('scripts.t510_correction_real_ip_check.preflight',return_value={'status':'READY'}), \
                 patch('scripts.t510_correction_real_ip_check.fingerprint',return_value={}), \
                 patch('scripts.t510_correction_real_ip_check.check_validation_reuse',return_value=audit), \
                 patch('scripts.t510_correction_real_ip_check.verify',return_value=verified) as model, \
                 patch('scripts.t510_correction_real_ip_check.verify_clock_audit',return_value={}), \
                 patch('scripts.t510_correction_real_ip_check.subprocess.run') as execute:
                (old/'mixed-gain-phase-switch.log').write_text('original simulation')
                run(base/'vivado',old/'digital',out,reuse_verified=old)
                execute.assert_not_called();model.assert_called_once()
                self.assertEqual(model.call_args.args[0],out/'mixed-gain-phase-switch')
                self.assertEqual(read_status(out,'iteration'),'PASS')
                self.assertTrue((out/'validation-reuse.json').is_file())
                self.assertFalse(json.loads((out/'results.json').read_text())['release_qualified'])

    def test_current_core_contract_matches_rtl_and_all_bus_assertions(self):
        candidate=json.loads((ROOT/'config/t510/current_build.json').read_text())
        check_core_version_contract(candidate['target_core_version'])
        with self.assertRaisesRegex(ValueError,'production RTL'):
            check_core_version_contract('0x00010039')

    def test_stale_burst_version_is_rejected_before_simulation(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name in ('rtl/feng_ctrl_axi.sv','sim/tb_feng_ctrl_axi.sv','sim/tb_axi4_to_axil_bridge.sv'):
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text((ROOT/name).read_text())
            path=root/'sim/tb_axi4_to_axil_bridge.sv'
            path.write_text(path.read_text().replace("32'h0001_003a, \"burst beat 0", "32'h0001_0039, \"burst beat 0"))
            with patch('scripts.t510_correction_real_ip_check.ROOT',root):
                with self.assertRaisesRegex(ValueError,'burst beat 0 version current'):
                    check_core_version_contract('0x0001003a')

    def test_failed_run_evidence_survives_in_place_report_rewrite(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);run=base/'demo-ant.runs/impl_1';run.mkdir(parents=True)
            report=run/'current_placed_hierarchy.rpt';report.write_text('failed placement')
            checkpoint=run/'current_placed_resource_error.dcp';checkpoint.write_bytes(b'failed checkpoint')
            script='source {'+str(ROOT/'scripts/t510_correction_verified_build.tcl')+'}\n'
            script+='set ::t510_correction_build::root {'+str(base)+'}\n'
            script+='set ::t510_correction_build::out {'+str(base/'queue')+'}\n'
            script+='set ::t510_correction_build::queue_started 0\n::t510_correction_build::preserve_failure\n'
            result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            copied=base/'queue/failure-artifacts/impl_1'
            self.assertNotEqual(report.stat().st_ino,(copied/report.name).stat().st_ino)
            report.write_text('next run');checkpoint.write_bytes(b'next checkpoint')
            self.assertEqual((copied/report.name).read_text(),'failed placement')
            self.assertEqual((copied/checkpoint.name).read_bytes(),b'failed checkpoint')

    def test_profile_worker_runs_the_required_cases_and_marks_release_scope(self):
        for profile in ('iteration','qualification'):
            with self.subTest(profile=profile),tempfile.TemporaryDirectory() as directory:
                base=Path(directory);vivado=base/'vivado';output=base/'queue'
                archive=vivado/'data/ip/xilinx/xfft_v9_1/cmodel/xfft_v9_1_bitacc_cmodel_lin64.zip'
                archive.parent.mkdir(parents=True)
                with zipfile.ZipFile(archive,'w') as z:
                    for name in ('libgmp.so.11','libIp_xfft_v9_1_bitacc_cmodel.so'):z.writestr(name,b'model')
                simulated=[]
                def execute(args,**kwargs):
                    args=[str(a) for a in args]
                    if args[0].endswith('/xsim'):
                        simulated.append(args)
                        (output/'tb_pfb_channelizer.pass').write_text('PASS')
                        kwargs['stdout'].write('PASS: tb_pfb_channelizer\nFAST_IP_CLOCK paused_cycles=98304 active_cycles=45000 restored=1\n')
                    return subprocess.CompletedProcess(args,0)
                def verified(*args):return dict(status='PASS',mismatches=0,frames=2,lanes=8,complex_cells=65536)
                with patch('scripts.t510_correction_real_ip_check.preflight',return_value={'status':'READY'}), \
                     patch('scripts.t510_correction_real_ip_check.fingerprint',return_value={}), \
                     patch('scripts.t510_correction_real_ip_check.subprocess.run',side_effect=execute), \
                     patch('scripts.t510_correction_real_ip_check.verify',side_effect=verified):
                    run(vivado,base/'proof',output,profile=profile)
                result=json.loads((output/'results.json').read_text())
                self.assertEqual(len(simulated),1 if profile=='iteration' else 2)
                self.assertEqual(result['release_qualified'],profile=='qualification')
                self.assertEqual(read_status(output,profile),'PASS')
                self.assertTrue(all('IP_RESET_CLOCK_PAUSE=1' in args for args in simulated))
    def test_profiles_keep_all_lanes_and_frames_but_remove_duplicate_case(self):
        self.assertEqual(case_plan('iteration'),(('mixed-gain-phase-switch',2,1),))
        self.assertEqual(len(case_plan('qualification')),2)
        with self.assertRaises(ValueError):case_plan('skip')

    def test_real_ip_clock_audit_requires_pause_reset_restore_and_processing(self):
        self.assertEqual(verify_clock_audit('FAST_IP_CLOCK paused_cycles=98304 active_cycles=45000 restored=1',True)['paused_cycles'],98304)
        for text in ('','FAST_IP_CLOCK paused_cycles=0 active_cycles=45000 restored=1',
                     'FAST_IP_CLOCK paused_cycles=98304 active_cycles=12 restored=1',
                     'FAST_IP_CLOCK paused_cycles=98304 active_cycles=45000 restored=0'):
            with self.assertRaises(ValueError):verify_clock_audit(text,True)
        verify_clock_audit('FAST_IP_CLOCK paused_cycles=0 active_cycles=45000 restored=1',False)

    def test_iteration_proof_cannot_satisfy_qualification(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory);(out/'queue-state.json').write_text('{"status":"PASS"}')
            result=dict(profile='iteration',release_qualified=False,cases={'mixed-gain-phase-switch':dict(
                status='PASS',frames=2,lanes=8,complex_cells=65536,mismatches=0)})
            (out/'results.json').write_text(json.dumps(result))
            self.assertEqual(read_status(out,'iteration'),'PASS')
            with self.assertRaisesRegex(ValueError,'scope'):read_status(out,'qualification')
            result['cases']['mixed-gain-phase-switch']['lanes']=1
            (out/'results.json').write_text(json.dumps(result))
            with self.assertRaisesRegex(ValueError,'incomplete'):read_status(out,'iteration')

    def test_fixture_comparison_rejects_stimulus_or_output_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)/'reference';base.mkdir();prefix=Path(directory)/'case'
            for suffix in ('-input.txt','-output.txt'):
                Path(str(prefix)+suffix).write_text('123\n');(base/('case'+suffix)).write_text('123\n')
            self.assertEqual(len(compare_fixtures(prefix,base)),2)
            Path(str(prefix)+'-output.txt').write_text('456\n')
            with self.assertRaisesRegex(ValueError,'changed fixture'):compare_fixtures(prefix,base)
    def test_current_hashes_all_gates_and_clean_logs_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            proof=Path(directory)
            results={name:'PASS' for name in PROOF_CHECKS}
            (proof/'results.json').write_text(json.dumps(results))
            (proof/'queue-state.json').write_text('{"status":"PASS"}')
            (proof/'sources.json').write_text(json.dumps({'rtl/pfb_channelizer.sv':sha(ROOT/'rtl/pfb_channelizer.sv')}))
            for name in PROOF_CHECKS:
                (proof/(name+'.log' if name=='pfb-live-correction' else name+'-simulate.log')).write_text('PASS\n')
            self.assertEqual(check_proof(proof),results)
            (proof/'queue-state.json').write_text('{"status":"PASS","top_load":"stream"}')
            self.assertEqual(check_proof(proof),results)
            with self.assertRaisesRegex(ValueError,'coefficient loader'):
                check_proof(proof,required_top_load='bus')
            (proof/'queue-state.json').write_text('{"status":"PASS","top_load":"bus"}')
            (proof/'sources.json').write_text('{"rtl/pfb_channelizer.sv":"stale"}')
            with self.assertRaisesRegex(ValueError,'does not match'):check_proof(proof)
            (proof/'sources.json').write_text('{}')
            results.pop('pfb-live-correction')
            (proof/'results.json').write_text(json.dumps(results))
            with self.assertRaisesRegex(ValueError,'required digital gates'):check_proof(proof)


    def test_failed_fresh_digital_gate_prevents_real_ip(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'new-queue'
            def failed_digital(args,**kwargs):
                return subprocess.CompletedProcess(args,1 if any(str(a).endswith('t510_correction_rtl_check.py') for a in args) else 0)
            with patch('scripts.t510_correction_real_ip_check.preflight',return_value={'status':'READY'}) as ready, \
                 patch('scripts.t510_correction_real_ip_check.fingerprint',return_value={}), \
                 patch('scripts.t510_correction_real_ip_check.subprocess.run',side_effect=failed_digital), \
                 patch('scripts.t510_correction_real_ip_check.verify') as model:
                with self.assertRaisesRegex(RuntimeError,'digital RTL gate failed'):
                    run(Path('/unused/vivado'),Path('/unused/stale-proof'),output,run_digital=True)
                self.assertIsNone(ready.call_args.args[1])
                model.assert_not_called()
                state=json.loads((output/'queue-state.json').read_text())
                self.assertEqual(state['status'],'FAIL')
                self.assertEqual(state['results'],{})

    def test_real_macro_compile_failure_prevents_the_digital_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'new-queue';calls=[]
            def failed_compile(args,**kwargs):
                calls.append([str(a) for a in args])
                return subprocess.CompletedProcess(args,1 if str(args[0]).endswith('/xvlog') else 0)
            with patch('scripts.t510_correction_real_ip_check.preflight',return_value={'status':'READY'}), \
                 patch('scripts.t510_correction_real_ip_check.fingerprint',return_value={}), \
                 patch('scripts.t510_correction_real_ip_check.subprocess.run',side_effect=failed_compile):
                with self.assertRaisesRegex(RuntimeError,'compile-verilog'):
                    run(Path('/unused/vivado'),Path('/unused/proof'),output,run_digital=True)
                self.assertFalse(any(any(a.endswith('t510_correction_rtl_check.py') for a in args) for args in calls))
                self.assertFalse(any(args[0].endswith('/xsim') for args in calls))


class GuiQueueTests(unittest.TestCase):
    def test_post_synth_receipts_must_be_fresh_and_complete(self):
        artifacts=('correction-memory-mapping.rpt','fifo-memory-mapping.rpt',
                   'source-prewarm-netlist/result.json','source-phase-netlist/result.json')
        for damage in (None,'missing-receipt','stale-receipt','incomplete-receipt','missing-artifact','stale-artifact'):
            with self.subTest(damage=damage),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);run=root/'run';out=root/'out';out.mkdir()
                gate=run/'current-synth-gates';gate.mkdir(parents=True)
                receipt=gate/'complete.txt'
                receipt.write_text('PASS correction_memory fifo_memory source_prewarm source_phase\n')
                for name in artifacts:
                    p=gate/name;p.parent.mkdir(exist_ok=True);p.write_text('PASS')
                if damage=='missing-receipt':receipt.unlink()
                if damage=='incomplete-receipt':receipt.write_text('PASS source_prewarm')
                if damage=='stale-receipt':os.utime(receipt,(1,1))
                if damage=='missing-artifact':(gate/artifacts[-1]).unlink()
                if damage=='stale-artifact':os.utime(gate/artifacts[-1],(1,1))
                script='source {'+str(ROOT/'scripts/t510_correction_verified_build.tcl')+'}\n'
                script+='set ::t510_correction_build::out {'+str(out)+'}\n'
                script+='set ::t510_correction_build::queue_started 2\n'
                script+='proc get_runs args {return synth_1}\n'
                script+='proc get_property args {return {'+str(run)+'}}\n'
                script+='if {[catch {::t510_correction_build::check_source_prewarm} detail]} {puts $detail;exit 1}\n'
                result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True)
                self.assertEqual(result.returncode!=0,damage is not None,result.stdout+result.stderr)
                self.assertEqual((out/'synth-netlist-gates.pass').exists(),damage is None)

    def test_synthesis_post_hook_does_not_leave_success_after_any_gate_fails(self):
        gates=('correction_memory','fifo_memory','source_prewarm','source_phase')
        helpers=('t510_correction_memory_check','t510_fifo_memory_check',
                 't510_source_prewarm_netlist_check','t510_source_phase_netlist_check')
        for failed_gate in (None,*gates):
            with self.subTest(failed_gate=failed_gate),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);scripts=root/'scripts';scripts.mkdir()
                hook=scripts/'t510_synth_netlist_gate.tcl'
                hook.write_text((ROOT/'scripts/t510_synth_netlist_gate.tcl').read_text())
                for name,helper in zip(gates,helpers):
                    body='lappend ::called '+name+';'
                    if name==failed_gate:body+='error {mapped gate failed}'
                    (scripts/(helper+'.tcl')).write_text('proc '+helper+' args {'+body+'}\n')
                gate=root/'current-synth-gates';gate.mkdir()
                receipt=gate/'complete.txt';receipt.write_text('PASS old stale receipt')
                script='set called {}\nif {[catch {source {'+str(hook)+'}} detail]} {puts $detail;exit 1}\nputs $called\n'
                result=subprocess.run(['tclsh'],input=script,text=True,capture_output=True,cwd=root)
                self.assertEqual(result.returncode!=0,failed_gate is not None,result.stdout+result.stderr)
                self.assertEqual(receipt.exists(),failed_gate is None)
                if failed_gate is None:self.assertIn(' '.join(gates),result.stdout)

    def run_tcl(self, body, run_digital=0,profile='iteration'):
        with tempfile.TemporaryDirectory() as directory:
            temp=Path(directory)
            proof=temp/'proof';proof.mkdir();(proof/'results.json').write_text('{}')
            bootstrap=r'''
source {%s/scripts/t510_correction_verified_build.tcl}
set mock_root {%s}
set mock_fingerprint frozen
set mock_worker_status RUNNING
set mock_dead 0
set mock_resource_error 0
set mock_prewarm_error 0
set prewarm_checked 0
set launches {}
set resets {}
set spawned {}
array set run_status {synth_1 {synth_design Complete!} impl_1 {write_bitstream Complete!}}
proc check {value message} {if {!$value} {error $message}}
proc current_project {} {return project}
proc get_runs {name} {return $name}
proc get_property {key object} {
    if {$key eq "NAME"} {return demo-ant}
    if {$key eq "DIRECTORY"} {
        if {$object eq "source_bank_synth_1"} {return [file join $::t510_correction_build::out memory-synth]}
        return $::mock_root
    }
    if {$key eq "STATUS"} {return $::run_status($object)}
    error "unexpected property $key"
}
proc reset_run {name} {lappend ::resets $name;set ::run_status($name) Not-started}
proc launch_runs {args} {lappend ::launches $args;set ::run_status([lindex $args 0]) Running}
proc after {args} {return mock-timer}
proc ::t510_correction_build::prepare_project {} {}
proc ::t510_correction_build::check_synth_resources {} {
    if {$::mock_resource_error} {error "synthesis resource gate failed"}
}
proc ::t510_correction_build::check_source_prewarm {} {
    set ::prewarm_checked 1
    if {$::mock_prewarm_error} {error "mapped source prewarm guard failed"}
}
proc ::t510_correction_build::python {args} {
    if {[lindex $args 0] eq "--fingerprint"} {return $::mock_fingerprint}
    if {[lindex $args 0] eq "--status"} {return $::mock_worker_status}
    return READY
}
proc ::t510_correction_build::diagnostic_python {args} {
    if {[lindex $args 0] eq "--status"} {return $::mock_worker_status}
    return READY
}
rename exec native_exec
proc exec {args} {
    if {[lsearch -exact $args --fingerprint]>=0} {return $::mock_fingerprint}
    if {[lsearch -exact $args --status]>=0} {return $::mock_worker_status}
    if {[lsearch -exact $args --output]>=0} {
        set ::spawned $args
        set d [lindex $args [expr {[lsearch -exact $args --output]+1}]]
        file mkdir $d
        foreach name {queue-state.json result.json} {set f [open [file join $d $name] w];puts $f {};close $f}
        return 424242
    }
    if {[lindex $args 0] eq "kill"} {
        if {$::mock_dead} {set ::mock_worker_status PASS;error "worker exited"}
        return
    }
    error "unexpected external command $args"
}
::t510_correction_build::start {%s/queue} {%s/proof} /unused/vivado 8 %s %s
check $::t510_correction_build::armed "complete queue must be armed"
check [expr {$::t510_correction_build::phase eq "prepare" && [llength $spawned]==0}] "submission blocked on GUI source preparation"
::t510_correction_build::prepare_and_launch
check [expr {[llength $launches]==0 && [llength $resets]==0}] "numeric gates must precede run resets"
''' % (ROOT,ROOT,temp,temp,run_digital,profile)
            result=subprocess.run(['tclsh'],input=bootstrap+body+'\nputs TEST_OK\n',text=True,
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            self.assertFalse(result.stderr,result.stderr+result.stdout)
            self.assertIn('TEST_OK',result.stdout)

    def test_full_success_is_automatic_and_stops_before_export(self):
        self.run_tcl(r'''
check [expr {[lsearch -exact $spawned --profile]>=0 && [lsearch -exact $spawned iteration]>=0}] "iteration profile missing"
check [expr {[string first real-XFFT-unity $::t510_correction_build::plan]<0}] "iteration still repeats the unity case"
::t510_correction_build::poll
check [expr {[llength $launches]==0}] "running numeric gate cannot launch synth"
# Re-sourcing must preserve an active queue's phase and protection.
rename ::t510_correction_build::check_synth_resources mock_check_synth_resources
rename ::t510_correction_build::check_source_prewarm mock_check_source_prewarm
source [file join $mock_root scripts t510_correction_verified_build.tcl]
rename ::t510_correction_build::check_synth_resources {}
rename mock_check_synth_resources ::t510_correction_build::check_synth_resources
rename ::t510_correction_build::check_source_prewarm {}
rename mock_check_source_prewarm ::t510_correction_build::check_source_prewarm
check [expr {$::t510_correction_build::phase eq "real_ip"}] "re-source changed queue phase"
set mock_worker_status PASS
::t510_correction_build::poll
check [expr {[lindex $launches 0] eq {synth_1 -jobs 8}}] "synth continuation missing"
set run_status(synth_1) {synth_design Complete!}
::t510_correction_build::poll
check [expr {[lindex $launches 1] eq {impl_1 -to_step write_bitstream -jobs 8}}] "implementation/bitstream continuation missing"
check $prewarm_checked "production mapped source guard must precede implementation"
set run_status(impl_1) {write_bitstream Complete!}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "BUILT_PENDING_REVIEW"}] "build must stop for final report review"
''')

    def test_mapped_source_fault_stops_before_implementation(self):
        self.run_tcl(r'''
set mock_worker_status PASS
::t510_correction_build::poll
set run_status(synth_1) {synth_design Complete!}
set mock_prewarm_error 1
::t510_correction_build::poll
check $prewarm_checked "mapped source guard not checked"
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "mapped source fault must stop queue"
check [expr {[llength $launches]==1}] "failed mapped guard started implementation"
''')

    def test_diagnostic_profile_uses_fast_gates_and_keeps_the_complete_physical_chain(self):
        self.run_tcl(r'''
check [expr {[string first t510_timing_integrity_check.py $spawned]>=0}] "diagnostic profile did not select fast checker"
check [expr {[string first t510_correction_real_ip_check.py $spawned]<0}] "diagnostic profile started the cancelled full numeric queue"
check [expr {[string first diagnostic-only $::t510_correction_build::plan]>=0}] "diagnostic scope missing"
::t510_correction_build::poll
check [expr {[llength $launches]==0}] "synth started before fast gates completed"
set mock_worker_status PASS
::t510_correction_build::poll
check [expr {[lindex $launches 0] eq {synth_1 -jobs 8}}] "diagnostic synth continuation missing"
set run_status(synth_1) {synth_design Complete!}
::t510_correction_build::poll
check $prewarm_checked "diagnostic mode bypassed mapped source gates"
check [expr {[lindex $launches 1] eq {impl_1 -to_step write_bitstream -jobs 8}}] "diagnostic implementation/bitstream continuation missing"
set run_status(impl_1) {write_bitstream Complete!}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "BUILT_PENDING_REVIEW"}] "diagnostic build did not stop before review"
''',run_digital=1,profile='diagnostic')

    def test_diagnostic_failure_does_not_reset_or_launch_synthesis(self):
        self.run_tcl(r'''
set mock_worker_status FAIL
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "diagnostic failure not terminal"
check [expr {[llength $launches]==0 && [llength $resets]==0}] "diagnostic failure changed old runs"
set f [open [file join $::t510_correction_build::out state.txt] r];set failure [read $f];close $f
check [expr {[string first quick/result.json $failure]>=0 && [string first quick-driver.log $failure]>=0}] "diagnostic failure points at unrelated numeric logs"
''',run_digital=1,profile='diagnostic')

    def test_diagnostic_worker_missing_terminal_result_points_to_startup_log(self):
        self.run_tcl(r'''
set mock_dead 1
file delete [file join $::t510_correction_build::out quick result.json]
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "worker exit without result did not stop"
check [expr {[llength $launches]==0 && [llength $resets]==0}] "failed startup modified physical runs"
set f [open [file join $::t510_correction_build::out state.txt] r];set failure [read $f];close $f
check [expr {[string first quick-driver.log $failure]>=0}] "startup failure does not identify the actual worker log"
''',run_digital=1,profile='diagnostic')

    def test_fresh_digital_gate_is_part_of_the_same_armed_queue(self):
        self.run_tcl(r'''
check [expr {[lsearch -exact $spawned --run-digital]>=0}] "fresh digital gate was not submitted"
check [expr {[string first complete-digital-RTL-gates $::t510_correction_build::plan]>=0}] "digital continuation is not recorded"
check [expr {![file exists [file join $::t510_correction_build::out digital-results.json]]}] "stale proof copied into fresh queue"
set mock_worker_status PASS
::t510_correction_build::poll
check [expr {[lindex $launches 0] eq {synth_1 -jobs 8}}] "fresh verification did not continue to synthesis"
''',run_digital=1)

    def test_numeric_failure_preserves_existing_runs(self):
        self.run_tcl(r'''
set mock_worker_status FAIL
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "numeric failure not terminal"
check [expr {[llength $launches]==0 && [llength $resets]==0}] "numeric failure modified existing runs"
''')

    def test_memory_mapping_failure_preserves_existing_runs(self):
        self.run_tcl(r'''
set ::t510_correction_build::memory_run source_bank_synth_1
set ::t510_correction_build::phase memory_synth
set run_status(source_bank_synth_1) {synth_design ERROR}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "RAM mapping failure not terminal"
check [expr {[llength $launches]==0 && [llength $resets]==0}] "RAM mapping failure modified existing runs"
''')

    def test_memory_mapping_proof_is_required_before_validation(self):
        self.run_tcl(r'''
set ::t510_correction_build::memory_run source_bank_synth_1
set ::t510_correction_build::phase memory_synth
set run_status(source_bank_synth_1) {synth_design Complete!}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "missing RAM proof accepted"
''')

    def test_memory_mapping_success_resumes_the_complete_queue(self):
        self.run_tcl(r'''
set ::t510_correction_build::memory_run source_bank_synth_1
set ::t510_correction_build::phase memory_synth
set run_status(source_bank_synth_1) {synth_design Complete!}
file mkdir [file join $::t510_correction_build::out memory-synth]
set f [open [file join $::t510_correction_build::out memory-synth science_source_ring.pass] w]
puts $f {PASS URAM288 0 FF 0 LUT 0 BRAM_tiles 1 DSP 109 preadd 52 add 56}; close $f
::t510_correction_build::poll
check [expr {$::t510_correction_build::armed && $::t510_correction_build::phase eq "real_ip"}] "RAM mapping success lost complete continuation"
check [expr {[llength $launches]==0 && [llength $resets]==0}] "RAM proof prematurely reset main runs"
''')

    def test_old_broadband_or_incomplete_dsp_mapping_proof_is_rejected(self):
        for proof in ('PASS URAM288 1 FF 0 LUT 0 BRAM_tiles 1 DSP 109 preadd 52 add 56',
                      'PASS URAM288 0 FF 0 LUT 0 BRAM_tiles 1 DSP 53 preadd 52',
                      'PASS URAM288 0 FF 0 LUT 0 BRAM_tiles 1 DSP 109 preadd 52 add 55'):
            with self.subTest(proof=proof):
                self.run_tcl(r'''
set ::t510_correction_build::memory_run source_bank_synth_1
set ::t510_correction_build::phase memory_synth
set run_status(source_bank_synth_1) {synth_design Complete!}
file mkdir [file join $::t510_correction_build::out memory-synth]
set f [open [file join $::t510_correction_build::out memory-synth science_source_ring.pass] w]
puts $f {@PROOF@}; close $f
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && $::t510_correction_build::phase eq "FAILED"}] "obsolete/incomplete source proof accepted"
check [expr {[llength $launches]==0 && [llength $resets]==0}] "invalid source proof modified main runs"
'''.replace('@PROOF@',proof))

    def test_qualification_keeps_both_cases_and_passes_scope_to_worker(self):
        self.run_tcl(r'''
check [expr {$::t510_correction_build::verification_profile eq "qualification"}] "qualification scope lost"
check [expr {[lsearch -exact $spawned qualification]>=0}] "worker did not receive qualification scope"
check [expr {[string first real-XFFT-unity $::t510_correction_build::plan]>=0}] "qualification omitted unity case"
check [expr {[string first zero-to-phase-switch $::t510_correction_build::plan]>=0}] "qualification omitted phase transition"
''',profile='qualification')

    def test_synthesis_failure_prevents_implementation(self):
        self.run_tcl(r'''
set mock_worker_status PASS
::t510_correction_build::poll
set run_status(synth_1) {synth_design ERROR}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && [llength $launches]==1}] "failed synth launched implementation"
''')

    def test_resource_failure_prevents_implementation(self):
        self.run_tcl(r'''
set mock_worker_status PASS
::t510_correction_build::poll
set mock_resource_error 1
set run_status(synth_1) {synth_design Complete!}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && [llength $launches]==1}] "oversized synthesis launched implementation"
''')

    def test_source_drift_prevents_the_next_stage(self):
        self.run_tcl(r'''
set mock_worker_status PASS
::t510_correction_build::poll
set mock_fingerprint changed
set run_status(synth_1) {synth_design Complete!}
::t510_correction_build::poll
check [expr {!$::t510_correction_build::armed && [llength $launches]==1}] "source drift launched implementation"
''')

    def test_worker_exit_race_rechecks_its_terminal_state(self):
        self.run_tcl(r'''
set mock_dead 1
::t510_correction_build::poll
check [expr {$::t510_correction_build::phase eq "synth"}] "missed PASS published just before worker exit"
''')


class SynthesisResourceTests(unittest.TestCase):
    def check_report(self, rows, expected):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'t510_fengine_board_top_utilization_synth.rpt').write_text('\n'.join(rows))
            program=r'''
source {%s/scripts/t510_correction_verified_build.tcl}
set ::t510_correction_build::out {%s}
proc get_runs {name} {return $name}
proc get_property {key run} {return {%s}}
set failed [catch {::t510_correction_build::check_synth_resources} reason]
puts [list FAILED $failed REASON $reason]
''' % (ROOT,root,root)
            result=subprocess.run(['tclsh'],input=program,text=True,capture_output=True)
            self.assertEqual(result.stderr,'',result.stderr)
            self.assertIn('FAILED '+str(int(expected)),result.stdout)
            self.assertTrue((root/'synth-resource-gate.txt').is_file())

    def rows(self):
        return ['| CLB LUTs* | 200000 | 0 | 0 | 425280 | 47.03 |',
                '| CLB Registers | 300000 | 0 | 0 | 850560 | 35.27 |',
                '| Block RAM Tile | 787 | 0 | 0 | 1080 | 72.87 |',
                '| URAM | 64 | 0 | 0 | 80 | 80.00 |',
                '| DSPs | 2696 | 0 | 0 | 4272 | 63.11 |']

    def test_all_resources_must_fit(self):
        self.check_report(self.rows(),False)

    def test_half_block_ram_tiles_are_valid_counts(self):
        rows=self.rows();rows[2]='| Block RAM Tile | 917.5 | 0 | 0 | 1080 | 84.95 |'
        self.check_report(rows,False)

    def test_ignored_ram_inference_scale_is_rejected(self):
        rows=self.rows();rows[1]='| CLB Registers | 4478361 | 0 | 0 | 850560 | 526.52 |'
        self.check_report(rows,True)

    def test_missing_resource_and_prohibited_capacity_fail_closed(self):
        self.check_report(self.rows()[:-1],True)
        rows=self.rows();rows[3]='| URAM | 64 | 0 | 20 | 80 | 80.00 |'
        self.check_report(rows,True)


if __name__=='__main__':unittest.main()
