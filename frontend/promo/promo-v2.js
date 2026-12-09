import { createOrbit } from './three-orbit.js';

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const clamp = (x, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, x));
const smooth = (x) => { x = clamp(x); return x * x * (3 - 2 * x); };
const reveal = (t, at, span = .7) => smooth((t - at) / span);
const hide = (t, at, span = .45) => 1 - smooth((t - at) / span);
const lerp = (a, b, p) => a + (b - a) * p;
const set = (selector, opacity, transform = '') => {
  const node = typeof selector === 'string' ? $(selector) : selector;
  if (!node) return;
  node.style.opacity = clamp(opacity).toFixed(4);
  if (transform) node.style.transform = transform;
};

const scenes = [
  ['intro', 0, 4.18], ['manifest', 4.18, 9.94], ['chat', 9.94, 19.09],
  ['capture', 19.09, 27.88], ['import', 27.88, 36.67],
  ['library', 36.67, 44.31], ['files', 44.31, 51.95],
  ['network', 51.95, 55.77], ['outro', 55.77, 60],
];
let BEAT = { window_start: 24.961 };
let ORBIT = null;
const svgNS = 'http://www.w3.org/2000/svg';
const traces = [];
const pulses = [];

function fieldSetup() {
  const paths = $('#field-lines');
  const dots = $('#field-pulses');
  for (let i = 0; i < 38; i++) {
    const y = 50 + (i * 77) % 625;
    const bend = Math.sin(i * 2.43) * 170;
    const d = `M -90 ${y} C 240 ${y + bend}, 350 ${y - bend * .72}, 650 ${y + bend * .26} S 1050 ${y - bend * .18}, 1380 ${y + bend * .46}`;
    const path = document.createElementNS(svgNS, 'path');
    path.setAttribute('d', d);
    path.setAttribute('fill', 'none');
    path.setAttribute('stroke', i % 4 === 0 ? '#a58bff' : '#65cbec');
    path.setAttribute('stroke-width', i % 7 === 0 ? '1.5' : '.65');
    path.setAttribute('stroke-dasharray', i % 3 === 0 ? '16 28' : '3 23');
    paths.appendChild(path);
    traces.push(path);
    if (i % 2 === 0) {
      const glow = document.createElementNS(svgNS, 'circle');
      glow.setAttribute('r', i % 6 === 0 ? '12' : '8');
      glow.setAttribute('fill', 'url(#node-glow)');
      dots.appendChild(glow);
      const core = document.createElementNS(svgNS, 'circle');
      core.setAttribute('r', i % 6 === 0 ? '2.2' : '1.5');
      core.setAttribute('fill', '#d6faff');
      dots.appendChild(core);
      pulses.push({ path, glow, core, i });
    }
  }
}

function techField(t, key) {
  const intensity = key === 'network' ? .95 : key === 'intro' || key === 'outro' ? .72 : .42;
  traces.forEach((path, i) => {
    path.setAttribute('opacity', (intensity * (.16 + .18 * (1 + Math.sin(t * 1.13 + i * 1.93)) / 2)).toFixed(3));
    path.setAttribute('stroke-dashoffset', (-t * (17 + i % 5 * 5)).toFixed(2));
  });
  pulses.forEach(({ path, glow, core, i }) => {
    const u = ((t * (.049 + (i % 4) * .006) + i * .173) % 1 + 1) % 1;
    const point = path.getPointAtLength(u * path.getTotalLength());
    glow.setAttribute('cx', point.x.toFixed(2)); glow.setAttribute('cy', point.y.toFixed(2));
    core.setAttribute('cx', point.x.toFixed(2)); core.setAttribute('cy', point.y.toFixed(2));
    const alpha = intensity * (.48 + .3 * Math.sin(t * 3 + i));
    glow.setAttribute('opacity', alpha.toFixed(3)); core.setAttribute('opacity', Math.min(1, alpha * 1.5).toFixed(3));
  });
  $('#light-sweep').style.transform = `translateX(${(-350 + ((t * 66) % 1780)).toFixed(2)}px) rotate(23deg)`;
}

function pop(selector, t, at, offset = 36, scale = .97, span = .65) {
  const p = reveal(t, at, span);
  set(selector, p, `translate3d(0,${((1 - p) * offset).toFixed(2)}px,0) scale(${lerp(scale, 1, p).toFixed(4)})`);
}

function appWindow(selector, t, start, end) {
  const a = reveal(t, start + .15, .95) * hide(t, end - .55, .5);
  const drift = Math.sin((t - start) * .35) * 4;
  const scale = lerp(.79, .90, reveal(t, start + .1, 1.15));
  set(selector, a, `perspective(1400px) translate3d(${(drift + 6).toFixed(2)}px,${((1 - reveal(t, start, 1)) * 43 - 30).toFixed(2)}px,0) rotateX(${((1 - reveal(t, start, 1)) * 5).toFixed(2)}deg) rotateY(${((1 - reveal(t, start, 1)) * -5).toFixed(2)}deg) scale(${scale.toFixed(4)})`);
  const beam = $(selector + ' .scan-beam');
  if (beam) {
    beam.style.top = `${((t - start) * 128 % 500 + 6).toFixed(2)}px`;
    beam.style.opacity = (.20 + .13 * Math.sin(t * 1.9)).toFixed(3);
  }
}

function frame(rawTime) {
  const t = clamp(Number(rawTime) || 0, 0, 60);
  const active = scenes.find(([, start, end], i) => t >= start && (t < end || i === scenes.length - 1)) || scenes[0];
  const [key, start, end] = active;
  $$('.scene').forEach(node => node.style.display = node.dataset.scene === key ? 'grid' : 'none');
  $('#progress').style.width = `${(t / 60 * 100).toFixed(3)}%`;
  $('#timecode').textContent = `00:${String(Math.floor(t)).padStart(2, '0')}`;
  techField(t, key);
  const orbitVisible = key === 'intro' ? hide(t, 3.3, .8) : key === 'outro' ? reveal(t, 55.9, .85) * hide(t, 59.45, .55) : 0;
  $('#three-orbit').style.opacity = orbitVisible.toFixed(3);
  if (ORBIT && orbitVisible > .001) ORBIT.render(t, { x: key === 'intro' ? 2.5 : -2.65, scale: key === 'intro' ? 1.05 : .82, opacity: orbitVisible });

  if (key === 'intro') {
    pop('#intro-glyph', t, .25, 65, .75, .75);
    pop('#intro-kicker', t, .74, 30, .94, .55);
    pop('#intro-title', t, 1.07, 48, .9, .75);
    pop('#intro-sub', t, 1.68, 26, .96, .65);
  } else if (key === 'manifest') {
    pop('#manifest-kicker', t, start + .34);
    pop('#manifest-line', t, start + .58, 60, .91, .82);
    pop('#manifest-foot', t, start + 2.5, 23, .97, .65);
    ['#word-a', '#word-b', '#word-c'].forEach((id, i) => pop(id, t, start + 1.05 + i * .64, 25, .85, .58));
  } else if (key === 'chat') {
    appWindow('#chat-window', t, start, end);
    pop('#chat-copy', t, start + .55, 35, .96, .8);
    pop('#chat-question', t, start + 1.5, 30, .98, .7);
    pop('#chat-answer', t, start + 3.2, 28, .98, .75);
    $$('[data-answer]').forEach((node, i) => pop(node, t, start + 4.25 + i * .64, 15, .99, .43));
  } else if (key === 'capture') {
    appWindow('#capture-window', t, start, end);
    pop('#capture-copy', t, start + .5, 32, .96, .7);
    const modalIn = reveal(t, start + 1.25, .7) * hide(t, start + 5.35, .55);
    set('#capture-shade', modalIn, `translateY(${((1 - reveal(t, start + 1.25, .7)) * 25).toFixed(1)}px)`);
    set('#capture-save', 1, `scale(${(1 + .025 * Math.sin(t * 5)).toFixed(4)})`);
    pop('#capture-toast', t, start + 5.7, 28, .93, .65);
  } else if (key === 'import') {
    appWindow('#import-window', t, start, end);
    pop('#import-copy', t, start + .45, 32, .96, .7);
    pop('#import-token', t, start + 1.7, 25, .95, .6);
    $$('[data-v2-draft]').forEach((node, i) => pop(node, t, start + 3.05 + .58 * i, 20, .97, .5));
    pop('#import-commit', t, start + 5.35, 20, .95, .6);
  } else if (key === 'library') {
    appWindow('#library-window', t, start, end);
    pop('#library-copy', t, start + .43, 32, .96, .7);
    $$('[data-lib-card]').forEach((node, i) => {
      pop(node, t, start + .9 + i * .38, 30, .93, .6);
      node.classList.toggle('highlight', i === 0 && t > start + 4.2);
    });
  } else if (key === 'files') {
    appWindow('#files-window', t, start, end);
    pop('#file-copy', t, start + .43, 32, .96, .7);
    pop('#file-question', t, start + 1.25, 25, .98, .55);
    pop('#file-answer', t, start + 2.4, 25, .98, .65);
    pop('#file-attachment', t, start + 3.2, 17, .96, .55);
    const drawerP = reveal(t, start + 4.75, .76);
    set('#file-drawer', drawerP, `translateX(${((1 - drawerP) * 355).toFixed(2)}px)`);
  } else if (key === 'network') {
    pop('#network-kicker', t, start + .17, 34, .94, .55);
    pop('#network-title', t, start + .48, 62, .89, .7);
    $$('[data-feature]').forEach((node, i) => pop(node, t, start + 1.38 + i * .28, 22, .9, .5));
  } else if (key === 'outro') {
    pop('#outro-glyph', t, start + .15, 52, .72, .76);
    pop('#outro-title', t, start + .55, 50, .89, .85);
    pop('#outro-sub', t, start + 1.21, 25, .96, .65);
  }
  $('#end-curtain').style.opacity = smooth((t - 59.35) / .65).toFixed(4);
}

const qs = new URLSearchParams(location.search);
init(qs.has('t') ? Number(qs.get('t')) || 0 : null);

async function init(renderTime) {
  try { BEAT = await fetch('./beats-60.json').then(r => r.json()); } catch {}
  fieldSetup();
  $$('.app-window').forEach(windowNode => {
    const beam = document.createElement('div');
    beam.className = 'scan-beam';
    windowNode.appendChild(beam);
  });
  try { ORBIT = createOrbit($('#three-orbit'), 1.5); }
  catch (error) { console.warn('[promo v2] 3D fallback:', error); }
  if (renderTime !== null) {
    document.body.classList.add('render');
    $('#play-overlay').remove();
    window.__seek = frame;
    frame(renderTime);
    window.__promoReady = true;
    return;
  }
  const overlay = $('#play-overlay');
  const audio = $('#promo-audio');
  const run = () => {
    overlay.remove();
    let audioStarted = false;
    if (!qs.has('mute')) {
      audio.currentTime = BEAT.window_start;
      audio.play().then(() => { audioStarted = true; }).catch(() => {});
    }
    let t0 = null;
    const tick = (now) => {
      if (t0 === null) t0 = now;
      const time = audioStarted ? audio.currentTime - BEAT.window_start : (now - t0) / 1000;
      frame(Math.max(0, time));
      if (time < 60.4) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  if (qs.has('autostart')) { overlay.remove(); window.__go = run; }
  else overlay.addEventListener('click', run);
  window.__promoReady = true;
}

let ENC = null;
window.__encodeInit = async function (fps = 30) {
  if (!window.Mp4Muxer || !('VideoEncoder' in window)) throw new Error('WebCodecs 或 mp4-muxer 不可用');
  const width = 1920, height = 1080;
  const config = { codec: 'avc1.640028', width, height, bitrate: 13_000_000, framerate: fps, latencyMode: 'quality' };
  const support = await VideoEncoder.isConfigSupported(config);
  if (!support.supported) throw new Error('浏览器不支持 1080p AVC 编码');
  const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height;
  const ctx = canvas.getContext('2d', { alpha: false });
  const { Muxer, ArrayBufferTarget } = window.Mp4Muxer;
  const target = new ArrayBufferTarget();
  const muxer = new Muxer({ target, video: { codec: 'avc', width, height, frameRate: fps }, fastStart: 'in-memory' });
  const encoder = new VideoEncoder({ output: (chunk, meta) => muxer.addVideoChunk(chunk, meta), error: e => { ENC.error = String(e); } });
  encoder.configure(config);
  ENC = { canvas, ctx, muxer, encoder, target, fps, frameIdx: 0, error: null };
  return 'ok';
};

window.__encodeChunk = async function (startFrame, endFrame) {
  if (!ENC) throw new Error('encoder 未初始化');
  const styleSource = document.querySelector('style').textContent;
  for (let i = startFrame; i < endFrame; i++) {
    frame(i / ENC.fps);
    const clone = $('#stage').cloneNode(true);
    clone.querySelectorAll('#three-orbit').forEach(node => node.remove());
    clone.style.cssText += ';width:1280px;height:720px;background:transparent!important;';
    const styleEl = document.createElement('style');
    styleEl.textContent = styleSource + '\n.stage{width:1280px!important;height:720px!important;position:relative!important} *{animation:none!important;transition:none!important}#play-overlay{display:none!important}';
    const wrap = document.createElement('div');
    wrap.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');
    wrap.appendChild(styleEl); wrap.appendChild(clone);
    const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1280 720"><foreignObject width="1280" height="720">${new XMLSerializer().serializeToString(wrap)}</foreignObject></svg>`;
    const img = new Image();
    img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);
    await img.decode();
    const bg = ENC.ctx.createRadialGradient(960, 370, 0, 960, 540, 1350);
    bg.addColorStop(0, '#111b32'); bg.addColorStop(.53, '#070b16'); bg.addColorStop(1, '#02040a');
    ENC.ctx.fillStyle = bg; ENC.ctx.fillRect(0, 0, 1920, 1080);
    const orbit = $('#three-orbit');
    const alpha = Number(orbit.style.opacity || 0);
    if (ORBIT && alpha > .001) {
      ENC.ctx.save(); ENC.ctx.globalAlpha = alpha;
      ENC.ctx.drawImage(orbit, 0, 0, 1920, 1080); ENC.ctx.restore();
    }
    ENC.ctx.drawImage(img, 0, 0, 1920, 1080);
    const vf = new VideoFrame(ENC.canvas, { timestamp: Math.round(i * 1e6 / ENC.fps), duration: Math.round(1e6 / ENC.fps) });
    ENC.encoder.encode(vf, { keyFrame: i % 90 === 0 }); vf.close();
    while (ENC.encoder.encodeQueueSize > 7) await new Promise(resolve => setTimeout(resolve, 1));
    ENC.frameIdx = i + 1;
  }
  return { encoded: ENC.frameIdx, error: ENC.error };
};

window.__encodeFinish = async function () {
  await ENC.encoder.flush(); ENC.muxer.finalize();
  const bytes = new Uint8Array(ENC.target.buffer);
  const chunkSize = 1 << 20;
  window.__b64chunks = [];
  for (let i = 0; i < bytes.length; i += chunkSize) {
    let binary = '';
    for (let j = i; j < Math.min(i + chunkSize, bytes.length); j += 0x8000)
      binary += String.fromCharCode.apply(null, bytes.subarray(j, Math.min(j + 0x8000, bytes.length)));
    window.__b64chunks.push(btoa(binary));
  }
  window.__b64ptr = 0;
  return { bytes: bytes.length, chunks: window.__b64chunks.length, error: ENC.error };
};
window.__takeChunk = () => window.__b64chunks[window.__b64ptr++] ?? null;
