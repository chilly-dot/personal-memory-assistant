// event-stream.js · UI v5：SSE 实时事件流面板。
//
// 充能特性：
//   - 每条事件带类型色条（working/episodic/semantic/procedural/system）
//   - 新事件 .fresh 入场 + 辉光脉冲，同时派发 window 'memory-event'
//     供 memory-matrix（cell 充能闪光）与 promotion-trail（晋升曲线）消费
//   - 顶部 W/E/S/P 过滤按钮 + 计数徽章 + 清空列表
//   - 点击任意事件行 → 右侧滑出「事件详情面板」：完整摘要 + 时间戳 +
//     data 载荷结构化可视化（键值表 / JSON 语法高亮）+ 原始事件一键复制

import { esc, toast, fmtFull, fmtRel, TYPE_META, TIER_META } from './ui.js';

const MAX_ITEMS = 200;
let count = 0;
let disposeStream = null;
function streamState(value) {
  window.pmEventStreamState = value;
  window.dispatchEvent(new CustomEvent('pm-stream-state', {detail: value}));
}

export function initEventStream() {
  disposeStream?.();
  const list = document.getElementById('event-list');
  if (!list) return;

  bindFilters(list);

  let src = null;
  const disconnect = () => { src?.close(); src = null; streamState('closed'); };
  const connect = () => {
    if (src) return;
    const current = new EventSource('/api/events?account_id=' + encodeURIComponent(window.pmAccount.id));
    src = current;
    streamState('connecting');

    current.addEventListener('open', () => {
      if (src !== current) return;
      streamState('connected');
      push({ ts: Date.now(), memory_type: 'system', type: 'sse', summary: 'SSE 已连接 · 实时监听记忆写入' });
    });

    current.onmessage = (e) => {
      if (src !== current) return;
      try {
        const ev = JSON.parse(e.data);
        if (ev.type === 'account.revoked') { disconnect(); document.body.classList.add('account-locked'); location.reload(); return; }
        push(ev);
        window.dispatchEvent(new CustomEvent('memory-event', { detail: ev }));
      } catch (err) {
        console.error('[SSE parse]', err);
      }
    };

    current.onerror = () => {
      if (src !== current) return;
      streamState('reconnecting');
      push({ ts: Date.now(), memory_type: 'system', type: 'sse', summary: '⚠ SSE 断连 · 自动重连中…' });
    };
  };
  // A document retained by the back/forward cache must not retain an HTTP/1
  // event stream. Reconnect once when that document becomes active again.
  window.addEventListener('pagehide', disconnect);
  window.addEventListener('pageshow', connect);
  const dispose = () => {
    disconnect();
    window.removeEventListener('pagehide', disconnect);
    window.removeEventListener('pageshow', connect);
    if (disposeStream === dispose) disposeStream = null;
  };
  disposeStream = dispose;
  connect();
  return dispose;
}

function push(ev) {
  const list = document.getElementById('event-list');
  if (!list) return;

  const li = document.createElement('li');
  const mtype = ev.memory_type || 'system';
  li.dataset.mtype = mtype;
  li.dataset.eventType = ev.type || '';
  li.classList.add('fresh');

  const ts = new Date(ev.ts || Date.now()).toLocaleTimeString('zh-CN', { hour12: false });
  const summary = esc(ev.summary || ev.type || '(无摘要)');
  const tagHtml = mtype !== 'system'
    ? `<span class="type-tag">${mtype.slice(0, 4).toUpperCase()}</span>`
    : `<span class="type-tag">SYS</span>`;

  li.innerHTML = `${tagHtml}<span class="ts">${ts}</span><span class="summary" title="${summary}">${summary}</span>`;
  li.classList.add('clickable');
  li.tabIndex = 0;
  li.setAttribute('role', 'button');
  li.setAttribute('aria-label', '查看事件详情');
  li.addEventListener('click', () => openEventDetail(ev));
  li.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openEventDetail(ev); }
  });
  list.prepend(li);

  while (list.children.length > MAX_ITEMS) list.lastChild.remove();
  syncTimeline(list);
  setTimeout(() => li.classList.remove('fresh'), 1300);

  count += 1;
  const badge = document.getElementById('event-count');
  if (badge) badge.textContent = String(count);
}

function bindFilters(list) {
  const box = document.getElementById('event-filters');
  if (!box) return;

  box.querySelectorAll('button[data-f]').forEach(btn => {
    btn.addEventListener('click', () => {
      box.querySelectorAll('button[data-f]').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      list.dataset.filter = btn.dataset.f;
      syncTimeline(list);
    });
  });

  document.getElementById('event-clear')?.addEventListener('click', () => {
    list.innerHTML = '';
    syncTimeline(list);
  });
}

function syncTimeline(list) {
  const filter = list.dataset.filter;
  const visible = [...list.children].filter(li => filter === 'all' || li.dataset.mtype === filter).length;
  list.style.setProperty('--timeline-height', `${Math.max(0, visible - 1) * 67}px`);
  list.style.setProperty('--timeline-count', visible);
}

/* ========== 事件详情面板（点击任意事件行查看完整内容） ========== */

let evdRoot = null; // { backdrop, panel } · 懒创建，之后复用

function ensureOverlay() {
  if (evdRoot) return evdRoot;
  const backdrop = document.createElement('div');
  backdrop.className = 'evd-backdrop';
  const panel = document.createElement('aside');
  panel.className = 'evd-panel';
  panel.setAttribute('aria-hidden', 'true');
  panel.setAttribute('aria-label', '事件详情');
  document.body.append(backdrop, panel);
  backdrop.addEventListener('click', closeEventDetail);
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeEventDetail();
  });
  evdRoot = { backdrop, panel };
  return evdRoot;
}

export function closeEventDetail() {
  if (!evdRoot) return;
  evdRoot.panel.classList.remove('open');
  evdRoot.panel.setAttribute('aria-hidden', 'true');
  evdRoot.backdrop.classList.remove('open');
}

export function openEventDetail(ev) {
  if (!ev) return;
  const { backdrop, panel } = ensureOverlay();
  const tm = TYPE_META[ev.memory_type];
  panel.style.setProperty('--ec', tm ? tm.color : 'var(--c-system)');
  panel.innerHTML = renderEventDetail(ev, tm);
  bindEventActions(panel, ev);
  panel.classList.add('open');
  panel.setAttribute('aria-hidden', 'false');
  backdrop.classList.add('open');
}

/* ---------- 渲染 ---------- */

function renderEventDetail(ev, tm) {
  const tierM = ev.storage_tier ? TIER_META[ev.storage_tier] : null;
  const color = tm ? tm.color : 'var(--c-system)';
  const icon = tm ? tm.icon : '⚡';
  const title = tm ? `${tm.zh}记忆事件` : '系统事件';
  const ts = ev.ts || Date.now();

  const sec = (i, label, inner) => `
    <section class="d-sec" style="--i:${i}">
      <h4 class="d-label">${label}</h4>
      ${inner}
    </section>`;

  let n = 0;

  const summarySec = sec(n++, '摘要 · SUMMARY',
    `<div class="d-text evd-summary">${esc(ev.summary || ev.type || '(无摘要)')}</div>`);

  const timeSec = sec(n++, '时间 · TIMESTAMP', `
    <div class="evd-time">
      <b>${fmtFull(ts)}</b><em>${fmtRel(ts)}</em>
      <span class="evd-raw-ts">epoch ${esc(String(ts))} ms</span>
    </div>`);

  const data = (ev.data && typeof ev.data === 'object' && Object.keys(ev.data).length)
    ? ev.data : null;
  const payloadSec = sec(n++, '载荷 · PAYLOAD', data
    ? renderPayload(data)
    : `<div class="d-text" style="color:var(--ink-3)">（此事件无附加载荷）</div>`);

  const rawSec = sec(n++, '原始事件 · RAW EVENT',
    `<pre class="evd-pre"><code>${jsonHL(ev)}</code></pre>`);

  return `
    <header class="evd-head drawer-head">
      <div class="dh-top">
        <span class="dh-ico" style="background:${color}">${icon}</span>
        <div>
          <h3>${title}</h3>
          <span class="evd-type">${esc(String(ev.type || 'event'))}</span>
        </div>
        <button class="icon-btn" type="button" data-act="close" aria-label="关闭">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>
        </button>
      </div>
      <div class="drawer-badges">
        <span class="d-badge type" style="--dc:${color}">${icon} ${tm ? tm.zh + '记忆 · ' + tm.en : 'SYSTEM · 系统'}</span>
        ${tierM ? `<span class="d-badge tier">${tierM.en} · ${tierM.zh}档 · ${tierM.heat}</span>` : ''}
        <span class="d-badge tier">TYPE · ${esc(String(ev.type || '—').toUpperCase())}</span>
      </div>
    </header>
    <div class="drawer-body">
      ${summarySec}${timeSec}${payloadSec}${rawSec}
    </div>
    <footer class="drawer-foot">
      <button class="d-action" type="button" data-act="copy">📋 复制事件 JSON</button>
    </footer>
  `;
}

/** 载荷：标量走键值表；长文本 / 对象 / 数组走语法高亮代码块 */
function renderPayload(data) {
  const rows = [];
  const blocks = [];
  for (const [k, v] of Object.entries(data)) {
    const t = typeof v;
    if (t === 'string' && v.length > 90) {
      blocks.push(payloadBlock(k, `<pre class="evd-pre wrap"><code>${esc(v)}</code></pre>`));
    } else if (v === null || t === 'string' || t === 'number' || t === 'boolean') {
      rows.push(`<tr><td>${esc(k)}</td><td>${esc(String(v))}</td></tr>`);
    } else {
      blocks.push(payloadBlock(k, `<pre class="evd-pre"><code>${jsonHL(v)}</code></pre>`));
    }
  }
  const table = rows.length
    ? `<div class="d-kv-wrap"><table class="d-kv">${rows.join('')}</table></div>`
    : '';
  return table + blocks.join('');
}

const payloadBlock = (k, inner) => `
    <div class="evd-block">
      <span class="evd-block-k">${esc(k)}</span>${inner}
    </div>`;

/** JSON 语法高亮（键 / 字符串 / 数字 / 布尔-null 四色，逐 token 转义，防注入） */
function jsonHL(obj) {
  const json = JSON.stringify(obj, null, 2) ?? 'null';
  return json.replace(
    /("(\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g,
    (m) => {
      let cls = 'j-num';
      if (m.startsWith('"')) cls = m.endsWith(':') ? 'j-key' : 'j-str';
      else if (/^(true|false|null)$/.test(m)) cls = 'j-bool';
      return `<span class="${cls}">${esc(m)}</span>`;
    },
  );
}

/* ---------- 交互 ---------- */

function bindEventActions(panel, ev) {
  panel.querySelector('[data-act="close"]')?.addEventListener('click', closeEventDetail);
  panel.querySelector('[data-act="copy"]')?.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(ev, null, 2));
      toast('已复制事件 JSON', 'ok');
    } catch {
      toast('复制失败', 'err');
    }
  });
}
