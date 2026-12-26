import {esc,toast} from './ui.js';
import {mountEditorDrafts} from './editor-draft-ui.js';
import {goalStatus,goalDomains,sourceKinds,progressLabel,createGoalIntent} from './goal-model.js';
import {createDraftStore} from './local-drafts.js';

let root,list,detail,selected='',current=null,ticket=0,listTicket=0,searchTicket=0,busy=false,editor,editing=null,drafts,intent,recovery,actionDrafts;
const options=(rows,value)=>Object.entries(rows).map(([k,v])=>`<option value="${esc(k)}" ${k===value?'selected':''}>${esc(v)}</option>`).join('');
async function api(path,method='GET',body){const r=await fetch(path,{method,...(body===undefined?{}:{headers:{'content-type':'application/json'},body:JSON.stringify(body)})});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'请核对输入内容');return j;}
function fields(){return Object.fromEntries(new FormData(editor.querySelector('form')));}
function inputGoal(){const f=fields();return {title:f.title,description:f.description,domain:f.domain,due_on:f.due_on||null,status:f.status,links:editing?.links||[]};}
function fill(row){const form=editor.querySelector('form');for(const k of ['title','description','domain','status','due_on'])form.elements[k].value=row?.[k]??({domain:'general',status:'active'}[k]||'');}
function showRecovery(){try{recovery.hidden=!intent.pending();}catch(error){recovery.hidden=false;recovery.querySelector('[data-goal-recovery-status]').textContent=error.message;}}
function startEdit(row=null){if(busy)return;drafts.beforeChange();editing=row;fill(row);editor.querySelector('h2').textContent=row?'编辑目标':'新建目标';editor.querySelector('[data-goal-editor-status]').textContent='目标完成状态由你确认，关联待办会单独统计。';editor.showModal();editor.querySelector('[name=title]').focus();}
export function initGoals(){
 root=document.createElement('section');root.id='view-goals';root.className='view goals-view';root.hidden=true;
 root.innerHTML=`<header class="panel goals-heading"><div><h1>目标工作台</h1><p>把资料、行动和真实记录放到同一个目标下。</p></div><div class="agent-actions"><button class="sb-btn" type="button" data-workspace-go="roadmap">阶段计划</button><button class="sb-btn" type="button" data-goal-home>今日概览</button><button class="sb-btn" type="button" data-goal-refresh>刷新</button><button class="sb-btn primary" type="button" data-goal-new>＋ 新建目标</button></div></header>
 <aside class="goal-recovery" hidden><span data-goal-recovery-status>上一笔保存结果待核对。重试会使用原内容和原标识。</span><button class="sb-btn" type="button" data-goal-resume>核对并重试原保存</button><button class="sb-btn" type="button" data-goal-forget>移除提示</button></aside>
 <div class="goals-toolbar"><label><input type="checkbox" data-goal-archived>包含归档目标</label><p data-goals-status role="status" aria-live="polite"></p></div><div class="goals-grid"><nav class="panel goal-list" aria-label="目标列表"></nav><section class="panel goal-detail" aria-live="polite"><p>选择或新建一个目标。</p></section></div>`;
 document.querySelector('.app-main').append(root);list=root.querySelector('.goal-list');detail=root.querySelector('.goal-detail');recovery=root.querySelector('.goal-recovery');intent=createGoalIntent(window.pmStorage);actionDrafts=createDraftStore(window.pmStorage);showRecovery();
 editor=document.createElement('dialog');editor.className='goal-dialog';editor.setAttribute('aria-label','编辑个人目标');editor.innerHTML=`<header><h2>新建目标</h2><button type="button" class="sb-btn" data-goal-close>关闭</button></header><form class="goal-form"><label>目标名称<input name="title" maxlength="120" required placeholder="例如：完成论文初稿"></label><label>具体要求与验收方式<textarea name="description" rows="4" maxlength="1500" placeholder="写明你希望完成什么、如何确认完成"></textarea></label><div class="goal-form-row"><label>领域<select name="domain">${options(goalDomains,'general')}</select></label><label>状态<select name="status">${options(goalStatus,'active')}</select></label></div><label>目标日期（可选）<input type="date" name="due_on"></label><p data-goal-editor-status role="status"></p><button type="submit" class="sb-btn primary">保存目标</button></form>`;document.body.append(editor);
 const form=editor.querySelector('form');drafts=mountEditorDrafts({kind:'goal',form,active:()=>editor.open,busy:()=>busy,read:()=>({label:fields().title||'未命名目标',editing,fields:fields()}),apply:async value=>{editing=value.editing||null;fill(value.fields);}});
 const close=()=>{if(busy)return;drafts.flush();editor.close();};editor.querySelector('[data-goal-close]').onclick=close;editor.addEventListener('cancel',e=>{if(busy)e.preventDefault();else drafts.flush();});
 form.onsubmit=async e=>{e.preventDefault();if(busy)return;const goal=inputGoal();busy=true;const controls=[...form.querySelectorAll('input,textarea,select,button')];controls.forEach(b=>b.disabled=true);
  try{const result=editing?await api('/api/goals/'+editing.id,'PUT',{expected_revision:editing.revision,goal}):await intent.run(api,'/api/goals',{goal});selected=result.id;drafts.saved();window.pmMarkClean?.(form);editor.close();await loadGoals(true);toast('目标已保存','ok');}
  catch(error){editor.querySelector('[data-goal-editor-status]').textContent=error.message;}finally{busy=false;controls.forEach(b=>b.disabled=false);showRecovery();}
 };
 root.querySelector('[data-goal-new]').onclick=()=>startEdit();root.querySelector('[data-goal-home]').onclick=()=>window.switchView?.('home');root.querySelector('[data-goal-refresh]').onclick=()=>loadGoals();root.querySelector('[data-goal-archived]').onchange=()=>loadGoals();
 root.querySelector('[data-goal-resume]').onclick=async()=>{if(busy)return;busy=true;try{const result=await intent.resume(api);selected=result.goal?.id||result.id;await loadGoals(true);toast('已核对原保存，未另建重复记录','ok');}catch(error){recovery.querySelector('[data-goal-recovery-status]').textContent=error.message;}finally{busy=false;showRecovery();}};
 root.querySelector('[data-goal-forget]').onclick=()=>{if(confirm('请先核对目标和待办列表。移除提示不会重试或删除原记录，确定继续？')){intent.clear();showRecovery();}};
 list.onclick=e=>{const b=e.target.closest('[data-goal-id]');if(b){if(busy||detail.querySelector('[data-goal-action-form]')){toast('请先完成或取消当前候选待办编辑，草稿会保留','warn');return;}selected=b.dataset.goalId;void loadDetail();}};
 detail.addEventListener('click',onDetailClick);detail.addEventListener('submit',onDetailSubmit);
 detail.addEventListener('input',e=>{const form=e.target.closest('[data-goal-action-form]');if(form&&current){const saved=actionDrafts.set(current.goal.id,Object.fromEntries(new FormData(form)));if(!saved)form.querySelector('[data-action-status]').textContent='本机草稿保存失败，请保留当前输入。';}});
 for(const event of ['todo-changed','memory-consolidated'])window.addEventListener(event,()=>{if(!root.hidden&&!busy)void loadDetail();});
 const menu=document.querySelector('.account-menu');if(menu){const button=document.createElement('button');button.type='button';button.textContent='目标工作台';button.onclick=()=>{menu.closest('details').open=false;window.switchView?.('goals');};menu.prepend(button);}
}
export async function loadGoals(force=false){
 const seq=++listTicket;
 const status=root.querySelector('[data-goals-status]');status.textContent='正在读取目标…';
 try{const data=await api('/api/goals?include_archived='+root.querySelector('[data-goal-archived]').checked);if(seq!==listTicket)return;if(!data.items.some(r=>r.id===selected)&&!detail.querySelector('[data-goal-action-form]'))selected=data.items[0]?.id||'';
 list.innerHTML=data.items.map(r=>`<button type="button" class="goal-list-item" data-goal-id="${esc(r.id)}" aria-current="${r.id===selected?'true':'false'}"><strong>${esc(r.title)}</strong><small>${esc(goalDomains[r.domain])} · ${esc(goalStatus[r.status])}${r.due_on?' · '+esc(r.due_on):''}</small></button>`).join('')||'<div class="goal-empty"><h2>从一个目标开始</h2><p>关联已有资料和待办，逐步落实下一步。</p><button type="button" class="sb-btn primary" data-goal-list-new>新建第一个目标</button></div>';
 list.querySelector('[data-goal-list-new]')?.addEventListener('click',()=>startEdit());status.textContent=`${data.items.length} 个目标 · 仅手动关联的数据参与进展`;
 await loadDetail(force);showRecovery();
 }catch(error){status.textContent=error.message+'，已保留当前内容。';}
}
async function loadDetail(force=false){
 if(!selected){current=null;detail.innerHTML='<div class="goal-empty"><h2>让行动围绕目标展开</h2><p>先创建目标，再关联记忆、待办、饮食或求职准备记录。</p></div>';return;}
 const id=selected,seq=++ticket;
 try{const data=await api('/api/goals/'+encodeURIComponent(id));if(selected!==id||seq!==ticket)return;current=data;
 // Keep open review forms and search results while background data refreshes.
 if(!force&&detail.dataset.goalId===id&&(detail.querySelector('[data-goal-action-form]')||detail.querySelector('.goal-link-picker')?.open))return;
 const resetScroll=force||detail.dataset.goalId!==id;renderDetail(data);if(resetScroll)detail.scrollTop=0;list.querySelectorAll('[data-goal-id]').forEach(b=>b.setAttribute('aria-current',String(b.dataset.goalId===id)));
 }catch(error){if(selected===id)root.querySelector('[data-goals-status]').textContent=error.message;}
}
function renderDetail(data){
 detail.dataset.goalId=data.goal.id;
 const g=data.goal,p=data.progress;
 detail.innerHTML=`<header class="goal-detail-heading"><div><span class="goal-domain">${esc(goalDomains[g.domain])} · ${esc(goalStatus[g.status])}</span><h2>${esc(g.title)}</h2></div><button type="button" class="sb-btn" data-edit-goal>编辑目标</button></header><p class="goal-description">${esc(g.description||'尚未填写验收要求')}</p>${g.due_on?`<p>目标日期：${esc(g.due_on)}</p>`:''}
 <section class="goal-progress"><strong>${progressLabel(p)}</strong>${p.ratio!=null?`<progress value="${p.completed_todos}" max="${p.existing_todos}"></progress>`:'<p>记录不足，暂不计算比例。</p>'}<small>${esc(p.label)}；目标状态由你手动确认。</small></section>
 ${data.needs_review?`<p class="goal-notice">${data.needs_review} 项关联资料需要核对，缺失或过期资料不会用于生成下一步。</p>`:''}
 <section><h3>当前下一步</h3>${data.next_todos.map(t=>`<article class="goal-next"><strong>${esc(t.title)}</strong><p>${esc(t.facts.due_at||'未指定日期')}</p><button type="button" class="sb-btn" data-source-open="todo" data-source-id="${esc(t.id)}">查看待办</button></article>`).join('')}${data.actions.map(a=>`<article class="goal-next"><strong>${esc(a.title)}</strong><p>${esc(a.reason)}</p><details><summary>查看建议依据</summary><blockquote>${esc(a.evidence[0].quote)}</blockquote></details><button type="button" class="sb-btn primary" data-action-draft="${esc(a.id)}">编辑候选待办</button></article>`).join('')}${!data.actions.length&&!data.next_todos.length?`<p>${g.status==='active'?'先关联当前有效的记忆或已有待办，资料不足时不生成行动。':'此目标已暂停、完成或归档，不生成新的候选行动。'}</p>`:''}<div data-goal-action-host></div></section>
 <section><h3>关联资料 · ${data.evidence.length}</h3><div class="goal-evidence">${data.evidence.map(s=>`<article><strong>${esc(sourceKinds[s.kind])} · ${esc(s.title)}</strong><span class="goal-source-state">${{current:'当前可核对',needs_review:'需要核对适用版本',missing:'记录缺失'}[s.state]}</span><p>${esc(s.quote)}</p>${s.kind==='diet_day'&&s.facts.totals?`<p>已记录热量：${s.facts.totals.kcal==null?'未填写':esc(s.facts.totals.kcal)+' 千卡'}${s.facts.totals.kcal_missing?' · '+s.facts.totals.kcal_missing+'项热量未填写':''}</p>`:''}<div class="agent-actions">${s.state!=='missing'?`<button type="button" class="sb-btn" data-source-open="${s.kind}" data-source-id="${esc(s.id)}">打开原记录</button>`:''}<button type="button" class="sb-btn" data-unlink-kind="${s.kind}" data-unlink-id="${esc(s.id)}">移除关联</button></div></article>`).join('')||'<p>尚未关联资料；不会从相似名称自动建立关联。</p>'}</div></section>
 <details class="goal-link-picker"><summary>＋ 关联已有记录</summary><form data-link-search class="goal-link-search"><label>资料类型<select name="kind">${options(sourceKinds,'memory')}</select></label><label>关键词<input name="q" maxlength="200" placeholder="搜索名称或内容"></label><button type="submit" class="sb-btn">搜索记录</button></form><div data-link-results></div></details><p data-goal-detail-status role="status"></p><div class="agent-actions"><button type="button" class="sb-btn" data-goal-chat>在对话中继续规划</button></div>`;
}
async function saveLinks(links){const g=current.goal;const goal=Object.fromEntries(['title','description','domain','due_on','status'].map(k=>[k,g[k]]));await api('/api/goals/'+g.id,'PUT',{expected_revision:g.revision,goal:{...goal,links}});await loadGoals(true);}
async function onDetailClick(e){
 const b=e.target.closest('button');if(!b||busy||!current)return;
 if(b.hasAttribute('data-edit-goal')){startEdit(current.goal);return;}
 if(b.hasAttribute('data-goal-chat')){const input=document.getElementById('chat-input');if(input.value.trim()){toast('对话输入框还有未发送内容，请先处理','warn');return;}window.switchView?.('chat');input.value=`请先调用 read_goal，目标ID为 ${current.goal.id}，核对“${current.goal.title}”的关联资料和已有待办，再帮我规划下一步；不要把待办比例当作目标已完成。`;input.dispatchEvent(new Event('input',{bubbles:true}));input.focus();return;}
 if(b.dataset.sourceOpen){const kind=b.dataset.sourceOpen,id=b.dataset.sourceId;try{window.switchView?.({memory:'library',todo:'todos',diet_day:'diet',career:'career'}[kind],kind==='diet_day'?id:'');if(kind==='memory'){const r=await api('/api/memory/entries');const row=r.find(it=>it.id===id);if(row)window.openMemoryDrawer?.(row);else toast('来源已变化，请刷新目标','warn');}}catch(error){toast(error.message,'err');}return;}
 if(b.dataset.actionDraft){const a=current.actions.find(r=>r.id===b.dataset.actionDraft);if(!a)return;const host=detail.querySelector('[data-goal-action-host]');host.innerHTML=`<form class="goal-form goal-action-form" data-goal-action-form="${a.id}" data-revision="${current.goal.revision}"><h4>核对候选待办</h4><label>要做的事<input name="title" required maxlength="180" value="${esc(a.draft.title)}"></label><label>行动说明<textarea name="notes" rows="4" maxlength="2000">${esc(a.draft.notes)}</textarea></label><label>截止日期 / 时间（可选）<input name="due_at" placeholder="YYYY-MM-DD 或 YYYY-MM-DDTHH:MM"></label><p>确认后只创建一项待办并关联此目标；目标日期不会自动变成待办截止日期。</p><div class="agent-actions"><button type="submit" class="sb-btn primary">确认创建并关联</button><button type="button" class="sb-btn" data-action-cancel>取消并保留草稿</button></div><p data-action-status role="status"></p></form>`;const saved=actionDrafts.get(current.goal.id);if(saved){for(const name of ['title','notes','due_at'])host.querySelector(`[name=${name}]`).value=saved[name]||'';host.querySelector('[data-action-status]').textContent='已恢复本机草稿，请结合当前依据重新核对。';}host.querySelector('input').focus();return;}
 if(b.hasAttribute('data-action-cancel')){detail.querySelector('[data-goal-action-host]').replaceChildren();return;}
 const kind=b.dataset.linkKind||b.dataset.unlinkKind,id=b.dataset.linkId||b.dataset.unlinkId;if(!kind)return;
 busy=true;b.disabled=true;
 try{const links=b.dataset.linkKind?[...current.goal.links,{kind,id}]:current.goal.links.filter(r=>r.kind!==kind||r.id!==id);await saveLinks(links);toast('关联已更新，原记录保留','ok');}
 catch(error){detail.querySelector('[data-goal-detail-status]').textContent=error.message;}finally{busy=false;b.disabled=false;}
}
async function onDetailSubmit(e){
 e.preventDefault();if(busy||!current)return;const form=e.target;
 if(form.hasAttribute('data-link-search')){
  const search=new FormData(form),box=detail.querySelector('[data-link-results]'),id=current.goal.id,seq=++searchTicket;box.textContent='正在查找当前账号记录…';
  try{const data=await api('/api/goals/'+id+'/candidates?'+new URLSearchParams(search));if(seq!==searchTicket||current?.goal.id!==id||!form.isConnected)return;box.innerHTML=data.items.map(s=>`<article class="goal-candidate"><strong>${esc(s.title)}</strong><small>${s.state==='current'?'当前可核对':'需要核对适用版本'}</small><p>${esc(s.quote)}</p><button type="button" class="sb-btn" data-link-kind="${s.kind}" data-link-id="${esc(s.id)}" ${current.goal.links.some(l=>l.kind===s.kind&&l.id===s.id)?'disabled':''}>${current.goal.links.some(l=>l.kind===s.kind&&l.id===s.id)?'已关联':'关联此记录'}</button></article>`).join('')||'<p>没有匹配记录，请先在对应模块记录或更换关键词。</p>';if(data.has_more)box.insertAdjacentHTML('beforeend','<p>结果较多，请缩小关键词范围。</p>');}catch(error){if(seq===searchTicket)box.textContent=error.message;}return;
 }
 if(!form.hasAttribute('data-goal-action-form'))return;const f=new FormData(form),payload={action_id:form.dataset.goalActionForm,expected_revision:Number(form.dataset.revision),todo:{title:f.get('title'),notes:f.get('notes'),due_at:f.get('due_at')||null}};
 busy=true;form.querySelectorAll('input,textarea,button').forEach(b=>b.disabled=true);
 try{await intent.run(api,'/api/goals/'+current.goal.id+'/actions',payload);actionDrafts.remove(current.goal.id);form.remove();window.dispatchEvent(new Event('todo-changed'));await loadGoals(true);toast('待办已创建并关联','ok');}
 catch(error){form.querySelector('[data-action-status]').textContent=error.message;}finally{busy=false;form.querySelectorAll('input,textarea,button').forEach(b=>b.disabled=false);showRecovery();}
}
