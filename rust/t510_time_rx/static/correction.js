/* Hardware fixed-correction controls. Every plotted phase comes from received
 * IQ cross-products; reference capture changes only the reported difference. */
globalThis.T510CorrectionMath=(() => {
  const wrap=v=>((v+180)%360+360)%360-180;
  const identity=r=>JSON.stringify([r.generation,r.board_id,String(r.correction_id),String(r.model_tag),r.configuration_crc32,
    String(r.effective_sample0),r.sample_rate_hz,r.reference,r.target,r.bin]);
  const matches=(r,h)=>h&&String(r.board_id)===String(h.board_id)&&String(r.correction_id)===String(h.correction_id)&&
    String(r.model_tag)===String(h.model_tag)&&String(r.effective_sample0)===String(h.effective_sample0)&&
    r.configuration_crc32===h.configuration_crc32&&r.sample_rate_hz===h.sample_rate_msps*1e6;
  function window(rows,bin,reference,target,seconds=2,after=0){
    const candidates=rows.filter(r=>r.bin===bin&&r.reference===reference&&r.target===target&&r.sequence>after);
    const last=candidates.at(-1);if(!last)throw Error(`bin ${bin} 尚无有效数据`);
    const key=identity(last), selected=[];let n=0,next=null;
    const step=BigInt(last.sample_rate_hz===160000000?8192:4096);
    for(let i=candidates.length-1;i>=0;i--){
      const r=candidates[i];
      if(identity(r)!==key||r.n_valid<=0||r.n_invalid||r.gaps||!Number.isFinite(r.phase_deg))break;
      const start=BigInt(r.sample0_start),end=BigInt(r.sample0_end);
      if(end<start||(next!==null&&end+step!==next)||(end-start)/step+1n!==BigInt(r.n_valid))break;
      selected.unshift(r);n+=r.n_valid;next=start;
      if(n*4096/last.sample_rate_hz>=seconds)break;
    }
    if(n*4096/last.sample_rate_hz<seconds)throw Error(`bin ${bin} 需要至少 ${seconds} 秒同一模型的连续有效数据`);
    const mean=k=>selected.reduce((a,r)=>a+r[k]*r.n_valid,0)/n;
    const re=mean('cross_re'),im=mean('cross_im'),pa=mean('power_reference'),pb=mean('power_target');
    if(!(pa>0&&pb>0&&Math.hypot(re,im)>0))throw Error(`bin ${bin} 信号功率或相干幅度为零`);
    const phase=Math.atan2(im,re)*180/Math.PI;
    const powerSpan=Math.max(...['power_reference','power_target'].map(k=>{
      const powers=selected.map(r=>r[k]);return 10*Math.log10(Math.max(...powers)/Math.min(...powers));
    }));
    return {...last,sequence_start:selected[0].sequence,sample0_start:selected[0].sample0_start,
      n_valid:n,n_invalid:0,gaps:0,duration_s:n*4096/last.sample_rate_hz,cross_re:re,cross_im:im,
      power_reference:pa,power_target:pb,phase_deg:phase,
      coherence_amplitude:Math.min(1,Math.hypot(re,im)/Math.sqrt(pa*pb)),
      snr_db:selected.every(r=>Number.isFinite(r.snr_db))?Math.min(...selected.map(r=>r.snr_db)):null,
      phase_span_deg:Math.max(...selected.map(r=>Math.abs(wrap(r.phase_deg-phase)))),
      power_span_db:powerSpan};
  }
  function comparison(hardware,baseline,measurement){
    const old=baseline.rows.find(r=>r.bin===measurement.bin&&r.reference===measurement.reference&&r.target===measurement.target);
    if(!old||!matches(measurement,hardware)||old.sample_rate_hz!==measurement.sample_rate_hz)throw Error('基线或硬件模型身份不匹配');
    const channel=(h,a)=>{const r=h.channels.find(r=>r.adc===a);if(!r)throw Error('硬件输入回读不完整');return r;};
    const pair=(h,k)=>channel(h,measurement.target)[k]-channel(h,measurement.reference)[k];
    const delay=pair(hardware,'delay_ns')-pair(baseline.hw,'delay_ns');
    const phase=pair(hardware,'phase_deg')-pair(baseline.hw,'phase_deg');
    const theory=wrap(phase-360*measurement.baseband_hz*delay/1e9),measured=wrap(measurement.phase_deg-old.phase_deg);
    const powerReference=10*Math.log10(measurement.power_reference/old.power_reference);
    const powerTarget=10*Math.log10(measurement.power_target/old.power_target);
    const error=wrap(measured-theory),errors=[];
    if(!Number.isFinite(measurement.snr_db)||measurement.snr_db<30)errors.push('SNR_BELOW_30_DB');
    if(Math.abs(error)>1)errors.push('PHASE_ERROR_OVER_1_DEG');
    if(Math.max(Math.abs(powerReference),Math.abs(powerTarget),measurement.power_span_db??0)>0.2)errors.push('POWER_CHANGE_OVER_0_2_DB');
    if((measurement.phase_span_deg??0)>1)errors.push('PHASE_NOT_STABLE');
    if((hardware.saturation_by_adc||[]).some(n=>n!==0))errors.push('SATURATION_COUNT_NONZERO');
    return {...measurement,baseline_correction_id:baseline.hw.correction_id,baseline_sample0_start:old.sample0_start,
      baseline_sample0_end:old.sample0_end,theory_deg:theory,measured_delta_deg:measured,phase_error_deg:error,
      power_reference_change_db:powerReference,power_target_change_db:powerTarget,hardware_readback:hardware,
      baseline:{hw:baseline.hw,measurement:old},status:errors.length?'FAIL':'PASS',errors};
  }
  return Object.freeze({wrap,identity,matches,window,comparison});
})();
// Serialize hardware I/O within a panel. HARDWARE_BUSY is returned before the
// Agent starts a helper, so only that explicit response is safe to retry.
globalThis.T510CorrectionControl=(request,wait=ms=>new Promise(resolve=>setTimeout(resolve,ms)))=>{
  let tail=Promise.resolve();
  return (path,body,retries=6)=>{
    const pending=tail.then(async()=>{
      for(let attempt=0;;attempt++){
        try{return await request(path,body);}
        catch(error){
          if(error.code!=='HARDWARE_BUSY'||attempt>=retries)throw error;
          await wait(Math.min(250*2**attempt,2000));
        }
      }
    });
    tail=pending.catch(()=>{});
    return pending;
  };
};
