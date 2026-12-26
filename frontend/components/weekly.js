import {calendar, money, totals} from './plugin-workspace.js';

function comparison(n,previous){
  const diff=n-previous;
  return diff?'较上周同期 '+(diff>0?'+':'')+diff:'与上周同期持平';
}

function facts(w,p){
  const list=[];
  if(w.habits)list.push(['习惯打卡',w.habits.done+' / '+w.habits.planned+' 次',comparison(w.habits.done,p.habits.done)]);
  if(w.ledger){
    list.push(['确认支出',money(w.ledger.expense),'上周同期 '+money(p.ledger.expense)]);
    list.push(['确认收入',money(w.ledger.income),'上周同期 '+money(p.ledger.income)]);
  }
  if(w.diet)list.push(['饮食记录',w.diet.days+' 天 · '+w.diet.entries+' 餐',comparison(w.diet.days,p.diet.days)]);
  return list;
}

function metrics(w,p){
  return [['完成待办','completed'],['新增待办','added'],['新增记忆','memories']]
    .map(([title,k])=>[title,w[k],comparison(w[k],p[k])]);
}

function insight(w){
  if(w.pending)return '这段时间内到期的待办中，仍有 '+w.pending+' 项未完成。可以先核对截止时间，再决定改期或完成。';
  if(w.habits && w.habits.planned>w.habits.done)return '还有 '+(w.habits.planned-w.habits.done)+' 次习惯计划未打卡。可以回看当天的实际情况再补记。';
  if(w.completed)return '这段时间完成了 '+w.completed+' 项待办，目前没有在此期间到期的未完成事项。';
  return '从一件小事开始，记录待办和记忆后，回到这里查看每天的变化。';
}

function render(root,{current:w,previous:p,day,window:mode}){
  const rolling=mode==='rolling';
  root.querySelector('.pw-export').href='/api/weekly/export.md?day='+day+'&window='+mode;
  root.querySelector('[data-act=today]').textContent=rolling?'截至今天':'本周';
  root.querySelector('input[type=date]').setAttribute('aria-label',rolling?'选择截止日期':'选择周内日期');
  for(const b of root.querySelectorAll('[data-act=window]'))b.setAttribute('aria-pressed',String(b.dataset.id===mode));
  const activity=`<section class="pw-panel activity-progress"><div class="pw-bar"><h2>消息与会议</h2>
    <button data-act="permissions">来源权限</button></div>
    ${w.inbox?`<button data-act="inbox">消息已处理 <b>${w.inbox.processed} / ${w.inbox.received} ›</b></button>`:'<p>消息中心 · 未授权</p>'}
    ${w.minutes?`<button data-act="minutes">会议纪要 <b>${w.minutes.count} 场 ›</b></button>
      <p>共 ${w.minutes.actions} 个行动项，已转待办 ${w.minutes.linked} 项，已完成 ${w.minutes.completed} 项。</p>`:'<p>会议纪要 · 未授权</p>'}
    <small>按接收日与会议日期统计，含归档会议。进度显示当前状态。</small></section>`;
  root.querySelector('.pw-totals').innerHTML=totals(metrics(w,p));
  const entries=facts(w,p);
  root.querySelector('.pw-content').innerHTML=`<div class="pw-grid">
    <main class="pw-panel"><div class="pw-bar"><h2>${w.start} 至 ${w.end}</h2><span class="pw-tag">共 ${w.days.length} 天</span></div>
    <p>对比 ${p.start} 至 ${p.end}，按北京时间统计。</p>
    <div role="table" aria-label="每日记录">
      <div class="pw-summary" role="row">${['日期','完成待办','新增待办','新增记忆'].map(t=>`<b role="columnheader">${t}</b>`).join('')}</div>
      ${w.days.map(d=>`<div class="pw-summary" role="row">${[d.day.slice(5),d.completed,d.added,d.memories].map(v=>`<span role="cell">${v}</span>`).join('')}</div>`).join('')}
    </div>
    <p>待办按实际完成日和创建日分别统计，新增记忆仅统计当前保留且未合并的档案。</p></main>
    <aside>${activity}<section class="pw-panel"><h2>本期回顾</h2><p>${insight(w)}</p>
    <button data-act="open">${w.pending?'查看待办':w.habits?'查看习惯':'查看记忆'}</button></section>
    <section class="pw-panel"><h2>生活记录</h2>${entries.map(([name,value,note])=>`<div class="pw-fact"><span>${name}</span><b>${value}</b><small>${note}</small></div>`).join('')}
    <p>${entries.length?'只统计已授权来源，草稿不计入。':'可在插件中心的个人周报权限中，逐项加入打卡、饮食和已确认收支。'}</p>
    <small>在本地汇总，导出文件不含原文和商户名称。</small></section></aside></div>`;
}

export function mount(view){
  return calendar(view,'weekly',render,async(act,id,state,load)=>{
    const c=state.current;
    if(act==='permissions'){
      await window.pmToolAccess('weekly');
      if(view.querySelector('.pw-weekly')?.isConnected)await load();
      return;
    }
    if(act==='minutes'||act==='inbox')return window.switchView(act,{start:c.start,end:c.end});
    if(act==='open')return window.switchView(c.pending?'todos':c.habits?'habits':'library',c.habits&&!c.pending?c.end:undefined);
  });
}
