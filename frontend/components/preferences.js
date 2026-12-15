import {esc,fmtFull,toast} from './ui.js';

export function preferenceUseHTML(task){
 const rows=task.applied_preferences||[];
 return `${task.saved_preference?'<p class="agent-caption">已保存你明确提出的长期回答偏好，可在设置中修改或停用。</p>':''}${rows.length?`<details class="agent-sources preference-use"><summary>本次提供给模型的偏好 · ${rows.length} 项</summary><p>仅作风格与任务参考，当前要求优先。</p>${rows.map(r=>`<p>${esc(r.text)}</p>`).join('')}<button type="button" class="sb-btn" data-open-preferences>管理或纠正偏好</button></details>`:''}`;
}
export function openPreferences(){window.switchView?.('settings');document.querySelector('[data-sblock=preferences]')?.click();}
export function initPreferences(){
 const panel=document.getElementById('preference-settings');if(!panel)return;
 let items=[],scopes={},editing=null,loading=0;
 const form=panel.querySelector('form'),list=panel.querySelector('[data-preference-list]'),status=panel.querySelector('[data-preference-status]');
 async function request(path='',method='GET',body){const r=await fetch('/api/memory/preferences'+path,{method,...(body===undefined?{}:{headers:{'content-type':'application/json'},body:JSON.stringify(body)})});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'请检查偏好内容或有效期');return j;}
 function reset(){editing=null;form.reset();form.elements.enabled.checked=true;form.querySelector('[type=submit]').textContent='保存新偏好';panel.querySelector('[data-preference-cancel]').hidden=true;window.pmMarkClean?.(form);}
 function render(){list.innerHTML=items.length?items.map(r=>{const p=r.metadata.preference;return `<article class="preference-card"><strong>${esc(r.text)}</strong><p>${esc(scopes[p.scope]||p.scope)} · ${p.enabled?'已启用':'已停用'} · ${p.valid_until?'到期日 '+esc(p.valid_until):'长期有效'}</p><small>最近提供给模型：${p.last_used_at?fmtFull(p.last_used_at):'尚未使用'}<br>来源：${esc(r.metadata.sources?.at(-1)?.label||'用户设置')}</small><div class="agent-actions"><button type="button" class="sb-btn" data-pref-edit="${esc(r.id)}">编辑</button><button type="button" class="sb-btn" data-pref-toggle="${esc(r.id)}">${p.enabled?'停用':'启用'}</button><button type="button" class="sb-btn" data-pref-delete="${esc(r.id)}">移入回收站</button></div><details><summary>来源与变更历史</summary>${(r.metadata.sources||[]).map(s=>`<p>${esc(s.quote)} · ${fmtFull(s.recorded_at)}</p>`).join('')}${(r.metadata.history||[]).map(h=>`<p>旧版本：${esc(h.text)} · ${fmtFull(h.at)}</p>`).join('')}</details></article>`;}).join(''):'<p>还没有长期偏好。可以在这里添加，或明确说“以后回答先给结论”。“这次简短一点”只用于本次任务。</p>';}
 async function refresh(){const ticket=++loading;status.textContent='正在读取偏好…';try{const data=await request();if(ticket!==loading)return;items=data.items;scopes=data.scopes;const previousScope=form.elements.scope.value;form.elements.scope.innerHTML=Object.entries(scopes).map(([k,v])=>`<option value="${esc(k)}">${esc(v)}</option>`).join('');if(scopes[previousScope])form.elements.scope.value=previousScope;render();status.textContent=`共 ${items.length} 条偏好；最多20条匹配偏好提供给一次对话。`;}catch(error){status.textContent=error.message;}}
 document.querySelector('[data-sblock=preferences]')?.addEventListener('click',()=>{if(!editing)void refresh();});
 panel.querySelector('[data-preference-refresh]').onclick=()=>{reset();void refresh();};
 panel.querySelector('[data-preference-cancel]').onclick=reset;
 form.addEventListener('submit',async e=>{e.preventDefault();const controls=[...form.querySelectorAll('input,textarea,select,button')];controls.forEach(el=>el.disabled=true);
  try{await request(editing?'/'+encodeURIComponent(editing.id):'',editing?'PUT':'POST',{text:form.elements.text.value,scope:form.elements.scope.value,enabled:form.elements.enabled.checked,valid_until:form.elements.valid_until.value||null,...(editing?{expected_updated_at:editing.updated_at}:{})});reset();await refresh();window.refreshLibrary?.();toast('偏好已保存，下次模型请求生效','ok');}catch(error){status.textContent=error.message;}finally{controls.forEach(el=>el.disabled=false);}
 });
 list.addEventListener('click',async e=>{
  const button=e.target.closest('button');if(!button)return;const id=button.dataset.prefEdit||button.dataset.prefToggle||button.dataset.prefDelete, row=items.find(r=>r.id===id);if(!row)return;
  if(button.dataset.prefEdit){editing=row;form.elements.text.value=row.text;form.elements.scope.value=row.metadata.preference.scope;form.elements.enabled.checked=row.metadata.preference.enabled;form.elements.valid_until.value=row.metadata.preference.valid_until||'';form.querySelector('[type=submit]').textContent='保存修改';panel.querySelector('[data-preference-cancel]').hidden=false;form.elements.text.focus();return;}
  button.disabled=true;try{if(button.dataset.prefDelete){const result=await request('/'+encodeURIComponent(id),'DELETE');toast('偏好已移入回收站','ok',{duration:10000,label:'恢复',action:()=>import('./recycle-bin.js').then(m=>m.undoDelete(result.recycle_id))});}
   else await request('/'+encodeURIComponent(id),'PUT',{text:row.text,scope:row.metadata.preference.scope,enabled:!row.metadata.preference.enabled,valid_until:row.metadata.preference.valid_until,expected_updated_at:row.updated_at});if(editing?.id===id)reset();await refresh();window.refreshLibrary?.();}
  catch(error){status.textContent=error.message;button.disabled=false;}
 });
 window.addEventListener('pm-account-changed',()=>{loading++;reset();items=[];render();});
}
