import {api, calendar, dialog, esc, totals, weekStrip} from './plugin-workspace.js';

function render(root,state,date){
  const rows=state.items;
  root.querySelector('.pw-totals').innerHTML=totals([
    ['当日安排',rows.length+' 项'],['已完成',rows.filter(r=>r.done).length+' 项'],
    ['时间接近',rows.filter(r=>r.conflict).length+' 项']]);
  const line=(r,i)=>`<article class="pw-row">
    <time>${r.time||'全天'}</time>
    <div><h3>${esc(r.title)}</h3><p>${({todo:'待办截止',point:'关键时间',habit:'习惯计划'})[r.kind]}
    ${r.labels.map(s=>' · '+esc(s)).join('')}</p></div>
    ${r.conflict?'<span class="pw-conflict">时间接近</span>':''}
    <footer>${r.done?'<span class="pw-tag">已完成</span>':r.kind==='habit'?'<button data-act="habit">去打卡</button>':
      r.kind==='point'?'<button data-act="todos">查看待办</button>':
      `<button data-act="move" data-id="${i}">改期</button><button data-act="complete" data-id="${i}">完成</button>`}</footer></article>`;
  root.querySelector('.pw-content').innerHTML=`<div class="pw-grid">
    <main class="pw-panel"><h2>${date} · 日程</h2>${weekStrip(state.week,date,d=>d.count+' 项')}
      ${rows.map(line).join('')||`<div class="pw-empty"><img src="/static/assets/todo-reference/checklist-cat.png" alt="">
      <h3>这天还没有安排</h3><p>设置截止时间的待办会自动出现在这里。</p>
      <button data-act="new">＋ 添加日程</button></div>`}</main>
    <aside><section class="pw-panel"><h2>建议时段</h2>
      <p>${state.slots.length?'选择时间，快速添加待办。':'这天没有可推荐的时段。'}</p>
      <div class="pw-slots">${state.slots.map(t=>`<button data-act="new" data-id="${t}">${t}</button>`).join('')}</div>
      <small>按 08:00 至 21:00 内的半点和整点推荐，与未完成安排至少相隔 30 分钟。全天事项和实际时长未计入。</small></section>
      <section class="pw-panel"><h2>日程来源</h2>
      <p>待办截止日和关键时间点${state.linked?'，以及已授权的习惯计划':'。可在插件权限中加入习惯计划'}。</p>
      <button data-act="todos">打开待办事项</button></section></aside></div>`;
}

export function mount(view){
  return calendar(view,'agenda',render,(act,id,state,load)=>{
    if(act==='habit')return window.switchView('habits',state.day);
    if(act==='todos')return window.switchView('todos');
    if(act==='new'){
      const request_id=crypto.randomUUID().replaceAll('-','');
      return dialog('添加日程',`<label>待办名称<input name="title" required maxlength="180" placeholder="例如，整理课题资料"></label>
        <label>截止时间<input name="due_at" type="datetime-local" required value="${state.day}T${id||state.slots[0]||'09:00'}"></label>
        <label>重复<select name="repeat"><option value="none">不重复</option><option value="daily">每天</option>
          <option value="weekly">每周</option><option value="monthly">每月</option></select></label>
        <small>将直接保存到待办事项。重复事项完成后生成下一次。</small>`,'保存日程',async v=>{
          await api('todos',{...v,request_id});await load(v.due_at.slice(0,10));
        });
    }
    const row=state.items[Number(id)];
    if(!row||row.kind!=='todo')return;
    if(act==='move')return dialog('修改截止时间',`<h3>${esc(row.title)}</h3>
      <label>新时间<input name="due_at" type="datetime-local" required value="${state.day}T${row.time||'09:00'}"></label>
      <small>同步修改原待办的截止时间。单独设置的关键时间点保持不变。</small>`,'确认改期',async v=>{
        await api('todos/'+encodeURIComponent(row.id),{...v,expected_revision:row.revision},'PATCH');
        await load(v.due_at.slice(0,10));
      });
    if(act==='complete')return dialog('完成待办',`<p>确认完成「${esc(row.title)}」？对应的关键时间点也会显示为已完成。</p>`,'确认完成',async()=>{
      await api('todos/'+encodeURIComponent(row.id)+'/complete',{});await load();
    });
  });
}
