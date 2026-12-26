import { uiIcon } from './icons.js';
// memory-browser.js：记忆库视图。
//
// 两种浏览模式：
//   archive  个人档案（semantic/long）：类别 chips + 搜索 + 排序 + 卡片网格
//   episodes 对话摘要（episodic/mid）：时间倒序列表
// 卡片点击 → 详情抽屉；卡片上的编辑按钮 → 录入表单。

import { esc, toast, fmtRel, fmtSize, CATEGORY_META, CATEGORIES, SOURCE_META, fileIcon, loadCategories, categoryOptions } from './ui.js';
import { initCategories } from './memory-categories.js?v=categories1';
import { renderGraph } from './memory-graph.js?v=memory1';
import { organizeMemories } from './memory-organize.js?v=memory1';
import { initCardMerge } from './memory-card-merge.js?v=garden1';
import {versionBadge} from './memory-correction.js';

import {refreshProgress} from './memory-todos.js';

const state = {
  mode: 'archive',       // archive | episodes
  category: 'all',
  q: '',
  sort: 'created',
  items: [],
  stats: null,
  focus: '',
};
let requestId = 0;
let selecting = false;
const selected = new Set();
let cardMerge;

export function initLibrary() {
  cardMerge = initCardMerge({ getItems: () => state.items, enabled: () => state.mode === 'archive' && !selecting, refresh: refreshLibrary });
  cardMerge.sync();
  initCategories();
  window.addEventListener('todo-changed',refreshProgress);
  for (const mode of ['archive', 'episodes', 'graph']) document.getElementById('lib-mode-' + mode)?.setAttribute('aria-pressed', String(state.mode === mode));
  document.getElementById('lib-body').addEventListener('click', async event => {
    const task=event.target.closest('[data-memory-tasks]');
    if(task){
      window.openMemoryDrawer?.(state.items.find(it=>it.id===task.dataset.memoryTasks));
      const root=document.querySelector('#memory-drawer [data-task-panel]');
      if(!task.classList.contains('linked'))root?.querySelector('[data-new]')?.click();
      return;
    }
    const action = event.target.closest('[data-library-action]')?.dataset.libraryAction;
    if (action === 'add') window.openEntryForm?.();
    if (action === 'chat') window.switchView?.('chat');
    if (action === 'import') {
      await window.openEntryForm?.();
      document.getElementById('entry-modal-title').textContent = '导入资料到记忆';
      toast('在表单下方添加附件，填写说明后保存即可入库');
    }
    if (action === 'clear') {
      state.q = ''; state.category = 'all'; state.focus = '';
      document.getElementById('lib-search').value = '';
      renderCats(); loadItems();
    }
  });
  window.addEventListener('memory-categories-changed', () => refreshLibrary());
  document.getElementById('lib-batch-toggle').onclick = () => {
    selecting = !selecting; selected.clear(); renderItems(); renderBatch();
  };
  document.getElementById('lib-select-all').onclick = () => {
    const all = state.items.every(it => selected.has(it.id));
    state.items.forEach(it => all ? selected.delete(it.id) : selected.add(it.id));
    renderItems(); renderBatch();
  };
  document.getElementById('lib-batch-apply').onclick = async e => {
    if (!selected.size) { toast('请先选择记忆', 'warn'); return; }
    e.target.disabled = true;
    try {
      const response = await fetch('/api/memory/reclassify', {method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify({item_ids:[...selected],category:document.getElementById('lib-batch-category').value})});
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '调整分类失败');
      selected.clear(); await refreshLibrary(); toast(`已调整 ${result.updated} 条记忆的分类`, 'ok');
    } catch (error) { toast(error.message, 'err'); }
    finally { e.target.disabled = false; }
  };
  document.getElementById('lib-add')?.addEventListener('click', () => {
    window.openEntryForm?.();
  });

  document.getElementById('lib-mode-archive')?.addEventListener('click', () => setMode('archive'));
  document.getElementById('lib-mode-episodes')?.addEventListener('click', () => setMode('episodes'));
  document.getElementById('lib-mode-graph')?.addEventListener('click', () => { state.focus=''; setMode('graph'); });
  document.getElementById('lib-organize')?.addEventListener('click', async () => {
    try {
      const params=new URLSearchParams({q:state.q, sort:state.sort});
      if(state.category!=='all')params.set('category',state.category);
      const r=await fetch('/api/memory/entries?'+params);
      if(!r.ok)throw new Error('读取记忆失败');
      organizeMemories(await r.json());
    } catch(e) { toast(e.message,'err'); }
  });
  window.openMemoryGraph=(focus='')=>{
    state.focus=focus; state.category='all'; state.q='';
    document.getElementById('lib-search').value=''; renderCats();
    window.switchView?.('library'); setMode('graph');
  };

  document.getElementById('lib-search')?.addEventListener('input', (e) => {
    state.q = e.target.value.trim();
    state.focus='';
    loadItems();
  });
  document.getElementById('lib-sort')?.addEventListener('change', (e) => {
    state.sort = e.target.value;
    loadItems();
  });

  // 初始拉一次统计（顶 badge / 类别 chips 数量）
  refreshStats();
}

function setMode(mode) {
  state.mode = mode;
  selecting = false; selected.clear(); renderBatch();
  cardMerge?.cancelSelection();
  document.getElementById('lib-batch-toggle').hidden = mode !== 'archive';
  document.getElementById('lib-mode-archive')?.classList.toggle('active', mode === 'archive');
  document.getElementById('lib-mode-episodes')?.classList.toggle('active', mode === 'episodes');
  document.getElementById('lib-mode-graph')?.classList.toggle('active', mode === 'graph');
  for (const value of ['archive', 'episodes', 'graph']) document.getElementById('lib-mode-' + value)?.setAttribute('aria-pressed', String(mode === value));
  document.getElementById('lib-organize').hidden=mode==='episodes';
  document.querySelector('.library-toolbar')?.style.setProperty('display', mode !== 'episodes' ? '' : 'none');
  loadItems();
}

/** 供外部（切视图 / 新增记忆后）刷新列表 */
export async function refreshLibrary() {
  await refreshStats();
  return await loadItems();
}

export async function refreshStats() {
  try {
    const [s] = await Promise.all([fetch('/api/memory/stats').then(r => { if (!r.ok) throw new Error('读取记忆统计失败'); return r.json(); }), loadCategories()]);
    state.stats = s;
    if (state.category !== 'all' && !CATEGORIES.includes(state.category)) state.category = 'all';
    const badge = document.getElementById('lib-total');
    if (badge) badge.textContent = String(s.archive_total ?? 0);
    renderCats();
    renderBatch();
  } catch (e) {
    console.warn('[lib stats]', e);
  }
}

async function loadItems() {
  const request=++requestId;
  const body = document.getElementById('lib-body');
  if (!body) return;
  body.innerHTML = '<div class="lib-loading">加载中…</div>';
  try {
    if(state.mode==='graph') {
      const p=new URLSearchParams({focus:state.focus,limit:'80'});
      if(state.category!=='all')p.set('category',state.category);
      if(state.q)p.set('q',state.q);
      const r=await fetch('/api/memory/graph?'+p); const graph=await r.json();
      if(request!==requestId)return;
      if(!r.ok)throw new Error(graph.detail||'图谱加载失败');
      renderGraph(body,graph,focus=>{state.focus=focus;loadItems();}); return;
    }
    let items;
    if (state.mode === 'episodes') {
      items = await fetch('/api/memory/episodes').then(r => r.json());
    } else {
      const p = new URLSearchParams();
      if (state.category !== 'all') p.set('category', state.category);
      if (state.q) p.set('q', state.q);
      p.set('sort', state.sort);
      items = await fetch('/api/memory/entries?' + p.toString()).then(r => r.json());
    }
    if(request!==requestId)return;
    state.items=items;
    for (const id of selected) if (!items.some(it => it.id === id)) selected.delete(id);
    renderItems();
    renderBatch();
    return true;
  } catch (e) {
    if(request!==requestId)return;
    console.error('[lib load]', e);
    body.innerHTML = '<div class="lib-loading err">加载失败：' + esc(e.message) + '</div>';
    return false;
  }
}

/* ---------- 类别 chips ---------- */

function renderBatch() {
  const bar = document.getElementById('lib-batch');
  bar.hidden = !selecting || state.mode !== 'archive';
  document.getElementById('lib-batch-toggle').innerHTML = uiIcon('archive') + (selecting ? '退出批量选择' : '批量归类');
  document.getElementById('lib-batch-toggle').setAttribute('aria-pressed', String(selecting));
  document.getElementById('lib-selected-count').textContent = `已选 ${selected.size} 条`;
  const select = document.getElementById('lib-batch-category');
  select.innerHTML = categoryOptions(select.value || 'other');
  document.getElementById('lib-batch-apply').disabled = !selected.size;
  cardMerge?.sync();
}

function renderCats() {
  const box = document.getElementById('lib-cats');
  if (!box) return;
  const by = (state.stats?.by_category) || {};
  const total = state.stats?.archive_total ?? 0;

  const chip = (key, label, count, color) => `
    <button type="button" class="lib-cat${state.category === key ? ' active' : ''}"
            data-cat="${esc(key)}" aria-pressed="${state.category === key}" style="--tc:${color}">
      <span class="lc-dot"></span>${esc(label)}<i>${count}</i>
    </button>`;

  let html = chip('all', '全部', total, '#ef6088');
  for (const c of CATEGORIES) {
    const m = CATEGORY_META[c];
    html += chip(c, m.zh, by[c] || 0, m.color);
  }
  box.innerHTML = html;

  box.querySelectorAll('.lib-cat').forEach(btn => {
    btn.addEventListener('click', () => {
      state.category = btn.dataset.cat;
      state.focus='';
      box.querySelectorAll('.lib-cat').forEach(b => { b.classList.toggle('active', b === btn); b.setAttribute('aria-pressed', String(b === btn)); });
      loadItems();
    });
  });
}

/* ---------- 条目渲染 ---------- */

function renderItems() {
  const body = document.getElementById('lib-body');
  if (!body) return;

  if (!state.items.length) {
    const filtered = state.mode === 'archive' && Boolean(state.q || state.category !== 'all');
    const empty = state.mode === 'episodes'
      ? { art: 'sleeping-books.png', t: '还没有对话摘要', s: '和助手聊天后，满一段对话会自动生成摘要。', actions: '<button type="button" class="sb-btn primary" data-library-action="chat">'+uiIcon('chat')+'去对话</button>' }
      : filtered
        ? { art: 'memory-box.png', t: '没有找到匹配的记忆', s: '试试其他关键词或分类，\n也可以清除筛选查看全部记忆。', actions: '<button type="button" class="sb-btn primary" data-library-action="clear">清除筛选</button><button type="button" class="sb-btn" data-library-action="add">'+uiIcon('plus')+'添加记忆</button>' }
        : { art: 'memory-box.png', t: '当前没有记忆', s: '点击「＋ 添加记忆」手动录入，\n或在对话中发送资料，让助手帮你保存。', actions: '<button type="button" class="sb-btn primary" data-library-action="add">'+uiIcon('plus')+'添加记忆</button><button type="button" class="sb-btn" data-library-action="import"><svg class="ui-icon" aria-hidden="true"><use href="/static/assets/library-icons.svg#upload"></use></svg>导入资料</button>' };
    body.innerHTML = `
      <div class="lib-empty">
        <img class="library-empty-art" src="/static/assets/library-reference/${empty.art}" alt="" aria-hidden="true"><b>${empty.t}</b>
        <span class="library-empty-message" role="status">${empty.s.replace('\n', '<br>')}</span>
        <div class="library-empty-actions">${empty.actions}</div>
      </div>`;
    return;
  }

  body.innerHTML = state.mode === 'episodes'
    ? '<div class="episode-list">' + state.items.map(renderEpisodeRow).join('') + '</div>'
    : '<div class="mem-grid">' + state.items.map(renderCard).join('') + '</div>';

  if(state.mode==='archive')void refreshProgress();
  body.querySelectorAll('[data-id]').forEach(card => {
    card.addEventListener('click', (e) => {
      if (e.target.closest('button,input,label')) return;
      const item = state.items.find(x => x.id === card.dataset.id);
      if (item) window.openMemoryDrawer?.(item);
    });
  });
  body.querySelectorAll('[data-select-memory]').forEach(input => {
    input.addEventListener('change', () => {
      input.checked ? selected.add(input.dataset.selectMemory) : selected.delete(input.dataset.selectMemory);
      renderBatch();
    });
  });
  body.querySelectorAll('[data-act="edit"]').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const item = state.items.find(x => x.id === btn.closest('[data-id]')?.dataset.id);
      if (item) window.openEntryForm?.(item);
    });
  });
}

function renderCard(it) {
  const cat = CATEGORY_META[it.category] || CATEGORY_META.other;
  const title = it.metadata?.title || (it.text || '').slice(0, 24);
  const src = SOURCE_META[it.metadata?.source] || SOURCE_META.manual;
  const tags = (it.tags || []).map(t => `<span class="mc-tag">${esc(t)}</span>`).join('');
  const atts = it.attachments || [];
  return `
    <article class="mem-card" data-id="${esc(it.id)}" style="--tc:${cat.color}">
      ${selecting ? `<label class="memory-select"><input type="checkbox" data-select-memory="${esc(it.id)}" aria-label="选择记忆：${esc(title)}" ${selected.has(it.id) ? 'checked' : ''}>选择</label>` : ''}
      <header class="mc-head">
        <span class="mc-cat"><span class="mc-ico">${cat.icon}</span>${esc(cat.zh)}</span>
        <span class="mc-src" title="来源：${src.zh}">${src.icon}</span>
      </header>
      <h3 class="mc-title">${esc(title)}</h3>
      ${!selecting?`<button type="button" data-memory-tasks="${esc(it.id)}">＋ 待办</button>`:''}
      ${versionBadge(it)}
      ${it.metadata?.auto_semantic ? '<span class="memory-origin">自主记忆 · '+(it.metadata.confidence==null?'置信度未标注':Math.round(it.metadata.confidence*100)+'% 来源支持度')+'</span>' : ''}
      ${it.metadata?.conflicts?.some(c=>c.status==='pending') ? '<span class="memory-conflict">有待核对的说法</span>' : ''}
      <p class="mc-text">${esc(it.text || '')}</p>
      <footer class="mc-foot">
        <div class="mc-meta">
          ${it.event_time ? `<span class="mc-time" title="发生时间">📅 ${esc(it.event_time)}</span>` : ''}
          ${atts.length ? `<span class="mc-att" title="${esc(atts.map(a => a.filename).join('、'))}">${atts.slice(0, 3).map(a => fileIcon(a.filename, a.mime)).join('')}${atts.length > 3 ? '…' : ''} ${atts.length}</span>` : ''}
          <span class="mc-ago" title="录入于 ${new Date(it.created_at).toLocaleString()}">${fmtRel(it.created_at)}</span>
        </div>
        <div class="mc-tags">${tags}</div>
      </footer>
      <button type="button" class="mc-edit" data-act="edit" title="编辑" aria-label="编辑记忆">${uiIcon('pencil')}</button>
      ${!selecting && !it.metadata?.todo_id && !it.metadata?.versioned && !it.metadata?.preference ? `<div class="mc-merge-actions"><button type="button" class="mc-merge" data-memory-merge aria-pressed="false" aria-label="合并记忆：${esc(title)}" title="拖到另一张卡片上；也可点击后选择目标">合并</button>${it.metadata?.drag_merge?.id ? `<button type="button" class="mc-merge" data-memory-undo="${esc(it.metadata.drag_merge.id)}">撤销合并</button>` : ''}</div>` : ''}
    </article>
  `;
}

function renderEpisodeRow(it) {
  return `
    <article class="episode-row" data-id="${esc(it.id)}" style="--tc:#ff9e6b">
      <span class="er-ico">🕒</span>
      <div class="er-body">
        <div class="er-summary">${esc(it.summary || '(无摘要)')}</div>
        <div class="er-text">${esc((it.text || '').slice(0, 120))}${(it.text || '').length > 120 ? '…' : ''}</div>
      </div>
      <span class="er-ago">${fmtRel(it.created_at)}</span>
    </article>
  `;
}
