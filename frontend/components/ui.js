// ui.js：共享工具（HTML 转义 / toast / 时间格式化 / 类别元信息）

export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[c]);
}

/** 右下角 toast。kind: '' | 'ok' | 'err' | 'warn' */
export const toastLifetime=kind=>kind==='err'?0:kind==='warn'?7000:2400;
export function toast(text, kind = '', options = {}) {
  const root = document.getElementById('toast-root');
  if (!root) { console.log('[toast]', text); return; }
  const el = document.createElement('div');
  el.className = 'toast' + (kind ? ' ' + kind : '');
  el.setAttribute('role',kind==='err'?'alert':'status');
  const message=document.createElement('span');message.textContent=text;el.append(message);
  const dismiss=()=>{el.classList.add('out');setTimeout(()=>el.remove(),320);};
  if(options.action){const action=document.createElement('button');action.type='button';action.textContent=options.label||'重试';action.onclick=options.action;el.append(action);}
  const close=document.createElement('button');close.type='button';close.textContent='×';close.setAttribute('aria-label','关闭提示');close.onclick=dismiss;el.append(close);
  root.appendChild(el);
  const lifetime=options.duration??toastLifetime(kind);if(lifetime)setTimeout(dismiss,lifetime);
}

const pad = n => String(n).padStart(2, '0');

/** HH:MM:SS */
export function fmtClock(d = new Date()) {
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** 2026-07-30 14:22:31 */
export function fmtFull(ms) {
  const d = new Date(ms);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** 相对时间：刚刚 / n 分钟前 / n 小时前 / n 天前 */
export function fmtRel(ms) {
  if (!ms) return '—';
  const diff = Date.now() - ms;
  if (diff < 45e3) return '刚刚';
  if (diff < 36e5) return `${Math.round(diff / 6e4)} 分钟前`;
  if (diff < 864e5) return `${Math.round(diff / 36e5)} 小时前`;
  return `${Math.round(diff / 864e5)} 天前`;
}

/** 仅时间 14:22 */
export function fmtHM(ms) {
  const d = new Date(ms);
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** 引擎三档记忆的展示元信息 */
export const TYPE_META = {
  working:  { zh: '工作', en: 'WORKING',  icon: '💬', color: '#f5b301' },
  episodic: { zh: '情景', en: 'EPISODIC', icon: '🕒', color: '#ffa45e' },
  semantic: { zh: '档案', en: 'ARCHIVE',  icon: '💎', color: '#c2a06b' },
};

/** 引擎三档（event-stream 详情面板仍在用） */
export const TIER_META = {
  short: { zh: '短期', en: 'SHORT', heat: '热' },
  mid:   { zh: '中期', en: 'MID',   heat: '温' },
  long:  { zh: '长期', en: 'LONG',  heat: '持久' },
};

/** 档案类别（semantic 条目的领域分类） */
export const CATEGORY_META = {  info:       { zh: '个人信息', icon: '🪪', color: '#c2a06b' },
  honor:      { zh: '荣誉奖项', icon: '🏆', color: '#d9a02f' },
  project:    { zh: '项目经历', icon: '📁', color: '#ffa45e' },
  work:       { zh: '工作经历', icon: '💼', color: '#ee8540' },
  skill:      { zh: '技能证书', icon: '🎓', color: '#7fae8d' },
  preference: { zh: '偏好习惯', icon: '❤️', color: '#f2884b' },
  other:      { zh: '未分类',     icon: '📌', color: '#a8936c' },
};

export const CATEGORIES = ['info', 'honor', 'project', 'work', 'skill', 'preference', 'other'];

export async function loadCategories() {
  const response = await fetch('/api/memory/categories');
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || '读取分类失败');
  for (const key of Object.keys(CATEGORY_META)) delete CATEGORY_META[key];
  CATEGORIES.splice(0, CATEGORIES.length);
  for (const row of data.categories) {
    CATEGORIES.push(row.id);
    CATEGORY_META[row.id] = { zh: row.name, icon: row.icon, color: row.color, fixed: row.fixed };
  }
  window.dispatchEvent(new Event('memory-categories-loaded'));
  return data.categories;
}

export function categoryOptions(selected = 'other') {
  if (!CATEGORIES.includes(selected)) selected = 'other';
  return CATEGORIES.map(c => `<option value="${esc(c)}" ${c === selected ? 'selected' : ''}>${esc(CATEGORY_META[c].icon)} ${esc(CATEGORY_META[c].zh)}</option>`).join('');
}

export const SOURCE_META = {
  manual: { zh: '手动录入', icon: '✍️' },
  chat:   { zh: '聊天提取', icon: '💬' },
  'auto-semantic': { zh: '自主记忆', icon: '💭' },
  import: { zh: '文档导入', icon: '📥' },
};

/** 附件图标：按扩展名/类型挑 emoji */
export function fileIcon(filename = '', mime = '') {
  const n = filename.toLowerCase();
  if (mime.startsWith('image/') || /\.(png|jpe?g|gif|webp|bmp|svg)$/.test(n)) return '🖼️';
  if (n.endsWith('.pdf')) return '📕';
  if (/\.(docx?|wps)$/.test(n)) return '📘';
  if (/\.(xlsx?|csv)$/.test(n)) return '📊';
  if (/\.(pptx?)$/.test(n)) return '📙';
  if (/\.(zip|rar|7z|tar|gz|tgz|bz2|xz|zst)$/.test(n)) return '🗜️';
  return '📄';
}

/** 字节数可读化 */
export function fmtSize(bytes = 0) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
