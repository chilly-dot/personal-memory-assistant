import {api,collection,dialog,esc,totals,toast,today} from './plugin-workspace.js';

const statuses={active:'进行中',paused:'已暂停',completed:'已完成',archived:'已归档',all:'全部'};
const domains={general:'通用',work:'工作',learning:'学习',fitness:'健身',career:'职业'};
const choices=(obj,value)=>Object.entries(obj).map(([k,label])=>`<option value="${k}" ${k===value?'selected':''}>${label}</option>`).join('');
function update(r,patch){
  const {title,description,domain,due_on,status,links}=r;
  return api('goals/'+r.id,{expected_revision:r.revision,goal:{title,description,domain,due_on,status,links,...patch}},'PUT');
}

function editor(r,load){
  const request_id=crypto.randomUUID().replaceAll('-','');
  dialog(r?'编辑目标':'新建目标',`<label>目标名称<input required name="title" maxlength="120" value="${esc(r?.title||'')}" placeholder="例如 完成毕业设计"></label>
    <label>预期成果<textarea name="description" maxlength="1500" rows="3">${esc(r?.description||'')}</textarea></label>
    <label>领域<select name="domain">${choices(domains,r?.domain)}</select></label>
    <label>目标截止日（可选）<input type="date" name="due_on" value="${esc(r?.due_on||'')}"></label>
    ${r?`<label>状态<select name="status">${choices(Object.fromEntries(Object.entries(statuses).slice(0,4)),r.status)}</select></label>
    <small>改变目标状态不会取消或完成关联待办。</small>`:''}`,'保存目标',async v=>{
    const goal={...v,due_on:v.due_on||null};
    if(r)await update(r,goal);
    else await api('goals',{request_id,goal});
    await load({q:'',status:goal.status||'active',offset:0});
  });
}

function plan(r,load){
  const form=dialog('拆分阶段任务',`<strong>${esc(r.title)}</strong>
    <small>按时间顺序填写，确认后会同步创建待办。${r.due_on?'最晚 '+esc(r.due_on):''}</small>
    <div class="pw-entries"></div><button type="button" data-add>＋ 增加阶段</button>`,'确认创建待办',async()=>{
    const stages=Array.from(form.querySelectorAll('fieldset'),el=>({
      title:el.querySelector('[type=text]').value.trim(),due_on:el.querySelector('[type=date]').value
    }));
    if(!stages.length)throw Error('请添加阶段任务');
    await api('roadmap/'+r.id+'/milestones',{revision:r.revision,stages,confirmed:true});
    toast('已创建并关联 '+stages.length+' 条待办');await load();
  });
  const entries=form.querySelector('.pw-entries');
  function add(){
    if(entries.childElementCount>=12)return toast('每批最多 12 项','err');
    const el=document.createElement('fieldset');
    el.innerHTML=`<label>阶段任务<input type="text" required maxlength="180" placeholder="例如 完成第一版初稿"></label>
      <label>截止日<input type="date" required max="${esc(r.due_on||'9999-12-31')}"></label><button type="button">移除</button>`;
    el.querySelector('button').onclick=()=>el.remove();
    entries.append(el);
  }
  add();form.querySelector('[data-add]').onclick=add;
}

function attach(r,load){
  const form=dialog('关联已有待办','<label>搜索待办<input type="search" maxlength="200"></label><button type="button" data-find>查询</button><label>选择待办<select required name="todo"></select></label><small>最多显示 50 条，找不到时可搜索完整标题。</small>','确认关联',async v=>{
    await update(r,{links:[...r.links,{id:v.todo,kind:'todo'}]});await load();
  });
  const select=form.elements.todo;
  let seq=0;
  async function search(){
    const token=++seq;
    select.replaceChildren(new Option('查询中…',''));
    try{
      const {items}=await api('goals/'+r.id+'/candidates?kind=todo&q='+encodeURIComponent(form.querySelector('input').value));
      if(token!==seq)return;
      const choices=items.filter(t=>!r.links.some(l=>l.kind==='todo'&&l.id===t.id));
      select.replaceChildren(new Option(choices.length?'请选择':'没有可关联的待办',''),...choices.map(t=>new Option(t.title+' · '+(t.facts.due_at||'无截止日'),t.id)));
    }catch(e){if(token===seq)select.replaceChildren(new Option(e.message,''));}
  }
  form.querySelector('[data-find]').onclick=search;search();
}

function render(root,{items,totals:t},query,load){
  root.querySelector('.pw-totals').innerHTML=totals([['进行中目标',t.active],['待完成任务',t.pending],['已逾期任务',t.late]]);
  root.querySelector('.pw-tools').innerHTML=`<select aria-label="目标状态">${choices(statuses,query.status)}</select><button data-act="reload">刷新进度</button>`;
  root.querySelector('.pw-tools select').onchange=e=>load({status:e.target.value,offset:0});
  root.querySelector('.pw-list').innerHTML=items.map(r=>`<article class="pw-doc"><div>
    <small>${domains[r.domain]} · ${statuses[r.status]} · ${esc(r.due_on||'暂无截止日')}${r.status==='active'&&r.due_on&&r.due_on<today()?' · 目标已到期':''}</small>
    <h2>${esc(r.title)}</h2><p>${esc(r.description)}</p>
    ${r.missing?'<p>部分待办已移除，请核对关联。</p>':r.steps.length?`<progress aria-label="关联待办完成进度" value="${r.done}" max="${r.steps.length}"></progress><small>已完成 ${r.done} / ${r.steps.length} 项</small>`:'<p>从第一个阶段开始，或关联已有待办。</p>'}
    ${r.steps.map(s=>`<div class="pw-step"><span>${esc(s.title)}<small>${esc(s.due_at?.replace('T',' ')||'无截止日')}${s.late?' · 已逾期':''}</small></span>
      ${s.status==='pending'?`<button data-id="${r.id}" data-task="${esc(s.id)}" data-act="complete">完成</button>`:s.status==='completed'?'<b>已完成</b>':''}
      <button data-id="${r.id}" data-task="${esc(s.id)}" data-act="detach">解除关联</button></div>`).join('')}
    <footer>${r.status==='active'?`<button class="pw-primary" data-act="plan" data-id="${r.id}">拆分阶段</button><button data-act="attach" data-id="${r.id}">关联待办</button>`:''}
    <button data-act="edit" data-id="${r.id}">编辑目标</button></footer></div></article>`).join('')||'<p>没有符合条件的目标。可以新建目标或切换状态查看。</p>';
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>下一步</h2>${items.filter(r=>r.status==='active'&&r.steps[0]?.status==='pending').map(r=>`<p>${esc(r.steps[0].title)}<br><small>${esc(r.title)} · ${esc(r.steps[0].due_at||'待安排')}</small></p>`).join('')||'<p>本页暂无待推进的阶段任务。</p>'}
    <small>统计进行中目标的关联待办，同一任务只计一次。要结束目标，请在编辑目标中将状态改为已完成。</small></section>`;
}

export function mount(view){
  return collection(view,'roadmap',{status:'active'},render,async(act,id,data,query,load,b)=>{
    const r=data.items.find(r=>r.id===id),task=b.dataset.task;
    if(act==='primary'||act==='edit')return editor(r,load);
    if(act==='plan')return plan(r,load);
    if(act==='attach')return attach(r,load);
    if(act==='complete'&&confirm('在待办清单中同步完成这项任务？重复任务会按原规则继续。')){
      await api('todos/'+encodeURIComponent(task)+'/complete',{});await load();
    }
    if(act==='detach'&&confirm('解除目标关联并保留原待办？')){
      await update(r,{links:r.links.filter(l=>l.kind!=='todo'||l.id!==task)});await load();
    }
  });
}
