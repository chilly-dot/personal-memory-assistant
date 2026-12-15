import {esc} from './ui.js';

export function citationSources(task) {
  if(!task.citations?.length)return '';
  return `<section class="agent-sources citation-sources"><strong>回答依据 · ${task.citations.length} 处</strong>${task.citations.map((c,i)=>`<button type="button" class="citation-source" data-citation-task="${esc(task.id)}" data-citation-id="${esc(c.id)}"><span>[${i+1}] ${esc(c.filename)} · ${esc(c.locator?.label||'来源片段')}</span>${c.claim?`<small>${esc(c.claim)}</small>`:''}<q>${esc(c.quote)}</q><small>查看原文与当前文件状态 →</small></button>`).join('')}</section>`;
}

export function citationDetail(c) {
  const current=c.status==='current';
  const status=current?'原文件当前可访问，内容与引用时一致':c.status==='history_current'?'原对话当前可查，内容与引用时一致':c.status==='stale'?`${c.history_message_id?'原对话':'原文件'}已变化或不可访问，以下保留引用时的记录`:'以下为检索时保存的来源记录，未核验当前内容';
  const preview=current&&typeof c.preview_url==='string'&&/^\/api\/file-resources\/[a-f0-9]{32}\/preview\?version=\d+&sha256=[a-f0-9]{64}#page=\d+$/.test(c.preview_url);
  const consistency=c.consistency?`<p class="agent-caption">${c.consistency.status==='checked'?'已检查直接数字、日期与明确否定，完整语义仍需核对':'人物、单位或适用条件仍需核对；程序未确认完整语义'}</p>`:'';
  return `<h3>${esc(c.filename)} · ${esc(c.locator?.label||'来源片段')}</h3><p class="agent-notice" role="status">${esc(status)}</p>${c.claim?`<p><strong>对应回答：</strong>${esc(c.claim)}</p>`:''}<blockquote class="citation-context">${esc(c.before||'')}<mark>${esc(c.quote)}</mark>${esc(c.after||'')}</blockquote>${preview?`<a class="sb-btn" href="${esc(c.preview_url)}" target="_blank" rel="noopener noreferrer">打开 PDF 对应页</a>`:''}${consistency}<p class="agent-caption">${esc(c.note)}</p>`;
}

export function initCitationSources(region) {
  if(!region||region.dataset.citationsReady)return;
  region.dataset.citationsReady='true';
  let opener,openerKey,ticket=0;
  const dialog=document.createElement('dialog');dialog.className='agent-tool-dialog citation-dialog';
  dialog.setAttribute('aria-labelledby','citation-dialog-title');
  dialog.innerHTML='<header class="agent-section-heading"><h2 id="citation-dialog-title">原文依据</h2><button type="button" class="sb-btn" data-citation-close>关闭</button></header><div data-citation-content aria-live="polite"></div>';
  document.body.append(dialog);
  dialog.querySelector('[data-citation-close]').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>{
    ticket++;
    // A viewport change can move the original button into a closed task
    // drawer; a task update can replace the button altogether. Restore the
    // current matching control and its visible parent before returning focus.
    const target=opener?.isConnected?opener:[...region.querySelectorAll('[data-citation-id]')].find(b=>b.dataset.citationId===openerKey?.id&&b.dataset.citationTask===openerKey?.task);
    const focus=target||region.querySelector('[data-agent-process]');
    const drawer=document.getElementById('task-activity-dialog'),open=document.getElementById('chat-activity-open');
    if(focus&&!focus.getClientRects().length&&open?.getClientRects().length&&!drawer?.open)open.click();
    focus?.focus({preventScroll:true});
  });
  region.addEventListener('click',async event=>{
    const button=event.target.closest('[data-citation-id]');if(!button)return;
    opener=button;openerKey={id:button.dataset.citationId,task:button.dataset.citationTask};const current=++ticket,box=dialog.querySelector('[data-citation-content]');
    box.textContent='正在核对原文与文件状态…';dialog.showModal();
    try {
      const response=await fetch(`/api/conversation-agent/tasks/${encodeURIComponent(button.dataset.citationTask)}/citations/${encodeURIComponent(button.dataset.citationId)}`);
      const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'原文暂时不可读取');
      if(current===ticket)box.innerHTML=citationDetail(data);
    }catch(error){if(current===ticket)box.textContent=error.message;}
  });
}
