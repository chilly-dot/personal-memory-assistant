// promo-60.js · Personal Memory 一分钟产品宣传片时间轴引擎
//
// 设计原则：**所有视觉状态都是时间 t 的纯函数** ——
//   播放模式：t 跟随 <audio>.currentTime（与音乐零漂移）
//   渲染模式：?t=<seconds> 定帧渲染（body.render 关闭一切 CSS 动画），
//             供 WebCodecs 逐帧编码后 ffmpeg 合入音轨
// 弹簧动画：闭式阻尼谐振解（确定性的 overshoot），不是 CSS transition
// 节拍：beats.json（BPM 157 · 0.382s/拍 · 窗口起点吸附强拍）

import { createOrbit } from './three-orbit.js';

const DURATION = 60;
const BEAT_FALLBACK = { bpm: 157, beat_period: 60 / 157, window_start: 24.961, beats: Array.from({ length: 158 }, (_, i) => +(i * 60 / 157).toFixed(3)), onsets_in_window: [] };

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

// ---------- 弹簧（闭式解，欠阻尼） ----------
// progress: 0→1，带 ~8% overshoot，~0.55s 收敛
function spring(dt) {
  if (dt <= 0) return 0;
  const zeta = 0.58, wn = 16.5;
  const wd = wn * Math.sqrt(1 - zeta * zeta);
  return 1 - Math.exp(-zeta * wn * dt) * (Math.cos(wd * dt) + (zeta * wn / wd) * Math.sin(wd * dt));
}
const clamp01 = (x) => Math.max(0, Math.min(1, x));
const easeOut = (dt) => 1 - Math.pow(1 - clamp01(dt / 0.6), 3);
const fade = (t, t0, tin, rem, din = 0.4, dout = 0.4) =>
  Math.min(clamp01((t - t0) / tin), clamp01(rem / dout));   // rem = 距场景结束的剩余时长

// setTransform(el, {x,y,scale,rot,opacity}) —— 统一写入
function apply(el, { x = 0, y = 0, scale = 1, rot = 0, opacity = 1, extra = '' } = {}) {
  el.style.transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px) rotate(${rot.toFixed(3)}deg) scale(${scale.toFixed(4)})`;
  el.style.opacity = opacity.toFixed(3);
  if (extra) el.style.cssText += ';' + extra;
}

// ---------- 节拍工具 ----------
let BEAT = BEAT_FALLBACK;
const B = (i) => BEAT.beats[Math.max(0, Math.min(BEAT.beats.length - 1, i))];
// 场景切换吸附到最近 onset（±0.12s 内）——卡点更"咬"音乐
function snap(t) {
  for (const o of BEAT.onsets_in_window ?? BEAT.onsets ?? []) if (Math.abs(o - t) <= 0.12) return o;
  return t;
}

// ---------- 时间轴常量（beat index） ----------
const SC = {
  open: [0, 5], title: [5, 16], problem: [16, 28], ask: [28, 47],
  capture: [47, 64], import: [64, 82], archive: [82, 99], files: [99, 116],
  stars: [116, 130], feats: [130, 143], outro: [143, 157],
};
const b = (name, i = 0) => B(SC[name][0] + i);          // 场景内第 i 拍的秒数
const sceneT0 = (name) => B(SC[name][0]);
const sceneT1 = (name) => B(SC[name][1]);

// 场景可见性
function sceneVisible(name, t) {
  return t >= sceneT0(name) - 0.02 && t < sceneT1(name);
}

// 交互镜头直接跟踪元素的本地边界，避免屏幕坐标与变换后元素脱节。
const clicks = () => [
  { t: snap(b('ask', 8) + 0.05), sel: '#s3-send' },
  { t: snap(b('archive', 13) + 0.05), sel: '#s4-c3' },
  { t: snap(b('files', 12) + 0.05), sel: '#sF-view' },
];
let ORBIT = null;

// ---------- 星空（场景 5） ----------
function buildStarfield() {
  const svg = $('#s5-svg');
  if (!svg || svg.childElementCount) return;
  let seed = 42;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const NS = 'http://www.w3.org/2000/svg';
  const g = document.createElementNS(NS, 'g'); g.id = 'stars';
  for (let i = 0; i < 110; i++) {
    const c = document.createElementNS(NS, 'circle');
    c.setAttribute('cx', (rnd() * 1280).toFixed(1));
    c.setAttribute('cy', (rnd() * 720).toFixed(1));
    c.setAttribute('r', (0.5 + rnd() * 1.3).toFixed(2));
    c.setAttribute('fill', rnd() > 0.82 ? '#FFC45A' : '#E8E4D9');
    c.dataset.ph = (rnd() * 6.28).toFixed(2);
    g.appendChild(c);
  }
  svg.appendChild(g);
  // 轨道环
  const rings = document.createElementNS(NS, 'g'); rings.id = 'rings';
  for (const [rx, ry, op] of [[430, 150, 0.2], [320, 110, 0.28], [540, 190, 0.12]]) {
    const e = document.createElementNS(NS, 'ellipse');
    e.setAttribute('cx', 640); e.setAttribute('cy', 360);
    e.setAttribute('rx', rx); e.setAttribute('ry', ry);
    e.setAttribute('fill', 'none');
    e.setAttribute('stroke', 'rgba(255,196,90,' + op + ')');
    e.setAttribute('stroke-width', '1');
    rings.appendChild(e);
  }
  svg.appendChild(rings);
  // 星云光斑
  const neb = document.createElementNS(NS, 'ellipse');
  neb.id = 'neb';
  neb.setAttribute('cx', 640); neb.setAttribute('cy', 380);
  neb.setAttribute('rx', 460); neb.setAttribute('ry', 240);
  neb.setAttribute('fill', 'url(#nebGrad)');
  const defs = document.createElementNS(NS, 'defs');
  defs.innerHTML = `<radialGradient id="nebGrad"><stop offset="0%" stop-color="rgba(255,181,71,.30)"/>
    <stop offset="55%" stop-color="rgba(255,166,64,.12)"/><stop offset="100%" stop-color="rgba(255,166,64,0)"/></radialGradient>`;
  svg.prepend(defs);
  svg.appendChild(neb);
}

// ---------- 主帧函数：一切状态 = f(t) ----------
function frame(t) {
  const stage = $('#stage');
  $('#progress-fill').style.width = `${(clamp01(t / DURATION) * 100).toFixed(2)}%`;
  const seconds = Math.min(DURATION, Math.max(0, Math.floor(t)));
  $('#timecode').textContent = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
  $('#end-curtain').style.opacity = clamp01((t - (DURATION - 0.52)) / 0.48).toFixed(3);
  // —— 场景开关 ——
  for (const sc of $$('.scene')) {
    sc.style.display = sceneVisible(sc.dataset.scene, t) ? '' : 'none';
  }

  // ThreeUI 轨道球由绝对时间驱动；定帧、播放、导出使用完全相同的姿态。
  if (ORBIT) {
    const poses = {
      open: { x: 0, y: 0, scale: 0.73, opacity: 0.64 },
      title: { x: 2.15, y: 0, scale: 1.05, opacity: 0.52 },
      problem: { x: 0, y: 0, scale: 1.11, opacity: 0.53 },
      ask: { x: 2.35, y: 0.1, scale: 0.85, opacity: 0.26 },
      capture: { x: 0, y: 0, scale: 1.05, opacity: 0.33 },
      import: { x: -2.3, y: 0, scale: 0.93, opacity: 0.34 },
      archive: { x: 0, y: 0, scale: 1.12, opacity: 0.35 },
      files: { x: 2.35, y: 0, scale: 0.95, opacity: 0.30 },
      stars: { x: 0, y: 0, scale: 1.32, opacity: 0.9 },
      feats: { x: -2.3, y: 0.15, scale: 0.94, opacity: 0.48 },
      outro: { x: 0, y: 0, scale: 0.84, opacity: 0.52 },
    };
    const name = Object.keys(SC).find(n => sceneVisible(n, t));
    ORBIT.render(t, poses[name] ?? { opacity: 0 });
  }

  // —— 全局拍点脉冲环（每个整拍一个涟漪） ——
  const ring = $('#pulse-ring');
  const beatPeriod = BEAT.beat_period;
  const tb = t % beatPeriod;                       // 当前拍内相位
  const rp = clamp01(tb / 0.5);
  ring.style.opacity = (0.16 * (1 - rp)).toFixed(3);
  ring.style.transform = `translate(-50%,-50%) scale(${(1 + rp * 26).toFixed(2)})`;

  // —— 开场暖金脉冲，低亮度，不盖住标志与粒子细节 ——
  const flash = t < 0.05 ? 0 : (t < 0.13 ? (t - 0.05) / 0.08 * 0.18 : (t < 0.19 ? (0.19 - t) / 0.06 * 0.18 : 0));
  let flashEl = document.getElementById('flash-marker');
  if (!flashEl) {
    flashEl = document.createElement('div');
    flashEl.id = 'flash-marker';
    flashEl.style.cssText = 'position:absolute;inset:0;background:#ffcd80;pointer-events:none;z-index:3;';
    $('#stage').appendChild(flashEl);
  }
  flashEl.style.opacity = flash.toFixed(3);

  // —— 场景 1：cold open ——
  if (sceneVisible('open', t)) {
    const t0 = b('open', 0) + 0.05;
    apply($('#s1-orb'), { scale: 0.5 + 0.5 * spring(t - t0), opacity: clamp01((t - t0) / 0.25), y: (1 - spring(t - t0)) * 40 });
    apply($('#s1-kicker'), { y: 10 - 10 * spring(t - b('open', 2)), opacity: fade(t, b('open', 2), 0.3, sceneT1('open') - t, 0.3, 0.25) });
    // 每拍 orb 轻微脉冲
    const kick = Math.exp(-tb * 9) * 0.10;
    $('#s1-orb .orb').style.transform = `scale(${1 + kick})`;
  }

  // —— 场景 2：title ——
  if (sceneVisible('title', t)) {
    $$('#s2-title .el').forEach((w, i) => {
      const t0 = b('title', i * 2) + 0.03;
      const p = spring(t - t0);
      apply(w, { y: (1 - p) * 70, scale: 0.6 + 0.4 * p, opacity: clamp01((t - t0) / 0.2) });
    });
    apply($('#s2-sub'), { y: 14 - 14 * spring(t - b('title', 7)), opacity: fade(t, b('title', 7), 0.35, sceneT1('title') - t, 0.3, 0.3) });
  }

  // —— Scene 3: 一个人的细节 ——
  if (sceneVisible('problem', t)) {
    const t0 = sceneT0('problem');
    ['#sP-t1', '#sP-t2', '#sP-t3', '#sP-t4'].forEach((sel, i) => {
      const at = t0 + 0.22 + i * 0.44;
      const p = spring(t - at);
      apply($(sel), { y: (1 - p) * (i % 2 ? -28 : 28), scale: 0.82 + 0.18 * p,
        opacity: fade(t, at, 0.22, sceneT1('problem') - t, 0.2, 0.35) });
    });
    const at = b('problem', 3);
    apply($('#sP-line'), { y: (1 - spring(t - at)) * 35,
      opacity: fade(t, at, 0.35, sceneT1('problem') - t, 0.3, 0.35) });
  }

  // —— 场景 3：ask ——
  if (sceneVisible('ask', t)) {
    const card = $('#s3-card');
    const cp = spring(t - b('ask', 0));
    apply(card, { y: (1 - cp) * 60, scale: 0.92 + 0.08 * cp, opacity: fade(t, b('ask', 0), 0.2, sceneT1('ask') - t, 0.25, 0.35) });
    card.style.transform = `perspective(1100px) translateY(${((1 - cp) * 60).toFixed(2)}px) rotateX(${((1 - cp) * 9).toFixed(2)}deg) scale(${(0.92 + 0.08 * cp).toFixed(4)})`;
    // 打字机
    const typeStart = b('ask', 1) + 0.25;
    const cps = 12.5;
    const nChars = Math.max(0, Math.floor((t - typeStart) * cps));
    $('#s3-type').textContent = 'What honors have I won?'.slice(0, nChars);
    $('#s3-caret').style.opacity = (Math.floor(t * 2.6) % 2) ? '0' : '1';
    // 发送按钮点击反馈
    const clickT = clicks()[0].t;
    const kick = t >= clickT ? Math.exp(-(t - clickT) * 10) * 0.22 : 0;
    $('#s3-send').style.transform = `scale(${1 - kick})`;
    // 答案卡 + 行级级联
    const a0 = b('ask', 9);
    apply($('#s3-answer'), { y: (1 - spring(t - a0)) * 36, opacity: clamp01((t - a0) / 0.25) });
    $$('#s3-answer [data-row]').forEach((r, i) => {
      const rt = a0 + 0.45 + i * 0.42;
      const p = spring(t - rt);
      apply(r, { x: (1 - p) * 26, opacity: clamp01((t - rt) / 0.18) });
    });
  }

  // —— Scene 5: 手动建档与聊天自动记忆 ——
  if (sceneVisible('capture', t)) {
    const end = sceneT1('capture') - t;
    const headAt = b('capture', 0);
    apply($('#sC-head'), { y: (1 - spring(t - headAt)) * 34,
      opacity: fade(t, headAt, 0.28, end, 0.25, 0.38) });
    [['#sC-manual', 2, -1], ['#sC-auto', 7, 1]].forEach(([sel, beat, dir]) => {
      const at = b('capture', beat);
      const p = spring(t - at);
      apply($(sel), { x: (1 - p) * dir * 65, y: (1 - p) * 28,
        opacity: fade(t, at, 0.22, end, 0.22, 0.35) });
      $(sel).style.transform = `translate(${((1 - p) * dir * 65).toFixed(2)}px,${((1 - p) * 28).toFixed(2)}px) rotateY(${((1 - p) * dir * -12).toFixed(2)}deg)`;
    });
    apply($('#sC-manual .saved-pill'), { y: (1 - spring(t - b('capture', 5))) * 16,
      opacity: clamp01((t - b('capture', 5)) / 0.22) });
    apply($('#sC-auto .saved-pill'), { y: (1 - spring(t - b('capture', 9))) * 16,
      opacity: clamp01((t - b('capture', 9)) / 0.22) });
  }

  // —— Scene 6: 文档导入、预览和保存 ——
  if (sceneVisible('import', t)) {
    const end = sceneT1('import') - t;
    const at = sceneT0('import');
    apply($('#sI-kicker'), { y: (1 - spring(t - at)) * 18,
      opacity: fade(t, at, 0.24, end, 0.2, 0.3) });
    apply($('#sI-head'), { y: (1 - spring(t - b('import', 2))) * 32,
      opacity: fade(t, b('import', 2), 0.26, end, 0.22, 0.3) });
    const boardAt = b('import', 4);
    apply($('#sI-board'), { y: (1 - spring(t - boardAt)) * 46,
      opacity: fade(t, boardAt, 0.25, end, 0.2, 0.3) });
    $$('[data-import-file]').forEach((el, i) => {
      const it = b('import', 5) + i * 0.34;
      apply(el, { x: (1 - spring(t - it)) * -24, opacity: clamp01((t - it) / 0.22) });
    });
    apply($('#sI-arrow'), { scale: 0.75 + 0.25 * spring(t - b('import', 8)),
      opacity: clamp01((t - b('import', 8)) / 0.2) });
    $$('[data-draft]').forEach((el, i) => {
      const it = b('import', 9) + i * 0.38;
      apply(el, { x: (1 - spring(t - it)) * 24, opacity: clamp01((t - it) / 0.22) });
    });
    apply($('#sI-caption'), { y: (1 - spring(t - b('import', 12))) * 14,
      opacity: fade(t, b('import', 12), 0.24, end, 0.2, 0.3) });
  }

  // —— Scene 7: 档案卡墙 ——
  if (sceneVisible('archive', t)) {
    const t0 = b('archive', 0);
    apply($('#s4-wall'), { y: (1 - spring(t - t0)) * 50, opacity: fade(t, t0, 0.2, sceneT1('archive') - t, 0.25, 0.35) });
    ['#s4-c1', '#s4-c2', '#s4-c3'].forEach((sel, i) => {
      const ct = t0 + 0.35 + i * 0.38;
      const p = spring(t - ct);
      apply($(sel), { y: (1 - p) * 56, scale: 0.85 + 0.15 * p, opacity: clamp01((t - ct) / 0.2) });
      $(sel).style.transform = `translateY(${((1 - p) * 56).toFixed(2)}px) rotateY(${((1 - p) * 18 + [-7, 0, 7][i]).toFixed(2)}deg) scale(${(0.85 + 0.15 * p).toFixed(4)})`;
    });
    // 点击 CERTIFICATES 卡：弹起 + 光晕
    const clickT = clicks()[1].t;
    const kick = t >= clickT ? spring(t - clickT) * Math.exp(-(t - clickT) * 1.7) : 0;
    const c3 = $('#s4-c3');
    const settle = spring(t - (t0 + 0.35 + 2 * 0.38));
    c3.style.transform = `translateY(${((1 - settle) * 56 - 26 * kick).toFixed(2)}px) rotateY(${((1 - settle) * 18 + 7 - 7 * kick).toFixed(2)}deg) scale(${(0.85 + 0.15 * settle + 0.07 * kick).toFixed(4)})`;
    c3.style.boxShadow = `0 ${(24 + 30 * kick).toFixed(0)}px ${70}px rgba(255,169,54,${(0.18 + 0.3 * kick).toFixed(2)})`;
  }

  // —— Scene 8: 从聊天找回附件原件 ——
  if (sceneVisible('files', t)) {
    const end = sceneT1('files') - t;
    const at = sceneT0('files');
    apply($('#sF-kicker'), { y: (1 - spring(t - at)) * 18,
      opacity: fade(t, at, 0.22, end, 0.2, 0.3) });
    apply($('#sF-head'), { y: (1 - spring(t - b('files', 2))) * 28,
      opacity: fade(t, b('files', 2), 0.25, end, 0.2, 0.3) });
    const panelAt = b('files', 3);
    apply($('#sF-panel'), { y: (1 - spring(t - panelAt)) * 45,
      opacity: fade(t, panelAt, 0.25, end, 0.2, 0.3) });
    const qAt = b('files', 4);
    apply($('#sF-question'), { x: (1 - spring(t - qAt)) * 50,
      opacity: clamp01((t - qAt) / 0.2) });
    const aAt = b('files', 7);
    apply($('#sF-answer'), { x: (1 - spring(t - aAt)) * -45,
      opacity: clamp01((t - aAt) / 0.22) });
    const fileAt = b('files', 8);
    apply($('#sF-attachment'), { y: (1 - spring(t - fileAt)) * 24,
      opacity: clamp01((t - fileAt) / 0.22) });
    const clickT = clicks()[2].t;
    const kick = t >= clickT ? Math.exp(-(t - clickT) * 11) * 0.12 : 0;
    $('#sF-view').style.transform = `scale(${(1 - kick).toFixed(4)})`;
  }

  // —— Scene 9: 星空标语 ——
  if (sceneVisible('stars', t)) {
    buildStarfield();
    const t0 = sceneT0('stars');
    const svg = $('#s5-svg');
    svg.style.opacity = fade(t, t0, 0.5, sceneT1('stars') - t, 0.4, 0.4);
    // 旋转轨道环 + 星星闪烁 + 星云漂移
    const rings = svg.querySelector('#rings');
    if (rings) rings.setAttribute('transform', `rotate(${(t * 7).toFixed(2)} 640 360)`);
    svg.querySelectorAll('#stars circle').forEach(c => {
      c.style.opacity = (0.35 + 0.65 * Math.abs(Math.sin(t * 1.8 + parseFloat(c.dataset.ph || 0)))).toFixed(3);
    });
    const neb = svg.querySelector('#neb');
    if (neb) neb.setAttribute('transform', `translate(${(Math.sin(t * 0.9) * 30).toFixed(1)} ${(Math.cos(t * 0.7) * 18).toFixed(1)})`);
    const l0 = b('stars', 2);
    apply($('#s5-line'), { y: (1 - spring(t - l0)) * 46, opacity: fade(t, l0, 0.25, sceneT1('stars') - t, 0.3, 0.3) });
  }

  // —— 场景 6：features ——
  if (sceneVisible('feats', t)) {
    apply($('#s6-k'), { y: (1 - spring(t - b('feats', 0))) * 30, opacity: fade(t, b('feats', 0), 0.25, sceneT1('feats') - t, 0.3, 0.3) });
    $$('[data-chip]').forEach((c, i) => {
      const ct = b('feats', 1) + i * 0.36;
      const p = spring(t - ct);
      apply(c, { y: (1 - p) * 40, scale: 0.8 + 0.2 * p, opacity: clamp01((t - ct) / 0.18) });
    });
  }

  // —— 场景 7：outro ——
  if (sceneVisible('outro', t)) {
    const t0 = b('outro', 0);
    const p = spring(t - t0);
    // 收尾两拍：整体脉冲后渐隐
    const endT = sceneT1('outro');
    const fadeOut = clamp01((endT - 0.10 - t) / 0.36);
    const finalKick = t >= endT - 1.15 ? Math.exp(-(t - (endT - 1.15)) * 6) * 0.05 : 0;
    apply($('#s7-wrap'), { scale: (0.9 + 0.1 * p) * (1 + finalKick), y: (1 - p) * 44, opacity: fade(t, t0, 0.25, endT - t, 0.3, 0.5) * fadeOut });
    apply($('#s7-line'), { scale: clamp01(spring(t - b('outro', 2))), opacity: clamp01((t - b('outro', 2)) / 0.2) });
  }

  // 聚焦光环：每帧从目标真实边界计算位置，卡片缩放时也保持对齐。
  const focus = $('#focus-ring');
  const active = clicks().find(c => t >= c.t - 0.58 && t < c.t + 0.94);
  if (active) {
    const r = $(active.sel).getBoundingClientRect();
    const s = stage.getBoundingClientRect();
    const pad = active.sel === '#s4-c3' ? 10 : 7;
    focus.style.left = `${(r.left - s.left - pad).toFixed(2)}px`;
    focus.style.top = `${(r.top - s.top - pad).toFixed(2)}px`;
    focus.style.width = `${(r.width + 2 * pad).toFixed(2)}px`;
    focus.style.height = `${(r.height + 2 * pad).toFixed(2)}px`;
    focus.style.borderRadius = active.sel === '#s4-c3' ? '24px' : (active.sel === '#sF-view' ? '13px' : '17px');
    focus.style.opacity = (Math.min(1, (t - active.t + 0.58) / 0.22) * clamp01((active.t + 0.94 - t) / 0.28)).toFixed(3);
  } else focus.style.opacity = '0';
  // 点击涟漪
  $$('.ripple').forEach(r => r.remove());
  for (const c of clicks()) {
    const dt = t - c.t;
    if (dt < 0 || dt > 0.6) continue;
    const p = clamp01(dt / 0.6);
    const box = $(c.sel).getBoundingClientRect();
    const stageBox = stage.getBoundingClientRect();
    const el = { x: box.left - stageBox.left + box.width / 2, y: box.top - stageBox.top + box.height / 2 };
    const r = document.createElement('div');
    r.className = 'ripple';
    const size = 12 + p * 90;
    r.style.cssText = `left:${el.x - size / 2}px; top:${el.y - size / 2}px; width:${size}px; height:${size}px; opacity:${(0.85 * (1 - p)).toFixed(2)};`;
    $('#stage').appendChild(r);
  }
}

// ---------- 启动 ----------
const qs = new URLSearchParams(location.search);
const renderT = qs.get('t');
if (renderT !== null) {
  document.body.classList.add('render');
  init(renderT === '' ? 0 : parseFloat(renderT));
} else {
  init(null);
}

async function init(renderT) {
  try {
    BEAT = await fetch('./beats-60.json').then(r => r.json());
  } catch { /* 用 fallback */ }
  try {
    ORBIT = createOrbit($('#three-orbit'));
  } catch (error) {
    console.warn('[promo] 3D 初始化失败，使用 2D 后备画面:', error);
  }
  if (renderT !== null) {
    document.getElementById('play-overlay')?.remove();
    window.__seek = (t) => frame(t);
    // 重绘心跳：保持合成器出帧，否则静态页面的截图会等不到新帧而超时
    (function kick() {
      const k = document.getElementById('kf');
      if (k) k.style.opacity = (0.005 + Math.random() * 0.01).toFixed(4);
      requestAnimationFrame(kick);
    })();
    frame(renderT);
    window.__promoReady = true;
    return;
  }
  // 播放模式（?autostart=1 可跳过遮罩；音轨可用时以音轨时钟驱动）
  const overlay = $('#play-overlay');
  const audio = $('#promo-audio');
  const run = () => {
    overlay.remove();
    let audioStarted = false;
    if (!new URLSearchParams(location.search).has('mute')) {
      audio.currentTime = BEAT.window_start;
      audio.play().then(() => { audioStarted = true; }).catch(() => {});
    }
    let t0 = null;
    const tick = (now) => {
      if (t0 === null) t0 = now;
      const t = audioStarted ? audio.currentTime - BEAT.window_start : (now - t0) / 1000;
      frame(Math.max(0, t));
      if (t < DURATION + 0.4) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  if (new URLSearchParams(location.search).has('autostart')) {
    // 录制流程用：页面就位后由外部调用 window.__go() 启动（录制期间不能有导航）
    overlay.remove();
    window.__go = run;
  } else {
    overlay.addEventListener('click', run);
  }
  window.__promoReady = true;
}

// =====================================================================
// ?encode=1 · 浏览器内逐帧编码 MP4（WebCodecs + mp4-muxer）
// 原理：WebGL canvas 单独绘入 2D canvas；DOM 克隆序列化为透明 SVG foreignObject
//       后叠加 → VideoFrame → AVC 编码 → muxer。
//       纯 CSS/SVG/文本内容，无跨域资源，栅格化无污染。
// 用法：?encode=1 → __encodeInit() → __encodeChunk(start,end)*N → __encodeFinish()
// =====================================================================
let ENC = null;

window.__encodeInit = async function (fps = 30) {
  if (!window.Mp4Muxer) throw new Error('mp4-muxer 未加载');
  if (!('VideoEncoder' in window)) throw new Error('WebCodecs 不可用');
  const canvas = document.createElement('canvas');
  canvas.width = 1280; canvas.height = 720;
  const ctx = canvas.getContext('2d', { alpha: false });
  const { Muxer, ArrayBufferTarget } = window.Mp4Muxer;
  const target = new ArrayBufferTarget();
  const muxer = new Muxer({ target, video: { codec: 'avc', width: 1280, height: 720, frameRate: fps }, fastStart: 'in-memory' });
  const encoder = new VideoEncoder({
    output: (chunk, meta) => muxer.addVideoChunk(chunk, meta),
    error: (e) => { ENC.error = String(e); },
  });
  encoder.configure({ codec: 'avc1.42001f', width: 1280, height: 720, bitrate: 8_000_000, framerate: fps });
  ENC = { canvas, ctx, muxer, encoder, target, fps, frameIdx: 0, error: null };
  return 'ok';
};

window.__encodeChunk = async function (startFrame, endFrame) {
  if (!ENC) throw new Error('encoder 未初始化');
  for (let i = startFrame; i < endFrame; i++) {
    const t = i / ENC.fps;
    frame(t);
    const stage = document.getElementById('stage');
    const clone = stage.cloneNode(true);
    clone.querySelectorAll('audio, #kf, #three-orbit').forEach(n => n.remove());
    clone.style.cssText += ';width:1280px;height:720px;background:transparent!important;';
    const styleEl = document.createElement('style');
    styleEl.textContent = document.querySelector('style').textContent +
      `\n#stage{width:1280px!important;height:720px!important;position:relative!important;}
       *{animation:none!important;transition:none!important;}
       #play-overlay{display:none!important;}`;
    const wrap = document.createElement('div');
    wrap.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
    wrap.appendChild(styleEl);
    wrap.appendChild(clone);
    const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><foreignObject width="100%" height="100%">${new XMLSerializer().serializeToString(wrap)}</foreignObject></svg>`;
    const img = new Image();
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);
    await img.decode();
    const bg = ENC.ctx.createRadialGradient(640, 90, 0, 640, 360, 920);
    bg.addColorStop(0, '#171416'); bg.addColorStop(0.55, '#0a090c'); bg.addColorStop(1, '#030304');
    ENC.ctx.fillStyle = bg;
    ENC.ctx.fillRect(0, 0, 1280, 720);
    const orbitCanvas = $('#three-orbit');
    if (ORBIT && orbitCanvas) {
      ENC.ctx.save();
      ENC.ctx.globalAlpha = parseFloat(orbitCanvas.style.opacity || '1');
      ENC.ctx.drawImage(orbitCanvas, 0, 0, 1280, 720);
      ENC.ctx.restore();
    }
    ENC.ctx.drawImage(img, 0, 0, 1280, 720);
    const vf = new VideoFrame(ENC.canvas, { timestamp: Math.round(i * 1e6 / ENC.fps), duration: Math.round(1e6 / ENC.fps) });
    ENC.encoder.encode(vf, { keyFrame: i % 90 === 0 });
    vf.close();
    while (ENC.encoder.encodeQueueSize > 8) await new Promise(resolve => setTimeout(resolve, 1));
    ENC.frameIdx = i + 1;
  }
  return { encoded: ENC.frameIdx, error: ENC.error };
};

window.__encodeFinish = async function () {
  await ENC.encoder.flush();
  ENC.muxer.finalize();
  const { buffer } = ENC.target;
  const bytes = new Uint8Array(buffer);
  // 分块 base64 挂到 window 上，由外部逐块取回
  const CHUNK = 1 << 20;
  window.__b64chunks = [];
  for (let i = 0; i < bytes.length; i += CHUNK) {
    let bin = '';
    for (let j = i; j < Math.min(i + CHUNK, bytes.length); j += 0x8000) {
      bin += String.fromCharCode.apply(null, bytes.subarray(j, Math.min(j + 0x8000, bytes.length)));
    }
    window.__b64chunks.push(btoa(bin));
  }
  window.__b64ptr = 0;
  return { bytes: bytes.length, chunks: window.__b64chunks.length, error: ENC.error };
};

window.__takeChunk = function () {
  if (window.__b64ptr >= window.__b64chunks.length) return null;
  return window.__b64chunks[window.__b64ptr++];
};
