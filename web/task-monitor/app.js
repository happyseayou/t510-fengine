'use strict';
const $ = id => document.getElementById(id);
const states = {
  PASS:['已通过','pass'],RUNNING:['运行中','running'],FAIL:['失败 · 已停止','fail'],
  INTERRUPTED:['异常退出','fail'],UNCONFIRMED:['状态待确认','warning'],UNAVAILABLE:['记录暂不可读','warning'],
  CANCELLED:['已中止','neutral'],BUILT_PENDING_REVIEW:['构建完成 · 待复核','warning'],
  PENDING:['未开始','neutral'],NOT_RUN:['未执行','neutral'],
};
let tasks=[], selected=null, selectedLog='queue', connected=false, busy=false, manual=false;
let logGeneration=0, activeLogController=null;
const date = value => value ? new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(new Date(value)) : '—';
const elapsed = seconds => { if(seconds===undefined)return '—';const h=Math.floor(seconds/3600),m=Math.floor(seconds%3600/60),s=seconds%60;return h?`${h}小时 ${m}分`:m?`${m}分 ${s}秒`:`${s}秒`; };
function badge(value) {const el=document.createElement('span'),v=states[value]||[value,'neutral'];el.className=`badge ${v[1]}`;el.textContent=v[0];return el;}
function item(tag,text,className) {const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el;}
async function json(url,signal) {const response=await fetch(url,{cache:'no-store',signal});if(!response.ok)throw Error(`HTTP ${response.status}`);return response.json();}
function connection(ok,generated) {
  connected=ok;$('disconnected').classList.toggle('hidden',ok);$('connection').classList.toggle('lost',!ok);
  $('connection').textContent=ok?`● 已连接 · ${date(generated)}`:'● 连接中断 · 正在重试';
  if(!ok){$('status').replaceChildren(badge('UNCONFIRMED'));$('current').textContent='页面已失联；以下保留上次收到的任务记录。';}
}
function renderList() {
  $('task-count').textContent=tasks.length;$('tasks').replaceChildren();
  if(!tasks.length)$('tasks').append(item('p','暂无已登记的任务。','empty'));
  for(const t of tasks){
    const b=item('button',undefined,`task-button${t.id===selected?' selected':''}`);b.type='button';b.dataset.task=t.id;
    b.setAttribute('aria-current',t.id===selected?'true':'false');b.append(badge(t.status),item('strong',t.title));
    b.append(item('small',`${t.completed??0} / ${t.total??0} 步骤 · ${date(t.started_at)}`));
    b.addEventListener('click',()=>{manual=true;selected=t.id;selectedLog='queue';renderList();renderDetail();loadLog();});$('tasks').append(b);
  }
}
function renderSteps(t) {
  const target=$('steps'),scroll=target.scrollTop;target.replaceChildren();
  const steps=(t.steps||[]).filter(s=>!$('only-open').checked || s.state!=='PASS');
  if(!steps.length)target.append(item('p','所有步骤均已完成。','empty'));
  for(const s of steps){
    const index=t.steps.indexOf(s)+1,b=item('button',undefined,`step${selectedLog===s.id?' selected':''}`);b.type='button';b.dataset.step=s.id;
    b.append(item('span',String(index).padStart(2,'0'),'step-number'),item('span',s.label,'step-name'));
    const v=states[s.state]||[s.state,'neutral'];b.append(item('span',v[0],`state ${v[1]}`));
    b.addEventListener('click',()=>{selectedLog=s.id;renderSteps(t);loadLog();});target.append(b);
  }
  target.scrollTop=scroll;
}
function renderDetail() {
  const t=tasks.find(t=>t.id===selected);if(!t)return;
  $('kind').textContent=t.kind||'任务详情';$('status').replaceChildren(badge(t.status));$('title').textContent=t.title;
  const text={PASS:'全部计划步骤执行完毕。',FAIL:'任务在失败步骤停止，后续项目未执行。',INTERRUPTED:'进程已退出，但最终结果缺失。',UNCONFIRMED:'当前证据不足，不能判为运行正常或通过。',UNAVAILABLE:'正在重试读取任务记录。',CANCELLED:'任务已中止，现场记录保留。',BUILT_PENDING_REVIEW:'bitstream 已生成，仍待报告复核与发布检查。'};
  $('current').textContent=t.status==='RUNNING'?`正在执行：${t.current_step||'准备任务'}${t.current_detail?' · '+t.current_detail:''}`:(text[t.status]||'等待任务状态');
  const complete=t.completed??0,total=t.total??0,percent=total?Math.round(complete/total*100):0;
  $('progress-label').textContent=`${complete} / ${total} 个步骤已通过`;$('percent').textContent=`${percent}%`;$('progress').value=percent;
  $('tests').textContent=t.tests_total?`${t.tests_passed} / ${t.tests_total} 项`:'此任务不按测试项计数';
  $('duration').textContent=elapsed(t.duration_seconds);$('started').textContent=date(t.started_at);$('updated').textContent=date(t.updated_at);
  if(t.status==='RUNNING'&&t.update_age_seconds>60)$('updated').textContent+=` · ${elapsed(t.update_age_seconds)}前，进程仍在`;
  $('failure').textContent=t.error||'';$('failure').classList.toggle('hidden',!t.error);
  $('scope').textContent=t.scope||'尚无范围说明';
  $('review').textContent=t.review?.status==='PASS'?'✓ 最终日志已复核':t.status==='PASS'?'结果文件已生成':'任务自动接续，失败即停';
  $('result').classList.toggle('hidden',!t.has_result);$('result').href=`/api/tasks/${encodeURIComponent(t.id)}/evidence/result`;
  renderSteps(t);if(!connected)connection(false);
}
async function loadLog() {
  if(!selected)return;const generation=++logGeneration;
  if(activeLogController)activeLogController.abort();activeLogController=new AbortController();
  const task=tasks.find(t=>t.id===selected),step=task?.steps?.find(s=>s.id===selectedLog);
  $('log-caption').textContent=step?.label||'队列最近输出';
  try{
    const signal=AbortSignal.any([activeLogController.signal,AbortSignal.timeout(5000)]);
    const data=await json(`/api/tasks/${encodeURIComponent(selected)}/logs/${encodeURIComponent(selectedLog)}`,signal);
    if(generation!==logGeneration)return;
    const pre=$('log'),position=pre.scrollTop;pre.textContent=data.text;
    $('log-state').textContent=data.available?`${data.truncated?'最近 64 KiB · ':''}日志更新 ${date(data.updated_at)}`:'日志尚未生成';
    pre.scrollTop=$('follow-log').checked?pre.scrollHeight:position;
  }catch(error){if(error.name!=='AbortError'&&generation===logGeneration)$('log-state').textContent='日志暂不可读，将自动重试';}
}
async function refresh() {
  if(busy)return;busy=true;$('refresh').disabled=true;
  try{
    const data=await json('/api/tasks',AbortSignal.timeout(5000));tasks=data.tasks;connection(true,data.generated_at);
    if(!selected||!tasks.some(t=>t.id===selected)||!manual)selected=tasks.find(t=>t.status==='RUNNING')?.id||tasks[0]?.id||null;
    const active=tasks.filter(t=>t.status==='RUNNING').length;
    $('overview').textContent=active?`${active} 个任务运行中 · 每 3 秒自动刷新`:'当前没有运行中的任务 · 下方保留已完成任务和证据';
    renderList();renderDetail();await loadLog();
  }catch(error){connection(false);$('overview').textContent='未能获取最新状态，3秒后重试。';}
  finally{busy=false;$('refresh').disabled=false;}
}
$('refresh').addEventListener('click',refresh);
$('only-open').addEventListener('change',renderDetail);
$('queue-log').addEventListener('click',()=>{selectedLog='queue';renderDetail();loadLog();});
refresh();setInterval(refresh,3000);
