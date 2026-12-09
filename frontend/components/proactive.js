import {esc,toast} from './ui.js';

export function suggestionCards(data) {
  return (data.items||[]).map(c=>`<article class="proactive-card" data-suggestion-id="${esc(c.id)}">
    <div class="proactive-card-heading"><strong>${c.kind==='encouragement'?'给你一点支持':'结合近况的小建议'}</strong><button type="button" class="proactive-dismiss" data-suggestion-dismiss="${esc(c.id)}" aria-label="不需要此建议，七天内减少相似推荐">不需要 ×</button></div>
    <p class="proactive-topic">${esc(c.title)}</p><p>${esc(c.text)}</p>
    ${c.evidence?.length>1?'<small>参考了相关的过往记录</small>':''}
    <div class="proactive-actions"><button type="button" class="sb-btn" data-suggestion-evidence="${esc(c.id)}">查看依据 · ${c.evidence?.length||0}</button>${c.kind==='suggestion'?`<button type="button" class="sb-btn" data-suggestion-draft="${esc(c.id)}">考虑加入待办</button>`:''}<small>${c.mode==='model'?'AI筛选 · 来源已核对':'本地建议 · 有来源依据'}</small></div>
  </article>`).join('');
}

export function evidenceHTML(data) {
  return `<h3>${esc(data.title)}</h3>${(data.sources||[]).map(s=>`<section class="proactive-evidence"><strong>${s.kind==='todo'?'待办':s.kind==='memory'?'记忆':'你的对话'} · ${esc(s.title)}</strong><small>${esc(new Date(s.recorded_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}))} · ${s.current?'与当前记录一致':'原记录已变化或删除'}</small><blockquote>${esc(s.quote)}</blockquote></section>`).join('')}`;
}

export function initProactive() {
  const region=document.getElementById('proactive-region');
  const cards=document.getElementById('proactive-cards');
  const settings=document.getElementById('proactive-settings-form');
  if(!region||!cards)return;
  let state={items:[]},busy=false,dialog,opener;
  async function request(path,options={}) {
    const r=await fetch('/api/suggestions'+path,options);
    const d=await r.json();if(!r.ok)throw new Error(d.detail||'建议暂时不可用');return d;
  }
  function show(data) {
    state=data;region.hidden=!data.items?.length;cards.innerHTML=suggestionCards(data);
    region.querySelector('summary').textContent=`给你的建议与关怀 · ${data.items?.length||0} 条`;
  }
  async function loadSettings() {
    if(!settings||window.pmHasUnsaved?.(settings))return;
    const data=await request('/settings');
    settings.elements.suggestions_enabled.checked=data.suggestions_enabled;
    settings.elements.encouragement_enabled.checked=data.encouragement_enabled;
  }
  async function check(explicit=false) {
    if(busy||document.hidden&&!explicit)return;
    busy=true;
    try { show(await request('/check',{method:'POST'})); }
    catch(e) { if(explicit)toast(e.message,'warn'); }
    finally { busy=false; }
  }
  function openDialog(title) {
    dialog?.remove();opener=document.activeElement;
    dialog=document.createElement('dialog');dialog.className='proactive-dialog';
    dialog.setAttribute('aria-label',title);
    const head=document.createElement('header'),h=document.createElement('h2'),close=document.createElement('button');
    h.textContent=title;close.type='button';close.className='sb-btn';close.textContent='关闭';
    close.addEventListener('click',()=>dialog.close());head.append(h,close);dialog.append(head);
    dialog.addEventListener('close',()=>{dialog.remove();opener?.isConnected&&opener.focus();});
    document.body.append(dialog);dialog.showModal();return dialog;
  }
  cards.addEventListener('click',async event=>{
    const dismiss=event.target.closest('[data-suggestion-dismiss]');
    const evidence=event.target.closest('[data-suggestion-evidence]');
    const draft=event.target.closest('[data-suggestion-draft]');
    const button=dismiss||evidence||draft;if(!button)return;
    const id=button.dataset.suggestionDismiss||button.dataset.suggestionEvidence||button.dataset.suggestionDraft;
    button.disabled=true;
    try {
      if(dismiss)show(await request('/'+encodeURIComponent(id)+'/dismiss',{method:'POST'}));
      if(evidence) {
        const data=await request('/'+encodeURIComponent(id)+'/evidence');
        const d=openDialog('建议依据');const content=document.createElement('div');content.innerHTML=evidenceHTML(data);d.append(content);
      }
      if(draft) {
        const c=state.items.find(c=>c.id===id);if(!c)return;
        const d=openDialog('确认后才加入待办');const form=document.createElement('form');
        form.innerHTML=`<p>请先检查内容；关闭此窗口不会创建待办。</p><label>待办标题<input name="title" maxlength="180" required value="${esc(c.draft.title)}"></label><label>补充说明<textarea name="notes" maxlength="2000" rows="3">${esc(c.draft.notes)}</textarea></label><label>截止时间（可留空）<input name="due_at" type="datetime-local"></label><p class="proactive-status" role="status"></p><button type="submit" class="sb-btn primary">确认创建待办</button>`;
        form.addEventListener('submit',async e=>{
          e.preventDefault();const submit=form.querySelector('[type="submit"]');submit.disabled=true;
          try {
            await request('/'+encodeURIComponent(id)+'/accept',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:form.elements.title.value,notes:form.elements.notes.value,due_at:form.elements.due_at.value||null})});
            d.close();show(await request(''));window.dispatchEvent(new Event('todo-changed'));toast('待办已创建','ok');
          } catch(e) { form.querySelector('[role="status"]').textContent=e.message; }
          finally {submit.disabled=false;}
        });d.append(form);
      }
    } catch(e) {toast(e.message,'warn');}
    finally {button.disabled=false;}
  });
  settings?.addEventListener('submit',async event=>{
    event.preventDefault();const button=settings.querySelector('[type="submit"]');button.disabled=true;
    try {
      await request('/settings',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({suggestions_enabled:settings.elements.suggestions_enabled.checked,encouragement_enabled:settings.elements.encouragement_enabled.checked})});
      window.pmMarkClean?.(settings);show(await request(''));toast('主动关怀设置已保存','ok');
    } catch(e) {toast(e.message,'warn');}
    finally {button.disabled=false;}
  });
  document.getElementById('proactive-check')?.addEventListener('click',()=>check(true));
  document.querySelector('[data-sblock="proactive"]')?.addEventListener('click',()=>loadSettings().catch(e=>toast(e.message,'warn')));
  window.addEventListener('visibilitychange',()=>{if(!document.hidden)void check();});
  for(const name of ['memory-consolidated','todo-changed','personal-message-saved'])window.addEventListener(name,()=>void check());
  // The durable server-side cooldown also bounds checks made by multiple windows.
  setInterval(()=>void check(),60000);
  void request('').then(show).catch(()=>{});
  void loadSettings().catch(()=>{});
  setTimeout(()=>void check(),1500);
  window.pmCheckSuggestions=()=>check(true);
}
