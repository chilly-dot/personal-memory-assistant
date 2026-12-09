// Daily agenda: only the explicit, persisted acknowledgement dismisses it.
import { esc } from './ui.js';

export function initReminders() {
  let dialog=null, payload=null, busy=false, pending=true, sending=false, read=false;
  let resize=null;
  window.pmDailyReminderPending=()=>pending;
  const groups=[['due_today','今日待办'],['due_tomorrow','明日待办'],['overdue','逾期未完成'],['undated','未设日期']];
  const priority={critical:'最高重要级',high:'高优先级',normal:'普通',low:'低优先级'};
  const repeat={daily:'每天重复',weekly:'每周重复',monthly:'每月重复'};

  function updateBadge(data) {
    const ids=new Set([...(data.overdue||[]),...(data.due_today||[])].map(r=>r.id));
    const tab=document.querySelector('#view-tabs .side-item[data-view="todos"]');
    if(!tab)return;
    let badge=tab.querySelector('.todo-badge');
    if(!ids.size){badge?.remove();return;}
    if(!badge){badge=document.createElement('span');badge.className='todo-badge';tab.append(badge);}
    badge.textContent=String(ids.size);
  }

  function removeDialog() {
    resize?.disconnect();resize=null;
    const old=dialog;dialog=null;
    old?.close();old?.remove();
  }

  function openDialog() {
    if(dialog)return;
    dialog=document.createElement('dialog');
    dialog.id='daily-reminder-dialog';dialog.className='daily-reminder';
    dialog.setAttribute('aria-labelledby','daily-reminder-title');
    dialog.setAttribute('aria-describedby','daily-reminder-instruction');
    dialog.addEventListener('cancel',event=>event.preventDefault());
    dialog.addEventListener('close',()=>{
      if(pending&&dialog&&!dialog.open)queueMicrotask(()=>dialog?.showModal());
    });
    document.body.append(dialog);
    dialog.showModal();
  }

  function row(item) {
    const end=item.due_at?item.due_at.replace('T',' '):'尚未设置日期';
    const date=item.starts_at?`${item.reminder_reason} · ${item.starts_at.replace('T',' ')} — ${end}`:end;
    return `<li class="daily-reminder-item"><div class="daily-reminder-item-top"><strong>${esc(item.title)}${item.time_label?` · ${esc(item.time_label)}`:''}</strong><span class="daily-reminder-priority ${['critical','high'].includes(item.priority)?'is-high':''}">${esc(priority[item.priority]||'普通')}</span></div><p class="daily-reminder-meta">${esc(date)}${item.repeat!=='none'?` · ${esc(repeat[item.repeat]||'重复待办')}`:''}${item.projected?' · 本次日程预览':''}</p>${item.notes?`<p class="daily-reminder-notes">${esc(item.notes)}</p>`:''}${item.attachments?`<p class="daily-reminder-meta">附件 ${Number(item.attachments)} 个</p>`:''}</li>`;
  }

  function show(data) {
    if(payload?.review_id===data.review_id&&dialog)return;
    payload=data;read=false;openDialog();resize?.disconnect();
    dialog.innerHTML=`<header class="daily-reminder-header"><div><p class="daily-reminder-date">${esc(data.date)} · 北京时间</p><h2 id="daily-reminder-title">今天与明天，有这些事要记得</h2></div><span class="daily-reminder-count">${data.total?`${data.total} 项日程`:'今日暂无具体事项'}</span></header><p id="daily-reminder-instruction" class="daily-reminder-instruction">请查看完整清单后，手动点击“我已查看”。确认仅关闭今日提醒，不会完成待办。</p><div class="daily-reminder-scroll" tabindex="0" role="region" aria-label="每日待办完整清单">${groups.map(([key,title])=>`<section class="daily-reminder-group"><h3>${title}<span>${data[key].length}</span></h3>${data[key].length?`<ul>${data[key].map(row).join('')}</ul>`:`<p class="daily-reminder-empty">${key==='due_today'?'今日暂无具体事项':key==='due_tomorrow'?'明日暂无具体事项':key==='overdue'?'暂无逾期事项':'暂无未设日期的待办'}</p>`}</section>`).join('')}<p class="daily-reminder-end">已到清单末尾${data.overdue.some(x=>x.repeat!=='none')?'；重复待办的历史未完成项与今明日日程分别列出':''}。</p></div><footer class="daily-reminder-footer"><p class="daily-reminder-status" role="status" aria-live="polite">请向下查看完整清单</p><button type="button" class="sb-btn primary daily-reminder-confirm" disabled>我已查看</button></footer>`;
    const scroll=dialog.querySelector('.daily-reminder-scroll');
    const button=dialog.querySelector('.daily-reminder-confirm');
    const status=dialog.querySelector('.daily-reminder-status');
    const update=()=>{
      if(scroll.scrollHeight-scroll.clientHeight-scroll.scrollTop<=3)read=true;
      button.disabled=!read||sending;
      if(!sending)status.textContent=read?'已查看至末尾，确认后今日不再弹出。':'请向下查看完整清单';
    };
    scroll.addEventListener('scroll',update,{passive:true});
    resize=new ResizeObserver(update);resize.observe(scroll);
    requestAnimationFrame(()=>{update();scroll.focus();});
    button.addEventListener('click',async()=>{
      if(!read||sending)return;
      sending=true;button.disabled=true;status.textContent='正在保存今日确认…';
      try{
        const response=await fetch('/api/todos/reminders/acknowledge',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({day:payload.date,review_id:payload.review_id})});
        const result=await response.json();
        if(!response.ok){
          if(response.status===409){payload=null;sending=false;await check();return;}
          throw new Error(result.detail||'确认未保存');
        }
        pending=false;removeDialog();payload=null;
      }catch(error){status.textContent=`确认未保存：${error.message}，请重试。`;}
      finally{sending=false;if(dialog)button.disabled=!read;}
    });
  }

  function showError(error) {
    if(dialog)return;
    openDialog();
    dialog.innerHTML=`<header class="daily-reminder-header"><h2 id="daily-reminder-title">每日待办暂时无法读取</h2></header><p id="daily-reminder-instruction" class="daily-reminder-instruction">${esc(error.message)}；尚未确认今日提醒，请重试。</p><footer class="daily-reminder-footer"><button class="sb-btn primary" type="button">重新读取</button></footer>`;
    dialog.querySelector('button').onclick=()=>{removeDialog();check();};
  }

  async function check() {
    if(busy||sending)return;
    busy=true;
    try{
      const response=await fetch('/api/todos/reminders');
      if(!response.ok)throw new Error('无法连接每日待办服务');
      const data=await response.json();updateBadge(data);
      pending=data.required;
      if(data.required)show(data);
      else{removeDialog();payload=null;}
    }catch(error){if(pending)showError(error);}
    finally{busy=false;}
  }
  window.pmCheckDailyReminders=check;
  setTimeout(check,300);
  setInterval(check,30*1000);
  window.addEventListener('focus',check);
  window.addEventListener('pageshow',check);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)check();});
  window.addEventListener('todo-changed',check);
}
