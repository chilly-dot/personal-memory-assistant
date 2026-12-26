// memory-form.js：记忆录入 / 编辑弹窗。
//
// - 创建：填类别 / 标题 / 内容 / 时间 / 标签 / 附件 → POST /api/memory/entry
// - 编辑：预填已有值，附件可增删 → PUT /api/memory/entry/{id}
// - 附件立即上传（POST /api/attachments/upload），表单里持有元数据列表

import { esc, toast, fmtSize, fileIcon, categoryOptions, loadCategories, CATEGORIES } from './ui.js';
import { MAX_ATTACHED_FILES, chooseAttachmentReplacement, uploadAttachment, uploadProgressHTML } from './file-upload.js?v=pm13';
import {mountEditorDrafts} from './editor-draft-ui.js';
import {changedFields} from './editor-drafts.js';

let editingId = null;         // null = 新建
let attachments = [];         // Attachment 元数据数组（随表单提交）
let uploading = 0;
let uploadController = null;
let uploadProgress = null;
let saving=false,draftController=null,editingUpdatedAt=null,basePayload=null;
function rawFields(){return {category:document.getElementById('ef-category').value,title:document.getElementById('ef-title').value,text:document.getElementById('ef-text').value,event_time:document.getElementById('ef-event-time').value,tags:document.getElementById('ef-tags').value,attachments:[...attachments]};}
function applyFields(v){for(const key of ['category','title','text','event_time','tags'])document.getElementById('ef-'+key.replace('_','-')).value=v[key]|| (key==='category'?'other':'');attachments=[...(v.attachments||[])];renderAttachments();}
function payloadFields(){const v=rawFields();return {...v,title:v.title.trim(),text:v.text.trim(),event_time:v.event_time.trim(),tags:v.tags.split(/[,，]/).map(x=>x.trim()).filter(Boolean)};}

// 供其他组件（记忆库「＋添加记忆」/ 卡片编辑 / 详情抽屉编辑）跨模块调用
window.openEntryForm = (item = null, draft = null) => openForm(item, draft);

export function initEntryForm() {
  const wrap = document.getElementById('entry-modal');
  if (!wrap) return;
  draftController=mountEditorDrafts({kind:'memory',form:document.getElementById('entry-form'),active:()=>!wrap.hidden,busy:()=>saving||uploading>0,
    read:()=>{const fields=rawFields();return fields.title||fields.text||fields.event_time||fields.tags||fields.attachments.length?{label:fields.title||fields.text.slice(0,60)||'未命名记忆',editingId,updatedAt:editingUpdatedAt,base:basePayload,fields}:null;},
    apply:async value=>{
      editingId=value.editingId||null;editingUpdatedAt=value.updatedAt;basePayload=value.base;
      applyFields(value.fields);document.getElementById('entry-modal-title').textContent=editingId?'编辑记忆 · 已恢复草稿':'添加记忆 · 已恢复草稿';
      window.pmMarkDirty?.(document.getElementById('entry-form'));
    }});

  // 类别下拉
  const sel = document.getElementById('ef-category');
  const refreshCategories = () => { if (sel) sel.innerHTML = categoryOptions(sel.value || 'other'); };
  refreshCategories();
  window.addEventListener('memory-categories-loaded', refreshCategories);

  document.getElementById('entry-close')?.addEventListener('click', closeForm);
  document.getElementById('entry-cancel')?.addEventListener('click', closeForm);
  wrap.addEventListener('click', (e) => { if (e.target === wrap) closeForm(); });
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !wrap.hidden && !document.querySelector('dialog[open]')) closeForm();
  });

  document.getElementById('ef-file')?.addEventListener('change', async (e) => {
    const files = [...e.target.files || []];
    e.target.value = '';
    if (!files.length || uploading) return;
    uploading += 1;
    renderAttachments();
    try {
      for (const f of files) {
        if (!(await uploadOne(f))) break;
      }
    } finally {
      uploading -= 1;
      renderAttachments();
    }
  });

  document.getElementById('ef-attach-list')?.addEventListener('click', event => {
    if (event.target.closest('[data-upload-cancel]')) uploadController?.abort();
  });

  document.getElementById('entry-form')?.addEventListener('submit', submit);
}

/** 打开表单。item 为空 = 新建；传入条目 = 编辑。 */
export async function openForm(item = null, draft = null) {
  if(saving||uploading){toast('请先等待当前保存或上传完成','warn');return;}
  try { await loadCategories(); } catch (e) { toast(e.message, 'err'); return; }
  const wrap = document.getElementById('entry-modal');
  if (!wrap) return;
  draftController?.beforeChange();
  editingId = item ? item.id : null;
  editingUpdatedAt=item?.updated_at??null;
  attachments = item ? [...(item.attachments || [])] : [];

  document.getElementById('entry-modal-title').textContent = item ? '✏️ 编辑记忆' : '✍️ 添加记忆';
  document.getElementById('ef-category').value = CATEGORIES.includes(item?.category) ? item.category : 'other';
  document.getElementById('ef-title').value = item?.metadata?.title || '';
  document.getElementById('ef-text').value = item?.text || '';
  document.getElementById('ef-event-time').value = item?.event_time || '';
  document.getElementById('ef-tags').value = (item?.tags || []).join(', ');
  if (!item && draft) {
    document.getElementById('ef-title').value = draft.title || '';
    document.getElementById('ef-text').value = draft.text || '';
    document.getElementById('ef-tags').value = draft.tags.join(', ');
  }
  basePayload=item?payloadFields():null;

  renderAttachments();
  wrap.hidden = false;
  window.pmMarkClean?.(document.getElementById('entry-form'));
  setTimeout(() => document.getElementById('ef-title').focus(), 60);
}

function closeForm() {
  if(saving){toast('正在保存，请稍后关闭','warn');return;}
  if (uploading) { toast('请先完成或取消当前上传', 'warn'); return; }
  const wrap = document.getElementById('entry-modal');
  draftController?.flush();
  if (wrap) wrap.hidden = true;
  editingId = null;
  attachments = [];
}

/* ---------- 附件 ---------- */

async function uploadOne(file) {
  let replaceIndex = null;
  if (attachments.length >= MAX_ATTACHED_FILES) {
    replaceIndex = await chooseAttachmentReplacement(attachments, file.name);
    if (replaceIndex === null) return true;
  }
  uploading += 1;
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
    window.pmMarkDirty?.(document.getElementById('entry-form'));
    toast(`附件已上传：${file.name}`, 'ok');
  } catch (err) {
    if (err.name === 'AbortError') { toast('上传已取消', 'warn'); return false; }
    console.error('[attach upload]', err);
    toast('附件上传失败：' + err.message, 'err');
  } finally {
    uploading -= 1;
    uploadController = null;
    uploadProgress = null;
    renderAttachments();
  }
  return true;
}

function removeAttachment(att) {
  window.pmMarkDirty?.(document.getElementById('entry-form'));
  attachments = attachments.filter(a => a.file_id !== att.file_id);
  draftController?.touch();
  // 同一文件可能同时被待办和记忆引用，移除表单引用时保留实体文件。
  renderAttachments();
}

function renderAttachments() {
  const box = document.getElementById('ef-attach-list');
  if (!box) return;
  if (!attachments.length && !uploadProgress) {
    box.innerHTML = '<span class="ef-attach-empty">未添加附件（可选，如证书照片）</span>';
  } else {
    box.innerHTML = attachments.map(a => `
      <span class="ef-file" title="${esc(a.filename)} · ${fmtSize(a.size)}">
        ${fileIcon(a.filename, a.mime)} ${esc(a.filename)}
        <button type="button" data-fid="${esc(a.file_id)}" title="移除" ${uploading ? 'disabled' : ''}>×</button>
      </span>`).join('')
      + (uploadProgress ? uploadProgressHTML(uploadProgress.name, uploadProgress.percent, uploadProgress.loaded, uploadProgress.total) : '');
  }

  document.getElementById('ef-file').disabled = uploading > 0;

  box.querySelectorAll('button[data-fid]').forEach(btn => {
    btn.addEventListener('click', () => {
      const att = attachments.find(a => a.file_id === btn.dataset.fid);
      if (att && !uploading) removeAttachment(att);
    });
  });
}

/* ---------- 提交 ---------- */

async function submit(e) {
  e.preventDefault();
  if(saving)return;
  const text = document.getElementById('ef-text').value.trim();
  if (!text) { toast('内容不能为空', 'err'); return; }
  if (uploading > 0) { toast('附件还在上传中，稍等一下', 'warn'); return; }
  if(editingId&&(!Number.isSafeInteger(editingUpdatedAt)||editingUpdatedAt<1)){toast('草稿缺少版本信息，请重新打开最新记忆后核对再保存','err');return;}

  const payload=payloadFields();

  const btn = document.getElementById('entry-save');
  draftController?.flush();saving=true;document.getElementById('entry-form').inert=true;
  btn.disabled = true;
  btn.textContent = editingId ? '保存中…' : '存入记忆库…';
  try {
    const url = editingId ? `/api/memory/entry/${editingId}` : '/api/memory/entry';
    const r = await fetch(url, {
      method: editingId ? 'PUT' : 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(editingId?{...changedFields(basePayload,payload),expected_updated_at:editingUpdatedAt}:payload),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'HTTP ' + r.status);
    window.pmMarkClean?.(document.getElementById('entry-form'));
    draftController?.saved();saving=false;
    toast(editingId ? '记忆已更新' : '已存入记忆库 ✅', 'ok');
    closeForm();
    window.refreshLibrary?.();
  } catch (err) {
    console.error('[entry save]', err);
    toast('保存失败：' + err.message, 'err');
  } finally {
    saving=false;document.getElementById('entry-form').inert=false;
    btn.disabled = false;
    btn.textContent = editingId ? '保存到记忆库' : '保存到记忆库';
  }
}
