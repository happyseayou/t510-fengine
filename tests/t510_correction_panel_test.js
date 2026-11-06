const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const source=path.resolve(__dirname,'../rust/t510_time_rx/static/correction.js');
require(source);
const M=globalThis.T510CorrectionMath,BASE=9007199254740992n;
function hardware(id='0',phase=0,delay=0,rate=320){
  return {board_id:1,correction_id:id,model_tag:'0',configuration_crc32:Number(BigInt(id)&0xffffffffn),
    effective_sample0:id==='0'?'0':String(BASE+640000000n),valid:true,state:'VALID',committed:true,sample_rate_msps:rate,
    saturation_by_adc:Array(8).fill(0),capabilities:{delay_ns_min:-13000,delay_ns_max:13000},
    channels:Array.from({length:8},(_,adc)=>({adc,delay_ns:adc===1?delay:0,phase_deg:adc===1?phase:0,coarse_samples:0,coarse_ns:0,fine_ns:0}))};
}
function rows(h=hardware(),phase=0,firstSequence=1,start=BASE){
  const result=[];let sample=start;
  const rate=h.sample_rate_msps*1000000,step=BigInt(rate===160000000?8192:4096),total=rate*2/4096;
  for(let k=0;k<20;k++){
    const n=Math.floor((k+1)*total/20)-Math.floor(k*total/20),a=(typeof phase==='function'?phase(k):phase)*Math.PI/180;
    result.push({sequence:firstSequence+k,generation:1,board_id:1,correction_id:h.correction_id,model_tag:h.model_tag,
      configuration_crc32:h.configuration_crc32,effective_sample0:h.effective_sample0,
      sample0_start:String(sample),sample0_end:String(sample+BigInt(n-1)*step),data_time_s:Number(sample-BASE)/320000000,
      sample_rate_hz:rate,bin:256,baseband_hz:20000000,reference:0,target:1,n_valid:n,n_invalid:0,gaps:0,
      cross_re:1000*Math.cos(a),cross_im:1000*Math.sin(a),power_reference:1000,power_target:1000,
      phase_deg:a*180/Math.PI,unwrapped_phase_deg:a*180/Math.PI,coherence_amplitude:1,snr_db:40});
    sample+=BigInt(n)*step;
  }
  return result;
}
function test(name,fn){fn();console.log('PASS '+name);}
test('two-second weighted complex baseline, full uint64 sample times',()=>{
  for(const rate of [160,320]){
    const values=rows(hardware('0',0,0,rate),k=>k===19?90:0),r=M.window(values,256,0,1);
    const nLast=values.at(-1).n_valid,nOther=values.slice(0,-1).reduce((s,r)=>s+r.n_valid,0);
    assert.ok(Math.abs(r.phase_deg-Math.atan2(nLast,nOther)*180/Math.PI)<1e-10);
    assert.equal(r.duration_s,2);assert.equal(r.sample0_start,String(BASE));
  }
});
test('wrapped phase is averaged as complex data',()=>{
  const r=M.window(rows(hardware(),k=>k%2?179:-179),256,0,1);
  assert.ok(Math.abs(Math.abs(r.phase_deg)-180)<0.01);
});
test('short history, invalid frames and hidden gaps cannot form a baseline',()=>{
  assert.throws(()=>M.window(rows().slice(1),256,0,1));
  for(const field of ['n_invalid','gaps']){const r=rows();r[10][field]=1;assert.throws(()=>M.window(r,256,0,1));}
  const r=rows();r[10].sample0_end=String(BigInt(r[10].sample0_end)-4096n);assert.throws(()=>M.window(r,256,0,1));
});
test('model identity and ADC selection boundaries remain separate',()=>{
  const r=rows();r[10].correction_id='9007199254740993';assert.throws(()=>M.window(r,256,0,1));
  r[10].correction_id='0';r[10].reference=2;assert.throws(()=>M.window(r,256,0,1));
  const h=hardware('9007199254740993'),last=rows(h).at(-1);
  assert.equal(M.matches(last,h),true);assert.equal(M.matches(last,{...h,correction_id:'9007199254740992'}),false);
});
test('real phase and signed-delay predictions, no display offsets',()=>{
  const old=hardware(),baseline={hw:old,rows:[M.window(rows(old),256,0,1)]};
  for(const [phase,delay,measured] of [[90,0,90],[-90,0,-90],[0,3.125,-22.5],[0,-3.125,22.5],[0,1,-7.2]]){
    const h=hardware('1',phase,delay),r=M.window(rows(h,measured,21,BASE+640000000n),256,0,1);
    const c=M.comparison(h,baseline,r);assert.equal(c.status,'PASS');assert.ok(Math.abs(c.phase_error_deg)<1e-9);
    assert.equal(c.baseline_correction_id,'0');assert.equal(c.n_valid,156250);
  }
});
test('comparison applies the unchanged acceptance thresholds',()=>{
  const old=hardware(),baseline={hw:old,rows:[M.window(rows(old),256,0,1)]},h=hardware('1',90);
  const r=M.window(rows(h,92,21,BASE+640000000n),256,0,1);
  assert.ok(M.comparison(h,baseline,r).errors.includes('PHASE_ERROR_OVER_1_DEG'));
  assert.ok(M.comparison(h,baseline,{...r,phase_deg:90,snr_db:29}).errors.includes('SNR_BELOW_30_DB'));
  assert.ok(M.comparison(h,baseline,{...r,phase_deg:90,power_target:1200}).errors.includes('POWER_CHANGE_OVER_0_2_DB'));
});
async function contentionRetries(){
  const create=globalThis.T510CorrectionControl,delays=[];let attempts=0;
  const busy=()=>Object.assign(Error('busy'),{code:'HARDWARE_BUSY'});
  const safe=create(async()=>{if(++attempts<3)throw busy();return {committed:true};},async ms=>delays.push(ms));
  assert.equal((await safe('/api/correction',{})).committed,true);
  assert.equal(attempts,3);assert.deepEqual(delays,[250,500]);
  let uncertain=0;
  const timeout=create(async(_path,body)=>{if(body){uncertain++;throw Object.assign(Error('unknown outcome'),{code:'HARDWARE_TIMEOUT'});}return 'readback';});
  await assert.rejects(timeout('/api/correction',{}),/unknown outcome/);
  assert.equal(uncertain,1);assert.equal(await timeout('/api/correction'),'readback');
  let rejected=0;
  const bounded=create(async()=>{rejected++;throw busy();},async()=>{});
  await assert.rejects(bounded('/api/correction',{},2),/busy/);assert.equal(rejected,3);
  console.log('PASS bounded HARDWARE_BUSY retries, no replay after uncertain timeout, queue recovery');
}
contentionRetries().catch(e=>{console.error(e);process.exitCode=1;});
