import json
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest
from scripts import t510_node_experiment as runner


def test_plan_is_offline_and_only_targets_v3(monkeypatch,tmp_path,capsys):
    monkeypatch.setattr(runner,'HubClient',lambda *a:pytest.fail('offline plan must not authenticate'))
    output=tmp_path/'not-created'
    assert runner.main(['--plan','--receiver','00000000-0000-0000-0000-000000000001','--output',str(output)])==0
    plan=json.loads(capsys.readouterr().out)
    assert plan['api']=='/api/v3/interferometer' and plan['storage_schema']=='xengine.node-observation.v1'
    assert not output.exists() and not any('consolidat' in s for s in plan['steps'])


def test_recording_files_requires_sealed_explicit_node_paths():
    snapshot={'nodes':{'spark-1':{'recording':{'files':[{'path':'/measurements/obs/spark-1.h5'}]}}}}
    assert runner.recording_files(snapshot)=={'spark-1':['/measurements/obs/spark-1.h5']}
    for path in ('/measurements/obs/spark-1.h5.partial','/measurements/../other.h5','relative.h5'):
        snapshot['nodes']['spark-1']['recording']['files']=[path]
        with pytest.raises(ValueError):runner.recording_files(snapshot)


def test_model_history_requests_full_immutable_payload():
    class Client:
        def call(self,path):
            assert path.startswith('/api/v3/interferometer/sessions/receiver/models?after=') and path.endswith('&view=full')
            return {'items':[{'payload':{'boards':[]}}],'next':'unused'}
    assert runner.models(Client(),'receiver')[0]['payload']=={'boards':[]}


def test_copy_does_not_guess_host_or_escape_measurement_root(tmp_path,monkeypatch):
    monkeypatch.setattr(runner.subprocess,'run',lambda *a,**kw:pytest.fail('invalid copy must not run SSH'))
    files={'spark-1':['/measurements/obs/spark-1.h5']}
    with pytest.raises(RuntimeError,match='explicit'):runner.copy_files(files,{},tmp_path)
    cfg={'nodes':{'spark-1':{'ssh_host':'host','measurement_root':'/elsewhere'}}}
    with pytest.raises(ValueError):runner.copy_files(files,cfg,tmp_path)


def local_config(root):
    return {'storage_mode':'node-local','local_node_id':'spark-426d','nodes':{'spark-426d':{'local_hostname':'spark-426d','measurement_root':str(root)}}}


def test_node_local_retains_original_and_requires_machine_node_and_canonical_root(tmp_path,monkeypatch):
    monkeypatch.setattr(runner.socket,'gethostname',lambda:'spark-426d')
    monkeypatch.setattr(runner.subprocess,'run',lambda *a,**kw:pytest.fail('node-local must not invoke SCP'))
    monkeypatch.setitem(sys.modules,'node_store',SimpleNamespace(NodeObservation=lambda p:SimpleNamespace(contract={'node_id':'spark-426d'})))
    cfg=local_config(tmp_path);path=tmp_path/'recording'/'spark-426d.h5';path.parent.mkdir();path.write_bytes(b'original')
    assert runner.local_files({'spark-426d':[str(path)]},cfg)==[path]
    assert path.read_bytes()==b'original'
    with pytest.raises(ValueError,match='local_node_id'):runner.local_root(cfg,{'another-node'})
    cfg['nodes']['spark-426d']['local_hostname']='other-host'
    with pytest.raises(ValueError,match='hostname'):runner.local_root(cfg,{'spark-426d'})
    cfg=local_config(tmp_path);alias=tmp_path/'alias';alias.symlink_to(path)
    with pytest.raises(ValueError,match='canonical'):runner.local_files({'spark-426d':[str(alias)]},cfg)
    monkeypatch.setitem(sys.modules,'node_store',SimpleNamespace(NodeObservation=lambda p:SimpleNamespace(contract={'node_id':'another-node'})))
    with pytest.raises(ValueError,match='identity'):runner.local_files({'spark-426d':[str(path)]},cfg)


class StopClient:
    def __init__(self,*,drained=True,disabled=True):self.calls=[];self.ops={};self.drained=drained;self.disabled=disabled
    def call(self,path,body=None,**kw):
        self.calls.append((path,body))
        session=path.split('/sessions/')[1].split('/')[0]
        if body is not None:
            assert path.endswith('/actions/stop')
            self.ops[session]=body['operation_id'];return {}
        if '/operations/' in path:
            steps=[] if session=='r' else [{'endpoint':'board/1/source/models/reset','state':'DONE','result':{'source':{'source_epoch':'47','status':0 if self.disabled else 1,'flags':0}}}]
            return {'operation_id':self.ops[session],'state':'DONE','result':{},'steps':steps}
        if path.endswith('/recording'):return {'nodes':{'spark-426d':{'state':'IDLE' if self.drained else 'DRAINING','running':False,'writer_active':not self.drained}}}
        return {'state':'STOPPED' if self.drained else 'STOPPING'}


def test_shutdown_orders_receiver_drain_before_source_and_checks_actual_dac_receipt(tmp_path):
    client=StopClient()
    result=runner.stop_sessions(client,'r','s',{'spark-426d'},[{'board_id':1,'hardware_session_id':'47'}],tmp_path,lambda _:None)
    writes=[p for p,b in client.calls if b is not None]
    assert writes==[runner.BASE+'/sessions/r/actions/stop',runner.BASE+'/sessions/s/actions/stop']
    assert client.calls.index((runner.BASE+'/sessions/r/recording',None))<next(i for i,(p,b) in enumerate(client.calls) if p.endswith('/s/actions/stop'))
    assert all(result.values()) and json.loads((tmp_path/'source-stopped.json').read_text())['dac_disabled']


def test_unconfirmed_receiver_drain_does_not_submit_source_stop(tmp_path):
    client=StopClient(drained=False)
    with pytest.raises(RuntimeError,match='drain unconfirmed'):
        runner.stop_sessions(client,'r','s',{'spark-426d'},[{'board_id':1,'hardware_session_id':'47'}],tmp_path,lambda _:None,timeout=-1)
    assert all('/s/' not in p for p,b in client.calls)


def test_source_stop_does_not_infer_dac_off_from_hub_state_alone(tmp_path):
    with pytest.raises(RuntimeError,match='DAC disable'):
        runner.stop_sessions(StopClient(disabled=False),'r','s',{'spark-426d'},[{'board_id':1,'hardware_session_id':'47'}],tmp_path,lambda _:None)


def test_complete_local_recording_seals_and_stops_before_opening_science_files(tmp_path,monkeypatch):
    receiver='00000000-0000-0000-0000-000000000001';source='00000000-0000-0000-0000-000000000002'
    measurement=tmp_path/'measurements';measurement.mkdir();original=measurement/'spark-426d.h5';original.write_bytes(b'original sealed file')
    cfg=local_config(measurement);config=tmp_path/'config.json';config.write_text(json.dumps(cfg));output=tmp_path/'review';events=[]
    class Client:
        def __init__(self):self.ops={};self.stopped=set();self.recording=None
        def call(self,path,body=None,**kw):
            if '/environments/' in path:return {'id':'e'}
            session=path.split('/sessions/')[1].split('/')[0]
            if body is not None:
                action=path.rsplit('/',1)[1];events.append(action+':'+session);self.ops[body['operation_id']]=(session,action)
                if action=='record_start':self.recording=body['recording_id']
                elif action=='stop':self.stopped.add(session)
                return {}
            if '/operations/' in path:
                operation=path.rsplit('/',1)[1];_,action=self.ops[operation]
                steps=[{'endpoint':'board/1/source/models/reset','state':'DONE','result':{'source':{'source_epoch':'47','status':0,'flags':0}}}] if session==source and action=='stop' else []
                return {'operation_id':operation,'state':'DONE','result':{},'steps':steps}
            if path.endswith('/recording'):
                events.append('seal' if session not in self.stopped else 'drained')
                return {'nodes':{'spark-426d':{'state':'IDLE' if session in self.stopped else 'RECEIVING','running':session not in self.stopped,'writer_active':False,'recording':{'state':'SEALED','recording_id':self.recording,'files':[str(original)]}}}}
            if '/models?' in path:return {'items':[]}
            return {'state':'STOPPED' if session in self.stopped else 'OBSERVING','environment_id':'e','source_session_id':source if session==receiver else None,'boards':[{'board_id':1,'hardware_session_id':'47'}],'configuration':{'topology':{'nodes':[{'node_id':'spark-426d'}]}}}
    client=Client();monkeypatch.setattr(runner,'HubClient',lambda *a:client);monkeypatch.setattr(runner,'register',lambda *a,**kw:pytest.fail('external parent is the only task registration'))
    monkeypatch.setattr(runner.socket,'gethostname',lambda:'spark-426d')
    monkeypatch.setattr(runner.subprocess,'run',lambda *a,**kw:pytest.fail('node-local must not copy'))
    def open_file(path):
        assert client.stopped=={receiver,source};events.append('open_original');return SimpleNamespace(contract={'node_id':'spark-426d'})
    monkeypatch.setitem(sys.modules,'node_store',SimpleNamespace(NodeObservation=open_file))
    def integrity(paths,output):
        assert client.stopped=={receiver,source} and paths==[original];events.append('integrity');return {'cluster_complete':True,'acquisition_result':'PASS'}
    def science(paths,evidence,calibration,output,validity_policy):
        assert validity_policy=='strict_zero_flags'
        assert evidence['receiver']['state']=='OBSERVING' and evidence['source']['state']=='OBSERVING'
        events.append('science');return {'status':'PASS'}
    monkeypatch.setitem(sys.modules,'independent_review',SimpleNamespace(review_node_observations=integrity))
    monkeypatch.setitem(sys.modules,'node_review',SimpleNamespace(calibrate=lambda *a:pytest.fail('no implicit calibration'),review_science=science))
    assert runner.main(['--submit','--receiver',receiver,'--source',source,'--hub-config',str(config),'--output',str(output),'--duration-seconds','1','--calibration',str(tmp_path/'prior.json'),'--stop-after','--externally-monitored'])==0
    assert events.index('seal')<events.index('stop:'+receiver)<events.index('drained')<events.index('stop:'+source)<events.index('open_original')<events.index('integrity')<events.index('science')
    assert original.read_bytes()==b'original sealed file' and not (output/'archive').exists()
    assert json.loads((output/'result.json').read_text())['source_shutdown']['dac_disabled']
    assert json.loads((output/'plan.json').read_text())['externally_monitored']
    assert json.loads((output/'progress.json').read_text())['state']=='PASS'
