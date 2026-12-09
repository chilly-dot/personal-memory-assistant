// 独立待办页：本地清单、编辑、完成历史和重复任务。
import { esc, toast, fileIcon, fmtSize } from './ui.js';
import { MAX_ATTACHED_FILES, chooseAttachmentReplacement, uploadAttachment, uploadProgressHTML } from './file-upload.js?v=pm13';
import {parseTimePoints} from './todo-alarms.js';
import {filterTodoItems,todoEmptyState} from './todo-view-model.js';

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
    throw new Error(typeof detail === 'string' ? detail : Array.isArray(detail)?detail.slice(0,3).map(v=>v.msg).join('；'):'请求失败（HTTP ' + response.status + '）');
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
  renderAttachments();
  window.pmMarkClean?.($('todo-form'));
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
        ${item.priority_reason?`<small class="todo-priority-reason">${esc(item.priority_reason)}</small>`:''}
        ${item.time_warnings?.length?`<ul class="todo-time-warnings">${item.time_warnings.map(w=>`<li>${esc(w)}</li>`).join('')}</ul>`:''}
        ${(item.time_points||[]).length?`<ul class="todo-key-times">${item.time_points.map(p=>`<li><b>${esc(p.label)}</b> · ${esc(p.at.replace('T',' '))}</li>`).join('')}</ul>`:''}
        <small class="todo-alarm-note">${item.alarm_enabled===false?'闹钟已关闭':!item.due_at&&!item.time_points?.length?'尚无明确时间，请补充后才会触发闹钟':item.priority==='critical'?'闹钟：提前7/3/1天、当天及到点；未确认每5分钟重复':'闹钟：按重要程度分阶段提醒'}</small>
        ${files.length ? `<div class="todo-files">${files.map(fileLinks).join('')}</div>` : ''}
      </div><div class="todo-actions"><button type="button" data-action="edit" title="编辑">编辑</button><button type="button" data-action="delete" title="删除">删除</button></div>
    </article>`;
  }).join('');
}

export async function refreshTodos() {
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
  } catch (error) {
    if(request!==requestId)return;
    $('todo-list').innerHTML = `<div class="todo-empty"><b>加载待办失败</b><small>${esc(error.message)}</small></div>`;
  } finally { if(request===requestId)$('todo-list').removeAttribute('aria-busy'); }
}

export function initTodos() {
  const form = $('todo-form');
  if (!form) return;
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
  $('todo-search').addEventListener('input', refreshTodos);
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
    window.pmMarkDirty?.(form);
    renderAttachments();
  });
  $('todo-cancel').addEventListener('click', () => {
    if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
    resetForm();
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
    const id = $('todo-edit-id').value;
    const payload = {
      title: $('todo-title').value.trim(), notes: $('todo-notes').value.trim(),
      due_at: $('todo-due').value || null, priority: $('todo-priority').value==='auto'?'normal':$('todo-priority').value,
      priority_mode:$('todo-priority').value==='auto'?'auto':'manual',alarm_enabled:$('todo-alarm-enabled').checked,
      repeat: $('todo-repeat').value, attachments: [...attachments],
    };
    const originalDue = $('todo-due').dataset.originalRaw;
    try{payload.time_points=parseTimePoints($('todo-time-points').value,originalPoints);}catch(error){toast(error.message,'warn');return;}
    if (originalDue?.length === 10 && payload.due_at === originalDue + 'T23:59') payload.due_at = originalDue;
    if (payload.repeat !== 'none' && !payload.due_at) {
      toast('重复待办需要设置截止时间', 'warn'); return;
    }
    saving = true;
    $('todo-save').disabled = true;
    renderAttachments();
    try {
      await api(id ? '/api/todos/' + encodeURIComponent(id) : '/api/todos', {
        method: id ? 'PATCH' : 'POST',
        headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
      });
      toast(id ? '待办已更新' : '待办已添加', 'ok');
      resetForm();
      await refreshTodos();
      window.dispatchEvent(new Event('todo-changed'));
    } catch (error) { toast(error.message, 'err'); }
    finally { saving = false; $('todo-save').disabled = false; renderAttachments(); }
  });
  $('todo-list').addEventListener('click', async event => {
    const emptyAction=event.target.closest('[data-todo-empty]')?.dataset.todoEmpty;
    if(emptyAction==='add')$('todo-title').focus();
    if(emptyAction==='chat'){window.switchView?.('chat');$('chat-input')?.focus();}
    if(emptyAction==='all'){setStatus('all');refreshTodos();}
    if(emptyAction==='clear'){$('todo-search').value='';clearRefinements();refreshTodos();}
    const button = event.target.closest('[data-action]');
    const card = button?.closest('[data-id]');
    if (!button || !card) return;
    const item = items.find(row => row.id === card.dataset.id);
    if (!item) return;
    if (button.dataset.action === 'edit') {
      if (uploading || saving) { toast('请等当前操作完成', 'warn'); return; }
      $('todo-edit-id').value = item.id;
      $('todo-title').value = item.title;
      $('todo-notes').value = item.notes;
      $('todo-due').value = item.due_at?.length > 10 ? item.due_at : (item.due_at ? item.due_at + 'T23:59' : '');
      $('todo-due').dataset.originalRaw = item.due_at || '';
      $('todo-priority').value = item.priority_mode==='manual'?item.priority:'auto';
      originalPoints=[...(item.time_points||[])];
      $('todo-time-points').value=originalPoints.map(p=>`${p.label} | ${p.at}`).join('\n');
      $('todo-alarm-enabled').checked=item.alarm_enabled!==false;
      $('todo-repeat').value = item.repeat;
      attachments = [...(item.attachments || [])];
      renderAttachments();
      $('todo-form-title').textContent = '编辑待办';
      setSaveLabel('保存修改');
      $('todo-cancel').hidden = false;
      $('todo-title').focus();
      window.pmMarkClean?.(form);
      return;
    }
    if (button.dataset.action === 'delete' && !window.confirm(`确定删除「${item.title}」吗？关联的记忆块，以及没有被其他条目引用的附件文件，也会一并删除。`)) return;
    button.disabled = true;
    try {
      if (button.dataset.action === 'complete') {
        const result = await api('/api/todos/' + encodeURIComponent(item.id) + '/complete', { method: 'POST' });
        toast(result.next ? '已完成，下一次待办已生成' : '已标记完成', 'ok');
      } else {
        await api('/api/todos/' + encodeURIComponent(item.id), { method: 'DELETE' });
        toast('待办已删除', 'ok');
        if ($('todo-edit-id').value === item.id) resetForm();
      }
      await refreshTodos();
      window.dispatchEvent(new Event('todo-changed'));
    } catch (error) { button.disabled = false; toast(error.message, 'err'); }
  });
  renderAttachments();
  refreshTodos();
  window.addEventListener('todo-changed',()=>{if(document.body.dataset.view==='todos')void refreshTodos();});
}
