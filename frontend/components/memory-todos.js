import {esc, toast} from './ui.js';

const url=id=>encodeURIComponent(id);
async function api(path,data){
  const response=await fetch('/api/todos/'+path,data?{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
  }:{});
  const result=await response.json();
  if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'请检查输入内容并重试');
  return result;
}

const notify=()=>window.dispatchEvent(new Event('todo-changed'));
const link=(id,memory_id,expected_revision,action='link')=>
  api(url(id)+'/memories',{memory_id,expected_revision,action});

let progressRequest=0;
export async function refreshProgress(){
  const version=++progressRequest;
  const cards=document.querySelectorAll('#lib-body [data-memory-tasks]');
  if(!cards.length||document.body.dataset.view!=='library')return;
  try{
    const counts=await api('memory-progress');
    if(version!==progressRequest)return;
    for(const button of cards){
      const row=counts[button.dataset.memoryTasks];
      button.textContent=row?`待办 ${row.completed}/${row.total} 已完成`:'＋ 待办';
      button.classList.toggle('linked',!!row);
    }
  }catch{
    // Detail keeps its own retry action when the summary is unavailable.
    if(version===progressRequest)for(const button of cards)button.textContent='查看待办';
  }
}

function picker(box,kind,choose,linked){
  const label=kind==='todo'?'待办':'记忆';
  box.innerHTML=`<input type="search" maxlength="120" placeholder="搜索${label}" aria-label="搜索${label}">
    <div class="mt-options" aria-live="polite"></div>`;
  const input=box.querySelector('input'),list=box.lastElementChild;
  let serial=0,timer;
  async function query(){
    const version=++serial;
    list.textContent='查找中…';
    try{
      const rows=(await api('link-options/'+kind+'?q='+url(input.value))).filter(r=>!linked.has(r.id));
      if(!box.isConnected||version!==serial)return;
      list.innerHTML=rows.map((row,i)=>`<button type="button" data-option="${i}">${row.status==='completed'?'已完成 · ':''}${esc(row.title)}<b>关联</b></button>`).join('')
        ||'没有可关联的'+label+'，试试其他关键词';
      list.onclick=e=>{
        const button=e.target.closest('[data-option]');
        if(button)choose(rows[button.dataset.option]);
      };
    }catch(err){if(version===serial)list.textContent=err.message;}
  }
  input.oninput=()=>{++serial;clearTimeout(timer);list.textContent='查找中…';timer=setTimeout(query,200);};
  input.focus();
  void query();
}

function guarded(root,refresh){
  let busy=false;
  return async (save,message)=>{
    if(busy||!root.isConnected)return;
    busy=true;
    root.setAttribute('aria-busy','true');
    const error=root.querySelector('[role=alert]');
    error.textContent='';
    try{
      await save();
      toast(message,'ok');
      notify();
      if(root.isConnected)await refresh();
    }catch(err){
      error.textContent=err.message+'。可刷新后重试。';
    }finally{
      busy=false;
      root.removeAttribute('aria-busy');
    }
  };
}

export function mountTasks(root,item,close){
  if(!root)return;
  root.innerHTML=`<header><strong>关联待办</strong><small aria-live="polite"></small>
    <button type="button" data-refresh>刷新</button></header>
    <div class="mt-list"></div>
    <div class="mt-actions"><button type="button" data-new>＋ 新建待办</button>
    <button type="button" data-choose>关联已有待办</button></div>
    <div class="mt-editor"></div><div role="alert"></div>`;
  const list=root.querySelector('.mt-list'),editor=root.querySelector('.mt-editor');
  const linked=new Set();
  const change=guarded(root,async()=>{editor.replaceChildren();await read();});
  let serial=0;
  async function read(){
    const version=++serial;
    try{
      const rows=await api('by-memory/'+url(item.id));
      if(!root.isConnected||version!==serial)return;
      linked.clear();
      rows.forEach(r=>linked.add(r.id));
      root.querySelector('small').textContent=rows.length?`已完成 ${rows.filter(r=>r.status==='completed').length} / ${rows.length}`:'';
      list.innerHTML=rows.map((r,i)=>`<div class="mt-row" data-index="${i}">
        <button type="button" data-go><strong>${esc(r.title)} ›</strong>
        <small class="${r.overdue?'late':''}">${r.status==='completed'?'✓ 已完成':r.overdue?'已逾期':'进行中'}${r.due_at?' · '+esc(r.due_at.replace('T',' ')):''}${r.mirror?' · 同步副本':''}</small></button>
        ${r.status==='pending'?'<button type="button" data-complete>完成</button>':''}
        ${r.keys.length?'<button type="button" data-remove>解除</button>':''}</div>`).join('')
        ||'<small>将这条记忆变成行动，保留原文与附件。</small>';
      list.onclick=e=>{
        const b=e.target.closest('button');
        if(!b)return;
        const r=rows[b.closest('[data-index]').dataset.index];
        if(b.hasAttribute('data-go')){close();window.switchView('todos',r.id);return;}
        if(b.hasAttribute('data-complete')&&confirm(`完成「${r.title}」？${r.repeat!=='none'?'将按原计划创建下一次待办。':''}`)){
          void change(()=>api(url(r.id)+'/complete?expected_revision='+r.revision,{}),'待办已完成');
        }
        if(b.hasAttribute('data-remove')&&confirm(`解除「${r.title}」与这条记忆的${r.keys.length>1?'全部':''}关联？双方内容都会保留。`)){
          void change(()=>api(url(r.id)+'/memories',{action:'unlink',expected_revision:r.revision,
            memory_id:r.keys[0],other_keys:r.keys.slice(1)}),'已解除关联');
        }
      };
    }catch(err){if(version===serial)list.textContent=err.message;}
  }
  root.querySelector('[data-refresh]').onclick=()=>{root.querySelector('[role=alert]').textContent='';void read();};
  root.querySelector('[data-choose]').onclick=()=>{
    if(editor.querySelector('form')&&!confirm('切换到已有待办会放弃未保存的输入，继续吗？'))return;
    picker(editor,'todo',r=>
    change(()=>link(r.id,item.id,r.revision),'已关联待办'),linked);
  };
  root.querySelector('[data-new]').onclick=()=>{
    if(editor.querySelector('form'))return;
    editor.innerHTML=`<form><label>要做的事<input name="title" required maxlength="180"></label>
      <label>截止时间（可选）<input type="datetime-local" name="due"></label>
      <small>只保存标题与时间，原文和附件留在记忆库。</small>
      <div class="mt-actions"><button>保存并关联</button><button type="button">取消</button></div></form>`;
    const form=editor.querySelector('form'),title=form.elements.namedItem('title');
    title.value=(item.metadata?.title||item.text||'').trim().split('\n')[0].slice(0,100);
    title.focus();title.select();
    form.querySelector('[type=button]').onclick=()=>editor.replaceChildren();
    let requestId;
    form.oninput=()=>{requestId=null;};
    form.onsubmit=e=>{
      e.preventDefault();
      if(!title.value.trim())return title.focus();
      requestId??=crypto.randomUUID().replaceAll('-','');
      const payload={title:title.value.trim(),due_at:form.elements.due.value||null,memory_id:item.id,request_id:requestId};
      void change(()=>api('from-memory',payload),'待办已创建');
    };
  };
  root.refreshTasks=read;
  void read();
}

export function showReferences(item){
  const root=document.createElement('dialog');
  root.className='mt-panel mt-dialog';
  root.setAttribute('aria-label','关联记忆');
  root.innerHTML=`<header><strong>关联记忆</strong><button type="button" data-refresh>刷新</button>
    <button type="button" data-close>关闭</button></header>
    <h3>${esc(item.title)}</h3><div class="mt-list"></div>
    <div role="alert"></div><div class="mt-editor"></div>`;
  document.body.append(root);
  root.addEventListener('close',()=>root.remove(),{once:true});
  root.querySelector('[data-close]').onclick=()=>root.close();
  const list=root.querySelector('.mt-list'),editor=root.querySelector('.mt-editor');
  const change=guarded(root,read);
  let serial=0;
  async function read(){
    const version=++serial;
    editor.replaceChildren();
    list.textContent='加载中…';
    try{
      const {sources,revision}=await api(url(item.id)+'/memories');
      if(!root.open||version!==serial)return;
      list.innerHTML=sources.map(({memory,mirror},i)=>`<div class="mt-row" data-index="${i}">
        <button type="button" data-go ${memory?'':'disabled'}><strong>${memory?esc(memory.metadata?.title||memory.text.slice(0,60))+' ›':'原记忆已不可用'}</strong>
        <small>${mirror?'待办同步副本':memory?'查看原文与附件':'可检查回收站'}</small></button>
        ${mirror?'':'<button type="button" data-remove>解除</button>'}</div>`).join('')
        ||'<small>选择资料后，可随时从这项待办查看原文。</small>';
      list.onclick=e=>{
        const b=e.target.closest('button');
        if(!b)return;
        const r=sources[b.closest('[data-index]').dataset.index];
        if(b.hasAttribute('data-go')){root.close();window.openMemoryDrawer(r.memory);}
        else if(confirm('仅解除关联，保留待办与原文？'))void change(()=>link(item.id,r.key,revision,'unlink'),'已解除关联');
      };
      picker(editor,'memory',r=>change(()=>link(item.id,r.id,revision),'已关联记忆'),new Set(sources.map(s=>s.memory?.id)));
    }catch(err){if(version===serial)list.textContent=err.message;}
  }
  root.querySelector('[data-refresh]').onclick=read;
  root.showModal();
  void read();
}
