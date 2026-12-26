import {api,collection,dialog,esc,totals,today,toast} from './plugin-workspace.js';

function review(info,draft,load,inbox){
  const id=crypto.randomUUID().replaceAll('-','');
  const form=dialog('核对会议纪要',`<strong>${esc(info.title)} · ${esc(info.day)}</strong>
    <label>会议摘要<textarea name="summary" required rows="4" maxlength="4000">${esc(draft.summary)}</textarea></label>
    <label>决议<textarea name="decisions" rows="3" maxlength="4000">${esc(draft.decisions)}</textarea></label>
    <h3>行动项</h3><small>请核对负责人和截止时间。保存纪要后可单独选择要创建的待办。${draft.omitted?'还有 '+draft.omitted+' 条超出 40 条上限，请分批整理。':''}</small>
    <div class="pw-entries"></div><button type="button" data-add>＋ 添加行动项</button>`,'保存纪要',async v=>{
    const actions=Array.from(form.querySelectorAll('fieldset'),el=>{
      const val=k=>el.querySelector('[data-field='+k+']').value.trim();
      const day=val('date'),time=val('time');
      if(time&&!day)throw Error('填写时间时请同时选择日期');
      return {title:val('title'),owner:val('owner'),due_at:day?day+(time?'T'+time:''):null};
    });
    const meeting={...info,id,actions,summary:v.summary,decisions:v.decisions};
    if(inbox){
      await api('minutes/from-inbox/'+encodeURIComponent(inbox.id),{meeting,posted_at:inbox.posted_at,confirmed:true});
      window.dispatchEvent(new Event('inbox-changed'));
    }else await api('minutes',meeting);
    toast('纪要已保存');await load({archived:false,follow:'all',offset:0,q:''});
  });
  form.closest('dialog').dataset.activityEditor='minutes';
  const entries=form.querySelector('.pw-entries');
  function add(a={}){
    if(entries.childElementCount>=40)return toast('每份纪要最多 40 项','err');
    const el=document.createElement('fieldset');
    el.innerHTML=`<label>任务<input data-field="title" required maxlength="180" value="${esc(a.title||'')}"></label>
      <label>负责人<input data-field="owner" maxlength="50" value="${esc(a.owner||'')}"></label>
      <div class="pw-pair"><label>截止日期<input data-field="date" type="date" value="${esc(a.due_at?.slice(0,10)||'')}"></label>
      <label>时间（可选）<input data-field="time" type="time" value="${esc(a.due_at?.slice(11)||'')}"></label></div>
      <button type="button">移除此项</button>`;
    el.querySelector('button').onclick=()=>el.remove();
    entries.append(el);
  }
  draft.actions.forEach(add);
  form.querySelector('[data-add]').onclick=()=>add();
}

function create(load,seed={}){
  const form=dialog('新建会议纪要',`<label>会议标题<input name="title" required maxlength="120" placeholder="例如 产品周会"></label>
    <label>会议日期<input type="date" name="day" value="${today()}" min="1900-01-01" max="2099-12-31" required></label>
    <label>导入文字（可选）<input type="file" accept=".md,.txt,text/plain,text/markdown"></label>
    <label>会议记录<textarea name="text" required rows="8" maxlength="60000" placeholder="粘贴会议文字，例如&#10;决议：周五发布新版&#10;行动项：小林负责明天 15:00 提交报告"></textarea></label>
    <small>在当前服务端按文字规则提取，不调用模型。只保存你确认的摘要、决议和行动项。</small>`,'提取并核对',async v=>{
    const draft=await api('minutes/preview',v);
    if(form.isConnected&&form.closest('dialog').open)review({title:v.title,day:v.day},draft,load,seed.inbox);
  });
  form.closest('dialog').dataset.activityEditor='minutes';
  if(seed.meetingText){
    form.elements.text.value=seed.meetingText;
    form.elements.title.value=seed.meetingTitle||'';
    form.elements.day.value=seed.day||today();
    if(seed.inbox){
      form.querySelector('[type=file]').closest('label').remove();
      form.querySelector('small').textContent='仅整理所选消息，核对并保存后才会标记已处理。取消不会写入，不调用模型。';
      return;
    }
  }
  const input=form.querySelector('[type=file]');
  input.onchange=async()=>{
    const f=input.files[0];
    if(!f)return;
    const error=form.querySelector('[role=alert]');
    try{
      if(!/\.(txt|md)$/i.test(f.name)||f.size>240000)throw Error('请选择 6 万字以内的 TXT 或 Markdown 文本');
      const text=await f.text();
      if(text.length>60000||text.includes('\uFFFD'))throw Error('请选择不超过 6 万字的 UTF-8 文本');
      if(form.elements.text.value&&!confirm('用文件内容替换已输入的文字？'))return;
      form.elements.text.value=text;
      if(!form.elements.title.value)form.elements.title.value=f.name.replace(/\.[^.]+$/,'').slice(0,120);
      error.textContent='';
    }catch(e){error.textContent=e.message;}
    finally{input.value='';}
  };
}

function render(root,{items,totals:t,focused},query,load){
  root.ondraft=seed=>create(load,seed);
  root.querySelector('.pw-totals').innerHTML=totals([['会议纪要',t.active],['未转待办',t.unassigned],['待跟进',t.pending]]);
  root.querySelector('.pw-tools').innerHTML=`<nav><button data-act="active" aria-pressed="${!query.archived&&query.follow==='all'}">进行中</button>
    <button data-act="pending" aria-pressed="${query.follow==='pending'}">待跟进</button>
    <button data-act="unassigned" aria-pressed="${query.follow==='unassigned'}">未转待办</button>
    <button data-act="archived" aria-pressed="${query.archived}">已归档</button></nav><button data-act="reload">刷新状态</button>`;
  if(query.start)root.querySelector('.pw-tools').innerHTML=`<span>${esc(query.start)} 至 ${esc(query.end)} · 含归档</span><button data-act="reset">清除日期</button>`;
  if(focused)root.querySelector('.pw-tools').innerHTML='<span>来自消息中心</span><button data-act="reset">返回全部纪要</button>';
  const states={pending:'待跟进',completed:'已完成',missing:'原待办已移除'};
  root.querySelector('.pw-list').innerHTML=items.map(r=>`<article class="pw-doc"><div>
    <small>${esc(r.day)}${r.archived?' · 已归档':''}</small><h2>${esc(r.title)}</h2><p>${esc(r.summary)}</p>
    ${r.decisions?`<h3>会议决议</h3><p>${esc(r.decisions)}</p>`:''}
    ${r.actions.length?' <h3>行动项 · '+r.actions.length+'</h3>':''}
    ${r.actions.map((a,i)=>`<label class="pw-step">${!r.archived&&!r.states[i]?`<input type="checkbox" value="${i}">`:''}
      <span>${esc(a.title)}<small>${esc(a.owner||'未指定负责人')} · ${esc(a.due_at?.replace('T',' ')||'无截止日期')}</small></span>
      ${['pending','completed'].includes(r.states[i])?`<button type="button" data-act="task" data-id="${r.links[i]}">${states[r.states[i]]} ›</button>`:`<b>${states[r.states[i]]||'未转待办'}</b>`}</label>`).join('')}
    <footer>${!r.archived&&r.actions.some((_,i)=>!r.states[i])?`<button class="pw-primary" data-act="convert" data-id="${r.id}">所选转待办</button>`:''}
    <button data-act="archive" data-id="${r.id}">${r.archived?'恢复':'归档'}</button></footer></div></article>`).join('')||
    '<p>这里还没有符合条件的纪要。</p>';
  root.querySelector('.pw-side').innerHTML='<section class="pw-panel"><h2>如何整理会议</h2><p>粘贴会议记录，或导入 TXT、Markdown 文件。用“决议”和“行动项”开头更容易识别。</p><p>核对摘要并保存，勾选需要跟进的任务，每次最多创建 12 条。</p><small>归档纪要会保留已创建的待办。负责人仅用于备注，不会向对方发消息。</small></section>';
}

export function mount(view){
  const root=view.querySelector('.pw');
  root.addEventListener('meeting-draft',event=>root.ondraft?.(event.detail));
  return collection(view,'minutes',{archived:false,follow:'all'},render,async(act,id,data,query,load,b)=>{
    if(act==='task')return window.switchView('todos',id);
    if(act==='primary')return create(load);
    if(['active','archived','pending','unassigned'].includes(act))return load({archived:act==='archived',follow:['pending','unassigned'].includes(act)?act:'all',offset:0});
    const row=data.items.find(r=>r.id===id);
    if(act==='archive'){
      await api('minutes/'+id+'/archive',{revision:row.revision,archived:!row.archived});
      return load();
    }
    if(act==='convert'){
      const selected=Array.from(b.closest('article').querySelectorAll('input:checked'),el=>Number(el.value));
      if(!selected.length||selected.length>12)throw Error('每次请选择 1 到 12 条行动项');
      if(!confirm('将所选 '+selected.length+' 项添加到你的待办清单？'))return;
      await api('minutes/'+id+'/todos',{revision:row.revision,selected,confirmed:true});
      window.dispatchEvent(new Event('todo-changed'));
      toast('已添加到待办清单');await load();
    }
  });
}
