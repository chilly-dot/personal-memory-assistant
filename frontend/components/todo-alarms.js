import {esc,toast} from './ui.js';
export const importanceLabels={critical:'最高重要级',high:'高重要级',normal:'普通',low:'低重要级'};
export const formatTimePoints=value=>Array.isArray(value)?value.map(p=>p&&typeof p==='object'?`${p.label??''} | ${p.at??''}`:String(p)).join('\n'):String(value??'');
export function parseTimePoints(text,previous=[]){
 return text.split(/\r?\n/).filter(s=>s.trim()).map(line=>{
  const at=line.indexOf('|');if(at<1)throw new Error('关键时间请按“名称 | YYYY-MM-DDTHH:MM”填写，一行一个');
  const label=line.slice(0,at).trim(),value=line.slice(at+1).trim();
  const old=previous.find(p=>p.label===label&&p.at===value);
  return old||{label,at:value,origin:'provided',evidence:'用户手动填写'};
 });
}
export function initTodoAlarms(){
 let dialog=null,items=[],busy=false,signature='',context=null,read=false,sending=false;
 const status=document.getElementById('todo-alarm-status');
 async function sound(enable=false){
  try{
   if(!context){const Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return false;context=new Audio();}
   if(enable)await context.resume();
   if(context.state!=='running')return false;
   [660,880,660].forEach((hz,i)=>{const start=context.currentTime+i*.22,osc=context.createOscillator(),gain=context.createGain();osc.frequency.value=hz;gain.gain.setValueAtTime(.0001,start);gain.gain.exponentialRampToValueAtTime(.12,start+.02);gain.gain.exponentialRampToValueAtTime(.0001,start+.18);osc.connect(gain);gain.connect(context.destination);osc.start(start);osc.stop(start+.2);});return true;
  }catch{return false;}
 }
 const unlock=()=>{if(!context){const Audio=window.AudioContext||window.webkitAudioContext;if(Audio)context=new Audio();}context?.resume().catch(()=>{});};
 document.addEventListener('pointerdown',unlock,{once:true});document.addEventListener('keydown',unlock,{once:true});
 document.getElementById('todo-alarm-sound')?.addEventListener('click',async()=>toast(await sound(true)?'测试音已播放；系统静音时仍需调整音量':'浏览器未允许声音，请检查浏览器声音权限','info'));
 function close(){dialog?.close();dialog?.remove();dialog=null;signature='';items=[];}
 async function submit(action){
  if(sending||action==='acknowledge'&&!read)return;
  sending=true;
  try{
   const r=await fetch('/api/todos/alarms/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({event_ids:items.map(i=>i.id)})});
   const data=await r.json();if(!r.ok)throw new Error(data.detail||'提醒确认未保存');
   close();await check();
  }catch(e){toast(e.message,'warn');signature='';await check();}
  finally{sending=false;}
 }
 function show(data){
  if(window.pmDailyReminderPending?.())return;
  const key=JSON.stringify(data.items);if(key===signature&&dialog)return;
  close();items=data.items;signature=key;read=false;
  dialog=document.createElement('dialog');dialog.className='todo-alarm-dialog';dialog.setAttribute('aria-labelledby','todo-alarm-title');
  dialog.innerHTML=`<header><span class="alarm-bell" aria-hidden="true">◷</span><div><h2 id="todo-alarm-title">关键事项提醒</h2><p>请查看后确认已知晓，待办本身仍保留为未完成。</p></div></header><div class="todo-alarm-scroll" tabindex="0" role="region" aria-label="待确认的关键时间提醒">${items.map(i=>`<article class="alarm-row ${i.priority==='critical'?'critical':''}"><span class="alarm-level">${esc(importanceLabels[i.priority])}</span><h3>${esc(i.title)}</h3><p><strong>${esc(i.label)}</strong> · ${esc(i.at.replace('T',' '))}</p><p>${esc(i.phase)}${i.catch_up?' · 补发最近阶段，早前阶段已合并':''}</p>${i.date_only?'<p>原事项未指定钟点，09:00是日期提醒时间，不代表实际截止时刻。</p>':''}<small>${esc(i.reason)}</small></article>`).join('')}${data.has_more?'<p>确认当前清单后会继续显示其余提醒。</p>':''}</div><footer><span data-alarm-read role="status">请查看完整提醒</span><div><button class="sb-btn" data-alarm-sound type="button">开启/测试声音</button>${!data.critical_pending?'<button class="sb-btn" data-alarm-snooze type="button">10分钟后提醒</button>':''}<button class="sb-btn primary" data-alarm-ack type="button" disabled>确认已知晓</button></div></footer>`;
  dialog.addEventListener('cancel',e=>{e.preventDefault();if(!data.critical_pending)void submit('snooze');});
  dialog.querySelector('[data-alarm-ack]').onclick=()=>submit('acknowledge');
  dialog.querySelector('[data-alarm-snooze]')?.addEventListener('click',()=>submit('snooze'));
  dialog.querySelector('[data-alarm-sound]').onclick=async()=>{if(!await sound(true))toast('浏览器未允许声音；文字提醒仍保留','warn');};
  document.body.append(dialog);dialog.showModal();
  const scroll=dialog.querySelector('.todo-alarm-scroll'),button=dialog.querySelector('[data-alarm-ack]');
  const update=()=>{if(scroll.scrollHeight-scroll.clientHeight-scroll.scrollTop<=3)read=true;button.disabled=!read;dialog.querySelector('[data-alarm-read]').textContent=read?'确认仅关闭当前阶段，后续阶段仍会提醒':'请查看完整提醒';};
  scroll.addEventListener('scroll',update,{passive:true});requestAnimationFrame(()=>{update();scroll.focus();});
 }
 async function check(){
  if(busy)return;busy=true;
  try{
   const r=await fetch('/api/todos/alarms/poll',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({audible:context?.state==='running'})});
   if(!r.ok)throw new Error('闹钟服务暂不可用，请检查后台');
   const data=await r.json();if(data.should_ring)await sound();
   if(status)status.textContent=data.total?`${data.total} 个关键时间提醒待确认`:'闹钟检查正常 · 北京时间';
   if(data.items.length)show(data);else close();
  }catch(e){if(status)status.textContent=e.message;}
  finally{busy=false;}
 }
 window.pmCheckTodoAlarms=check;
 window.pmTodoAlarmPending=()=>items.some(i=>i.priority==='critical');
 setTimeout(check,700);setInterval(check,15000);
 window.addEventListener('focus',check);window.addEventListener('pageshow',check);window.addEventListener('todo-changed',check);
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)void check();});
 document.getElementById('todo-alarm-rebuild')?.addEventListener('click',async e=>{
  const b=e.currentTarget;b.disabled=true;
  try{const r=await fetch('/api/todos/intelligence/rebuild',{method:'POST'});const data=await r.json();if(!r.ok)throw new Error(data.detail||'整理失败');toast(`已整理${data.processed}项，保留${data.manual_preserved}项手动设置；未调用模型`,'ok');window.dispatchEvent(new Event('todo-changed'));}
  catch(error){toast(error.message,'warn');}finally{b.disabled=false;}
 });
 document.getElementById('todo-priority-forget')?.addEventListener('click',async()=>{
  if(!window.confirm('清除优先级学习样例？现有待办和手动优先级不会改变。'))return;
  try{const r=await fetch('/api/todos/intelligence/preferences',{method:'DELETE'});if(!r.ok)throw new Error('清除失败');toast('学习样例已清除','ok');}catch(e){toast(e.message,'warn');}
 });
}
