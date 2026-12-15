import {esc,fmtFull,toast} from './ui.js';

const today=()=>{const d=new Date();return new Date(d-d.getTimezoneOffset()*60000).toISOString().slice(0,10);};
export function versionBadge(item){
 const m=item.metadata||{},day=today();
 if(m.preference){const p=m.preference;return `<span class="memory-version-badge">长期偏好 · ${!p.enabled?'已停用':p.valid_until&&p.valid_until<day?'已到期':'已启用'}</span>`;}
 if(!m.versioned)return '';
 const future=m.valid_from&&m.valid_from>day,past=m.valid_to&&m.valid_to<=day;
 return `<span class="memory-version-badge" data-version-state="${future?'future':past?'past':'current'}">${future?'待生效':past?'已结束有效期':'当前有效'} · ${esc(m.valid_from||'未指定日期')}${m.history?.length?' · 保留历史版本':''}</span>`;
}
async function api(path,body){
 const r=await fetch('/api/memory/'+path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
 const value=await r.json();if(!r.ok)throw Error(typeof value.detail==='string'?value.detail:'请检查内容和日期格式');return value;
}
export function correctionHTML(item){
 if(item.metadata?.preference)return '<p class="modal-foot">这是一条长期偏好，可在设置 → 偏好管理中启用、停用或修改。</p>';
 const m=item.metadata||{};
 return `<section class="d-sec memory-correction"><h4 class="d-label">版本与有效期</h4>${versionBadge(item)}<p>本次记录：${fmtFull(item.updated_at)}<br>事实生效：${esc(m.valid_from||'未指定')} → ${esc(m.valid_to||'持续有效')}</p>
 <details><summary>纠正记忆与查看影响</summary><p>适用于“以前是这样，现在改为……”；旧说法保留供历史查询。普通错字可使用底部编辑。</p>
 <form data-correction><label>正确的新内容<textarea name="text" rows="4" maxlength="30000" required>${esc(item.text)}</textarea></label>
 <label>新内容生效日期<input type="date" name="effective_from" value="${today()}" required></label><label>纠正原因<input name="reason" maxlength="500" placeholder="例如：本周起改为每周健身三次" required></label>
 <button class="sb-btn" type="submit">预览关联影响</button><p data-correction-status role="status" aria-live="polite"></p><div data-correction-preview></div></form></details></section>`;
}
export function impactHTML(plan){
 return `<div class="correction-preview"><strong>核对后保存</strong><p>旧版本保留至 ${esc(plan.correction.effective_from)} 前，新版本从该日生效。所选待办调整会立即保存，请自行核对日期；不勾选的待办保持原样。</p><p class="memory-raw">旧：${esc(plan.before.text)}<br>新：${esc(plan.correction.text)}</p>
 ${plan.todos.length?'': '<p>未发现明确关联或名称相关的未完成待办。</p>'}
 ${plan.todos.map(({item:t,relation,note})=>`<fieldset data-impact-todo="${esc(t.id)}"><legend><label><input type="checkbox" data-choose-todo> ${relation==='linked'?'明确关联':'可能相关'} · ${esc(t.title)}</label></legend><p>${esc(note)} · 仅勾选后应用你在下方的修改</p>
 <label>标题<input data-todo-title maxlength="180" value="${esc(t.title)}" required></label><label>说明<textarea data-todo-notes maxlength="2000">${esc(t.notes||'')}</textarea></label><label>截止日期 / 时间<input data-todo-due value="${esc(t.due_at||'')}" placeholder="YYYY-MM-DD 或 YYYY-MM-DDTHH:MM"></label>
 <label>重复<select data-todo-repeat>${[['none','不重复'],['daily','每天'],['weekly','每周'],['monthly','每月']].map(([k,v])=>`<option value="${k}" ${t.repeat===k?'selected':''}>${v}</option>`).join('')}</select></label><label><input data-todo-alarm type="checkbox" ${t.alarm_enabled?'checked':''}>启用提醒</label><small>优先级、附件及独立关键时间点会保留；涉及关键时间点时请到待办详情核对。</small></fieldset>`).join('')}
 ${plan.suggestions.map(c=>`<label class="correction-suggestion"><input type="checkbox" data-dismiss-suggestion="${esc(c.id)}">撤下关联旧建议：${esc(c.title||c.text)}</label>`).join('')}
 <button type="button" class="sb-btn primary" data-apply-correction>保存纠正与所选调整</button></div>`;
}
export function bindCorrection(drawer,item,reopen){
 const form=drawer.querySelector('[data-correction]');if(!form)return;let plan=null;
 const status=form.querySelector('[data-correction-status]'),view=form.querySelector('[data-correction-preview]'),previewButton=form.querySelector('button[type=submit]');
 form.addEventListener('input',e=>{if(['text','effective_from','reason'].includes(e.target.name)){plan=null;view.replaceChildren();status.textContent='内容已修改，请重新预览。';}});
 form.addEventListener('submit',async e=>{
  e.preventDefault();previewButton.disabled=true;status.textContent='正在核对关联记录…';plan=null;view.replaceChildren();
  try{const payload={...Object.fromEntries(new FormData(form)),expected_updated_at:item.updated_at};const signature=JSON.stringify(payload);const next=await api('corrections/'+encodeURIComponent(item.id)+'/preview',payload);
   if(!form.isConnected)return;
   if(signature!==JSON.stringify({...Object.fromEntries(new FormData(form)),expected_updated_at:item.updated_at})){status.textContent='内容已修改，请重新预览。';return;}
   plan=next;view.innerHTML=impactHTML(plan);status.textContent='预览完成，尚未修改记忆或待办。';
  }catch(error){status.textContent=error.message;}finally{previewButton.disabled=false;}
 });
 view.addEventListener('click',async e=>{
  const button=e.target.closest('[data-apply-correction]');if(!button||!plan)return;
  const chosen=[...view.querySelectorAll('[data-impact-todo]')].filter(b=>b.querySelector('[data-choose-todo]').checked).map(box=>{
   const original=plan.todos.find(r=>r.item.id===box.dataset.impactTodo).item;
   return {id:original.id,expected_revision:original.revision,title:box.querySelector('[data-todo-title]').value,notes:box.querySelector('[data-todo-notes]').value,due_at:box.querySelector('[data-todo-due]').value.trim()||null,repeat:box.querySelector('[data-todo-repeat]').value,alarm_enabled:box.querySelector('[data-todo-alarm]').checked};
  });
  const payload={todos:chosen,dismiss_suggestions:[...view.querySelectorAll('[data-dismiss-suggestion]:checked')].map(b=>b.dataset.dismissSuggestion)};
  const controls=[...form.querySelectorAll('input,textarea,select,button')];controls.forEach(el=>el.disabled=true);status.textContent='正在保存…';
  try{const result=await api('corrections/'+encodeURIComponent(plan.id)+'/apply',payload);if(form.isConnected)reopen(result.item);window.refreshLibrary?.();window.dispatchEvent(new Event('todo-changed'));toast('记忆已纠正，旧版本和未选待办均已保留','ok');}
  catch(error){status.textContent=error.message;button.disabled=false;}
  finally{controls.forEach(el=>el.disabled=false);}
 });
}
