// Run with Playwright on NODE_PATH. All write operations target this local
// deterministic API fixture; the lab board is never mutated by this suite.
const assert=require('node:assert/strict');
const fs=require('node:fs');const path=require('node:path');const http=require('node:http');
const {chromium}=require('playwright');
const ROOT=path.resolve(__dirname,'..'),STATIC=path.join(ROOT,'rust/t510_time_rx/static');
const OUT=path.resolve(process.argv[2]||path.join(ROOT,'build/correction-browser-tests'));fs.mkdirSync(OUT,{recursive:true});
const MATH_SOURCE=path.join(STATIC,'correction.js');require(MATH_SOURCE);
const M=globalThis.T510CorrectionMath;
const start=9007199254740992n;
let seq=0,sample=start,generation=1,frame=0,data=[],events=[],writes=[],paused=false;
let activeHardware=0,maxHardware=0,holdNextRead=false,releaseRead=null,held=false;
let settings={sample_rate_msps:320,center_mhz:200,output_mode:'spec_only'};
let monitor={reference:0,target:1,bins:[256],enabled:true};
let hw={board_id:1,correction_id:'4',model_tag:'0',configuration_crc32:4,effective_sample0:String(start),valid:true,
  committed:true,output_applied:true,state:'APPLIED',sample_rate_msps:320,saturation_by_adc:Array(8).fill(0),
  capabilities:{delay_ns_min:-12796.875,delay_ns_max:12796.875},
  channels:Array.from({length:8},(_,adc)=>({adc,delay_ns:0,phase_deg:0,coarse_samples:0,coarse_ns:0,fine_ns:0}))};
function append(count){
  for(let i=0;i<count;i++){
    const rate=hw.sample_rate_msps*1000000,step=rate===160000000?8192n:4096n;
    const n=Math.floor((frame+1)*rate/40960)-Math.floor(frame*rate/40960);frame++;
    const first=sample,last=sample+BigInt(n-1)*step;
    for(const bin of monitor.bins){
      const frequency=(bin<2048?bin:bin-4096)*rate/4096;
      const target=hw.channels[monitor.target],ref=hw.channels[monitor.reference];
      const phase=M.wrap(.3+target.phase_deg-ref.phase_deg-360*frequency*(target.delay_ns-ref.delay_ns)/1e9),a=phase*Math.PI/180;
      data.push({sequence:++seq,generation,board_id:1,correction_id:hw.correction_id,model_tag:hw.model_tag,
        configuration_crc32:hw.configuration_crc32,effective_sample0:hw.effective_sample0,sample0_start:String(first),sample0_end:String(last),
        data_time_s:Number(first)/320000000,sample_rate_hz:rate,bin,baseband_hz:frequency,
        reference:monitor.reference,target:monitor.target,n_valid:n,n_invalid:0,gaps:0,cross_re:1000*Math.cos(a),cross_im:1000*Math.sin(a),
        power_reference:1000,power_target:1000,phase_deg:phase,unwrapped_phase_deg:phase,coherence_amplitude:1,snr_db:52.5});
    }
    sample+=BigInt(n)*step;
  }
  if(data.length>4096)data.splice(0,data.length-4096);
}
append(90);
function json(response,value,status=200){response.writeHead(status,{'content-type':'application/json','cache-control':'no-store'});response.end(JSON.stringify(value));}
const server=http.createServer(async(request,response)=>{
  try{
    const url=new URL(request.url,'http://localhost');let body='';for await(const piece of request)body+=piece;
    const value=body?JSON.parse(body):null;
    if(url.pathname==='/favicon.ico'){response.writeHead(204);return response.end();}
    if(url.pathname==='/api/state')return json(response,{config:settings,stats:{packets_per_sec:paused?0:1250000}});
    if(url.pathname==='/api/correction'){
      activeHardware++;maxHardware=Math.max(maxHardware,activeHardware);
      try{
        if(request.method==='GET'&&holdNextRead){holdNextRead=false;held=true;await new Promise(resolve=>releaseRead=resolve);held=false;}
        if(request.method==='POST'){
          if(value.expected_correction_id!==hw.correction_id)return json(response,{code:'STALE_CORRECTION_ID',message:'stale model'},409);
          writes.push(value);hw.correction_id=String(BigInt(hw.correction_id)+1n);hw.model_tag=value.model_tag;hw.configuration_crc32++;
          hw.effective_sample0=String(sample);
          for(const update of value.channels){
            const row=hw.channels[update.adc];Object.assign(row,update);
            const period=1000/hw.sample_rate_msps;row.coarse_samples=Math.round(row.delay_ns/period);row.coarse_ns=row.coarse_samples*period;row.fine_ns=row.delay_ns-row.coarse_ns;
          }
        }
        return json(response,structuredClone(hw));
      }finally{activeHardware--;}
    }
    if(url.pathname==='/api/correction/data'){
      if(!paused)append(3);const since=Number(url.searchParams.get('since_seq')||0);
      let selected=data.filter(row=>row.sequence>since);selected=url.searchParams.get('tail')==='1'?selected.slice(-512):selected.slice(0,512);
      return json(response,{config:monitor,generation,directory:`/measurements/test-${generation}`,agent_configured:true,
        rows:selected,last_sequence:seq,log_errors:0,...(url.searchParams.get('events')==='0'?{}:{events})});
    }
    if(url.pathname==='/api/correction/event'){events.push({kind:'operator_event',event:value});return json(response,{});}
    if(url.pathname==='/api/correction/monitor'){
      monitor=value;generation++;data=[];append(25);events=[];return json(response,{generation,config:monitor,rows:[]});
    }
    if(url.pathname==='/api/config'){settings={...settings,...value};return json(response,{config:settings});}
    if(url.pathname.startsWith('/api/correction/export.'))return json(response,{records:events});
    let file=url.pathname==='/'||url.pathname==='/correction'?'correction.html':url.pathname==='/preview'?'index.html':url.pathname.replace('/static/','');
    let content;
    if(file==='echarts.min.js')content=Buffer.concat([1,2,3].map(n=>fs.readFileSync(path.join(STATIC,`echarts.part${n}.js`))));
    else content=fs.readFileSync(path.join(STATIC,path.basename(file)));
    response.writeHead(200,{'content-type':file.endsWith('.css')?'text/css':file.endsWith('.js')?'application/javascript':'text/html; charset=utf-8'});response.end(content);
  }catch(error){json(response,{error:String(error)},500);}
});
async function main(){
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:1050},deviceScaleFactor:1});const errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    await page.goto(`http://127.0.0.1:${server.address().port}/`);
    await page.waitForFunction(()=>document.getElementById('corrOutputStatus').textContent.includes('已在接收数据中生效'));
    assert.equal(await page.locator('#corrAdvanced').getAttribute('open'),null);
    await page.screenshot({path:path.join(OUT,'desktop-initial.png'),fullPage:true});
    await page.click('#corrBaseline');await page.waitForFunction(()=>document.getElementById('corrBaselineBadge').textContent==='模型 4');
    await page.click('#corrPresetPlus90');
    assert.equal(await page.inputValue('#corrSelectedPhase'),'90');assert.equal(writes.length,0);
    assert.ok((await page.textContent('#corrPrediction')).includes('+90.00'));
    await page.click('#corrApply');
    await page.waitForFunction(()=>document.getElementById('corrMeasured').textContent==='+90.00°');
    await page.waitForFunction(()=>document.querySelector('#corrHistoryBody tr td')?.textContent==='5');
    assert.equal(await page.textContent('#corrHistoryBody tr td:nth-child(2)'),'220.000');
    assert.equal(await page.textContent('#corrBin option'),'220.000 MHz');
    assert.equal(writes.length,1);assert.equal(writes[0].channels.length,1);assert.equal(writes[0].channels[0].adc,1);
    assert.equal(await page.textContent('#corrPhaseError'),'+0.00°');
    const options=await page.evaluate(()=>echarts.getInstanceByDom(document.getElementById('corrPhaseChart')).getOption());
    assert.equal(options.xAxis[0].min,-30);assert.equal(options.xAxis[0].max,0);
    const values=options.series[0].data.map(row=>row.value);
    assert.ok(values.every(([x])=>x>=-30&&x<=0));
    assert.ok(values.some(([,y])=>Math.abs(y-.3)<1e-6));assert.ok(values.some(([,y])=>Math.abs(y-90.3)<1e-6));
    assert.ok(options.series[0].markLine.data.some(v=>v.name==='基线'&&Math.abs(v.yAxis-.3)<1e-6));
    assert.ok(events.some(e=>e.event.type==='comparison'&&e.event.comparison.theory_deg===90));
    console.log('PASS real DOM baseline, one-input atomic apply, true IQ phase and bounded data-time axis');
    await page.screenshot({path:path.join(OUT,'desktop-plus90.png'),fullPage:true});
    await page.click('#corrApply');await page.waitForFunction(()=>document.getElementById('corrOutputStatus').textContent.includes('模型 6'));
    await page.waitForFunction(()=>document.getElementById('corrMeasured').textContent==='+90.00°');
    assert.equal(hw.channels[1].phase_deg,90);console.log('PASS repeated +90 remains absolute, not cumulative');
    await page.click('#corrPresetMinus90');await page.click('#corrApply');
    await page.waitForFunction(()=>document.getElementById('corrMeasured').textContent==='-90.00°');
    await page.click('#corrPresetPlusSample');await page.click('#corrApply');
    await page.waitForFunction(()=>document.getElementById('corrMeasured').textContent==='-22.50°');
    console.log('PASS signed phase and coarse-delay presets produce the expected measured differences');
    holdNextRead=true;
    await page.waitForFunction(()=>document.getElementById('corrApply').disabled===false);
    const limit=Date.now()+10000;while(!held){if(Date.now()>limit)throw Error('background hardware read did not start');await new Promise(r=>setTimeout(r,100));}
    const before=writes.length;await page.click('#corrPresetFine');await page.click('#corrApply');
    await new Promise(r=>setTimeout(r,250));assert.equal(writes.length,before);releaseRead();
    await page.waitForFunction(()=>document.getElementById('corrMeasured').textContent==='-7.20°');
    assert.equal(writes.length,before+1);assert.equal(maxHardware,1);
    console.log('PASS applying while a background hardware read is in flight serializes correctly');
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:path.join(OUT,'mobile.png'),fullPage:true});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
    await page.setViewportSize({width:1440,height:1050});
    await page.fill('#corrFrequency','220,230');await page.click('#corrMonitor');
    await page.waitForFunction(()=>document.getElementById('corrBaselineBadge').textContent==='尚未记录');
    await page.waitForTimeout(250);await page.click('#corrBaseline');
    await page.waitForFunction(()=>document.getElementById('corrBaselineBadge').textContent.startsWith('模型'));
    assert.equal(monitor.bins.length,2);assert.equal(await page.locator('#corrBin option').count(),2);
    await page.selectOption('#corrBin','384');await page.click('#corrPresetPlus90');await page.click('#corrApply');
    await page.waitForFunction(()=>document.getElementById('corrVerdict').textContent==='与理论一致');
    const baseline=events.findLast(e=>e.event.type==='baseline').event.baseline;assert.equal(baseline.rows.length,2);
    console.log('PASS multiple frequency bins reset the baseline and retain independent real comparisons');
    await page.click('#corrAdvanced summary');await page.fill('#corrPhase2','45');await page.click('#corrApplyAll');
    await page.waitForFunction(()=>!document.getElementById('corrApplyAll').disabled);
    assert.equal(writes.at(-1).channels.length,8);assert.equal(hw.channels[2].phase_deg,45);
    await page.screenshot({path:path.join(OUT,'desktop-advanced.png'),fullPage:true});
    console.log('PASS eight-input edits are available in the expandable atomic batch form');
    paused=true;await page.waitForFunction(()=>document.getElementById('corrVerdict').textContent==='数据已暂停');
    assert.equal(await page.textContent('#corrMeasured'),'—');
    console.log('PASS stopped streams do not display stale results as current');
    paused=false;hw.sample_rate_msps=160;hw.correction_id='20';hw.configuration_crc32=20;hw.effective_sample0=String(sample);
    for(const row of hw.channels)Object.assign(row,{delay_ns:0,phase_deg:0,coarse_samples:0,coarse_ns:0,fine_ns:0});
    settings.sample_rate_msps=160;monitor.bins=[512];generation++;data=[];append(25);
    await page.waitForFunction(()=>document.getElementById('corrRate').textContent==='160 MS/s');
    await page.fill('#corrFrequency','220');await page.click('#corrMonitor');
    await page.waitForFunction(()=>!document.getElementById('corrBaseline').disabled);await page.click('#corrBaseline');
    await page.waitForFunction(()=>document.getElementById('corrBaselineBadge').textContent==='模型 20');
    await page.click('#corrPresetPlusSample');assert.equal(await page.inputValue('#corrSelectedDelay'),'6.25');
    await page.click('#corrApply');await page.waitForFunction(()=>document.getElementById('corrMeasured').textContent==='-45.00°');
    hw.valid=false;hw.output_applied=false;hw.state='FAULT';await page.click('#corrRead');
    await page.waitForFunction(()=>document.getElementById('corrVerdict').textContent==='硬件参数未核验');
    assert.equal(await page.textContent('#corrMeasured'),'—');assert.equal(await page.isDisabled('#corrApply'),true);
    console.log('PASS matching packet identities never turn an unverified hardware readback into a passing result');
    assert.deepEqual(errors,[]);console.log('PASS 160 MS/s uses 6.25 ns samples and measures the expected -45 degrees, no browser errors');
    fs.writeFileSync(path.join(OUT,'browser-result.json'),JSON.stringify({status:'PASS',writes:writes.length,errors,max_hardware_requests:maxHardware},null,2)+'\n');
  }finally{await browser.close();server.close();}
}
main().catch(error=>{console.error(error);server.close();process.exitCode=1;});
