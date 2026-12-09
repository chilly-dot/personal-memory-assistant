// dolly.js ·《Dolly 的一年 · 贴纸大作战》时间轴引擎
// 所有视觉状态 = f(t) 纯函数 · BPM 120（0.5s/拍 · 2s/小节）
// ?t=<秒> 定帧渲染 · ?autostart=1 播放 · ?encode=1 WebCodecs 编码 + 自动上传

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const clamp01 = (x) => Math.max(0, Math.min(1, x));
const BEAT = 0.5, BAR = 2.0;
const B = (bar, beat = 0) => (bar - 1) * BAR + beat * BEAT;   // bar 从 1 起

// 闭式弹簧（欠阻尼）
function spring(dt) {
  if (dt <= 0) return 0;
  const zeta = 0.55, wn = 15;
  const wd = wn * Math.sqrt(1 - zeta * zeta);
  return 1 - Math.exp(-zeta * wn * dt) * (Math.cos(wd * dt) + (zeta * wn / wd) * Math.sin(wd * dt));
}
const easeOut = (dt) => 1 - Math.pow(1 - clamp01(dt / 0.5), 3);
function apply(el, { x = 0, y = 0, sx = 1, sy = 1, rot = 0, opacity = 1 } = {}) {
  el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${rot.toFixed(2)}deg) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
  el.style.opacity = opacity.toFixed(3);
}

// ---------- 阿记仓鼠 ----------
function buildHamster() {
  const host = $('#hamster');
  host.innerHTML = `
  <svg id="hm" width="360" height="360" viewBox="0 0 200 200" style="position:absolute; overflow:visible;">
    <g id="hm-root" stroke="#5a4632" stroke-width="4" stroke-linecap="round" fill="#FFE9C7">
      <path id="hm-ahoge" d="M100 26 q-3 -12 4 -18 M100 26 q3 -12 -2 -16 M100 26 q8 -8 14 -8" fill="none"/>
      <circle id="hm-earL" cx="72" cy="66" r="16" /><circle id="hm-earR" cx="128" cy="66" r="16"/>
      <circle cx="72" cy="66" r="8" fill="#FFC48A" stroke="none"/><circle cx="128" cy="66" r="8" fill="#FFC48A" stroke="none"/>
      <ellipse id="hm-body" cx="100" cy="120" rx="58" ry="52"/>
      <ellipse cx="82" cy="118" rx="8" ry="12" fill="#FFC48A" stroke="none"/>
      <ellipse cx="118" cy="118" rx="8" ry="12" fill="#FFC48A" stroke="none"/>
      <ellipse cx="72" cy="122" rx="9" ry="6" fill="#FF9FB0" stroke="none" opacity=".7"/>
      <ellipse cx="128" cy="122" rx="9" ry="6" fill="#FF9FB0" stroke="none" opacity=".7"/>
      <g id="hm-face">
        <circle id="hm-eyeL" cx="86" cy="104" r="5" fill="#5a4632" stroke="none"/>
        <circle id="hm-eyeR" cx="114" cy="104" r="5" fill="#5a4632" stroke="none"/>
        <path id="hm-mouth" d="M94 114 q6 6 12 0" fill="none"/>
      </g>
      <g id="hm-armL"><ellipse cx="52" cy="128" rx="12" ry="18"/></g>
      <g id="hm-armR"><ellipse cx="148" cy="128" rx="12" ry="18"/></g>
    </g>
  </svg>`;
  return {
    root: $('#hm'), body: $('#hm-body'), face: $('#hm-face'),
    earL: $('#hm-earL'), earR: $('#hm-earR'),
    eyeL: $('#hm-eyeL'), eyeR: $('#hm-eyeR'),
    armL: $('#hm-armL'), armR: $('#hm-armR'), ahoge: $('#hm-ahoge'),
  };
}
let HM;

// 阿记姿态（每个场景每帧调用）
function hamsterPose(t, { x, y, scale = 1, armL = 0, armR = 0, squash = 1, buried = false, holdBook = false } = {}) {
  if (!HM) return;
  const bob = Math.sin(t * 3.1) * 5;
  const blink = (Math.sin(t * 1.7) > 0.985) ? 0.12 : 1;   // 偶发眨眼
  HM.root.setAttribute('transform',
    `translate(${(x - 180).toFixed(1)}, ${(y - 180 + bob).toFixed(1)}) scale(${(scale).toFixed(3)})`);
  if (buried) {
    // 被埋：只露呆毛 + 头顶一点
    HM.body.setAttribute('ry', '10');
    HM.root.setAttribute('transform', `translate(${(x - 180).toFixed(1)}, ${(y + 44).toFixed(1)}) scale(${scale})`);
    HM.face.setAttribute('opacity', '0');
    HM.armL.setAttribute('opacity', '0'); HM.armR.setAttribute('opacity', '0');
    HM.earL.setAttribute('opacity', '0'); HM.earR.setAttribute('opacity', '0');
    HM.ahoge.setAttribute('opacity', '1');
    return;
  }
  HM.body.setAttribute('ry', '52');
  HM.face.setAttribute('opacity', '1');
  HM.earL.setAttribute('opacity', '1'); HM.earR.setAttribute('opacity', '1');
  HM.ahoge.setAttribute('opacity', '1');
  HM.armL.setAttribute('opacity', '1'); HM.armR.setAttribute('opacity', '1');
  HM.eyeL.setAttribute('ry', String(5 * blink)); HM.eyeR.setAttribute('ry', String(5 * blink));
  HM.armL.setAttribute('transform', `rotate(${armL} 52 128)`);
  HM.armR.setAttribute('transform', `rotate(${armR} 148 128)`);
}

// ---------- 贴纸定义 ----------
// 荣誉贴纸（落点 = 左页 HONORS 栏 5 个槽位，stage 坐标）
const HONOR_STICKERS = [
  { slam: 6.0,  x: 560,  y: 400, label: 'MathorCup · 全国二等奖', color: '#FFB547' },
  { slam: 7.0,  x: 470,  y: 520, label: '蓝桥杯 · 省级二等奖', color: '#7FBF9E' },
  { slam: 8.0,  x: 620,  y: 610, label: '数模竞赛 · 省二等奖', color: '#FF8FA5' },
  { slam: 9.0,  x: 480,  y: 700, label: '生物工程竞赛 · 国赛三等奖', color: '#9FD8CB' },
  { slam: 10.0, x: 700,  y: 720, label: '数据分析竞赛 · 国赛一等奖', color: '#FFD98A' },
];
// 项目贴纸（右页 3 槽）
const PROJECT_STICKERS = [
  { flip: 14.0, stamp: 15.0, x: 1280, y: 300, title: '光子技术实验室', sub: '2023 → 至今 · 科研' },
  { flip: 15.0, stamp: 16.0, x: 1280, y: 500, title: '国家级大创项目', sub: '2024 → 2025 · 成员' },
  { flip: 16.0, stamp: 17.0, x: 1280, y: 700, title: 'SCI 论文一作', sub: '2024 → 2025 · 共一' },
];
// 徽章
const BADGES = [
  { pop: 21.5, x: 1250, y: 430, label: 'CET-6' },
  { pop: 22.0, x: 1390, y: 430, label: 'CET-4' },
  { pop: 22.5, x: 1320, y: 560, label: '计算机二级' },
];
// 贴纸雨（固定种子随机）
const STORM = (() => {
  let seed = 20260401;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  return Array.from({ length: 14 }, (_, i) => ({
    drop: 26.0 + i * 0.09,
    x: 200 + rnd() * 1520, y: 140 + rnd() * 800,
    rot: (rnd() - 0.5) * 60,
    w: 90 + rnd() * 110, label: ['🏅', '🏆', '📄', '⭐', '📎', '🎖️'][i % 6],
  }));
})();
const LAST_STICKER = { place: 34.5, x: 1230, y: 520, label: '📎 证书原件' };

function makeSticker(id, label, color, w) {
  const d = document.createElement('div');
  d.className = 'sticker'; d.id = id;
  d.innerHTML = `<div class="card" style="border-color:${color}; min-width:${w}px;">${label}</div><div class="tape" style="background:${color}55"></div>`;
  d.style.opacity = '0';
  $('#stickers').appendChild(d);
  return d;
}
function buildStickers() {
  HONOR_STICKERS.forEach((h, i) => { h.el = makeSticker('hs' + i, h.label, h.color, 200); h.el.dataset.scn = 'honors'; });
  PROJECT_STICKERS.forEach((p, i) => {
    p.el = makeSticker('ps' + i, `<b style="font-size:30px;">${p.title}</b><br><span style="font-size:20px;color:#8a6f4d;font-weight:500;">${p.sub}</span>`, '#7FBF9E', 330);
    p.el.dataset.scn = 'projects';
  });
  STORM.forEach((m, i) => {
    m.el = document.createElement('div');
    m.el.className = 'sticker'; m.el.id = 'sm' + i;
    m.el.innerHTML = `<div style="width:${m.w}px; height:${m.w * 0.62}px; border-radius:10px; background:#fff; border:3px solid rgba(90,70,50,.6); display:grid; place-items:center; font-size:34px; box-shadow:0 8px 20px rgba(120,90,40,.2);">${m.label}</div>`;
    m.el.style.opacity = '0'; m.el.dataset.scn = 'storm';
    $('#stickers').appendChild(m.el);
  });
  const l = makeSticker('last', LAST_STICKER.label, '#FFB547', 280);
  l.querySelector('.card').style.fontSize = '34px';
  l.dataset.scn = 'last';
  LAST_STICKER.el = l;
  // 盖章环
  PROJECT_STICKERS.forEach((p, i) => {
    const r = document.createElement('div');
    r.className = 'stamp-ring'; r.id = 'stamp' + i;
    r.style.width = '110px'; r.style.height = '110px';
    r.style.left = (p.x + 90) + 'px'; r.style.top = (p.y - 10) + 'px';
    r.innerHTML = '已存档'; r.dataset.scn = 'projects';
    $('#stamps').appendChild(r);
  });
}

// ---------- 场景可见性（时间区间门控） ----------
const SCENES = {
  journal: [0, 35.6], hook: [0, 2.0], title: [2, 6.2],
  honors: [5.7, 14.3], projects: [13.8, 20.3], edu: [19.7, 26.3],
  storm: [25.7, 32.3], last: [32, 36.2], book: [36.6, 50.6], outro: [50.2, 60.4],
};
function sceneVis(t) {
  for (const el of $$('[data-scn]')) {
    const range = SCENES[el.dataset.scn];
    el.style.display = (range && t >= range[0] - 0.02 && t < range[1]) ? '' : 'none';
  }
}

// ---------- 主帧函数 ----------
function frame(t) {
  sceneVis(t);
  // ===== 手账 & 阿记 =====
  const journal = $('#journal');
  // 合上动画：bar17.5（35s）页面合拢 → 书封弹出
  const closeT = 35.0;
  const closing = clamp01((t - closeT) / 0.6);
  journal.style.transform = `translate(-50%,-50%) scaleY(${(1 - 0.92 * easeOut(closing)).toFixed(3)})`;
  journal.style.opacity = closing >= 1 ? 0 : (t < closeT ? 1 : (1 - closing)).toFixed(2);

  const cover = $('#book-cover');
  const coverIn = spring(t - 36.6);
  const spin = t >= 40 && t < 50 ? (t - 40) / 8 * Math.PI * 2 : 0;   // 8s 两圈
  const settled = t >= 48 ? spring(t - 48) : 0;
  const spinAngle = t >= 48 ? (Math.PI * 4) * (1 - settled) : spin;
  const c = Math.cos(spinAngle);
  apply(cover, {
    sx: Math.max(0.08, Math.abs(c)),
    sy: 1,
    opacity: t >= 36.8 && t < 50.6 ? clamp01((t - 36.8) / 0.3) * fadeLast(t, 50.4, 0.4) : 0,
    y: (1 - coverIn) * 60,
  });
  cover.style.boxShadow = `0 40px 110px rgba(120,80,20,${(0.45 + 0.3 * Math.abs(Math.sin(t * 2.2)) * (t > 38.5 && t < 40.5 ? 1 : 0.2)).toFixed(2)})`;

  // ===== 场景 1：钩子（0-2s）=====
  if (t < 4.2) {
    const slam = spring(t - 0.1);
    const g = $('#gold-sticker');
    if (g) {
      g.style.transform = `translate(${(700).toFixed(0)}px, ${(-300 + (520 - -300) * slam).toFixed(0)}px) rotate(${(18 - 24 * slam).toFixed(1)}deg) scale(${(1 + Math.exp(-(t - 0.28) * 9) * (t > 0.28 ? 0.25 : 0)).toFixed(3)})`;
      g.style.opacity = t >= 0.02 ? '1' : '0';
    }
    // 阿记探头
    const peek = spring(t - 1.5);
    hamsterPose(t, { x: 960, y: 1210 - 420 * peek, scale: 1.15, armR: peek > 0.5 ? -40 : 0 });
    // 探头时手持小手账
    if (peek > 0.5) { /* 手账即页面本身，无需道具 */ }
  }

  // ===== 场景 2：标题（2-6s）=====
  if (t >= 2 && t < 6.2) {
    hamsterPose(t, { x: 420, y: 830, scale: 1.05, armR: -30 - Math.sin((t - 5) * 8) * 25 });
    $$('.title-word').forEach((w, i) => {
      const wt = 2.0 + i * 0.5;
      const p = spring(t - wt);
      apply(w, { y: (1 - p) * 80, scale: 0.5 + 0.5 * p, opacity: clamp01((t - wt) / 0.15) });
    });
    const sub = $('#title-sub');
    apply(sub, { y: 16 - 16 * spring(t - 4.5), opacity: fadeLast(t, 5.9, 0.25) * clamp01((t - 4.5) / 0.25) });
    // 空白贴纸晃动预告
    $$('.ghost-sticker').forEach((g, i) => {
      g.style.opacity = (0.4 + 0.2 * Math.sin(t * 3 + i)).toFixed(2);
      g.style.transform = `rotate(${(Math.sin(t * 2 + i * 2) * 6).toFixed(1)}deg)`;
    });
  }

  // ===== 场景 3：荣誉贴纸雨（6-14s）=====
  if (t >= 5.7 && t < 14.3) {
    hamsterPose(t, { x: 340, y: 880, scale: 1.0, armL: 20, armR: -60 - Math.sin(t * 4) * 20 });
    HONOR_STICKERS.forEach((h, i) => {
      const p = spring(t - h.slam);
      const fallY = h.y - 950 * (1 - Math.min(1, (t - h.slam) / 0.4 + 0.0001));
      const kick = t >= h.slam + 0.28 ? Math.exp(-(t - h.slam - 0.28) * 9) * 0.18 : 0;
      apply(h.el, {
        x: h.x - 130, y: (t < h.slam ? fallY : h.y + kick * 40),
        rot: (1 - p) * 26, sx: 1 + kick, sy: 1 - kick,
        opacity: t >= h.slam - 0.25 ? 1 : 0,
      });
    });
    // 计数器 1→11
    const countStart = 10.5;
    const n = t < countStart ? 1 : Math.min(11, 1 + Math.floor((t - countStart) / 0.25));
    const tickT = countStart + (n - 1) * 0.25;
    const ck = Math.exp(-(t - tickT) * 8) * 0.25;
    const counter = $('#counter');
    counter.textContent = '×' + n;
    apply(counter, { scale: 1 + ck, rot: ck * 6 });
    // 阿记随接贴跳起
    const lastSlam = HONOR_STICKERS.filter(h => h.slam <= t).pop();
    if (lastSlam) {
      const jp = Math.exp(-Math.max(0, t - lastSlam.slam) * 6) * 40;
      $('#hamster').style.marginTop = (-jp).toFixed(1) + 'px';
    }
  }

  // ===== 场景 4：项目盖章（14-20s）=====
  if (t >= 13.8 && t < 20.3) {
    hamsterPose(t, { x: 1650, y: 880, scale: 1.0, armR: -95 + Math.sin(t * 6) * 6 });
    PROJECT_STICKERS.forEach((p, i) => {
      const fp = spring(t - p.flip);
      apply(p.el, { x: p.x - 180, y: p.y - 60, sx: fp, sy: 1, opacity: clamp01((t - p.flip) / 0.15) });
      // 盖章环
      const st = t - p.stamp;
      const ring = $('#stamp' + i);
      if (st >= 0) {
        const rp = Math.min(1, st / 0.3);
        ring.style.opacity = (0.9 * (1 - Math.max(0, st - 1.2) / 0.4)).toFixed(2);
        ring.style.transform = `rotate(-12deg) scale(${(1.6 - 0.6 * rp).toFixed(2)})`;
        const kick = Math.exp(-st * 9) * 0.15;
        p.el.style.transform = p.el.style.transform.replace(/scale\([^)]+\)/, `scale(${(fp * (1 - kick)).toFixed(3)})`);
      } else ring.style.opacity = '0';
    });
  }

  // ===== 场景 5：教育/技能（20-26s）=====
  if (t >= 19.7 && t < 26.3) {
    hamsterPose(t, { x: 1620, y: 880, scale: 1.0, armR: -50 });
    // 录取信展开
    const env = $('#envelope');
    const ep = spring(t - 20.0);
    apply(env, { y: (1 - ep) * 60, sx: Math.max(0.06, ep), sy: 1, opacity: fadeLast(t, 26.0, 0.3) });
    // 徽章
    BADGES.forEach((b2, i) => {
      const p = spring(t - b2.pop);
      const el = $('#badge' + i);
      apply(el, { scale: 0.3 + 0.7 * p, y: (1 - p) * 30, opacity: clamp01((t - b2.pop) / 0.15) });
    });
  }

  // ===== 场景 6：贴纸风暴（26-32s）=====
  if (t >= 25.7 && t < 32.3) {
    const buried = t >= 27.5;
    hamsterPose(t, { x: 960, y: 900, scale: 1.1, buried });
    STORM.forEach((m, i) => {
      const p = spring(t - m.drop);
      apply(m.el, {
        x: m.x - m.w / 2, y: m.y - 800 * (1 - Math.min(1, (t - m.drop) / 0.35 + 0.001)),
        rot: m.rot * (1 - p) + m.rot * 0.4, opacity: t >= m.drop - 0.15 ? 0.95 : 0,
      });
    });
    // 大字：太多啦！！
    const c1 = $('#copy1');
    const cp = spring(t - 28.5);
    apply(c1, { scale: 0.6 + 0.4 * cp, y: (1 - cp) * 40, opacity: clamp01((t - 28.5) / 0.15) * (t < 31.5 ? 1 : clamp01((32.2 - t) / 0.5)) });
    // 页面抖动
    if (t >= 26 && t < 27.6) {
      $('#stage').style.transform = `translate(${((Math.random() - 0.5) * 7).toFixed(1)}px, ${((Math.random() - 0.5) * 5).toFixed(1)}px)`;
    } else $('#stage').style.transform = '';
  }

  // ===== 场景 7：钻出 + 最后贴纸 + 合上（32-40s）=====
  if (t >= 32 && t < 40.3) {
    // 风暴贴纸飞走
    STORM.forEach((m, i) => {
      const out = clamp01((t - 32.0 - i * 0.05) / 0.5);
      apply(m.el, { x: m.x - m.w / 2 + out * 1400, y: m.y - 800 * (1 - Math.min(1, (t - m.drop) / 0.35)), rot: m.rot + out * 260, opacity: (1 - out) * 0.95 });
    });
    const emerge = spring(t - 33.2);
    hamsterPose(t, { x: 960, y: 1210 - 330 * emerge, scale: 1.1, armR: -70 * emerge, squash: emerge });
    // 最后贴纸
    const lp = spring(t - LAST_STICKER.place);
    apply(LAST_STICKER.el, { x: LAST_STICKER.x - 160, y: LAST_STICKER.y - 60 + (1 - lp) * 300, scale: 0.9 + 0.1 * lp, opacity: clamp01((t - LAST_STICKER.place) / 0.15) });
    const lkick = t >= LAST_STICKER.place + 0.25 ? Math.exp(-(t - LAST_STICKER.place - 0.25) * 8) * 0.2 : 0;
    LAST_STICKER.el.querySelector('.card').style.transform = `scale(${1 + lkick})`;
    // 阿记下压贴纸
    if (t >= LAST_STICKER.place && t < LAST_STICKER.place + 0.5) {
      hamsterPose(t, { x: 960, y: 1210 - 330 * emerge + 30, scale: 1.1, armR: -120 });
    }
  }

  // ===== 场景 9：收尾（50-60s）=====
  if (t >= 50.2) {
    const out = $('#outro');
    const p = spring(t - 50.5);
    apply($('#o-brand'), { y: (1 - p) * 70, scale: 0.7 + 0.3 * p, opacity: clamp01((t - 50.5) / 0.2) * fadeLast(t, 59.9, 0.3) });
    // slogan 逐字（52s 起，每字 0.5s）
    const slogan = '把人生，一张张贴进记忆。';
    const n = Math.max(0, Math.floor((t - 52.0) / 0.5));
    $('#o-slogan').textContent = slogan.slice(0, n);
    const sp = spring(t - (52.0 + n * 0.5));
    apply($('#o-slogan'), { y: (1 - sp) * 20, opacity: clamp01((t - 52.0) / 0.2) * fadeLast(t, 59.9, 0.3) });
    apply($('#o-next'), { opacity: fadeLast(t, 59.9, 0.3) * clamp01((t - 58.5) / 0.3) });
    // 最后一拍全员轻弹
    if (t >= 59.4) {
      const k = Math.exp(-(t - 59.4) * 7) * 0.04;
      $('#outro').style.transform = `scale(${1 + k})`;
    }
  }

  // ===== book/outro 场景：阿记在左下角观看 =====
  if (t >= 36.6) {
    hamsterPose(t, { x: 300, y: 950, scale: 0.8, armR: -25 - Math.sin(t * 3) * 15 });
  }

  // ===== 模拟光标 =====
  const cur = $('#cursor');
  const wp = cursorTarget(t);
  if (wp) {
    cur.style.opacity = '0.95';
    cur.style.transform = `translate(${(wp.x - 2).toFixed(1)}px, ${(wp.y - 2).toFixed(1)}px)`;
  } else cur.style.opacity = '0';
}

function fadeLast(t, end, dout) { return clamp01((end - t) / dout); }

// 光标目标（跟随最近的落点/盖章/按压）
function cursorTarget(t) {
  if (t >= 5.7 && t < 14.3) {
    const landed = HONOR_STICKERS.filter(h => t >= h.slam - 0.15 && t <= h.slam + 0.9).pop();
    if (landed) return { x: landed.x + 40, y: landed.y - 20 };
    return null;
  }
  if (t >= 13.8 && t < 20.3) {
    const stamped = PROJECT_STICKERS.filter(p => t >= p.stamp - 0.3 && t <= p.stamp + 0.8).pop();
    if (stamped) return { x: stamped.x + 130, y: stamped.y + 40 };
    return null;
  }
  if (t >= LAST_STICKER.place - 0.3 && t <= LAST_STICKER.place + 0.9)
    return { x: LAST_STICKER.x - 40, y: LAST_STICKER.y - 40 };
  return null;
}

// ---------- 页面初始化 ----------
let built = false;
function buildAll() {
  if (built) return;
  built = true;
  HM = buildHamster();
  buildStickers();
  // 金色钩子贴纸 + 标题 + 幽灵贴纸 + 录取信 + 徽章
  const g = document.createElement('div');
  g.className = 'sticker'; g.id = 'gold-sticker';
  g.innerHTML = `<div class="card" style="font-size:40px; padding: 26px 40px; background:#FFB547; color:#fff; border-color:rgba(90,70,50,.7);">荣誉 ×11</div>`;
  g.style.opacity = '0'; g.style.zIndex = '30'; g.dataset.scn = 'hook';
  $('#stickers').appendChild(g);

  const title = document.createElement('div');
  title.className = 'big-copy el'; title.id = 'title-wrap';
  title.style.top = '180px';
  title.innerHTML = `<div style="display:flex; justify-content:center; gap:0 30px;">
      ${['贴', '纸', '大', '作', '战'].map(w => `<span class="el title-word" style="font-size:120px; color:#5a4632;">${w}</span>`).join('')}
    </div>
    <div class="el" id="title-sub" style="font-size:44px; color:#8a6f4d; margin-top:18px; font-weight:700;">Dolly 的一年</div>`;
  title.dataset.scn = 'title';
  $('#stage').appendChild(title);

  [[300, 220], [1620, 260], [1700, 700]].forEach(([x, y], i) => {
    const gs = document.createElement('div');
    gs.className = 'ghost-sticker';
    gs.style.cssText = `position:absolute; left:${x}px; top:${y}px; width:130px; height:86px; border-radius:12px; background:rgba(255,255,255,.7); border:3px dashed rgba(138,111,77,.5); z-index:5;`;
    gs.dataset.scn = 'title';
    $('#stage').appendChild(gs);
  });

  const env = document.createElement('div');
  env.className = 'sticker el'; env.id = 'envelope';
  env.style.left = '1150px'; env.style.top = '240px';
  env.innerHTML = `<div class="card" style="font-size:32px; padding: 30px 46px; background:#fff; border-color:#7FBF9E;">保研 · <b style="color:#7FBF9E;">东南大学</b><br><span style="font-size:22px; color:#8a6f4d; font-weight:500;">电子信息 · 微波方向</span></div>`;
  env.dataset.scn = 'edu';
  $('#stickers').appendChild(env);

  BADGES.forEach((b2, i) => {
    const bd = document.createElement('div');
    bd.className = 'sticker'; bd.id = 'badge' + i;
    bd.style.left = (b2.x - 90) + 'px'; bd.style.top = (b2.y - 44) + 'px';
    bd.innerHTML = `<div style="min-width:180px; text-align:center; padding: 12px 20px; border-radius:999px; background:#FFB547; color:#fff; font-size:24px; font-weight:800; border:3px solid rgba(90,70,50,.5); box-shadow:0 8px 20px rgba(255,169,54,.35);">${b2.label}</div>`;
    bd.style.opacity = '0'; bd.dataset.scn = 'edu';
    $('#stickers').appendChild(bd);
  });
}

// ---------- 启动 ----------
const qs = new URLSearchParams(location.search);
const renderT = qs.get('t');
if (renderT !== null) {
  document.body.classList.add('render');
  document.getElementById('play-overlay')?.remove();
  window.__seek = (t) => { buildAll(); frame(parseFloat(t)); };
  buildAll(); frame(parseFloat(renderT));
  (function kick() { const k = document.getElementById('kf'); if (k) k.style.opacity = (0.005 + Math.random() * 0.01).toFixed(4); requestAnimationFrame(kick); })();
} else {
  const overlay = $('#play-overlay');
  const start = () => {
    overlay.remove();
    let t0 = null;
    const tick = (now) => { if (t0 === null) t0 = now; frame((now - t0) / 1000); if ((now - t0) / 1000 < 60.4) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  };
  overlay.addEventListener('click', start);
  if (qs.has('autostart')) { overlay.remove(); setTimeout(start, 300); }
}

// ---------- ?encode=1 · WebCodecs 编码 + 自动上传 ----------
window.__encodeInit = async function (fps = 30, W = 1920, H = 1080) {
  if (!window.Mp4Muxer) throw new Error('mp4-muxer 未加载');
  if (!('VideoEncoder' in window)) throw new Error('WebCodecs 不可用');
  buildAll();
  const canvas = document.createElement('canvas');
  canvas.width = W; canvas.height = H;
  const ctx = canvas.getContext('2d', { alpha: false });
  const { Muxer, ArrayBufferTarget } = window.Mp4Muxer;
  const target = new ArrayBufferTarget();
  const muxer = new Muxer({ target, video: { codec: 'avc', width: W, height: H, frameRate: fps }, fastStart: 'in-memory' });
  const encoder = new VideoEncoder({ output: (c, m) => muxer.addVideoChunk(c, m), error: (e) => { ENC.error = String(e); } });
  encoder.configure({ codec: 'avc1.42002a', width: W, height: H, bitrate: 12_000_000, framerate: fps });
  ENC = { canvas, ctx, muxer, encoder, target, fps, frameIdx: 0, error: null, W, H };
  return 'ok';
};
let ENC = null;
window.__encodeChunk = async function (startFrame, endFrame) {
  if (!ENC) throw new Error('encoder 未初始化');
  for (let i = startFrame; i < endFrame; i++) {
    const t = i / ENC.fps;
    frame(t);
    const stage = document.getElementById('stage');
    const clone = stage.cloneNode(true);
    clone.querySelectorAll('audio, #kf').forEach(n => n.remove());
    const styleEl = document.createElement('style');
    styleEl.textContent = document.querySelector('style').textContent +
      `\n.stage{width:${ENC.W}px!important;height:${ENC.H}px!important;} *{animation:none!important;transition:none!important;} #play-overlay{display:none!important;}`;
    const wrap = document.createElement('div');
    wrap.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
    wrap.appendChild(styleEl); wrap.appendChild(clone);
    const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="${ENC.W}" height="${ENC.H}"><foreignObject width="100%" height="100%">${new XMLSerializer().serializeToString(wrap)}</foreignObject></svg>`;
    const img = new Image();
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);
    await img.decode();
    ENC.ctx.fillStyle = '#000'; ENC.ctx.fillRect(0, 0, ENC.W, ENC.H);
    ENC.ctx.drawImage(img, 0, 0, ENC.W, ENC.H);
    const vf = new VideoFrame(ENC.canvas, { timestamp: Math.round(i * 1e6 / ENC.fps), duration: Math.round(1e6 / ENC.fps) });
    ENC.encoder.encode(vf, { keyFrame: i % 120 === 0 });
    vf.close();
    ENC.frameIdx = i + 1;
  }
  return { encoded: ENC.frameIdx, error: ENC.error };
};
window.__encodeFinish = async function (uploadName) {
  await ENC.encoder.flush();
  ENC.muxer.finalize();
  const bytes = new Uint8Array(ENC.target.buffer);
  const r = await fetch('/api/promo/upload?name=' + encodeURIComponent(uploadName), {
    method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: bytes,
  });
  return await r.json();
};
window.__renderAndUploadMusic = async function (uploadName) {
  const wav = await window.DollyMusic.render();
  const r = await fetch('/api/promo/upload?name=' + encodeURIComponent(uploadName), {
    method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: wav,
  });
  return await r.json();
};
