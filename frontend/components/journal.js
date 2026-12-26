import {api,collection,dialog,esc,totals,shiftDay,toast} from './plugin-workspace.js';

function write(row,day,load){
  const locked=row?.todo_id;
  dialog(row?'编辑复盘':'写复盘',`<label>复盘日期<input type="date" name="id" min="1900-01-01" max="${day}" value="${row?.id||day}" ${row?'readonly':''} required></label>
    <label>一句话标题<input name="title" required maxlength="100" value="${esc(row?.title)}" placeholder="例如 完成第一次产品演示"></label>
    <label>今天的收获<textarea name="wins" rows="4" maxlength="3000" required placeholder="有哪些事做得不错？">${esc(row?.wins)}</textarea></label>
    <label>遇到的困难（可选）<textarea name="challenge" rows="2" maxlength="2000">${esc(row?.challenge)}</textarea></label>
    <label>下一步（可选）<input name="next_step" maxlength="180" value="${esc(row?.next_step)}" ${locked?'readonly':''}></label>
    <small>${locked?'已转为待办，原计划留作记录。':'保存后可选择把下一步转为待办。'}复盘正文不自动写入记忆库。</small>`,'保存复盘',async v=>{
    await api('journal',{...v,revision:row?.revision||0});
    toast('复盘已保存');await load({archived:false,q:v.id,offset:0});
  });
}

function render(root,{items,totals:t},q){
  root.querySelector('.pw-totals').innerHTML=totals([['本月复盘',t.month+' 天'],['连续记录',t.streak+' 天'],['累计复盘',t.days+' 天']]);
  root.querySelector('.pw-tools').innerHTML=`<nav><button data-act="active" aria-pressed="${!q.archived}">我的复盘</button>
    <button data-act="archive-list" aria-pressed="${q.archived}">已归档</button></nav><button data-act="reload">刷新</button>`;
  const state={completed:'已完成',pending:'待跟进',missing:'原待办已移除'};
  root.querySelector('.pw-list').innerHTML=items.map(r=>`<article class="pw-doc"><div>
    <small>${r.id}</small><h2>${esc(r.title)}</h2><p>${esc(r.wins)}</p>
    ${r.challenge?`<h3>遇到的困难</h3><p>${esc(r.challenge)}</p>`:''}
    ${r.next_step?`<div class="r5-box"><small>下一步 ${state[r.state]||''}</small><h3>${esc(r.next_step)}</h3></div>`:''}
    <footer>${!r.archived?`<button data-act="edit" data-id="${r.id}">编辑</button>
      ${r.next_step&&!r.todo_id?`<button class="pw-primary" data-act="todo" data-id="${r.id}">下一步转待办</button>`:''}`:''}
      <button data-act="archive" data-id="${r.id}">${r.archived?'恢复':'归档'}</button></footer></div></article>`).join('')||
    '<p>还没有符合条件的复盘。可以从今天的一件小事写起。</p>';
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>记录提示</h2><p>每天一篇，支持补记。连续天数从今天或昨天向前计算，归档后不再计入。</p>
    <h3>谁能看到</h3><p>复盘保存在你的账号中。单独授权后，记忆时间轴可以显示日期和标题。</p>
    <small>转为待办的计划会出现在待办清单中。迁移时请选择每日复盘和待办，并使用加密备份。</small></section>`;
}

export function mount(view){
  return collection(view,'journal',{archived:false},render,async(act,id,data,q,load)=>{
    if(act==='active'||act==='archive-list')return load({archived:act==='archive-list',q:'',offset:0});
    const row=data.items.find(r=>r.id===id);
    if(act==='primary'||act==='edit')return write(row,data.today,load);
    if(act==='todo')return dialog('将下一步加入待办',`<h3>${esc(row.next_step)}</h3>
      <label>截止日期<input name="due_on" type="date" required min="${row.id}" value="${shiftDay(data.today,1)}"></label>
      <small>只复制这条计划和截止日。归档复盘后，待办仍保留。</small>`,'确认添加',async v=>{
      await api('journal/'+id+'/todo',{...v,revision:row.revision,confirmed:true});
      await load();toast('已添加到待办');
    });
    if(act==='archive'){
      await api('journal/'+id+'/archive',{revision:row.revision,archived:!row.archived});
      await load({q:''});
    }
  });
}
