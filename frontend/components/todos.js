// 独立待办页：本地清单、编辑、完成历史和重复任务。
import { esc, toast, fileIcon, fmtSize } from './ui.js';
import { MAX_ATTACHED_FILES, chooseAttachmentReplacement, uploadAttachment, uploadProgressHTML } from './file-upload.js?v=pm13';
import {parseTimePoints} from './todo-alarms.js';
import {filterTodoItems,todoEmptyState} from './todo-view-model.js';
import {createTodoIntent} from './todo-create-intent.js';
import {changedFields} from './editor-drafts.js';
import {mountEditorDrafts} from './editor-draft-ui.js';
import {showReferences} from './memory-todos.js';
import {undoDelete} from './recycle-bin.js';

const $ = (id) => document.getElementById(id);
const labels = { low: '低重要级', normal: '普通', high: '高重要级',critical:'最高重要级' };
const repeats = { none: '', daily: '每天重复', weekly: '每周重复', monthly: '每月重复' };
let status = 'pending';
let items = [];
let attachments = [];
let uploading = false;
let saving = false;
let uploadController = null;
let uploadProgress = null;
let originalPoints=[];
let requestId=0;
let completedCount=0;
let createIntent=null;
let searchTimer=null;
let editingRevision=null,editBase=null,conflictCurrent=null,draftController=null,conflictBox=null;
const todoIcon=name=>`<svg class="todo-icon" aria-hidden="true"><use href="/static/assets/todo-icons.svg#${name}"></use></svg>`;
const setSaveLabel=text=>{ $('todo-save').innerHTML=todoIcon('save')+`<span>${esc(text)}</span>`; };
function setStatus(value) {
  status=value;
  $('todo-filters').querySelectorAll('[data-status]').forEach(button=>{
    button.classList.toggle('active',button.dataset.status===status);
    button.setAttribute('aria-pressed',String(button.dataset.status===status));
  });
}
function syncRefinements() {
  const count=Number($('todo-filter-priority').value!=='all')+Number($('todo-filter-overdue').checked);
  $('todo-refine-count').hidden=!count; $('todo-refine-count').textContent=String(count);
}
function clearRefinements() {
  $('todo-filter-priority').value='all'; $('todo-filter-overdue').checked=false;
  syncRefinements(); render();
}

function fileLinks(attachment) {
  const url = '/api/attachments/' + encodeURIComponent(attachment.file_id);
  const mime = attachment.mime || '';
  const previewable = mime === 'application/pdf' || mime === 'text/plain' || (mime.startsWith('image/') && mime !== 'image/svg+xml');
  const name = esc(attachment.filename);
  const label = `${fileIcon(attachment.filename, mime)} ${name}`;
  if (!previewable) return `<a href="${url}" target="_blank" rel="noopener" title="下载 ${name}">${label} ↓</a>`;
  return `<a href="${url}?inline=true" target="_blank" rel="noopener" title="查看 ${name}">${label}</a>`
    + `<a class="todo-download" href="${url}" title="下载 ${name}" aria-label="下载 ${name}">↓</a>`;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const error=new Error(typeof detail === 'string' ? detail : detail?.message || (Array.isArray(detail)?detail.slice(0,3).map(v=>v.msg).join('；'):'请求失败（HTTP ' + response.status + '）'));
    error.current=detail?.current;
    error.status=response.status;throw error;
  }
  return data;
}

function resetForm() {
  $('todo-form').reset();
  $('todo-due').dataset.originalRaw = '';
  $('todo-edit-id').value = '';
  $('todo-form-title').textContent = '添加待办';
  setSaveLabel('保存待办');
  $('todo-cancel').hidden = true;
  attachments = [];
  originalPoints=[];
  editingRevision=null;editBase=null;conflictCurrent=null;if(conflictBox)conflictBox.hidden=true;
  renderAttachments();
  window.pmMarkClean?.($('todo-form'));
}

function readPayload(){
  const p={title:$('todo-title').value.trim(),notes:$('todo-notes').value.trim(),due_at:$('todo-due').value||null,
    priority:$('todo-priority').value==='auto'?'normal':$('todo-priority').value,priority_mode:$('todo-priority').value==='auto'?'auto':'manual',
    alarm_enabled:$('todo-alarm-enabled').checked,repeat:$('todo-repeat').value,attachments:[...attachments],
    time_points:parseTimePoints($('todo-time-points').value,originalPoints)};
  const raw=$('todo-due').dataset.originalRaw;if(raw?.length===10&&p.due_at===raw+'T23:59')p.due_at=raw;return p;
}
function rawFields(){return {title:$('todo-title').value,notes:$('todo-notes').value,due:$('todo-due').value,priority:$('todo-priority').value,repeat:$('todo-repeat').value,points:$('todo-time-points').value,alarm:$('todo-alarm-enabled').checked,attachments:[...attachments]};}
function applyFields(v){$('todo-title').value=v.title||'';$('todo-notes').value=v.notes||'';$('todo-due').value=v.due||'';$('todo-priority').value=v.priority||'auto';$('todo-repeat').value=v.repeat||'none';$('todo-time-points').value=v.points||'';$('todo-alarm-enabled').checked=v.alarm!==false;attachments=[...(v.attachments||[])];renderAttachments();}
function loadEditor(item){
  $('todo-edit-id').value=item.id;editingRevision=item.revision;
  originalPoints=[...(item.time_points||[])];$('todo-due').dataset.originalRaw=item.due_at||'';
  applyFields({title:item.title,notes:item.notes,due:item.due_at?.length>10?item.due_at:(item.due_at?item.due_at+'T23:59':''),
    priority:item.priority_mode==='manual'?item.priority:'auto',repeat:item.repeat,points:originalPoints.map(p=>`${p.label} | ${p.at}`).join('\n'),alarm:item.alarm_enabled,attachments:item.attachments});
  editBase=readPayload();conflictCurrent=null;if(conflictBox)conflictBox.hidden=true;
  $('todo-form-title').textContent='编辑待办';setSaveLabel('保存修改');$('todo-cancel').hidden=false;
}
function showConflict(current){
  conflictCurrent=current;
  const delta=changedFields(editBase,readPayload());
  const names={title:'标题',notes:'说明',due_at:'截止时间',priority:'重要程度',priority_mode:'重要程度模式',alarm_enabled:'闹钟',repeat:'重复',attachments:'附件',time_points:'关键时间点'};
  const describe=v=>Array.isArray(v)?v.map(x=>x.filename||`${x.label||''} ${x.at||''}`).join('；'):v==null?'未设置':String(v);
  conflictBox.hidden=false;
  conflictBox.innerHTML=`<b>其它窗口已修改这条待办，你的输入已保留</b><p>请核对冲突。只提交你修改过的字段；没有改动的字段保留服务器最新值。</p><div class="editor-conflict-values">${Object.keys(delta).map(k=>`<p><strong>${esc(names[k]||k)}</strong><br>我的修改：${esc(describe(delta[k]))}<br>当前记录：${esc(describe(current[k]))}</p>`).join('')}</div><button type="button" class="sb-btn primary" data-conflict-rebase>已核对，保留我的字段改动</button><button type="button" class="sb-btn" data-conflict-latest>保留草稿，载入最新记录</button>`;
}

function renderAttachments() {
  const box = $('todo-attachment-list');
  if (!box) return;
  box.innerHTML = attachments.map(a => `<span class="todo-attachment-chip">
    <a href="/api/attachments/${encodeURIComponent(a.file_id)}" target="_blank" rel="noopener" title="${esc(a.filename)} · ${fmtSize(a.size)}">${fileIcon(a.filename, a.mime)} ${esc(a.filename)}</a>
    <button type="button" data-file-id="${esc(a.file_id)}" aria-label="移除 ${esc(a.filename)}" ${uploading || saving ? 'disabled' : ''}>×</button>
  </span>`).join('') || (uploading ? '' : '<span class="todo-attachment-empty">未添加附件</span>');
  if (uploadProgress) box.insertAdjacentHTML('beforeend', uploadProgressHTML(uploadProgress.name, uploadProgress.percent, uploadProgress.loaded, uploadProgress.total));
  const fileInput = $('todo-file');
  const disabled = uploading || saving;
  fileInput.disabled = disabled;
  fileInput.closest('label')?.classList.toggle('disabled', disabled);
}

async function addAttachments(files) {
  if (!files.length) return;
  if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
  uploading = true;
  renderAttachments();
  try {
    for (const file of files) {
      let replaceIndex = null;
      if (attachments.length >= MAX_ATTACHED_FILES) {
        replaceIndex = await chooseAttachmentReplacement(attachments, file.name);
        if (replaceIndex === null) continue;
      }
      uploadController = new AbortController();
      uploadProgress = { name: file.name, percent: 0, loaded: 0, total: file.size };
      renderAttachments();
      try {
        const saved = await uploadAttachment(file, {
          signal: uploadController.signal,
          onProgress: (percent, loaded, total) => {
            uploadProgress = { name: file.name, percent, loaded, total: total || file.size };
            renderAttachments();
          },
        });
        if (replaceIndex === null) attachments.push(saved);
        else attachments.splice(replaceIndex, 1, saved);
        draftController?.touch();
        window.pmMarkDirty?.($('todo-form'));
      } catch (error) {
        if (error.name === 'AbortError') { toast('上传已取消', 'warn'); break; }
        toast(`附件上传失败：${error.message}`, 'err');
      } finally {
        uploadController = null;
        uploadProgress = null;
      }
      renderAttachments();
    }
  } finally {
    uploading = false;
    renderAttachments();
  }
}

function render() {
  const list = $('todo-list');
  const priority=$('todo-filter-priority').value,overdue=$('todo-filter-overdue').checked;
  const visible=filterTodoItems(items,{priority,overdue});
  if (!visible.length) {
    const empty=todoEmptyState({status,query:$('todo-search').value,priority,overdue,completed:completedCount});
    const primary=empty.kind==='filtered'?'<button type="button" class="sb-btn primary" data-todo-empty="clear">清除筛选</button>':`<button type="button" class="sb-btn primary" data-todo-empty="add">${todoIcon('plus')}添加待办</button>`;
    const secondary=['completed','clear'].includes(empty.kind)?'<button type="button" class="sb-btn" data-todo-empty="all">查看全部</button>':`<button type="button" class="sb-btn" data-todo-empty="chat">${todoIcon('sparkles')}从对话生成</button>`;
    list.innerHTML = `<div class="todo-empty"><img class="todo-empty-art" src="/static/assets/todo-reference/${empty.art}" alt="" aria-hidden="true"><b>${empty.title}</b><small>${empty.message}</small><div class="todo-empty-actions">${primary}${secondary}</div></div>`;
    return;
  }
  list.innerHTML = visible.map(item => {
    const due = item.due_at ? item.due_at.replace('T', ' ') : '未设截止时间';
    const files = item.attachments || [];
    return `<article class="todo-card${item.status === 'completed' ? ' completed' : ''}${item.overdue ? ' overdue' : ''}" data-id="${esc(item.id)}">
      <div class="todo-check">${item.status === 'pending' ? `<button type="button" data-action="complete" aria-label="完成 ${esc(item.title)}" title="标记完成">○</button>` : '<span title="已完成">✓</span>'}</div>
      <div class="todo-main"><h3>${esc(item.title)}</h3>${item.notes ? `<p>${esc(item.notes)}</p>` : ''}
        <div class="todo-meta"><span class="due${item.overdue ? ' late' : ''}">${item.overdue ? '逾期 · ' : ''}${esc(due)}</span><span class="priority ${esc(item.priority)}">${esc(labels[item.priority] || '普通')}</span><span>${item.priority_mode==='manual'?'手动锁定':item.priority_origin==='ai'?'AI判断':'本地自动判断'}</span>${item.urgency?`<span>${esc(item.urgency.label)}</span>`:''}${item.repeat !== 'none' ? `<span class="repeat">↻ ${esc(repeats[item.repeat])}</span>` : ''}${item.status === 'completed' ? '<span>已完成</span>' : ''}</div>
        <button type="button" data-action="references">↗ ${item.memory_id||item.reference_memory_ids?.length?'查看记忆 · '+((item.reference_memory_ids?.length||0)+Number(!!item.memory_id)):'关联记忆'}</button>
        ${item.priority_reason?`<small class="todo-priority-reason">${esc(item.priority_reason)}</small>`:''}
        ${item.time_warnings?.length?`<ul class="todo-time-warnings">${item.time_warnings.map(w=>`<li>${esc(w)}</li>`).join('')}</ul>`:''}
        ${(item.time_points||[]).length?`<ul class="todo-key-times">${item.time_points.map(p=>`<li><b>${esc(p.label)}</b> · ${esc(p.at.replace('T',' '))}</li>`).join('')}</ul>`:''}
        <small class="todo-alarm-note">${item.alarm_enabled===false?'闹钟已关闭':!item.due_at&&!item.time_points?.length?'尚无明确时间，请补充后才会触发闹钟':item.priority==='critical'?'闹钟：提前7/3/1天、当天及到点；未确认每5分钟重复':'闹钟：按重要程度分阶段提醒'}</small>
        ${files.length ? `<div class="todo-files">${files.map(fileLinks).join('')}</div>` : ''}
      </div><div class="todo-actions">${item.status==='pending'?'<button type="button" data-action="focus" title="为这项待办开始专注">专注</button>':''}<button type="button" data-action="edit" title="编辑">编辑</button><button type="button" data-action="delete" title="删除">删除</button></div>
    </article>`;
  }).join('');
}

export async function refreshTodos(focusId='') {
  if(typeof focusId!=='string')focusId='';
  if(focusId){
    clearTimeout(searchTimer);
    $('todo-search').value='';
    setStatus('all');
    clearRefinements();
  }
  if (!$('todo-list')) return;
  const request=++requestId;
  $('todo-list').setAttribute('aria-busy','true');
  try {
    const q = $('todo-search').value.trim();
    const [list, stats] = await Promise.all([
      api('/api/todos?status=' + encodeURIComponent(status) + '&q=' + encodeURIComponent(q)),
      api('/api/todos/stats'),
    ]);
    if(request!==requestId)return;
    items = list; completedCount=stats.completed;
    $('todo-stat-pending').textContent = stats.pending;
    $('todo-stat-overdue').textContent = stats.overdue;
    $('todo-stat-completed').textContent = stats.completed;
    $('todo-pending-count').textContent = stats.pending;
    render();
    if(focusId){
      const card=Array.from($('todo-list').querySelectorAll('.todo-card')).find(c=>c.dataset.id===focusId);
      if(!card)return toast('待办已变更，请刷新核对','warn');
      card.tabIndex=-1;
      card.focus({preventScroll:true});
      card.scrollIntoView({block:'center',behavior:'instant'});
    }
  } catch (error) {
    if(request!==requestId)return;
    $('todo-list').innerHTML = `<div class="todo-empty"><b>加载待办失败</b><small>${esc(error.message)}</small><button type="button" class="sb-btn primary" data-todo-empty="retry">重新加载</button></div>`;
  } finally { if(request===requestId)$('todo-list').removeAttribute('aria-busy'); }
}

export function initTodos() {
  const form = $('todo-form');
  if (!form) return;
  draftController=mountEditorDrafts({kind:'todo',form,busy:()=>saving||uploading,
    read:()=>{const fields=rawFields();return fields.title||fields.notes||fields.due||fields.points||fields.attachments.length?{label:fields.title||'未命名待办',itemId:$('todo-edit-id').value,revision:editingRevision,base:editBase,fields,originalDue:$('todo-due').dataset.originalRaw,originalPoints}:null;},
    apply:async value=>{
      if(value.itemId)await api('/api/todos/item/'+encodeURIComponent(value.itemId));
      resetForm();applyFields(value.fields);originalPoints=value.originalPoints||[];$('todo-due').dataset.originalRaw=value.originalDue||'';
      if(value.itemId){$('todo-edit-id').value=value.itemId;editingRevision=value.revision;editBase=value.base;$('todo-form-title').textContent='编辑待办 · 已恢复草稿';setSaveLabel('保存修改');$('todo-cancel').hidden=false;}
      window.pmMarkDirty?.(form);
    }});
  conflictBox=document.createElement('aside');conflictBox.className='editor-conflict';conflictBox.hidden=true;conflictBox.setAttribute('role','alert');form.prepend(conflictBox);
  conflictBox.addEventListener('click',async event=>{
    if(saving||uploading||!conflictCurrent)return;
    if(event.target.closest('[data-conflict-rebase]')){
      const delta=changedFields(editBase,readPayload()),current=conflictCurrent;
      loadEditor(current);const latestBase=editBase;loadEditor({...current,...delta});editBase=latestBase;
      draftController.touch();toast('已合并未改动的最新字段，请再次点击保存提交','warn');
    }
    if(event.target.closest('[data-conflict-latest]')){try{draftController.beforeChange();const latest=await api('/api/todos/item/'+encodeURIComponent($('todo-edit-id').value));loadEditor(latest);window.pmMarkClean?.(form);}catch(error){toast(error.message,'err');}}
  });
  createIntent=createTodoIntent(async(path,options)=>{
    // Static files may update before a source-mode server has restarted.
    let capability;
    try{capability=await api('/api/todos/save-capabilities');}
    catch(error){if([404,405].includes(error.status))throw Object.assign(Error('待办保存机制已更新，请先重启软件后再保存'),{status:422});throw error;}
    if(capability.manual_create_receipts!==1)throw Object.assign(Error('后端尚不支持安全重试，请先重启新版软件'),{status:422});
    return api(path,options);
  },window.pmStorage);
  const recovery=document.createElement('div');recovery.className='todo-save-recovery';recovery.hidden=true;
  recovery.setAttribute('role','status');form.prepend(recovery);
  function showRecovery(){
    try {
      const row=createIntent.pending();recovery.hidden=!row;
      recovery.innerHTML=row?`<b>上一笔待办保存结果待核对</b><p>${esc(row.payload.title)}</p><p>重新打开页面不会自动提交。核对时只重试原请求，不使用当前表单内容。</p><button type="button" class="sb-btn primary" data-todo-recover>核对原保存</button><button type="button" class="sb-btn" data-todo-reviewed>已检查列表，移除提示</button>`:'';
    }catch(error){recovery.hidden=false;recovery.textContent=error.message;}
  }
  recovery.addEventListener('click',async event=>{
    if(uploading||saving)return;
    if(event.target.closest('[data-todo-reviewed]')){
      if(!window.confirm('请先检查列表确认原待办是否已保存。移除提示不会删除任何待办，也不会重新提交。'))return;
      try{createIntent.acknowledge();showRecovery();}catch(error){toast(error.message,'err');}return;
    }
    if(!event.target.closest('[data-todo-recover]'))return;
    saving=true;form.inert=true;form.setAttribute('aria-busy','true');
    try{await createIntent.resume();toast('原保存已核对，请以当前列表为准','ok');await refreshTodos();window.dispatchEvent(new CustomEvent('todo-changed',{detail:{listUpdated:true}}));}
    catch(error){toast(error.message,'err');}
    finally{saving=false;form.inert=false;form.removeAttribute('aria-busy');showRecovery();}
  });
  showRecovery();
  $('todo-filters').addEventListener('click', event => {
    const button = event.target.closest('[data-status]');
    if (!button) return;
    setStatus(button.dataset.status);
    refreshTodos();
  });
  setStatus(status);
  for(const id of ['todo-filter-priority','todo-filter-overdue'])$(id).addEventListener('change',()=>{syncRefinements();render();});
  $('todo-filter-reset').addEventListener('click',clearRefinements);
  for(const id of ['todo-refine','todo-more'])$(id).addEventListener('toggle',()=>{if($(id).open)$(id==='todo-refine'?'todo-more':'todo-refine').open=false;});
  $('todo-search').addEventListener('input',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(refreshTodos,250);});
  $('todo-file').addEventListener('change', event => {
    const files = [...event.target.files || []];
    event.target.value = '';
    addAttachments(files);
  });
  $('todo-attachment-list').addEventListener('click', event => {
    if (event.target.closest('[data-upload-cancel]')) { uploadController?.abort(); return; }
    const button = event.target.closest('button[data-file-id]');
    if (!button || uploading || saving) return;
    attachments = attachments.filter(a => a.file_id !== button.dataset.fileId);
    draftController.touch();
    window.pmMarkDirty?.(form);
    renderAttachments();
  });
  $('todo-cancel').addEventListener('click', () => {
    if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
    draftController.beforeChange();resetForm();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
    const id = $('todo-edit-id').value;
    let payload;try{payload=readPayload();}catch(error){toast(error.message,'warn');return;}
    if (payload.repeat !== 'none' && !payload.due_at) {
      toast('重复待办需要设置截止时间', 'warn'); return;
    }
    if(id&&!Object.keys(changedFields(editBase,payload)).length){draftController.saved();resetForm();toast('没有需要提交的修改','ok');return;}
    draftController.flush();saving = true;
    form.inert=true;
    form.setAttribute('aria-busy','true');
    $('todo-save').disabled = true;
    renderAttachments();
    try {
      if(!id)await createIntent.run(payload);
      else {
        const capability=await api('/api/todos/save-capabilities');
        if(capability.todo_edit_revision!==1||!editingRevision)throw Error('请重启新版软件并重新打开待办，再核对修改后保存');
        await api('/api/todos/' + encodeURIComponent(id), {
        method: id ? 'PATCH' : 'POST',
        headers: { 'content-type': 'application/json' }, body: JSON.stringify({...changedFields(editBase,payload),expected_revision:editingRevision}),
      });
      }
      toast(id ? '待办已更新' : '待办已添加', 'ok');
      draftController.saved();
      resetForm();
      await refreshTodos();
      window.dispatchEvent(new CustomEvent('todo-changed',{detail:{listUpdated:true}}));
    } catch (error) { if(id&&error.status===409&&error.current)showConflict(error.current);toast(error.message,'err'); }
    finally { saving = false; form.inert=false; form.removeAttribute('aria-busy'); $('todo-save').disabled = false; renderAttachments(); showRecovery(); }
  });
  $('todo-list').addEventListener('click', async event => {
    const emptyAction=event.target.closest('[data-todo-empty]')?.dataset.todoEmpty;
    if(emptyAction==='retry')refreshTodos();
    if(emptyAction==='add')$('todo-title').focus();
    if(emptyAction==='chat'){window.switchView?.('chat');$('chat-input')?.focus();}
    if(emptyAction==='all'){setStatus('all');refreshTodos();}
    if(emptyAction==='clear'){$('todo-search').value='';clearRefinements();refreshTodos();}
    const button = event.target.closest('[data-action]');
    const card = button?.closest('[data-id]');
    if (!button || !card) return;
    const item = items.find(row => row.id === card.dataset.id);
    if (!item) return;
    if (button.dataset.action === 'references') return showReferences(item);
    if (button.dataset.action === 'focus') return window.switchView('focus',item.id);
    if (button.dataset.action === 'edit') {
      if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
      draftController.beforeChange();loadEditor(item);
      $('todo-title').focus();
      window.pmMarkClean?.(form);
      return;
    }
    if (button.dataset.action === 'delete' && !window.confirm(`将「${item.title}」${item.memory_id?'及其同步副本':''}移入回收站？引用的原记忆会保留。`)) return;
    button.disabled = true;
    try {
      if (button.dataset.action === 'complete') {
        const result = await api('/api/todos/' + encodeURIComponent(item.id) + '/complete', { method: 'POST' });
        toast(result.next ? '已完成，下一次待办已生成' : '已标记完成', 'ok');
      } else {
        await (await import('./recycle-bin.js')).requireRecycleBin();
        draftController.flush();
        const removed=await api('/api/todos/' + encodeURIComponent(item.id), { method: 'DELETE' });
        toast('待办已移入回收站','ok',{duration:10000,label:'恢复',action:()=>undoDelete(removed.recycle_id)});
        if ($('todo-edit-id').value === item.id){draftController.beforeChange();resetForm();}
      }
      await refreshTodos();
      window.dispatchEvent(new CustomEvent('todo-changed',{detail:{listUpdated:true}}));
    } catch (error) { button.disabled = false; toast(error.message, 'err'); }
  });
  renderAttachments();
  window.addEventListener('todo-changed',e=>{
    if(!e.detail?.listUpdated&&document.body.dataset.view==='todos')void refreshTodos();
  });
}
