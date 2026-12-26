import {collection,esc,totals,today} from './plugin-workspace.js';

function render(root,d,q,load){
  const t=d.totals;
  root.querySelector('.pw-totals').innerHTML=totals([['有记录的日期',t.days+' 天'],['个人记忆',t.memories],['完成待办',t.completed]]);
  const kinds={'':'全部',memory:'记忆',todo:'待办',...(d.shared?{journal:'复盘'}:{})};
  root.querySelector('.pw-tools').innerHTML=`<nav>${Object.entries(kinds).map(([k,v])=>`<button data-act="filter" data-id="${k}" aria-pressed="${q.kind===k}">${v}</button>`).join('')}</nav>
    <label>月份 <input type="month" value="${esc(q.month)}" aria-label="按月查看"></label>`;
  root.querySelector('input[type=month]').onchange=e=>load({month:e.target.value,offset:0});
  let previous='';
  root.querySelector('.pw-list').innerHTML=d.items.map(r=>{
    const date=r.day===previous?'':`<h3 class="r5-day">${esc(r.day)}</h3>`;
    previous=r.day;
    return date+`<article class="r5-event r5-${r.kind}"><small>${kinds[r.kind]} · ${esc(r.label)}</small><h3>${esc(r.title)}</h3>
    ${r.tags.length?`<small>${r.tags.map(s=>'#'+esc(s)).join('　')}</small>`:''}</article>`;
  }).join('')||'<p>这段时间没有匹配的记录。可以切换月份或重置筛选。</p>';
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>按月回看</h2><p>${d.shared?'当前筛选中有 '+t.journals+' 篇复盘，仅显示标题。':'在插件中心单独授权后，可显示每日复盘标题。'}</p>
    <button data-act="month" data-id="" aria-pressed="${!q.month}">全部月份</button>
    <nav class="r5-months">${d.months.map(([month,n])=>`<button data-act="month" data-id="${month}" aria-pressed="${q.month===month}">${month} · ${n} 条</button>`).join('')}</nav>
    <small>记忆优先按明确的年月日排列。日期模糊时使用录入日，待办按实际完成日排列。</small></section>`;
}

export function mount(view){
  return collection(view,'timeline',{kind:'',month:''},render,async(act,id,d,q,load)=>{
    if(act==='primary')return load({kind:'',q:'',month:today().slice(0,7),offset:0});
    if(act==='filter')return load({kind:id,offset:0});
    if(act==='month'){
      await load({month:id,offset:0});
      view.querySelector('.pw-tools').scrollIntoView({block:'nearest'});
    }
  });
}
