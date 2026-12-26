// memory-detail.js：记忆详情抽屉。
//
// 点击记忆库卡片 → 右侧滑出：
//   类别徽章 · 标题/原文 · 发生时间 · 附件预览（图片缩略 / 文件链接）· 标签
//   · 重要度仪表 + 因子分解 · 元数据 · 生命周期
// 底部操作：编辑 / 删除。情景记忆（对话摘要）也用这个抽屉，只读展示。

import { TYPE_META, CATEGORY_META, SOURCE_META, esc, fmtFull, fmtRel, fmtSize, fileIcon, toast } from './ui.js';
import { provenanceHTML, bindProvenance } from './memory-provenance.js?v=memory1';
import {correctionHTML,bindCorrection} from './memory-correction.js';

import {mountTasks} from './memory-todos.js';
let currentItem = null;

// 供其他组件（记忆库卡片 / chat 固化提示）跨模块调用
window.openMemoryDrawer = (item) => openDrawer(item);

export function initDrawer() {
  document.getElementById('drawer-backdrop')?.addEventListener('click', closeDrawer);
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape'&&!document.querySelector('dialog[open]')) closeDrawer();
  });
}

export function closeDrawer() {
  document.getElementById('memory-drawer')?.classList.remove('open');
  document.getElementById('drawer-backdrop')?.classList.remove('open');
  document.getElementById('memory-drawer')?.setAttribute('aria-hidden', 'true');
  currentItem = null;
}

export function openDrawer(item) {
  if (!item) return;
  currentItem = item;
  const drawer = document.getElementById('memory-drawer');
  if (!drawer) return;

  drawer.innerHTML = renderDetail(item);
  bindActions(drawer, item);
  mountTasks(drawer.querySelector('[data-task-panel]'),item,closeDrawer);
  drawer.querySelector('.drawer-body').scrollTop=0;

  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
  document.getElementById('drawer-backdrop')?.classList.add('open');
}

/* ---------- 渲染 ---------- */

function renderDetail(it) {
  const isArchive = it.memory_type === 'semantic';
  const cat = CATEGORY_META[it.category] || CATEGORY_META.other;
  const tm = TYPE_META[it.memory_type] || TYPE_META.semantic;
  const color = isArchive ? cat.color : tm.color;
  const icon = isArchive ? cat.icon : tm.icon;
  const title = it.metadata?.title || (it.text || '').slice(0, 26);
  const src = SOURCE_META[it.metadata?.source];
  const meta = it.metadata || {};
  const metaRows = Object.entries(meta).filter(([k]) => !['importance_detail', 'title','sources','history','conflicts','confidence','worth_reason'].includes(k));
  const imp = Math.round((Number(it.importance) || 0) * 100);

  const det = meta.importance_detail || null;
  const impMethod = det ? (det.method === 'llm' ? '🤖 AI 评判' : '📐 启发式') : '';
  const impFactors = (det && det.factors) ? Object.entries(det.factors) : [];
  const impBars = impFactors.map(([k, v]) => `
      <div class="d-imp-row">
        <span class="d-imp-k">${esc(k)}</span>
        <span class="d-imp-track"><i style="width:0%" data-w="${Math.round(Number(v) * 100)}"></i></span>
        <em>${Number(v).toFixed(2)}</em>
      </div>`).join('');
  const impReason = (det && det.reason) ? `<div class="d-imp-reason">💡 ${esc(det.reason)}</div>` : '';

  const sec = (i, label, inner) => `
    <section class="d-sec" style="--i:${i}">
      <h4 class="d-label">${label}</h4>
      ${inner}
    </section>`;

  let n = 0;

  const titleSec = isArchive && it.metadata?.title
    ? sec(n++, '标题 · TITLE', `<div class="d-text" style="font-weight:800">${esc(it.metadata.title)}</div>`)
    : '';

  const contentSec = sec(n++, isArchive ? '内容 · CONTENT' : '摘要 · SUMMARY',
    `<div class="d-text">${esc(it.summary || it.text || '(空)')}</div>`
    + (isArchive && it.summary ? `<div class="d-text" style="margin-top:8px">${esc(it.text)}</div>` : ''));

  const timeSec = isArchive && it.event_time
    ? sec(n++, '发生时间 · WHEN', `<div class="d-text">📅 ${esc(it.event_time)}</div>`)
    : '';

  const attachSec = (isArchive && (it.attachments || []).length)
    ? sec(n++, `附件 · FILES (${it.attachments.length})`,
        `<div class="d-files">${it.attachments.map(renderFile).join('')}</div>
         ${it.attachments.some(a => (a.mime || '').startsWith('image/')) ? '<div class="d-thumbs">' + it.attachments.filter(a => (a.mime || '').startsWith('image/')).map(renderThumb).join('') + '</div>' : ''}`)
    : '';

  const tagSec = (isArchive && (it.tags || []).length)
    ? sec(n++, '标签 · TAGS', `<div class="d-tags">${it.tags.map(t => `<span class="mc-tag">${esc(t)}</span>`).join('')}</div>`)
    : '';

  const meterSec = sec(n++, '重要度 · IMPORTANCE', `
    <div class="d-meter"><i style="width:0%"></i></div>
    <div class="d-meter-val">${imp} / 100${imp >= 70 ? ' · 高优先召回' : imp >= 40 ? ' · 常规' : ' · 低权重'}${impMethod ? ' · ' + impMethod : ''}</div>
    ${impBars ? `<div class="d-imp-factors">${impBars}</div>` : ''}
    ${impReason}
  `);

  const kvSec = metaRows.length
    ? sec(n++, '元数据 · METADATA', `<div class="d-kv-wrap"><table class="d-kv">${
        metaRows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(typeof v === 'string' ? v : JSON.stringify(v))}</td></tr>`).join('')
      }</table></div>`)
    : '';

  const lifeSec = sec(n++, '生命周期 · LIFECYCLE', `
    <ul class="d-timeline">
      <li><b>创建</b><span>${fmtFull(it.created_at)} · <em>${fmtRel(it.created_at)}</em></span></li>
      <li><b>最后更新</b><span>${fmtFull(it.updated_at)} · <em>${fmtRel(it.updated_at)}</em></span></li>
      <li><b>最近召回</b><span>${it.last_access_at ? fmtFull(it.last_access_at) + ' · <em>' + fmtRel(it.last_access_at) + '</em>' : '尚未被召回'}</span></li>
    </ul>`);

  const badges = isArchive
    ? `<span class="d-badge type" style="--dc:${color}">${icon} ${esc(cat.zh)}</span>
       ${src ? `<span class="d-badge tier">${src.icon} ${src.zh}</span>` : ''}
       <span class="d-badge tier">ARCHIVE · 长期</span>`
    : `<span class="d-badge type" style="--dc:${color}">${icon} ${tm.zh}记忆 · ${tm.en}</span>
       <span class="d-badge tier">${(it.storage_tier || '').toUpperCase()}</span>`;

  return `
    <header class="drawer-head">
      <div class="dh-top">
        <span class="dh-ico" style="background:${color}">${icon}</span>
        <div>
          <h3>${esc(title)}</h3>
          <span class="dh-id" title="点击复制 ID">#${esc(it.id)}</span>
        </div>
        <button class="icon-btn" type="button" data-act="close" aria-label="关闭">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>
        </button>
      </div>
      <div class="drawer-badges">${badges}</div>
    </header>
    <div class="drawer-body">
      ${titleSec}${isArchive?'<section class="mt-panel" data-task-panel></section>':''}${contentSec}${timeSec}${attachSec}${tagSec}${isArchive?correctionHTML(it)+provenanceHTML(it):''}${meterSec}${kvSec}${lifeSec}
    </div>
    <footer class="drawer-foot">
      ${isArchive ? '<button class="d-action" type="button" data-act="edit">✏️ 编辑</button>' : ''}
      ${isArchive ? '<button class="d-action" type="button" data-act="graph">关联图谱</button>' : ''}
      <button class="d-action danger" type="button" data-act="delete">🗑 删除</button>
    </footer>
  `;
}

function renderFile(a) {
  const url = `/api/attachments/${a.file_id}`;
  return `
    <a class="d-file" href="${url}" target="_blank" rel="noopener" title="${esc(a.filename)} · ${fmtSize(a.size)}">
      ${fileIcon(a.filename, a.mime)} <span>${esc(a.filename)}</span><em>${fmtSize(a.size)}</em>
    </a>`;
}

function renderThumb(a) {
  return `<a href="/api/attachments/${a.file_id}" target="_blank" rel="noopener" class="d-thumb">
    <img loading="lazy" src="/api/attachments/${a.file_id}" alt="${esc(a.filename)}">
  </a>`;
}

/* ---------- 交互 ---------- */

function bindActions(drawer, it) {
  bindProvenance(drawer,it,openDrawer);
  bindCorrection(drawer,it,openDrawer);
  drawer.querySelector('[data-act="graph"]')?.addEventListener('click',()=>{closeDrawer();window.openMemoryGraph?.(it.id);});
  requestAnimationFrame(() => {
    const bar = drawer.querySelector('.d-meter i');
    if (bar) bar.style.width = `${Math.round((Number(it.importance) || 0) * 100)}%`;
    drawer.querySelectorAll('.d-imp-track i').forEach((b) => { b.style.width = (b.dataset.w || '0') + '%'; });
  });

  drawer.querySelector('.dh-id')?.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(it.id);
      toast('已复制记忆 ID', 'ok');
    } catch { toast('复制失败', 'err'); }
  });

  drawer.querySelector('[data-act="close"]')?.addEventListener('click', closeDrawer);

  drawer.querySelector('[data-act="edit"]')?.addEventListener('click', () => {
    closeDrawer();
    window.openEntryForm?.(it);
  });

  drawer.querySelector('[data-act="delete"]')?.addEventListener('click', async () => {
    if (!confirm('将这条记忆移入回收站？记忆和附件会保留，可从回收站恢复。')) return;
    try {
      await (await import('./recycle-bin.js')).requireRecycleBin();
      const r = await fetch(`/api/memory/${it.memory_type}/${it.storage_tier}/${it.id}`, { method: 'DELETE' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const removed=await r.json();
      closeDrawer();
      window.refreshLibrary?.();
      toast('记忆已移入回收站','ok',{duration:10000,label:'恢复',action:()=>import('./recycle-bin.js').then(m=>m.undoDelete(removed.recycle_id))});
    } catch (err) {
      console.error('[drawer delete]', err);
      toast('删除失败：' + err.message, 'err');
    }
  });
}
