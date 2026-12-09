// status-bar.js：顶栏状态胶囊（LLM / Embedding / SSE）+ 大屏时钟。
// 配置存在不代表模型在线；SSE状态只来自实际连接事件。

import { esc, fmtClock } from './ui.js';
let currentSettings = null;
let refreshTimer;
const updateStream = () => {
  const bar = document.getElementById('status-bar');
  if (bar && currentSettings) bar.innerHTML = renderPills(currentSettings, window.pmEventStreamState);
};

export function initStatusBar() {
  clearInterval(refreshTimer);
  window.removeEventListener('pm-stream-state', updateStream);
  window.addEventListener('pm-stream-state', updateStream);
  document.getElementById('status-bar')?.addEventListener('click',event=>{if(event.target.closest('[data-setup]')){window.switchView?.('settings');document.querySelector('[data-sblock=api]')?.click();}});
  refresh();
  refreshTimer = setInterval(refresh, 5000);
}

export function initClock() {
  const time = document.getElementById('clock-time');
  const date = document.getElementById('clock-date');
  const week = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  function tick() {
    const d = new Date();
    if (time) time.textContent = fmtClock(d);
    if (date) date.textContent = `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日 · ${week[d.getDay()]}`;
    tickAnalog(d);
  }
  tick();
  setInterval(tick, 1000);
}

/** 模拟钟表：时分秒指针随真实时间转动 */
function tickAnalog(d) {
  const h = document.getElementById('ac-hour');
  const m = document.getElementById('ac-minute');
  const sec = document.getElementById('ac-second');
  if (!h || !m || !sec) return;
  const ms = d.getMilliseconds() / 1000;
  const s = d.getSeconds() + ms;
  const mi = d.getMinutes() + s / 60;
  const hr = (d.getHours() % 12) + mi / 60;
  h.style.transform = `rotate(${hr * 30}deg)`;
  m.style.transform = `rotate(${mi * 6}deg)`;
  sec.style.transform = `rotate(${s * 6}deg)`;
}

async function refresh() {
  const bar = document.getElementById('status-bar');
  if (!bar) return;
  try {
    const response = await fetch('/api/settings');
    if (!response.ok) throw new Error('Settings unavailable');
    currentSettings = await response.json();
    bar.innerHTML = renderPills(currentSettings, window.pmEventStreamState);
  } catch (e) {
    currentSettings = null;
    bar.innerHTML = '<span class="status-pill err"><span class="dot pulse"></span>状态读取失败</span>';
  }
}

export function renderPills(s, streamState = 'connecting') {
  const llm = s.llm || {};
  const emb = s.embedding || {};

  const llmPill = llm.api_key && llm.base_url && llm.model
    ? `<button type="button" class="status-pill ok" data-setup title="文字模型 ${esc(llm.model)} 已配置，当前联通状态需测试确认；点击打开设置">
        <span class="dot"></span><span class="status-full">AI 已配置</span><span class="status-short">AI 已配置</span>
      </button>`
    : `<button type="button" class="status-pill warn" data-setup title="请在设置中配置文字模型（LLM）；手动记忆、待办与饮食仍可使用">
        <span class="dot pulse"></span>AI 待配置
      </button>`;

  const embPill = emb.provider === 'local-e5'
    ? '<span class="status-pill ok" title="已选择本地CPU检索；模型就绪和索引覆盖请在设置中查看"><span class="dot"></span>本地检索模式</span>'
    : emb.api_key && emb.base_url && emb.model
    ? `<span class="status-pill ok" title="嵌入模型已配置，索引覆盖和联通状态请在设置中查看"><span class="dot"></span><span class="status-full">语义检索已配置</span><span class="status-short">语义检索已配置</span></span>`
    : `<span class="status-pill warn" title="未配置嵌入模型，使用本地关键词检索"><span class="dot"></span><span class="status-full">本地关键词检索</span><span class="status-short">关键词检索</span></span>`;

  const stream = {connected: '实时更新已连接', reconnecting: '实时更新重连中', closed: '实时更新未连接', connecting: '实时更新连接中'};
  return llmPill + embPill + `<span title="SSE 实时更新通道，独立于模型接口联通状态" class="status-pill ${streamState === 'connected' ? 'ok' : 'warn'}"><span class="dot"></span>${stream[streamState] || stream.connecting}</span>`;
}
