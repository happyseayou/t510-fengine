/* The experiment view renders received measurements and verified hardware
 * readbacks. Draft parameters never alter plotted IQ or measured numbers. */
(() => {
  const root=document.getElementById('correctionApp');if(!root)return;
  const M=globalThis.T510CorrectionMath,$=id=>document.getElementById(id);
  const colors={blue:'#6abbf3',amber:'#e6b965',gray:'#8594a5',muted:'#9aacc0',line:'#293747',green:'#6bd6b0'};
  const fmt=(n,d=2)=>Number.isFinite(n)?n.toFixed(d):'—';
  const signed=(n,d=2)=>Number.isFinite(n)?`${n>=0?'+':''}${n.toFixed(d)}`:'—';
  const seconds=(a,b)=>Number(BigInt(a)-BigInt(b))/320000000;
  const set=(id,text)=>{$(id).textContent=text;};
  const channels=Array.from({length:8},(_,adc)=>`<option value="${adc}">CH${adc}</option>`).join('');
  $('corrRef').innerHTML=channels;$('corrTarget').innerHTML=channels;$('corrTarget').value='1';
  $('corrChannelBody').innerHTML=Array.from({length:8},(_,adc)=>`<tr><td>CH${adc}</td><td><input id="corrDelay${adc}" type="number" step="0.001" value="0" aria-label="CH${adc}延迟 ns"></td><td><input id="corrPhase${adc}" type="number" min="-180" max="180" step="0.1" value="0" aria-label="CH${adc}相位 °"></td><td id="corrCoarse${adc}">—</td><td id="corrFine${adc}">—</td></tr>`).join('');
  const phaseChart=echarts.init($('corrPhaseChart')),phasorChart=echarts.init($('corrPhasorChart'));
  const observer=new ResizeObserver(()=>{phaseChart.resize();phasorChart.resize();render();});
  observer.observe($('corrPhaseChart'));observer.observe($('corrPhasorChart'));
  let hw=null,config=null,monitor=null,rows=[],since=0,generation=null,baseline=null;
  let busy=false,hardwarePolling=false,polling=false,recording=false,logErrors=0;
  let lastAdvance=-Infinity,lastHardware=0,rate=0,selectionInitialized=false,selectionTouched=false;
  let hardwareNotice=false,errorSource=null,restoreEvents=[],history=new Map(),recorded=new Map();
  let sessionDirectory=null;

  function showError(message,source='action'){errorSource=source;set('corrError',message);$('corrError').hidden=!message;}
  async function api(path,body){
    const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const value=await response.json();
    if(!response.ok){
      const code=value.code||value.error?.code;
      const error=Error(code==='HARDWARE_BUSY'?'板端正在处理其他请求，本次操作尚未执行，请稍后重试。':
        value.message||value.error?.message||(typeof value.error==='string'?value.error:JSON.stringify(value)));
      error.code=code;throw error;
    }
    return value.result??value;
  }
  const hardwareApi=globalThis.T510CorrectionControl(api);
  const target=()=>Number($('corrTarget').value),reference=()=>Number($('corrRef').value);
  const activeBin=()=>Number($('corrBin').value||monitor?.bins?.[0]||256);
  const fresh=()=>monitor?.enabled&&performance.now()-lastAdvance<2000&&rate>0;
  function chosenBins(){
    if(!config||!hw)throw Error('请等待采样率与硬件参数读回');
    const frequencies=$('corrFrequency').value.split(/[,，]/).map(s=>Number(s.trim()));
    if(!frequencies.length||frequencies.length>8||frequencies.some(f=>!Number.isFinite(f)))throw Error('请输入 1～8 个观测频率，以逗号分隔');
    const fs=hw.sample_rate_msps*1e6;
    const bins=frequencies.map(f=>{
      const k=Math.round((f-config.center_mhz)*1e6/fs*4096);
      if(k< -2048||k>2047)throw Error('观测频率超出当前采样率的 FFT 频段');
      return (k+4096)%4096;
    });
    if(new Set(bins).size!==bins.length)throw Error('多个频率落在同一 FFT 频点，请保留一个');
    if(reference()===target())throw Error('参考输入与目标输入请选择不同通道');
    return bins;
  }
  function selectionMatches(){
    try{return monitor?.enabled&&monitor.reference===reference()&&monitor.target===target()&&JSON.stringify(chosenBins())===JSON.stringify(monitor.bins);}
    catch{return false;}
  }
  function rf(bin,fs=hw?.sample_rate_msps*1e6){return config?config.center_mhz+(bin<2048?bin:bin-4096)*fs/4096/1e6:NaN;}
  function syncSelected(){
    const adc=target();$('corrSelectedDelay').value=$(`corrDelay${adc}`).value;$('corrSelectedPhase').value=$(`corrPhase${adc}`).value;
    set('corrEditTitle',`调整 CH${adc}`);set('corrApply',`应用到 CH${adc}`);renderDraft();
  }
  function renderDraft(){
    const adc=target(),actual=hw?.channels?.find(c=>c.adc===adc);
    const delay=Number($(`corrDelay${adc}`).value),phase=Number($(`corrPhase${adc}`).value);
    const dirty=actual&&(delay!==actual.delay_ns||phase!==actual.phase_deg);
    set('corrDraftState',dirty?'待应用':'与硬件一致');$('corrDraftState').style.color=dirty?colors.amber:'';
    set('corrAppliedValues',actual?`硬件实际：${fmt(actual.delay_ns,6)} ns · ${signed(actual.phase_deg,3)}°`:'正在读取硬件实际值');
    const old=baseline?.rows.find(r=>r.bin===activeBin()&&r.reference===reference()&&r.target===target());
    if(old&&actual){
      const beforeT=baseline.hw.channels.find(c=>c.adc===target()),beforeR=baseline.hw.channels.find(c=>c.adc===reference());
      const refDelay=Number($(`corrDelay${reference()}`).value),refPhase=Number($(`corrPhase${reference()}`).value);
      const prediction=M.wrap((phase-refPhase)-(beforeT.phase_deg-beforeR.phase_deg)-360*old.baseband_hz*((delay-refDelay)-(beforeT.delay_ns-beforeR.delay_ns))/1e9);
      set('corrPrediction',`${signed(prediction)}°`);set('corrPredictionHint',dirty?'待应用参数的预计值':'当前设置的预计变化');
    }else{set('corrPrediction','—');set('corrPredictionHint','先记录基线，再查看预计变化');}
  }
  function updateBinOptions(){
    if(!monitor||!hw||!config)return;
    const key=`${monitor.bins.join(',')}/${config.center_mhz}/${hw.sample_rate_msps}`;if($('corrBin').dataset.bins===key)return;
    const old=$('corrBin').value;$('corrBin').innerHTML=monitor.bins.map(bin=>`<option value="${bin}">${fmt(rf(bin),3)} MHz</option>`).join('');
    if(monitor.bins.includes(Number(old)))$('corrBin').value=old;
    $('corrBin').dataset.bins=key;
  }
  function initializeSelection(){
    if(selectionInitialized||!hw||!config||!monitor)return;
    if(!selectionTouched&&monitor.enabled){
      $('corrRef').value=String(monitor.reference);$('corrTarget').value=String(monitor.target);
      $('corrFrequency').value=monitor.bins.map(bin=>fmt(rf(bin),6)).join(',');
    }
    selectionInitialized=true;updateBinOptions();syncSelected();
  }
  async function read(fill=true,background=false){
    hw=await hardwareApi('/api/correction',undefined,background?0:6);lastHardware=performance.now();hardwareNotice=false;
    if(errorSource==='hardwarePoll')showError('','hardwarePoll');
    for(const c of hw.channels||[]){
      if(fill){$(`corrDelay${c.adc}`).value=c.delay_ns;$(`corrPhase${c.adc}`).value=c.phase_deg;}
      set(`corrCoarse${c.adc}`,`${c.coarse_samples} 样本 / ${fmt(c.coarse_ns,6)} ns`);set(`corrFine${c.adc}`,fmt(c.fine_ns,6));
      $(`corrDelay${c.adc}`).min=hw.capabilities.delay_ns_min;$(`corrDelay${c.adc}`).max=hw.capabilities.delay_ns_max;
    }
    $('corrSelectedDelay').min=hw.capabilities.delay_ns_min;$('corrSelectedDelay').max=hw.capabilities.delay_ns_max;
    if(fill)syncSelected();initializeSelection();restoreBaseline();render();return hw;
  }
  function draftChannels(all=false,zero=false){
    const adcs=all?Array.from({length:8},(_,i)=>i):[target()];
    const result=adcs.map(adc=>({adc,delay_ns:zero?0:Number($(`corrDelay${adc}`).value),phase_deg:zero?0:Number($(`corrPhase${adc}`).value)}));
    if(result.some(c=>!Number.isFinite(c.delay_ns)||!Number.isFinite(c.phase_deg)))throw Error('延迟和相位必须是有限数字');
    return result;
  }
  async function apply(all=false,zero=false){
    if(!hw)await read(false);
    const channels=draftChannels(all,zero);
    await hardwareApi('/api/correction',{expected_board_id:hw.board_id,expected_correction_id:hw.correction_id,model_tag:'0',channels});
    await read(true);
  }
  async function observe(){
    if(!hw)await read();
    await api('/api/correction/monitor',{reference:reference(),target:target(),bins:chosenBins(),enabled:true});
    baseline=null;history.clear();recorded.clear();rows=[];since=0;generation=null;restoreEvents=[];lastAdvance=-Infinity;
    $('corrBin').dataset.bins='';await poll();
  }
  function restoreBaseline(){
    if(baseline||!hw||generation===null||!monitor)return;
    const candidates=restoreEvents.filter(e=>e.kind==='operator_event'&&e.event?.type==='baseline').reverse();
    const saved=candidates.find(e=>{const b=e.event.baseline;return b?.generation===generation&&b.hw?.board_id===hw.board_id&&b.hw.sample_rate_msps===hw.sample_rate_msps&&
      b.rows?.length===monitor.bins.length&&b.rows.every(r=>monitor.bins.includes(r.bin)&&r.reference===monitor.reference&&r.target===monitor.target&&M.matches(r,b.hw));});
    if(saved){baseline=structuredClone(saved.event.baseline);restoreEvents=[];}
  }
  function measurementFor(bin){
    if(!monitor||!hw?.valid||!hw.output_applied||!fresh()||!selectionMatches())return null;
    try{const r=M.window(rows,bin,monitor.reference,monitor.target);return M.matches(r,hw)?r:null;}catch{return null;}
  }
  function availableSeconds(){
    if(!monitor||!hw)return 0;const selected=rows.filter(r=>r.bin===activeBin()&&r.reference===monitor.reference&&r.target===monitor.target);
    const latest=selected.at(-1);if(!latest||!M.matches(latest,hw))return 0;
    let n=0,next=null;const step=BigInt(latest.sample_rate_hz===160000000?8192:4096),identity=M.identity(latest);
    for(let i=selected.length-1;i>=0;i--){const r=selected[i],a=BigInt(r.sample0_start),b=BigInt(r.sample0_end);
      if(M.identity(r)!==identity||r.n_invalid||r.gaps||r.n_valid<=0||(next!==null&&b+step!==next)||(b-a)/step+1n!==BigInt(r.n_valid))break;
      n+=r.n_valid;next=a;if(n*4096/latest.sample_rate_hz>=2)break;
    }
    return Math.min(2,n*4096/latest.sample_rate_hz);
  }
  async function captureBaseline(){
    await read(false);if(!selectionMatches()||!hw.valid||hw.state==='PENDING'||!fresh())throw Error('请先更新观测，并等待当前模型的有效数据');
    if(logErrors||hw.saturation_by_adc.some(n=>n!==0))throw Error('实验记录或饱和计数异常，当前数据不能用于基线');
    const measurements=monitor.bins.map(bin=>M.window(rows,bin,monitor.reference,monitor.target));
    if(measurements.some(r=>!M.matches(r,hw)))throw Error('当前数据与硬件模型不一致，请稍后记录基线');
    if(measurements.some(r=>!Number.isFinite(r.snr_db)||r.snr_db<30||r.phase_span_deg>1||r.power_span_db>.2))throw Error('基线的单音 SNR 或稳定性不满足验收门限');
    const candidate={hw:structuredClone(hw),generation,rows:measurements.map(r=>structuredClone(r))};
    await api('/api/correction/event',{type:'baseline',baseline:candidate});baseline=candidate;history.clear();recorded.clear();render();
  }
  async function recordComparisons(){
    if(recording||!baseline||!hw||hw.correction_id===baseline.hw.correction_id||busy||logErrors||!fresh())return;recording=true;
    const saved=baseline,gen=generation;
    try{
      for(const bin of monitor.bins){
        if(baseline!==saved||generation!==gen)break;
        const r=measurementFor(bin),key=`${generation}/${hw.correction_id}/${hw.configuration_crc32}/${bin}`;
        if(!r)continue;
        let independent;try{independent=M.window(rows,bin,monitor.reference,monitor.target,2,recorded.get(key)||0);}catch{continue;}
        if(!M.matches(independent,hw))continue;
        const result=M.comparison(structuredClone(hw),saved,independent);
        await api('/api/correction/event',{type:'comparison',comparison:result});
        recorded.set(key,independent.sequence);history.set(key,result);while(history.size>32)history.delete(history.keys().next().value);
      }
    }catch(e){showError(`结果记录失败：${e.message}`,'journal');}finally{recording=false;}
  }
  function setVerdict(text,tone='neutral'){set('corrVerdict',text);$('corrVerdict').className=`corr-verdict ${tone}`;}
  function status(){
    const receiving=fresh(),chosen=selectionMatches();
    const selected=rows.findLast(r=>r.bin===activeBin()&&r.reference===monitor?.reference&&r.target===monitor?.target);
    const seen=receiving&&selected&&hw?.valid&&hw.output_applied&&M.matches(selected,hw)&&selected.n_valid>0;
    $('corrConnectionDot').className=receiving?'good':rate>0?'':'bad';
    set('corrConnection',receiving?`板 ${hw?.board_id??'—'} · 实时接收`:'等待实时数据');
    set('corrRate',hw?`${hw.sample_rate_msps} MS/s`:'采样率 —');
    set('corrPair',monitor?`CH${monitor.target} 相对 CH${monitor.reference}`:'请选择输入');
    set('corrOutputStatus',busy?'正在执行硬件操作，请等待…':!chosen?'观测选择已修改，点击「更新观测」':hardwareNotice?'板端忙，稍后自动读取':
      !receiving?'当前没有新的接收数据':!hw?'正在读取硬件身份':!hw.valid?'硬件参数未核验，请重新读取':hw.state==='PENDING'?`模型 ${hw.correction_id} 已提交，等待输出`:
      seen?`模型 ${hw.correction_id} 已在接收数据中生效`:`等待接收端确认模型 ${hw.correction_id}`);
    for(const id of ['corrRead','corrMonitor','corrBaseline','corrApplyAll','corrZero'])$(id).disabled=busy;
    const writable=hw?.valid&&hw.state!=='PENDING';$('corrApply').disabled=busy||!writable||!chosen;
    $('corrApplyAll').disabled=busy||!writable;$('corrZero').disabled=busy||!writable;
    for(const name of ['Plus90','Minus90','PlusSample','MinusSample','Fine','Zero'])$(`corrPreset${name}`).disabled=busy||!hw;
    set('corrApply',busy?'正在操作…':`应用到 CH${target()}`);
    $('corrBaseline').disabled=busy||!chosen||!receiving||!writable;
    set('corrBaselineBadge',baseline?`模型 ${baseline.hw.correction_id}`:'尚未记录');
    const base=baseline?.rows.find(r=>r.bin===activeBin());
    set('corrBaselineInfo',base?`已记录 ${fmt(base.duration_s,1)} 秒基线 · 原始相位 ${signed(base.phase_deg,3)}°。重新记录会替换当前对比参考。`:'保持当前参数稳定，取得两秒有效数据后记录。');
    const changed=baseline&&hw&&baseline.hw.correction_id!==hw.correction_id;
    for(let step=1;step<=4;step++)$(`corrStep${step}`).className=step===1?(chosen?'done':'active'):step===2?(baseline?'done':chosen?'active':''):step===3?(changed&&seen?'done':baseline?'active':''):changed&&seen?'active':'';
    if(hw){
      set('corrModelSummary',`板 ${hw.board_id} · 模型 ${hw.correction_id}`);
      const entries=[['硬件状态',hw.state],['输出已确认',String(hw.output_applied)],['补偿编号',hw.correction_id],['全局模型 tag',hw.model_tag],['生效 sample0',hw.effective_sample0],['配置 CRC',String(hw.configuration_crc32)],['逐路饱和计数',hw.saturation_by_adc.join(' / ')]];
      $('corrHardwareDetails').replaceChildren(...entries.flatMap(([key,value])=>{const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=key;dd.textContent=value;return [dt,dd];}));
      const sample=1000/hw.sample_rate_msps;set('corrPresetPlusSample',`+${fmt(sample,3)} ns`);set('corrPresetMinusSample',`−${fmt(sample,3)} ns`);
    }
    const fs=hw?.sample_rate_msps*1e6;
    set('corrObserveMeta',config&&fs?`中心 ${fmt(config.center_mhz,3)} MHz · 基带 ${signed((activeBin()<2048?activeBin():activeBin()-4096)*fs/4096/1e6,3)} MHz`:'读取当前频段…');
    return {seen,selected,receiving};
  }
  function renderMetrics(live){
    const r=measurementFor(activeBin()),available=availableSeconds();
    $('corrProgressBar').style.width=`${available*50}%`;set('corrProgressText',live.receiving?`连续有效数据 ${fmt(available,1)} / 2.0 秒`:'等待新数据');
    set('corrCoherence',fmt((r||live.selected)?.coherence_amplitude,6));set('corrSnr',`${fmt((r||live.selected)?.snr_db,1)} dB`);
    set('corrValid',r?r.n_valid.toLocaleString(): '—');set('corrQualityNote',logErrors?`记录错误 ${logErrors}`:'过渡与无效帧不参与两秒统计');
    for(const id of ['corrTheory','corrMeasured','corrPhaseError','corrPowerDelta'])set(id,'—');
    if(logErrors){setVerdict('记录异常，结果不可用于验收','bad');return null;}
    if(!baseline){setVerdict('先记录基线');return null;}
    if(!hw?.valid){setVerdict('硬件参数未核验','bad');return null;}
    if(!live.receiving){setVerdict('数据已暂停','warn');return null;}
    if(!live.seen){setVerdict('等待新模型输出','warn');return null;}
    if(!r){setVerdict('积累两秒有效数据','warn');return null;}
    const result=M.comparison(hw,baseline,r);
    set('corrTheory',`${signed(result.theory_deg)}°`);set('corrMeasured',`${signed(result.measured_delta_deg)}°`);
    set('corrPhaseError',`${signed(result.phase_error_deg)}°`);set('corrPowerDelta',`${signed(result.power_target_change_db,3)} dB`);
    if(hw.correction_id===baseline.hw.correction_id)setVerdict('基线已就绪');
    else setVerdict(result.status==='PASS'?'与理论一致':'超出验收门限',result.status==='PASS'?'good':'bad');return result;
  }
  function renderPlots(result){
    const chosen=rows.filter(r=>r.bin===activeBin()&&r.reference===monitor?.reference&&r.target===monitor?.target);
    const newest=chosen.at(-1);if(!newest){phaseChart.clear();phasorChart.clear();return;}
    const duration=Number($('corrWindow').value),unwrapped=$('corrPhaseMode').value==='unwrapped';
    const visible=chosen.filter(r=>seconds(r.sample0_start,newest.sample0_start)>=-duration);
    const changes=[];let previous=null;
    for(const row of visible){const key=`${row.correction_id}/${row.model_tag}/${row.configuration_crc32}`;
      if(previous!==null&&key!==previous)changes.push({xAxis:seconds(row.sample0_start,newest.sample0_start),name:`模型 ${row.correction_id}`,label:{show:false}});previous=key;
    }
    if(changes.length)changes[changes.length-1].label={show:true};
    const old=baseline?.rows.find(r=>r.bin===activeBin());
    if(old&&!unwrapped)changes.push({yAxis:old.phase_deg,name:'基线',lineStyle:{color:colors.gray,type:'dashed'}});
    if(result&&old&&!unwrapped)changes.push({yAxis:M.wrap(old.phase_deg+result.theory_deg),name:'理论',lineStyle:{color:colors.amber,type:'dashed'}});
    phaseChart.setOption({animation:false,textStyle:{color:colors.muted},tooltip:{trigger:'axis',valueFormatter:v=>fmt(v,3)},
      grid:{left:53,right:24,top:30,bottom:43},xAxis:{type:'value',min:-duration,max:0,scale:true,name:'距最新数据 / s',nameLocation:'middle',nameGap:27,
        axisLabel:{color:colors.muted},axisLine:{lineStyle:{color:colors.line}},splitLine:{lineStyle:{color:colors.line}}},
      yAxis:{type:'value',name:unwrapped?'展开相位 / °':'相对相位 / °',min:unwrapped?undefined:-180,max:unwrapped?undefined:180,interval:unwrapped?undefined:90,
        scale:true,axisLabel:{color:colors.muted},splitLine:{lineStyle:{color:colors.line}}},
      series:[{name:'实测相对相位',type:'line',showSymbol:false,connectNulls:false,lineStyle:{width:2,color:colors.blue},itemStyle:{color:colors.blue},
        markLine:{silent:true,symbol:['none','none'],label:{color:colors.muted,formatter:'{b}',fontSize:10},lineStyle:{type:'dashed',color:'#52728e'},data:changes},
        data:visible.map(r=>({value:[seconds(r.sample0_start,newest.sample0_start),r.n_invalid||r.gaps?null:unwrapped?r.unwrapped_phase_deg:r.phase_deg],model:r.correction_id,sample0:r.sample0_start}))}]},true);
    const vectors=[];const vector=(name,angle,radius,color,type='solid')=>{
      if(!Number.isFinite(angle)||!Number.isFinite(radius))return;
      const a=angle*Math.PI/180;vectors.push({name,type:'line',data:[[0,0],[radius*Math.cos(a),radius*Math.sin(a)]],symbol:'none',lineStyle:{opacity:0},
        markLine:{silent:true,symbol:['none','arrow'],symbolSize:[0,10],label:{show:false},lineStyle:{color,type,width:2},data:[[{coord:[0,0]},{coord:[radius*Math.cos(a),radius*Math.sin(a)]}]]}});
    };
    if(old)vector('基线',old.phase_deg,old.coherence_amplitude,colors.gray);
    if(result&&old)vector('理论',M.wrap(old.phase_deg+result.theory_deg),old.coherence_amplitude,colors.amber,'dashed');
    vector('实测',newest.phase_deg,newest.coherence_amplitude,colors.blue);
    const circle=Array.from({length:73},(_,i)=>[Math.cos(i*Math.PI/36),Math.sin(i*Math.PI/36)]);
    const width=phasorChart.getWidth(),height=phasorChart.getHeight(),diameter=Math.min(width,height)-50;
    const annotation=(text,x,y)=>({type:'text',x,y,style:{text,fill:colors.muted,font:'10px sans-serif',align:'center'}});
    phasorChart.setOption({animation:false,textStyle:{color:colors.muted},tooltip:{show:false},grid:{left:(width-diameter)/2,top:(height-diameter)/2,width:diameter,height:diameter},
      graphic:[annotation('+90°',width/2,8),annotation('−90°',width/2,height-15),annotation('0°',width-14,height/2-12),annotation('±180°',23,height/2-12)],
      xAxis:{type:'value',min:-1.15,max:1.15,axisLabel:{show:false},axisLine:{lineStyle:{color:colors.line}},axisTick:{show:false},splitLine:{show:false}},
      yAxis:{type:'value',min:-1.15,max:1.15,axisLabel:{show:false},axisLine:{lineStyle:{color:colors.line}},axisTick:{show:false},splitLine:{show:false}},
      series:[{name:'单位圆',type:'line',data:circle,symbol:'none',lineStyle:{color:colors.line,width:1}},...vectors]},true);
    set('corrPhasorInfo',`实测 ${signed(newest.phase_deg,2)}° · 相干幅度 ${fmt(newest.coherence_amplitude,5)}`);
  }
  function renderHistory(){
    const table=$('corrHistoryBody');if(!history.size){table.innerHTML='<tr><td colspan="6" class="corr-empty">记录基线并应用一次补偿后，结果会出现在这里。</td></tr>';return;}
    table.replaceChildren(...[...history.values()].reverse().slice(0,8).map(r=>{
      const tr=document.createElement('tr');const cells=[r.correction_id,fmt(rf(r.bin,r.sample_rate_hz),3),`${signed(r.theory_deg)}°`,`${signed(r.measured_delta_deg)}°`,`${signed(r.phase_error_deg)}°`,r.status==='PASS'?'通过':'超限'];
      for(const text of cells){const td=document.createElement('td');td.textContent=text;tr.appendChild(td);}tr.lastChild.className=r.status==='PASS'?'corr-table-pass':'corr-table-fail';return tr;
    }));
  }
  function render(){initializeSelection();updateBinOptions();renderDraft();const live=status();const result=renderMetrics(live);renderPlots(result);renderHistory();}
  async function action(fn){if(busy)return;busy=true;hardwareNotice=false;showError('');status();try{await fn();}catch(e){showError(e.message);}finally{busy=false;render();}}
  async function poll(){
    if(polling||document.hidden)return;polling=true;
    try{
      const first=generation===null;
      const value=await api(`/api/correction/data?since_seq=${since}&events=${first?1:0}${first?'&tail=1':''}`);
      if(generation!==null&&(generation!==value.generation||(sessionDirectory&&sessionDirectory!==value.directory)||value.last_sequence<since)){
        rows=[];since=0;baseline=null;history.clear();recorded.clear();selectionInitialized=false;generation=null;sessionDirectory=value.directory;return;
      }
      sessionDirectory=value.directory;
      generation=value.generation;monitor=value.config;logErrors=value.log_errors||0;
      if(first)restoreEvents=value.events||[];
      let advanced=false;
      for(const row of value.rows||[])if(row.sequence>since){rows.push(row);since=row.sequence;advanced=true;}
      if(advanced)lastAdvance=performance.now();if(rows.length>4096)rows.splice(0,rows.length-4096);
      if(logErrors)showError(`实验记录错误 ${logErrors}，结果不能用于验收`,'journal');else if(errorSource==='dataPoll')showError('','dataPoll');
      set('corrSession',value.directory?`记录目录：${value.directory}`:'实验记录随接收数据保存');
      restoreBaseline();render();void recordComparisons();
    }catch(e){showError(e.message,'dataPoll');}finally{polling=false;}
  }
  $('corrSelectedDelay').oninput=()=>{$(`corrDelay${target()}`).value=$('corrSelectedDelay').value;renderDraft();};
  $('corrSelectedPhase').oninput=()=>{$(`corrPhase${target()}`).value=$('corrSelectedPhase').value;renderDraft();};
  for(let adc=0;adc<8;adc++)for(const kind of ['Delay','Phase'])$(`corr${kind}${adc}`).oninput=()=>{if(adc===target())syncSelected();else renderDraft();};
  for(const id of ['corrRef','corrTarget','corrFrequency'])$(id).addEventListener('input',()=>{selectionTouched=true;syncSelected();render();});
  for(const id of ['corrBin','corrWindow','corrPhaseMode'])$(id).onchange=render;
  const preset=(delay,phase)=>{$(`corrDelay${target()}`).value=delay;$(`corrPhase${target()}`).value=phase;syncSelected();};
  $('corrPresetPlus90').onclick=()=>preset(0,90);$('corrPresetMinus90').onclick=()=>preset(0,-90);
  $('corrPresetPlusSample').onclick=()=>preset(1000/hw.sample_rate_msps,0);$('corrPresetMinusSample').onclick=()=>preset(-1000/hw.sample_rate_msps,0);
  $('corrPresetFine').onclick=()=>preset(1,0);$('corrPresetZero').onclick=()=>preset(0,0);
  $('corrApply').onclick=()=>action(()=>apply());$('corrApplyAll').onclick=()=>action(()=>apply(true));$('corrZero').onclick=()=>action(()=>apply(true,true));
  $('corrRead').onclick=()=>action(()=>read());$('corrMonitor').onclick=()=>action(observe);$('corrBaseline').onclick=()=>action(captureBaseline);
  setInterval(poll,250);
  setInterval(async()=>{if(busy||hardwarePolling||document.hidden)return;
    const latest=rows.at(-1),urgent=hw?.state==='PENDING'||(latest&&hw&&!M.matches(latest,hw));
    if(performance.now()-lastHardware<(urgent?1000:5000))return;hardwarePolling=true;
    try{await read(false,true);}catch(e){if(e.code==='HARDWARE_BUSY')hardwareNotice=true;else showError(e.message,'hardwarePoll');render();}finally{hardwarePolling=false;}
  },1000);
  async function receiverState(){try{const value=await api('/api/state');config=value.config;rate=value.stats.packets_per_sec||0;if(errorSource==='receiver')showError('','receiver');initializeSelection();render();}catch(e){showError(e.message,'receiver');}}
  setInterval(receiverState,2000);void receiverState();void read().catch(e=>showError(e.message,'hardwarePoll'));void poll();
})();
