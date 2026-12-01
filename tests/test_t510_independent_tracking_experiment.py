import numpy as np
import pytest
from scripts.t510_independent_tracking_experiment import integrated_pair

@pytest.mark.parametrize('start,end,n',[(0,0,1),(.25,.25,100),(12.9,13.1,7813),(-.4,-.7,7812),(0,1,101)])
def test_valid_frame_integration_matches_explicit_complex_average(start,end,n):
    direct=np.mean(np.exp(2j*np.pi*np.linspace(start,end,n)))
    assert abs(integrated_pair(start,end,n)-direct)<1e-12

def test_target_minus_reference_is_conjugate_of_stored_visibility():
    v=integrated_pair(-.25,-.25,50)
    assert np.angle(v,deg=True)==pytest.approx(-90)
    assert -np.angle(v,deg=True)==pytest.approx(90)


def test_transient_switch_must_be_fresh_known_and_short():
 from scripts.t510_independent_tracking_experiment import transient_switch_output
 v={'runtime':{'state':'running','running':True,'error':'','age_ms':90},'data':{'model':{'model_tag':'9'}}}
 assert transient_switch_output(v,{8,9},2)
 assert not transient_switch_output(v,None,0)
 assert not transient_switch_output(v,{8,9},5.1)
 assert not transient_switch_output(v,{7,8},0)
 for key,value in [('error','GPU failed'),('running',False),('age_ms',3000),('state','faulted')]:
  changed={'runtime':dict(v['runtime'],**{key:value}),'data':v['data']}
  assert not transient_switch_output(changed,{8,9},0)


def test_partial_bucket_wait_does_not_accept_faults_or_unknown_identity():
 from copy import deepcopy
 from scripts.t510_independent_tracking_experiment import bounded_partial_product
 m={'model_tag':'13'}
 v={'runtime':{'state':'running','running':True,'valid_data':True,'error':'','age_ms':105},'data':{'sequence':23,'model':m,'history':[{'sequence':23,'model':m,'flags':4,'invalid_frames':8}]}}
 assert bounded_partial_product(v,{13},0)
 assert not bounded_partial_product(v,{12},0)
 assert not bounded_partial_product(v,{13},5.1)
 for field,value in [('flags',6),('flags',260),('invalid_frames',0),('invalid_frames',65),('sequence',22)]:
  bad=deepcopy(v);bad['data']['history'][-1][field]=value
  assert not bounded_partial_product(bad,{13},0)
 bad=deepcopy(v);bad['runtime']['valid_data']=False
 assert not bounded_partial_product(bad,{13},0)

@pytest.mark.parametrize('extra,expected',[
 ([],['preflight','record','correct_initial','off','correct_return','wrong_target','correct_final','seal','copy','integrity','quantitative']),
 (['--prepare-rate','320','--continuous-seconds','28800','--single-file'],['prepare_rate','preflight','record','continuous','seal','park','integrity','consolidate']),
])
def test_complete_queue_is_registered_before_any_hardware_access(tmp_path,monkeypatch,extra,expected):
 import scripts.t510_independent_tracking_experiment as m
 out=tmp_path/'build'/'queue'
 monkeypatch.setattr(m,'ROOT',tmp_path)
 monkeypatch.setattr('sys.argv',['runner','--output',str(out),'--receiver','r','--source','s',*extra])
 def registered(root,directory,title,kind,plan,scope,**kw):
  assert directory==out and out.is_dir()
  assert [x['id'] for x in plan]==expected
  raise RuntimeError('registered before hardware')
 monkeypatch.setattr(m,'register',registered)
 with pytest.raises(RuntimeError,match='registered before hardware'):m.main()

def display_race():
 m={'model_tag':'1','source_epoch':'25','configuration_crc32':100,'independent':{'receive_session_id':'26','time_mapping_id':'152','time_anchor_sample0':'100','time_anchor_tai_seconds':'200','time_anchor_tai_fraction_ns':'0'}}
 return {'valid_data':False,'runtime':{'state':'waiting_valid_data','running':True,'error':'','age_ms':89,'latest_sequence':107701,'model':m},'data':{'ready':True,'sequence':107702,'model':m,'history':[{'sequence':107702,'model':m,'flags':0,'invalid_frames':0}]}}

def test_read_race_requires_newer_clean_data_and_same_identity():
 from copy import deepcopy
 from scripts.t510_independent_tracking_experiment import retryable_display_snapshot
 v=display_race();assert retryable_display_snapshot(v,{1})
 assert not retryable_display_snapshot(v,{2})
 for key,value in [('running',False),('age_ms',900),('error','failed'),('state','faulted'),('latest_sequence',107702)]:
  bad=deepcopy(v);bad['runtime'][key]=value
  assert not retryable_display_snapshot(bad,{1})

def test_repeated_inconsistency_does_not_become_valid():
 from scripts.t510_independent_tracking_experiment import read_confirmed_snapshot
 now=[0.];retries=[];v=display_race()
 r=read_confirmed_snapshot(lambda:v,{1},retries.append,clock=lambda:now[0],sleep=lambda dt:now.__setitem__(0,now[0]+dt))
 assert r['valid_data'] is False and 5<=now[0]<5.3
 assert retries

def test_retry_returns_only_new_valid_response():
 from scripts.t510_independent_tracking_experiment import read_confirmed_snapshot
 good={'valid_data':True};items=iter([display_race(),good]);seen=[]
 assert read_confirmed_snapshot(lambda:next(items),{1},seen.append,sleep=lambda _:None) is good
 assert len(seen)==1

@pytest.mark.parametrize('changed', ['correction_id','source_model_id','model_reference_sample0','model_valid_until_sample0'])
def test_execution_segment_change_permits_re_read_not_approval(changed):
 from copy import deepcopy
 from scripts.t510_independent_tracking_experiment import retryable_display_snapshot,read_confirmed_snapshot
 v=display_race();new=deepcopy(v['data']['model']);new[changed]='3214'
 v['data']['model']=new;v['data']['history'][-1]['model']=new
 assert retryable_display_snapshot(v,{1})
 responses=iter([v,{'valid_data':True}]);seen=[]
 assert read_confirmed_snapshot(lambda:next(responses),{1},seen.append,sleep=lambda _:None)['valid_data']
 assert len(seen)==1

@pytest.mark.parametrize('key',['model_tag','source_epoch','configuration_crc32','receive_session_id','time_mapping_id','time_anchor_sample0','time_anchor_tai_seconds','time_anchor_tai_fraction_ns'])
def test_observation_identity_change_is_not_a_retryable_segment_boundary(key):
 from copy import deepcopy
 from scripts.t510_independent_tracking_experiment import retryable_display_snapshot
 v=display_race();new=deepcopy(v['data']['model'])
 if key in new:new[key]='changed'
 else:new['independent'][key]='changed'
 v['data']['model']=new;v['data']['history'][-1]['model']=new
 assert not retryable_display_snapshot(v,{1})

def test_transport_outage_longer_than_old_three_reads_recovers_without_writes():
 import urllib.error
 from scripts.t510_independent_tracking_experiment import resilient_read
 now=[0];calls=[];seen=[]
 def read():
  calls.append(1)
  if now[0]<45:raise urllib.error.URLError('disconnected')
  return {'valid':True}
 assert resilient_read(read,60,seen.append,clock=lambda:now[0],sleep=lambda dt:now.__setitem__(0,now[0]+dt))=={'valid':True}
 assert len(calls)>3 and len(seen)==len(calls)-1

def test_monitor_deadline_leaves_autonomous_observation_untouched():
 import urllib.error
 from scripts.t510_independent_tracking_experiment import resilient_read,MonitoringUnavailable
 now=[0]
 def read():raise urllib.error.URLError('offline')
 with pytest.raises(MonitoringUnavailable):
  resilient_read(read,20,lambda _:None,clock=lambda:now[0],sleep=lambda dt:now.__setitem__(0,now[0]+dt))
 assert now[0]==20

def test_permission_failure_is_not_retried():
 import urllib.error,io
 from scripts.t510_independent_tracking_experiment import read_confirmed_snapshot
 calls=[]
 def bad():
  calls.append(1);raise urllib.error.HTTPError('http://local',403,'forbidden',{},io.BytesIO(b'forbidden'))
 with pytest.raises(urllib.error.HTTPError):read_confirmed_snapshot(bad,{1},lambda _:None,sleep=lambda _:None)
 assert len(calls)==1


def test_lost_write_reply_queries_same_operation_without_resubmitting():
 from scripts.t510_independent_tracking_experiment import wait_operation
 posts=[];queries=[];now=[0]
 def post():posts.append('same');raise TimeoutError('reply lost')
 def query():
  queries.append(1)
  if len(queries)<4:raise ConnectionError('link down')
  return {'operation_id':'same','state':'DONE','result':{'started':True}}
 assert wait_operation(post,query,'same',lambda _:None,clock=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n))=={'started':True}
 assert len(posts)==1 and len(queries)==4


def test_only_explicit_receipt_absence_allows_same_id_retry():
 import urllib.error,io
 from scripts.t510_independent_tracking_experiment import wait_operation
 posts=[];reads=[]
 def post():posts.append('original')
 def query():
  reads.append(1)
  if len(reads)==1:
   e=urllib.error.HTTPError('url',409,'Conflict',{},io.BytesIO())
   e.control_payload={'error':{'code':'INDEPENDENT_SESSION','message':'unknown operation'}};raise e
  return {'operation_id':'original','state':'DONE','result':True}
 assert wait_operation(post,query,'original',lambda _:None,sleep=lambda _:None) is True
 assert posts==['original','original']


def test_unresolved_write_does_not_replay_or_authorize_recording_cleanup():
 from scripts.t510_independent_tracking_experiment import wait_operation,MonitoringUnavailable
 posts=[]
 with pytest.raises(MonitoringUnavailable,match='outcome unresolved'):
  wait_operation(lambda:posts.append(1),lambda:{'operation_id':'original','state':'UNKNOWN'},'original',lambda _:None)
 assert posts==[1]


def test_operation_waits_for_slow_receipt_without_repeating_write():
 from scripts.t510_independent_tracking_experiment import wait_operation
 now=[0];posts=[]
 def query():return {'operation_id':'original','state':'DONE' if now[0]>=300 else 'RUNNING','result':'ok'}
 assert wait_operation(lambda:posts.append(1),query,'original',lambda _:None,clock=lambda:now[0],sleep=lambda n:now.__setitem__(0,now[0]+n))=='ok'
 assert posts==[1] and now[0]==300


def test_broken_receipt_endpoint_is_not_confirmed_absence():
 import urllib.error,io
 from scripts.t510_independent_tracking_experiment import wait_operation
 posts=[]
 def missing():raise urllib.error.HTTPError('url',404,'Not Found',{},io.BytesIO())
 with pytest.raises(urllib.error.HTTPError):wait_operation(lambda:posts.append(1),missing,'original',lambda _:None)
 assert posts==[1]
