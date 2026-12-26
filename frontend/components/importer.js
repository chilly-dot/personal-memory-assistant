// importer.js：批量导入视图（双模式）。
//
// 模式一 · 文档拆条：上传文档 → POST /api/import/parse（AI 拆条，进度走 SSE）
// 模式二 · 文件存档：上传证书/成绩单等原文件（可多选）→ POST /api/import/files
//          每个文件生成一条带附件的草稿
// 两种草稿都进同一个预览列表，可编辑 → 勾选 → POST /api/import/commit 确认入库。

import { esc, toast, CATEGORY_META, CATEGORIES, fileIcon, fmtSize } from './ui.js';
import { uploadFormData, uploadProgressHTML } from './file-upload.js?v=pm13';
import {reviewFileName} from './file-naming.js';

let drafts = [];        // {category, title, text, event_time, tags, _selected, _attachments?}
let parsing = false;
let importController = null;

export function initImporter() {
  const progress = document.createElement('div');
  progress.id = 'import-upload-progress';
  progress.hidden = true;
  document.getElementById('import-status')?.before(progress);
  progress.addEventListener('click', event => {
    if (event.target.closest('[data-upload-cancel]')) importController?.abort();
  });
  // ---- 模式切换 ----
  const modeDocs = document.getElementById('import-mode-docs');
  const modeFiles = document.getElementById('import-mode-files');
  modeDocs?.addEventListener('click', () => setMode('docs'));
  modeFiles?.addEventListener('click', () => setMode('files'));

  // ---- 模式一：文档拆条 dropzone ----
  bindDropzone({
    zone: document.getElementById('dropzone'),
    input: document.getElementById('import-file'),
    multiple: false,
    onFiles: (files) => { if (files[0]) parseDoc(files[0]); },
  });

  // ---- 模式二：文件存档 dropzone ----
  bindDropzone({
    zone: document.getElementById('dropzone-files'),
    input: document.getElementById('import-files-input'),
    multiple: true,
    onFiles: (files) => { if (files.length) parseFileArchive([...files]); },
  });

  document.getElementById('draft-select-all')?.addEventListener('click', () => {
    const allOn = drafts.every(d => d._selected);
    drafts.forEach(d => { d._selected = !allOn; });
    renderDrafts();
  });

  document.getElementById('draft-commit')?.addEventListener('click', commit);
}

function showUploadProgress(name, percent, loaded, total) {
  const box = document.getElementById('import-upload-progress');
  if (!box) return;
  box.hidden = false;
  box.innerHTML = uploadProgressHTML(name, percent, loaded, total);
}

function clearUploadProgress() {
  const box = document.getElementById('import-upload-progress');
  if (box) { box.hidden = true; box.innerHTML = ''; }
  importController = null;
}

function setMode(mode) {
  const docs = mode === 'docs';
  document.getElementById('import-mode-docs')?.classList.toggle('active', docs);
  document.getElementById('import-mode-files')?.classList.toggle('active', !docs);
  document.getElementById('doc-mode-block').hidden = !docs;
  document.getElementById('file-mode-block').hidden = docs;
  const badge = document.getElementById('import-mode-badge');
  if (badge) badge.textContent = docs ? 'AI 拆条' : '文件存档';
}

function bindDropzone({ zone, input, multiple, onFiles }) {
  if (!zone || !input) return;
  zone.addEventListener('click', () => { if (!parsing) input.click(); });
  zone.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && !parsing) { e.preventDefault(); input.click(); }
  });
  input.addEventListener('change', () => {
    const files = [...input.files || []];
    input.value = '';
    onFiles(files);
  });
  ['dragenter', 'dragover'].forEach(ev => zone.addEventListener(ev, (e) => {
    e.preventDefault();
    zone.classList.add('drag');
  }));
  ['dragleave', 'drop'].forEach(ev => zone.addEventListener(ev, (e) => {
    e.preventDefault();
    zone.classList.remove('drag');
  }));
  zone.addEventListener('drop', (e) => {
    const files = [...e.dataTransfer?.files || []];
    if (files.length && !parsing) onFiles(multiple ? files : [files[0]]);
  });
}

/* ---------- 模式一：文档拆条 ---------- */

async function parseDoc(file) {
  if (parsing) return;
  if (file.size > 30 * 1024 * 1024) {
    toast('文档拆条仍限 30 MB；如需保留大文件，请使用「文件存档」', 'warn');
    return;
  }
  parsing = true;
  const dz = document.getElementById('dropzone');
  const status = document.getElementById('import-status');
  dz?.classList.add('busy');
  showStatus(`<span class="spin"></span> 正在上传并解析 <b>${esc(file.name)}</b>…`);

  try {
    const fd = new FormData();
    fd.append('file', file);
    importController = new AbortController();
    showUploadProgress(file.name, 0, 0, file.size);
    const j = await uploadFormData('/api/import/parse', fd, {
      signal: importController.signal,
      onProgress: (percent, loaded, total) => showUploadProgress(file.name, percent, loaded, total || file.size),
    });
    clearUploadProgress();

    const fresh = (j.drafts || []).map(d => ({ ...d, _selected: true }));
    drafts.push(...fresh);
    const warnings = Array.isArray(j.warnings) ? j.warnings : [];
    showStatus(`${warnings.length ? '⚠️ 部分处理完成' : '✅ 拆条完成'}：${esc(file.name)} · ${j.chunks ?? 1} 块 → <b>${fresh.length}</b> 条草稿${warnings.length ? `<p>${warnings.map(w => esc(String(w))).join('<br>')}</p>` : ''}`);
    renderDrafts();
    if (!fresh.length) toast('没有拆出可保存的条目，试试内容更具体的文档', 'warn');
  } catch (err) {
    if (err.name === 'AbortError') { showStatus('上传已取消'); return; }
    console.error('[import]', err);
    showStatus(`❌ 解析失败：${esc(err.message)}`);
    toast('解析失败：' + err.message, 'err');
  } finally {
    clearUploadProgress();
    parsing = false;
    dz?.classList.remove('busy');
  }
}

/* ---------- 模式二：文件存档 ---------- */

async function parseFileArchive(files) {
  if (parsing) return;
  parsing = true;
  const dz = document.getElementById('dropzone-files');
  const status = document.getElementById('import-status');
  dz?.classList.add('busy');
  showStatus(`<span class="spin"></span> 正在上传并识别 <b>${files.length}</b> 个文件…`);

  try {
    let added = 0;
    const warnings = [];
    for (const [index, file] of files.entries()) {
      const fd = new FormData();
      fd.append('files', file);
      importController = new AbortController();
      const name = `${file.name}（${index + 1}/${files.length}）`;
      showStatus(`<span class="spin"></span> 正在存档第 ${index + 1}/${files.length} 个文件：${esc(file.name)}`);
      showUploadProgress(name, 0, 0, file.size);
      const j = await uploadFormData('/api/import/files', fd, {
        signal: importController.signal,
        onProgress: (percent, loaded, total) => showUploadProgress(name, percent, loaded, total || file.size),
      });
      clearUploadProgress();
      const fresh = (j.drafts || []).map(d => ({ ...d, _attachments: d.attachments || [], _selected: true }));
      for(const draft of fresh){
        for(let i=0;i<draft._attachments.length;i++){
          const file=draft._attachments[i];
          try {draft._attachments[i]=await reviewFileName(file);}catch {warnings.push('原件已保存，可稍后在文件资料中核对名称');}
        }
        draft.attachments=draft._attachments;
      }
      drafts.push(...fresh);
      added += fresh.length;
      if (Array.isArray(j.warnings)) warnings.push(...j.warnings.map(String));
      renderDrafts();
      if (warnings.length) break;
    }
    showStatus(`${warnings.length ? '⚠️ 文件识别已暂停' : '✅ 文件存档识别完成'}：<b>${added}</b> 份草稿已加入预览列表${warnings.length ? `<p>${[...new Set(warnings)].map(esc).join('<br>')} 尚未处理的文件请在调整预算后重新选择上传。</p>` : ''}`);
    if (!added) toast('没有生成草稿，请检查文件是否为空', 'warn');
  } catch (err) {
    if (err.name === 'AbortError') { showStatus('上传已取消，已经生成的草稿仍在预览列表中'); return; }
    console.error('[file import]', err);
    showStatus(`❌ 文件存档失败：${esc(err.message)}`);
    toast('文件存档失败：' + err.message, 'err');
  } finally {
    clearUploadProgress();
    parsing = false;
    dz?.classList.remove('busy');
  }
}

/* ---------- 状态行 / SSE 进度 ---------- */

function showStatus(html) {
  const status = document.getElementById('import-status');
  if (status) { status.hidden = false; status.innerHTML = html; }
}

/** SSE 进度：解析期间用 import.stage 事件实时更新状态行 */
window.addEventListener('memory-event', (e) => {
  const ev = e.detail || {};
  if (ev.type !== 'import.stage' || !parsing) return;
  if (ev.summary) showStatus(`<span class="spin"></span> ${esc(ev.summary)}`);
});

/* ---------- 草稿编辑 ---------- */

function renderDrafts() {
  const box = document.getElementById('draft-list');
  const count = document.getElementById('draft-count');
  const commitBtn = document.getElementById('draft-commit');
  if (!box) return;

  const selected = drafts.filter(d => d._selected).length;
  if (count) count.textContent = String(drafts.length);
  if (commitBtn) {
    commitBtn.disabled = !selected;
    commitBtn.textContent = selected ? `✅ 确认入库（${selected}）` : '✅ 确认入库';
  }

  if (!drafts.length) {
    box.innerHTML = `
      <div class="draft-empty">
        <span class="big">🫧</span>
        <b>还没有草稿</b>
        <span>左侧上传文件后，AI 拆出的记忆条目会出现在这里，<br>编辑确认后再入库</span>
      </div>`;
    return;
  }

  box.innerHTML = drafts.map((d, i) => {
    const cat = CATEGORY_META[d.category] || CATEGORY_META.other;
    const atts = d._attachments || [];
    const fileChips = atts.map(a => `
      <span class="dc-file">${fileIcon(a.filename, a.mime)} ${esc(a.filename)}
        <em>${fmtSize(a.size)}</em>
      </span>`).join('');
    return `
    <article class="draft-card${d._selected ? ' on' : ''}" data-i="${i}" style="--tc:${cat.color}">
      <label class="dc-check" title="选择是否入库">
        <input type="checkbox" data-act="sel" ${d._selected ? 'checked' : ''}>
      </label>
      <div class="dc-body">
        <div class="dc-row">
          <select data-k="category">
            ${CATEGORIES.map(c => `<option value="${c}"${c === d.category ? ' selected' : ''}>${CATEGORY_META[c].icon} ${CATEGORY_META[c].zh}</option>`).join('')}
          </select>
          <input data-k="title" class="dc-title" placeholder="标题" value="${esc(d.title)}">
          <input data-k="event_time" class="dc-time" placeholder="发生时间" value="${esc(d.event_time || '')}">
        </div>
        <textarea data-k="text" rows="3" placeholder="内容">${esc(d.text)}</textarea>
        <input data-k="tags" class="dc-tags" placeholder="标签（逗号分隔）" value="${esc((d.tags || []).join(', '))}">
        ${fileChips ? `<div class="dc-files">${fileChips}</div>` : ''}
      </div>
      <button type="button" class="dc-del" data-act="del" title="丢弃这条">×</button>
    </article>`;
  }).join('');

  box.querySelectorAll('.draft-card').forEach(card => {
    const i = Number(card.dataset.i);
    card.querySelector('[data-act="sel"]')?.addEventListener('change', (e) => {
      drafts[i]._selected = e.target.checked;
      card.classList.toggle('on', e.target.checked);
      const selected = drafts.filter(d => d._selected).length;
      if (commitBtn) commitBtn.textContent = selected ? `✅ 确认入库（${selected}）` : '✅ 确认入库';
      if (commitBtn) commitBtn.disabled = !selected;
    });
    card.querySelector('[data-act="del"]')?.addEventListener('click', () => {
      drafts.splice(i, 1);
      renderDrafts();
    });
    card.querySelectorAll('[data-k]').forEach(inp => {
      inp.addEventListener('change', () => {
        const k = inp.dataset.k;
        if (k === 'tags') {
          drafts[i].tags = inp.value.split(/[,，]/).map(t => t.trim()).filter(Boolean);
        } else {
          drafts[i][k] = inp.value.trim();
        }
      });
    });
  });
}

/* ---------- 入库 ---------- */

async function commit() {
  const items = drafts.filter(d => d._selected)
    .map(({ _selected, _attachments, _warnings, ...rest }) => ({ ...rest, attachments: _attachments || rest.attachments || [] }));
  if (!items.length) return;

  const btn = document.getElementById('draft-commit');
  btn.disabled = true;
  btn.textContent = '⏳ 入库中…';
  try {
    const r = await fetch('/api/import/commit', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ items }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
    const skipNote = j.skipped_duplicates ? `，${j.skipped_duplicates} 条与已有记忆重复已跳过` : '';
    toast(`已入库 ${j.saved} 条记忆${skipNote} ✅`, 'ok');
    drafts = [];
    renderDrafts();
    showStatus('');
    document.getElementById('import-status').hidden = true;
    window.refreshLibrary?.();
  } catch (err) {
    console.error('[commit]', err);
    toast('入库失败：' + err.message, 'err');
  } finally {
    btn.disabled = !drafts.some(d => d._selected);
    const selected = drafts.filter(d => d._selected).length;
    btn.textContent = selected ? `✅ 确认入库（${selected}）` : '✅ 确认入库';
  }
}
