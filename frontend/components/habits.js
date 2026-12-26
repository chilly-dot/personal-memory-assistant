import {api, calendar, dialog, esc, shiftDay, toast, today, totals, weekStrip} from './plugin-workspace.js';

const days = [...'一二三四五六日'];
const frequency = row => row.weekdays.length===7?'每天':'周'+row.weekdays.map(n=>days[n]).join('、');

function render(root,state,date){
  const current=state.week.find(r=>r.day===date);
  const active=state.items.filter(r=>!r.stop);
  const scheduled=state.items.filter(r=>r.scheduled);
  const elapsed=state.week.filter(r=>r.day<=state.today);
  const sum=key=>elapsed.reduce((v,r)=>v+r[key],0);
  const writable=date>=state.earliest && date<=state.today;
  root.querySelector('.pw-totals').innerHTML=totals([
    ['当日完成',current.done+' / '+current.planned],['本周已打卡',sum('done')+' 次','截至今天的计划共 '+sum('planned')+' 次'],
    ['坚持中的习惯',active.length+' 个']]);
  const line=(r,showMark)=>`<article class="pw-row">
    <time>${r.time}</time><div><h3>${esc(r.name)}</h3>
    <p>${frequency(r)} · 累计 ${r.total} 次 · 当前连续 ${r.streak} 次</p></div>
    <footer>${showMark && writable && !r.stop?
      `<button class="${r.done?'':'pw-primary'}" data-act="mark" data-id="${r.id}">${r.done?'已打卡 · 撤销':date===state.today?'打卡':'补卡'}</button>`:
      showMark?`<span class="pw-tag">${r.done?'已完成':date>state.today?'计划中':'未记录'}</span>`:
      r.stop?'已归档':`<button data-act="remind" data-id="${r.id}">设提醒</button><button data-act="archive" data-id="${r.id}">归档</button>`}</footer>
    </article>`;
  root.querySelector('.pw-content').innerHTML=`<div class="pw-grid">
    <main class="pw-panel"><h2>${date===state.today?'今天的计划':date+' 的计划'}</h2>
    ${weekStrip(state.week,date,d=>d.planned?d.done+'/'+d.planned:'休')}
    ${scheduled.map(r=>line(r,true)).join('')||`<div class="pw-empty">
      <img src="/static/assets/todo-reference/resting-cat.png" alt="">
      <h3>${active.length?'这天没有安排':'从一个小习惯开始'}</h3><p>可选每周几天，计划从创建当天开始。</p>
      <button data-act="new">＋ 新建习惯</button></div>`}</main>
    <aside><section class="pw-panel"><h2>管理习惯</h2>
    ${active.map(r=>line(r,false)).join('')||'<p>试试每天散步、阅读或按时吃饭。</p>'}
    ${state.items.some(r=>r.stop)?`<details><summary>已归档</summary>${state.items.filter(r=>r.stop).map(r=>line(r,false)).join('')}</details>`:''}</section>
    <section class="pw-panel"><h2>打卡规则</h2><p>每天每项最多一次。可以补记或撤销最近 30 天内的计划日。归档后保留历史记录。</p>
    <small>计划时间仅用于排序。需要通知时，请单独设置提醒。</small></section></aside></div>`;
}

export function mount(view){
  return calendar(view,'habits',render,(act,id,state,load)=>{
    if(act==='new')return dialog('新建习惯',`<label>习惯名称<input name="name" required maxlength="60" placeholder="例如，晚饭后散步"></label>
      <label>计划时间<input type="time" name="time" value="19:00" required></label>
      <b>每周重复</b><div class="pw-choices">${days.map((d,i)=>`<label><input type="checkbox" name="weekday" value="${i}" checked>${d}</label>`).join('')}</div>
      <small>从今天开始。保存后可单独添加待办提醒。</small>`,'保存习惯',async(v,form)=>{
        const weekdays=new FormData(form).getAll('weekday').map(Number);
        if(!weekdays.length)throw Error('至少选择一天');
        await api('habits',{name:v.name,time:v.time,weekdays});
        await load(today());
      });
    const row=state.items.find(r=>r.id===id);
    if(!row)return;
    const revision=row.revision;
    if(act==='mark')return api('habits/'+id+'/mark',{revision,day:state.day,done:!row.done},'PUT').then(()=>load());
    if(act==='archive')return dialog('归档习惯',`<p>归档「${esc(row.name)}」后停止计划并保留打卡记录。独立的提醒需在待办事项中取消。</p>`,'确认归档',async()=>{
      await api('habits/'+id+'/archive',{revision}); await load();
    });
    if(act==='remind'){
      const daily=row.weekdays.length===7;
      const request_id=crypto.randomUUID().replaceAll('-','');
      const now=new Date(Date.now()+8*3600000).toISOString().slice(0,16);
      const dates=Array.from({length:8},(_,i)=>shiftDay(today(),i))
        .filter(d=>row.weekdays.includes((new Date(d).getUTCDay()+6)%7) && d+'T'+row.time>now).slice(0,daily?1:row.weekdays.length);
      return dialog('添加待办提醒',`<h3>${esc(row.name)} · ${row.time}</h3>
        <label>${daily?'首次提醒':'选择每周提醒日'}<select name="day">${dates.map(d=>`<option value="${d}">${d} 周${days[(new Date(d).getUTCDay()+6)%7]}</option>`).join('')}</select></label>
        <small>添加一项${daily?'每天':'每周这一天'}重复的待办，完成后生成下一次。打卡和待办各自记录，归档习惯不会取消待办。</small>`,'添加提醒',async v=>{
          await api('todos',{request_id,title:'习惯提醒 · '+row.name,repeat:daily?'daily':'weekly',due_at:v.day+'T'+row.time});
          toast('已添加重复待办','ok');
        });
    }
  });
}
