import {esc,fmtFull,toast} from './ui.js';

function sources(item){return item.metadata?.sources?.length?item.metadata.sources:[{source_id:item.source_id||item.id,kind:item.metadata?.source||'legacy',label:'历史来源（未核实）',quote:item.text,recorded_at:item.created_at,confidence:null}];}
const localTime=ms=>{const d=new Date(ms);return Number.isNaN(d.getTime())?'':new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,19);};

export function provenanceHTML(item){
  const meta=item.metadata||{}, conflicts=(meta.conflicts||[]).filter(c=>c.status==='pending');
  return `<section class="d-sec memory-provenance"><h4 class="d-label">来源与置信度</h4><p>${meta.confidence==null?'置信度未标注':Math.round(meta.confidence*100)+'% 来源支持度'}${meta.auto_semantic?' · 模型主动记忆':''}</p>${meta.worth_reason?`<p>保存理由：${esc(meta.worth_reason)}</p>`:''}<p class="modal-foot">置信度表示来源对信息的支持程度，供核对参考。</p>
    ${sources(item).map(s=>`<details><summary>${esc(s.label||s.filename||(s.kind==='user_message'?'用户原话':'记录来源'))} · ${fmtFull(s.recorded_at)}</summary><p class="memory-raw">${esc(s.quote)}</p><small>${esc(s.kind)} · ${esc(s.source_id)}${s.confidence==null?'':' · '+Math.round(s.confidence*100)+'%'}</small></details>`).join('')}
    ${conflicts.length?`<div class="memory-conflict-box"><strong>${conflicts.length} 项说法待核对</strong>${conflicts.map(c=>`<p>${esc(c.reason)}</p>${(c.previous||[]).map(v=>`<p class="memory-raw">原记录：${esc(v.text)}</p>`).join('')}${c.incoming?`<p class="memory-raw">新记录：${esc(c.incoming)}</p>`:''}`).join('')}</div>`:''}
    <details class="memory-source-editor"><summary>编辑来源与置信度</summary><form data-provenance><label>整体置信度（0–1，可留空）<input type="number" step="any" min="0" max="1" name="confidence" value="${esc(meta.confidence??'')}"></label>
      ${sources(item).map((s,i)=>`<fieldset data-source="${i}"><legend>来源 ${i+1} · ${esc(s.source_id)}</legend><label>来源说明<input data-label maxlength="300" value="${esc(s.label||s.filename||'')}"></label><label>原文引用<textarea data-quote rows="3" maxlength="30000" required>${esc(s.quote)}</textarea></label><label>记录时间<input data-time type="datetime-local" step="1" value="${localTime(s.recorded_at)}" required></label><label>来源置信度（0–1）<input data-confidence type="number" step="any" min="0" max="1" value="${esc(s.confidence??'')}"></label></fieldset>`).join('')}
      ${conflicts.length?'<label><input type="checkbox" name="resolved">我已核对上述不同说法，将冲突标记为已核对（原文仍保留）</label>':''}<button class="sb-btn primary" type="submit">保存核对结果</button><p data-save-status role="status"></p></form></details>
    ${(meta.history||[]).length?`<details><summary>变更历史 · ${meta.history.length} 条</summary>${[...meta.history].reverse().map(h=>`<article><b>${esc(h.reason||'历史版本')} · ${fmtFull(h.at)}</b>${h.version_id?`<p>历史有效期：${esc(h.metadata?.valid_from||'未指定')} 至 ${esc(h.effective_to)} 前</p>`:''}<p class="memory-raw">${esc(h.text||'')}</p><small>原记录 ${esc(h.id||'')} · ${(h.metadata?.sources||[]).length} 个来源</small><details><summary>当时的来源记录</summary>${(h.metadata?.sources||[]).map(s=>`<p class="memory-raw">${esc(s.label||s.source_id)} · ${fmtFull(s.recorded_at)}<br>${esc(s.quote)}</p>`).join('')||'未记录来源'}</details></article>`).join('')}</details>`:''}</section>`;
}

export function bindProvenance(drawer,item,reopen){
  drawer.querySelector('[data-provenance]')?.addEventListener('submit',async e=>{
    e.preventDefault();const form=e.currentTarget, button=form.querySelector('button'),status=form.querySelector('[data-save-status]');button.disabled=true;
    try {
      const original=sources(item), updated=[...form.querySelectorAll('[data-source]')].map((box,i)=>({...original[i],label:box.querySelector('[data-label]').value,quote:box.querySelector('[data-quote]').value,recorded_at:new Date(box.querySelector('[data-time]').value).getTime(),confidence:box.querySelector('[data-confidence]').value===''?null:Number(box.querySelector('[data-confidence]').value)}));
      const r=await fetch('/api/memory/entry/'+encodeURIComponent(item.id),{method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify({expected_updated_at:item.updated_at,confidence:form.confidence.value===''?null:Number(form.confidence.value),sources:updated,resolve_conflicts:!!form.resolved?.checked})});
      const j=await r.json();if(!r.ok)throw new Error(typeof j.detail==='string'?j.detail:'保存失败，请检查来源字段');
      if(form.isConnected)reopen(j);window.refreshLibrary?.();toast('来源与核对结果已保存','ok');
    }catch(err){status.textContent=err.message;button.disabled=false;}
  });
}
