#!/usr/bin/env python3
"""Record five independent-source tracking states and review sealed integer products.

Relative phase qualification only: the first stable segment defines one fixed
instrument phase per baseline. No per-state recalibration or phase detrending.
"""
import argparse,json,os,sys,time,uuid,subprocess,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];HUB=ROOT.parent/'Center-HUB'
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(HUB/'science'))
from scripts.t510_science_hardware_queue import HubClient
from python.t510_task_status import register,atomic_json

STAGES=['correct_initial','off','correct_return','wrong_target','correct_final']
PLAN=['preflight','record',*STAGES,'seal','copy','integrity','quantitative']
CONTROL_WAIT_SECONDS=180
OPERATION_WAIT_SECONDS=600
START_VALID_SECONDS=180
SEAL_GRACE_SECONDS=600

def command(args,log):
 with log.open('w') as f:subprocess.run(list(map(str,args)),stdout=f,stderr=subprocess.STDOUT,check=True)

def integrated_pair(start, end, count):
 import numpy as np
 step=0 if count==1 else (end-start)/(count-1)
 factor=1 if abs(step)<1e-15 else np.sinc(count*step)/np.sinc(step)
 return factor*np.exp(2j*np.pi*(start+step*(count-1)/2))

def transient_switch_output(v, allowed_revisions, elapsed):
 r=v.get('runtime',{});model=v.get('data',{}).get('model') or r.get('model') or {}
 return (bool(allowed_revisions) and elapsed<=5 and r.get('state')=='running'
         and r.get('running') is True and not r.get('error')
         and isinstance(r.get('age_ms'),(int,float)) and r['age_ms']<1000
         and str(model.get('model_tag')) in {str(x) for x in allowed_revisions})

def bounded_partial_product(v, allowed_revisions, elapsed):
 """Wait for a fresh clean display bucket; never count this as valid science.
 Raw correction flags and total valid fraction are checked from HDF5 later.
 """
 if not transient_switch_output(v, allowed_revisions, elapsed):return False
 r=v.get('runtime',{});d=v.get('data',{});history=d.get('history') or []
 if r.get('valid_data') is not True or not history:return False
 last=history[-1]
 return (last.get('sequence')==d.get('sequence') and last.get('model')==d.get('model')
         and last.get('flags') in (4,5) and 0<last.get('invalid_frames',0)<=64)

def retryable_display_snapshot(v, revisions):
 """Permit a bounded read-only retry, never declare science valid here."""
 r=v.get('runtime',{});d=v.get('data',{});h=d.get('history') or []
 if not h or r.get('state') not in ('running','waiting_valid_data'):return False
 if r.get('running') is not True or r.get('error'):return False
 if not isinstance(r.get('age_ms'),(int,float)) or not 0<=r['age_ms']<700:return False
 m=r.get('model',{});new=d.get('model') or {};last=h[-1]
 if last.get('model')!=new:return False
 # Source/receiver execution descriptors advance independently every two seconds.
 # Compare immutable observation identity here, then require a newly validated
 # Hub response. This predicate itself never approves a descriptor or data.
 for key in ('model_tag','source_epoch','configuration_crc32'):
  if key not in m or m[key]!=new.get(key):return False
 for key in ('receive_session_id','time_mapping_id','time_anchor_sample0','time_anchor_tai_seconds','time_anchor_tai_fraction_ns'):
  old=m.get('independent',{});current=new.get('independent',{})
  if key not in old or old[key]!=current.get(key):return False
 if str(m.get('model_tag')) not in {str(x) for x in revisions}:return False
 if last.get('sequence')!=d.get('sequence'):return False
 if m==new and last.get('flags') in (4,5) and 0<last.get('invalid_frames',0)<=64:return True
 return (d.get('ready') is True and last.get('flags') in (0,1)
         and last.get('invalid_frames')==0
         and isinstance(r.get('latest_sequence'),int)
         and r['latest_sequence']<d.get('sequence',0))

class MonitoringUnavailable(RuntimeError):
 """Read-only observer lost contact; it must not terminate autonomous recording."""

def transport_failure(exc):
 import urllib.error
 if isinstance(exc,urllib.error.HTTPError):
  payload=getattr(exc,'control_payload',{})
  return exc.code in (408,429,502,503,504) or (exc.code==409 and payload.get('code')=='HARDWARE_BUSY')
 import http.client
 return isinstance(exc,(TimeoutError,ConnectionError,urllib.error.URLError,http.client.IncompleteRead,json.JSONDecodeError))

def resilient_read(read,deadline,on_retry,clock=time.monotonic,sleep=time.sleep):
 """Retry GET only until the observer's deadline; never issue control writes."""
 attempts=0
 while True:
  try:return read()
  except Exception as exc:
   if not transport_failure(exc):raise
   attempts+=1;on_retry({'transport_error':str(exc),'retry_number':attempts})
   if clock()>=deadline:raise MonitoringUnavailable('monitor connection unavailable; remote observation left untouched') from exc
   sleep(min(5,.5*2**min(attempts-1,4),max(0,deadline-clock())))

def wait_operation(post,query,operation,on_retry,seconds=OPERATION_WAIT_SECONDS,clock=time.monotonic,sleep=time.sleep):
 """Keep one immutable operation ID; only confirmed absence permits resending.

 Connection loss changes our knowledge, not the physical observation. A receipt
 marked UNKNOWN never authorizes replay or automatic recording cleanup.
 """
 import urllib.error
 deadline=clock()+seconds
 def submit():
  try:post()
  except Exception as exc:
   if not transport_failure(exc):raise
   on_retry({'state':'post_uncertain','operation_id':operation,'error':str(exc)})
 submit()
 while clock()<deadline:
  try:r=resilient_read(query,deadline,on_retry,clock=clock,sleep=sleep)
  except urllib.error.HTTPError as exc:
   e=getattr(exc,'control_payload',{}).get('error',{})
   if exc.code!=409 or e.get('code')!='INDEPENDENT_SESSION' or e.get('message')!='unknown operation':raise
   on_retry({'state':'confirmed_operation_absent','operation_id':operation})
   submit();sleep(min(1,max(0,deadline-clock())));continue
  if str(r.get('operation_id'))!=operation:raise RuntimeError('operation receipt identity mismatch')
  if r['state']=='DONE':return r['result']
  if r['state']=='UNKNOWN':raise MonitoringUnavailable('operation '+operation+' outcome unresolved; reconcile original receipt; observation left untouched')
  if r['state']=='FAILED':raise RuntimeError('operation '+operation+' rejected: '+str(r.get('result')))
  sleep(min(1,max(0,deadline-clock())))
 raise MonitoringUnavailable('operation '+operation+' receipt not confirmed; observation left untouched')

def read_confirmed_snapshot(read,revisions,on_retry,clock=time.monotonic,sleep=time.sleep):
 deadline=clock()+5
 while True:
  v=read()
  if v.get('valid_data') is True:return v
  if not retryable_display_snapshot(v,revisions) or clock()>=deadline:return v
  on_retry(v)
  sleep(.2)

def review(out):
 import numpy as np,h5py,erfa,math
 from astropy.time import Time,TimeDelta
 from astropy.utils import iers
 from astropy_iers_data import IERS_A_FILE,IERS_LEAP_SECOND_FILE
 import astropy.units as u
 from review import PAIRS,AUTOS,CROSS,wrap,frequency
 recording=json.loads((out/'recording-final.json').read_text())
 for key in ['rx_missing_packets','missing_spectra','alignment_discarded_packets','duplicates','parse_errors','kernel_drops','kernel_packet_drops','kernel_freeze_events','ring_drops','gpu_errors']:
  if recording['counters_last'][key]!=recording['counters_before'][key]:raise RuntimeError('recording counter changed: '+key)
 initial=json.loads((out/'initial.json').read_text());env=initial['environment']['configuration'];source=initial['source'];rate=env['sample_rate_hz'];raw=320000000;stride=4096*raw//rate
 iers.conf.auto_download=False;iers.conf.auto_max_age=None
 table=iers.IERS_A.open(IERS_A_FILE);iers.earth_orientation_table.set(table);iers.LeapSeconds.open(IERS_LEAP_SECOND_FILE).update_erfa_leap_seconds()
 site=env['array']['origin'];target=source['configuration']['session']['target'];tone=source['configuration']['session']['tone_hz'];bb=tone-env['center_hz'];bin_=round(bb/rate*4096)%4096
 coords={a['id']:np.array(a['enu_m']) for a in env['array']['antennas']};b=np.array([coords[x['antenna']]-coords[env['array']['reference_antenna']] for x in env['input_map']])
 mapping=source['runtime']['time'];ns=int(mapping['anchor_tai_ns']);anchor=Time(ns//10**9,(ns%10**9)/1e9,format='unix_tai',scale='tai');origin=int(mapping['anchor_sample0'])
 def advance(ticks,sky):
  t=anchor+TimeDelta(np.array(ticks,dtype=float)/raw,format='sec');dut,status=table.ut1_utc(t,return_status=True)
  if np.any(status<0):raise RuntimeError('IERS outside qualified coverage')
  xp,yp=table.pm_xy(t)
  az,zd,*_=erfa.atco13(math.radians(sky['ra_deg']),math.radians(sky['dec_deg']),0.,0.,0.,0.,t.utc.jd1,t.utc.jd2,dut.to_value(u.s),math.radians(site['longitude_deg']),math.radians(site['latitude_deg']),site['height_m'],xp.to_value(u.rad),yp.to_value(u.rad),0.,0.,0.,1.)
  return np.stack((np.sin(zd)*np.sin(az),np.sin(zd)*np.cos(az),np.cos(zd)),axis=-1)@b.T/299792458.
 segments={}
 for batch in json.loads((out/'receiver-models.json').read_text()).values():
  if batch['state']!='LOADED':continue
  for s in batch['segments']:segments[int(s['segment_id'])]=s
 windows=json.loads((out/'windows.json').read_text());rows=[];quality={name:[0,0] for name in STAGES};archive=out/'archive'
 result_record=json.loads((archive/'result.json').read_text())
 for key in ('rx_missing_packets','kernel_packet_drops','kernel_freeze_events','missing_spectra','parse_errors','ring_drops','duplicates','gpu_errors'):
  if result_record['counters_last'][key]!=result_record['counters_before'][key]:raise RuntimeError('integrity counter changed: '+key)
 for manifest in map(json.loads,(archive/'manifest.jsonl').read_text().splitlines()):
  with h5py.File(archive/manifest['file']) as f:
   g=f['native'];ranges=g['valid_ranges_u64'][:]
   for n in range(len(g['sample0_start'])):
    start=int(g['sample0_start'][n]);end=int(g['sample0_end'][n]);tag=int(g['model_tag'][n]);segment=segments.get(int(g['correction_id'][n]))
    stage=next((w for w in windows if tag==w['revision'] and start>=w['start'] and end<=w['end']),None)
    if not stage:continue
    if int(g['invalid_correction_flags'][n]) & ~2:raise RuntimeError('non-transition invalid correction flags')
    if int(g['flags'][n]) & ~5:raise RuntimeError('integrity or unapproved model flags')
    quality[stage['name']][0]+=int(g['expected_frames'][n]);quality[stage['name']][1]+=int(g['invalid_frames'][n])
    # Flags 1/4 describe split/partial products, not corruption. The sums
    # already exclude invalid frames; integrate only persisted valid ranges.
    if segment is None:raise RuntimeError('missing executed model')
    if int(g['source_epoch'][n])!=int(initial['epoch']):raise RuntimeError('source identity changed')
    rr=[(int(r[1]),int(r[2])) for r in ranges if int(r[0])==n];count=sum(k for _,k in rr)
    sums=g['sum_i64'][n];counts=g['n_valid'][n]
    if not count:continue
    if not np.all(counts[bin_]==count) or count+int(g['invalid_frames'][n])!=int(g['expected_frames'][n]):raise RuntimeError('valid range/count mismatch')
    z=(sums[bin_,:,0]+1j*sums[bin_,:,1])/count;power=z[AUTOS].real
    coherence=np.array([abs(z[k])/np.sqrt(power[i]*power[j]) for k,(i,j) in enumerate(PAIRS)])
    mask=np.ones(4096,bool)
    for delta in range(-4,5):mask[(bin_+delta)%4096]=False
    full=sums[:,AUTOS,0]/np.maximum(counts[:,AUTOS],1);snr=10*np.log10(power/np.median(full[mask],axis=0))
    pred=np.zeros(36,complex);descriptor_error=0.
    for first,length in rr:
     last=first+(length-1)*stride;mid=(first+last)//2
     times=[first,mid,last];window=(8*4096-1)/2*raw/rate
     phase=tone*advance([v-origin+window for v in times],target)
     sky=stage['target'];geom=advance([v-origin for v in times],sky)
     for channel in segment['channels']:
      i=channel['adc'];dt=[v-int(segment['reference_sample0']) for v in times]
      d=np.array([(int(channel['delay_q48'])+v*int(channel['delay_rate_q48']))/(2**48*rate) for v in dt])
      p=np.array([((int(channel['phase_u64'])+v*int(channel['phase_rate_i64']))%2**64)/2**64 for v in dt]);p=np.unwrap(p*2*np.pi)/(2*np.pi)
      phase[:,i]+=p-bb*d
      theory=np.zeros(3) if stage['name']=='off' else -tone*geom[:,i]
      descriptor_error=max(descriptor_error,float(np.max(np.abs(wrap((p-bb*d-theory)*360)))))
     # Independent midpoint confirms that linear geometric-series integration
     # is sufficiently accurate across this sub-second valid interval.
     curvature=np.max(np.abs(wrap((phase[1]-(phase[0]+phase[2])/2)*360)))
     if curvature>.01:raise RuntimeError('theory integration curvature exceeds 0.01 degree')
     for k,(i,j) in enumerate(PAIRS):
      a=phase[0,i]-phase[0,j];endphase=phase[2,i]-phase[2,j]
      pred[k]+=length*integrated_pair(a,endphase,length)
    pred/=count
    rows.append(dict(stage=stage['name'],sample0=start,count=count,z=z,pred=pred,power=power,coherence=coherence,snr=snr,descriptor_error=descriptor_error))
 if not rows:raise RuntimeError('no stable rows')
 base=[r for r in rows if r['stage']==STAGES[0]]
 factor=sum(r['count']*r['z']/r['pred'] for r in base)/sum(r['count'] for r in base);factor/=np.maximum(abs(factor),1e-300)
 basepower=sum(r['count']*r['power'] for r in base)/sum(r['count'] for r in base)
 import csv
 summary=[]
 with (out/'phase-comparison.csv').open('w') as f:
  w=csv.writer(f);w.writerow(['stage','sample0','target','reference','measured_deg','predicted_with_fixed_instrument_deg','error_deg','coherence','n_valid'])
  for name in STAGES:
   selected=[r for r in rows if r['stage']==name];seconds=sum(r['count'] for r in selected)*stride/raw
   if seconds<58:raise RuntimeError('insufficient stable valid duration: '+name)
   worst=0.;powerchange=0.;coh=1.;snr=100.;desc=0.
   for r in selected:
    expected=r['pred']*factor;error=wrap(np.angle(r['z']/expected,deg=True));worst=max(worst,float(np.max(abs(error[CROSS]))));powerchange=max(powerchange,float(np.max(abs(10*np.log10(r['power']/basepower)))));coh=min(coh,float(min(r['coherence'][CROSS])));snr=min(snr,float(min(r['snr'])));desc=max(desc,r['descriptor_error'])
    for k in CROSS:
     i,j=PAIRS[k];w.writerow([name,r['sample0'],j,i,-np.angle(r['z'][k],deg=True),-np.angle(expected[k],deg=True),-error[k],r['coherence'][k],r['count']])
   fraction=1-quality[name][1]/max(1,quality[name][0])
   summary.append(dict(stage=name,valid_fraction=fraction,valid_seconds=seconds,max_phase_error_deg=worst,max_power_change_db=powerchange,min_coherence=coh,min_snr_db=snr,max_descriptor_error_deg=desc,pass_limits=fraction>=.999 and worst<=1 and powerchange<=.2 and coh>=.99 and snr>=30 and desc<=.1))
 result={'status':'PASS' if all(s['pass_limits'] for s in summary) else 'FAIL','scope':'single-frequency relative phase with one fixed initial instrument reference; not absolute instrument calibration','stages':summary,'iers_sha256':hashlib.sha256(Path(IERS_A_FILE).read_bytes()).hexdigest(),'source_epoch':initial['epoch']}
 atomic_json(out/'quantitative.json',result)
 if result['status']!='PASS':raise RuntimeError('quantitative thresholds failed; see quantitative.json')

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--receiver',required=True);p.add_argument('--source',required=True);p.add_argument('--prepare-rate',type=int,choices=[160,320]);p.add_argument('--continuous-seconds',type=int);p.add_argument('--single-file',action='store_true');a=p.parse_args()
 if a.continuous_seconds is not None and not 60<=a.continuous_seconds<=28800:p.error('continuous seconds must be 60..28800')
 if a.single_file and not a.continuous_seconds:p.error('single file requires continuous recording')
 if a.continuous_seconds and not a.single_file:p.error('continuous recording currently requires single-file finalization')
 out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
 plan=(['prepare_rate']+PLAN if a.prepare_rate else list(PLAN))
 if a.continuous_seconds:plan=[x for x in plan if x not in STAGES]+[];plan.insert(plan.index('seal'),'continuous')
 if a.prepare_rate:plan.insert(plan.index('copy'),'park')
 if a.single_file:plan=[x for x in plan if x not in ('copy','quantitative')]+['consolidate']
 register(ROOT,out,'320 MS/s · 8小时跟踪与单文件封存' if a.continuous_seconds==28800 and a.single_file else '独立源跟踪 · 五状态定量核验','科学比较',[{'id':x,'label':x,'role':'test'} for x in plan],'500 ms全频录制；连续模式保持正确目标；失败保留数据；单文件模式结束后合并校验再清理本次分片。',task_id='-'.join(out.relative_to(ROOT/'build').parts),pid=os.getpid())
 done=[];phase='prepare_rate' if a.prepare_rate else 'preflight';record=None;bin_=None;models={'source':{},'receiver':{}};windows=[];oplog=[]
 def save():atomic_json(out/'progress.json',{'state':'RUNNING','step':phase,'pid':os.getpid(),'completed_steps':[{'name':s,'returncode':0} for s in done]})
 def hub_event(event):
  # Successful polling payloads are already represented by model/record evidence.
  # Keep errors verbatim, but do not duplicate full plan/history on every GET.
  compact=event if event.get('state')=='rejected' else {k:v for k,v in event.items() if k!='result'}
  with (out/'hub-events.jsonl').open('a') as f:f.write(json.dumps(compact)+'\n')
 c=HubClient(json.loads((HUB/'science/qualification.example.json').read_text()),hub_event);base='/api/v2/interferometer/sessions/'
 raw_call=c.call
 def network_event(value):
  with (out/'network-events.jsonl').open('a') as f:f.write(json.dumps({'utc':time.time(),**value})+'\n')
 def call(path,body=None):
  if body is not None:return raw_call(path,body)
  # A fresh recovery window for every read, including after a slow RF setup.
  return resilient_read(lambda:raw_call(path,timeout=8),time.monotonic()+CONTROL_WAIT_SECONDS,network_event)
 c.call=call

 def action(sid,name,**kw):
  op=str(uuid.uuid4());intent={'session':sid,'operation':op,'action':name,'body':kw};oplog.append(intent);atomic_json(out/'operations.json',oplog)
  def query():
   r=raw_call(base+sid+'/operations/'+op,timeout=8);intent['receipt']=r;atomic_json(out/'operations.json',oplog);return r
  return wait_operation(lambda:raw_call(base+sid+'/actions/'+name,dict(operation_id=op,**kw),timeout=15),query,op,network_event)
 invalid_since=None
 model_cursors={"source":str(uuid.UUID(int=0)),"receiver":str(uuid.UUID(int=0))}
 active_revision=None
 def sample(allowed_revisions=None):
  nonlocal invalid_since
  def log_retry(snapshot):
   with (out/'snapshot-retries.jsonl').open('a') as f:
    f.write(json.dumps({'phase':phase,'transport_error':snapshot.get('transport_error'),'status_sequence':snapshot.get('runtime',{}).get('latest_sequence'),'data_sequence':snapshot.get('data',{}).get('sequence'),'runtime_state':snapshot.get('runtime',{}).get('state'),'status_model':snapshot.get('runtime',{}).get('model'),'data_model':snapshot.get('data',{}).get('model')})+'\n')
  v=read_confirmed_snapshot(lambda:c.call(base+a.receiver+'/live?reference=0&target=1&bins='+str(bin_)),allowed_revisions or {active_revision},log_retry)
  s=None if a.continuous_seconds else c.call(base+a.source)
  if str(v['runtime'].get('model',{}).get('source_epoch'))!=str(epoch):raise RuntimeError('output source epoch changed')
  if s is not None and (s['state']!='SOURCE_RUNNING' or s['hardware_session_id']!=epoch):raise RuntimeError('source changed or stopped')
  if not v['valid_data']:
   atomic_json(out/'invalid-output-snapshot.json',{'source':s,'live':v,'phase':phase})
   if invalid_since is None:invalid_since=time.monotonic()
   elapsed=time.monotonic()-invalid_since
   partial=bounded_partial_product(v,allowed_revisions or {active_revision},elapsed)
   if not partial and not transient_switch_output(v,allowed_revisions,elapsed):raise RuntimeError('valid X output lost outside bounded model transition')
   with (out/'excluded-display-products.jsonl').open('a') as f:f.write(json.dumps({'phase':phase,'reason':'partial_product' if partial else 'model_switch','runtime':v['runtime'],'latest_history':(v['data'].get('history') or [None])[-1]})+'\n')
  else:invalid_since=None
  for key,sid in [('source',a.source),('receiver',a.receiver)]:
   while True:
    page=c.call(base+sid+'/models?after='+model_cursors[key])
    for batch in page['items']:models[key][batch['id']]=batch
    if page['items']:model_cursors[key]=page['next']
    if len(page['items'])<32:break
   atomic_json(out/(key+'-models.json'),models[key])
  return v
 try:
  save();import shutil
  if shutil.disk_usage(out).free<20*1024**3:raise RuntimeError('less than 20 GiB local review reserve')
  command(['ssh','astrolab@192.168.100.162','python3','-c',"'import shutil;assert shutil.disk_usage(\"/var/lib/xengine/measurements\").free>20*1024**3'"],out/'disk.log')
  if a.single_file:
   required=(a.continuous_seconds or 900)*32_000_000+20*1024**3
   import shlex
   check=f"import h5py,numpy,shutil,pathlib;assert shutil.disk_usage('/var/lib/xengine/measurements').free>{required};assert pathlib.Path('/opt/xengine/tools/t510_consolidate_recording.py').is_file()"
   command(['ssh','astrolab@192.168.100.162','/opt/xengine/tools-venv/bin/python','-c',shlex.quote(check)],out/'single-file-preflight.log')
  if a.prepare_rate:
   old_receiver=c.call(base+a.receiver);old_source=c.call(base+a.source)
   old_env=c.call('/api/v2/interferometer/environments/'+old_receiver['environment_id'])
   old_live=c.call(base+a.receiver+'/live?reference=0&target=1&bins=256')
   atomic_json(out/'previous-sessions.json',{'receiver':old_receiver,'source':old_source,'live':old_live})
   if old_live['runtime'].get('recording',{}).get('writer_active'):raise RuntimeError('existing recording must not be interrupted')
   if old_receiver['state']=='FAULT_STOPPED':
    fault=old_receiver['runtime'].get('fault_stop_operation')
    if not fault or c.call(base+a.receiver+'/operations/'+fault)['state']!='DONE':raise RuntimeError('unconfirmed previous fault stop')
    action(a.receiver,'stop')
   elif old_receiver['state'] not in ('STOPPED','DRAFT'):
    action(a.receiver,'stop')
   if old_source['state']=='SOURCE_RUNNING':action(a.source,'stop')
   elif old_source['state']=='FAULT_STOPPED':
    fault=old_source['runtime'].get('fault_stop_operation')
    if not fault or c.call(base+a.source+'/operations/'+fault)['state']!='DONE':raise RuntimeError('unconfirmed previous source fault stop')
    action(a.source,'stop')
   elif old_source['state'] not in ('STOPPED','DRAFT'):raise RuntimeError('previous source not safely stopped')
   cfg=dict(old_env['configuration']);rate=a.prepare_rate*1000000
   cfg.update(label=f'定量核验-{a.prepare_rate} MS/s（虚拟）',sample_rate_hz=rate,band_hz=[cfg['center_hz']-rate/2,cfg['center_hz']+rate/2-rate/4096])
   env=c.call('/api/v2/interferometer/environments',{'collector_id':old_env['collector_id'],'agent_node_id':old_env['agent_node_id'],'configuration':cfg})
   atomic_json(out/'prepared-environment.json',env)
   source=c.call(base.rstrip('/'),{'environment_id':env['id'],'kind':'source','source_session_id':None,'configuration':old_source['configuration']['session']})
   atomic_json(out/'prepared-source.json',source);a.source=source['id']
   receiver=c.call(base.rstrip('/'),{'environment_id':env['id'],'kind':'receiver','source_session_id':a.source,'configuration':{'input_kind':'dac_loopback','compensation':'tracking','recording_mode':'interactive','target':source['configuration']['session']['target']}})
   atomic_json(out/'prepared-receiver.json',receiver);a.receiver=receiver['id']
   bin_=round((220000000-cfg['center_hz'])/rate*4096)%4096
   action(a.receiver,'prepare_instrument');action(a.source,'source_configure');action(a.source,'timing_auto');action(a.source,'start');action(a.receiver,'start')
   deadline=time.monotonic()+START_VALID_SECONDS
   while True:
    receiver=c.call(base+a.receiver);live=c.call(base+a.receiver+'/live?reference=0&target=1&bins='+str(bin_))
    if receiver['state']=='OBSERVING' and receiver['runtime'].get('science_valid') and live['valid_data']:break
    if receiver['state'] in ('FAULT_STOPPED','RECONCILE_REQUIRED') or time.monotonic()>deadline:raise RuntimeError('new receiver did not become scientifically valid')
    time.sleep(2)
   atomic_json(out/'console.json',{'url':'http://192.168.99.119/?tab=science&environment='+env['id']+'&source='+a.source+'&receiver='+a.receiver})
   done.append(phase);phase='preflight';save()
  source=c.call(base+a.source);receiver=c.call(base+a.receiver);epoch=source['hardware_session_id'];target=source['configuration']['session']['target'];env=c.call('/api/v2/interferometer/environments/'+receiver['environment_id'])
  assert source['state']=='SOURCE_RUNNING' and receiver['state']=='OBSERVING' and receiver['source_session_id']==a.source
  assert env['configuration']['sample_rate_hz'] in (160000000,320000000) and source['configuration']['session']['tone_hz']==220000000
  bin_=round((220000000-env['configuration']['center_hz'])/env['configuration']['sample_rate_hz']*4096)%4096
  atomic_json(out/'initial.json',{'source':source,'receiver':receiver,'environment':env,'epoch':epoch});active_revision=int(c.call(base+a.receiver+'/live?reference=0&target=1&bins='+str(bin_))['runtime']['model']['model_tag']);sample();done.append(phase)
  phase='record';save();record=action(a.receiver,'record_start',mode='interactive',duration_seconds=a.continuous_seconds or 900,dump_ms=500,selection={'reference':0,'target':1,'bins':[bin_]});atomic_json(out/'recording.json',record);done.append(phase)
  for phase in ([] if a.continuous_seconds else STAGES):
   save();mode='off' if phase=='off' else 'tracking';sky=dict(target)
   if phase=='wrong_target':sky['ra_deg']=(sky['ra_deg']+30)%360
   previous=int(sample()['data']['model']['model_tag'])
   r=action(a.receiver,'target',compensation=mode,target=sky);revision=int(r['pending_revision']['revision_id']);deadline=time.monotonic()+140
   while True:
    v=sample({previous,revision})
    if v['valid_data'] and int(v['data']['model']['model_tag'])==revision:break
    if time.monotonic()>deadline:raise RuntimeError('new revision did not become effective')
    time.sleep(2)
   active_revision=revision
   start=int(v['runtime']['counters']['last_sample0'])+2*320000000;end=start+60*320000000
   while int(v['runtime']['counters']['last_sample0'])<end:
    time.sleep(3);v=sample()
    if int(v['data']['model']['model_tag'])!=revision:raise RuntimeError('unexpected external model change')
   windows.append({'name':phase,'revision':revision,'start':start,'end':end,'target':sky});atomic_json(out/'windows.json',windows);done.append(phase)
  phase='continuous' if a.continuous_seconds else 'seal';save();deadline=time.monotonic()+(a.continuous_seconds or 900)+SEAL_GRACE_SECONDS
  continuous_tag=active_revision
  while True:
   v=sample();r=v['runtime']['recording']
   if a.continuous_seconds and int(v['runtime']['model']['model_tag'])!=continuous_tag:raise RuntimeError('unexpected target change during continuous observation')
   if r.get('id')!=record['id']:raise RuntimeError('recording identity changed')
   if r.get('sealed'):break
   if time.monotonic()>deadline:raise MonitoringUnavailable('recording terminal state not confirmed by observer deadline')
   time.sleep(10 if a.continuous_seconds else 3)
  if a.continuous_seconds:done.append(phase);phase='seal';save()
  atomic_json(out/'recording-final.json',r)
  if not r.get('complete'):raise RuntimeError('recording ended incomplete')
  if a.continuous_seconds:
   for key in ('rx_missing_packets','missing_spectra','alignment_discarded_packets','duplicates','parse_errors','kernel_drops','kernel_packet_drops','kernel_freeze_events','ring_drops','gpu_errors'):
    if r['counters_last'][key]!=r['counters_before'][key]:raise RuntimeError('continuous recording counter changed: '+key)
   invalid=r['counters_last']['invalid_frames']-r['counters_before']['invalid_frames']
   expected=a.continuous_seconds*env['configuration']['sample_rate_hz']/4096
   if invalid/expected>.001:raise RuntimeError('continuous recording valid fraction below 99.9%')
  done.append(phase)
  if a.prepare_rate:
   phase='park';save();action(a.receiver,'stop');action(a.source,'stop');done.append(phase)
  remote=r['directory'];assert remote.startswith('/var/lib/xengine/measurements/experiment-') and '..' not in remote
  if not a.single_file:
   phase='copy';save();command(['rsync','-a','astrolab@192.168.100.162:'+remote+'/',str(out/'archive')+'/'],out/'copy.log');done.append(phase)
  phase='integrity';save();command(['ssh','astrolab@192.168.100.162','/opt/xengine/current/bin/xengine','--current-review',remote],out/'integrity.log');assert json.loads((out/'integrity.log').read_text())['status']=='PASS';done.append(phase)
  if a.single_file:
   phase='consolidate';save()
   command(['ssh','astrolab@192.168.100.162','/opt/xengine/tools-venv/bin/python','/opt/xengine/tools/t510_consolidate_recording.py',remote,'--remove-shards'],out/'consolidate.log')
   command(['scp','astrolab@192.168.100.162:'+remote+'/single-file-result.json',out/'single-file-result.json'],out/'receipt-copy.log')
   assert json.loads((out/'single-file-result.json').read_text())['status']=='PASS';done.append(phase)
  else:
   phase='quantitative';save();review(out);done.append(phase)
  atomic_json(out/'progress.json',{'state':'PASS','step':phase,'pid':os.getpid(),'completed_steps':[{'name':s,'returncode':0} for s in done]})
  atomic_json(out/'result.json',{'status':'PASS','steps':[{'name':s,'returncode':0} for s in done]})
 except BaseException as exc:
  atomic_json(out/'progress.json',{'state':'FAIL','step':phase,'pid':os.getpid(),'completed_steps':[{'name':s,'returncode':0} for s in done]})
  if record and not isinstance(exc,MonitoringUnavailable):
   try:
    v=c.call(base+a.receiver+'/live?reference=0&target=1&bins='+str(bin_))
    if v['runtime']['recording'].get('writer_active'):action(a.receiver,'record_stop')
   except Exception as cleanup:atomic_json(out/'cleanup-error.json',{'error':str(cleanup)})
  atomic_json(out/'result.json',{'status':'FAIL','failed_step':phase,'error':str(exc),'steps':[{'name':s,'returncode':0} for s in done]});raise
if __name__=='__main__':main()
