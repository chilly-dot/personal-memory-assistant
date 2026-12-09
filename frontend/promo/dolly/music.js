// music.js · 《贴纸大作战》配乐合成器
// Web Audio OfflineAudioContext 离线渲染 60s 治愈系轻音乐 → WAV Uint8Array
// 节拍表：BPM 120（0.5s/拍 · 2s/小节），与画面共用同一张时间轴
// 乐器：马林巴（主旋律）+ kick（贴纸砸落）+ clap（小节头）+ swish（翻页/下落）+ shimmer（发光铃）

window.DollyMusic = (() => {
  const SR = 44100;
  const BPM = 120, BEAT = 0.5, BAR = 2.0;
  const b = (bar, beat = 0) => (bar - 1) * BAR + beat * BEAT; // bar 从 1 起

  // 音色
  function marimba(ctx, dest, t, freq, dur = 0.5, vol = 0.5) {
    for (const [mult, v, dec] of [[1, 1, dur], [4, 0.28, dur * 0.35], [9.2, 0.1, dur * 0.18]]) {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = 'sine'; o.frequency.value = freq * mult;
      g.gain.setValueAtTime(vol * v, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + dec);
      o.connect(g).connect(dest); o.start(t); o.stop(t + dec + 0.02);
    }
  }
  function kick(ctx, dest, t, vol = 0.8) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = 'sine';
    o.frequency.setValueAtTime(170, t);
    o.frequency.exponentialRampToValueAtTime(45, t + 0.12);
    g.gain.setValueAtTime(vol, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.16);
    o.connect(g).connect(dest); o.start(t); o.stop(t + 0.18);
  }
  function clap(ctx, dest, t, vol = 0.35) {
    const len = 0.09 * SR, buf = ctx.createBuffer(1, len, SR), d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.2);
    const s = ctx.createBufferSource(); s.buffer = buf;
    const f = ctx.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = 1600; f.Q.value = 1.2;
    const g = ctx.createGain(); g.gain.value = vol;
    s.connect(f).connect(g).connect(dest); s.start(t);
  }
  function swish(ctx, dest, t, vol = 0.3, dur = 0.28) {
    const len = dur * SR, buf = ctx.createBuffer(1, len, SR), d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.sin(Math.PI * i / len);
    const s = ctx.createBufferSource(); s.buffer = buf;
    const f = ctx.createBiquadFilter(); f.type = 'bandpass';
    f.frequency.setValueAtTime(700, t); f.frequency.exponentialRampToValueAtTime(3200, t + dur);
    f.Q.value = 0.8;
    const g = ctx.createGain(); g.gain.value = vol;
    s.connect(f).connect(g).connect(dest); s.start(t);
  }
  function shimmer(ctx, dest, t, base = 1568, vol = 0.22) {
    [0, 0.12, 0.24, 0.38].forEach((dt, i) => marimba(ctx, dest, t + dt, base * [1, 1.25, 1.5, 2][i], 0.8, vol));
  }

  // C 大调五声音阶频率
  const N = { C4: 261.6, D4: 293.7, E4: 329.6, G4: 392.0, A4: 440.0, C5: 523.3, D5: 587.3, E5: 659.3, G5: 784.0, A5: 880.0, C6: 1046.5 };

  // 主旋律事件表：[时间, 音名, 时值]
  function melodyEvents() {
    const ev = [];
    // bar2-3 主题进场
    const th = [N.E5, N.G5, N.A5, N.G5, N.E5, N.D5, N.C5, N.D5];
    th.forEach((f, i) => ev.push([b(2, i * 0.5), f, 0.45]));
    // bar4-7 荣誉段：轻快上行循环（贴纸每落一次，旋律回一句）
    const up = [N.C5, N.D5, N.E5, N.G5, N.E5, N.D5, N.C5, N.A4];
    for (let i = 0; i < 16; i++) ev.push([b(4, i * 0.5), up[i % 8] * (i % 16 >= 8 ? 1 : 1), 0.3]);
    // bar8-10 项目段：沉稳一点
    const pr = [N.E5, N.C5, N.D5, N.G4, N.E5, N.C5, N.D5, N.E5, N.G5, N.A5, N.G5, N.E5];
    pr.forEach((f, i) => ev.push([b(8, i * 0.5), f, 0.32]));
    // bar11-13 教育/技能：跳跃
    const ed = [N.G5, N.A5, N.C6, N.A5, N.G5, N.E5, N.G5, N.D5, N.E5, N.C5, N.D5, N.C5];
    ed.forEach((f, i) => ev.push([b(11, i * 0.5), f, 0.3]));
    // bar14-16 贴纸雨：密集十六分音符（喜剧慌乱）→ 29s 静默半拍
    const storm = [N.C6, N.A5, N.G5, N.E5, N.G5, N.A5, N.C6, N.A5];
    for (let i = 0; i < 14; i++) { const t = b(14, i * 0.25); if (t < 29.0) ev.push([t, storm[i % 8], 0.18]); }
    // bar17-20 恢复：温暖
    const warm = [N.E5, N.D5, N.C5, N.D5, N.E5, N.G5, N.A5, N.G5];
    warm.forEach((f, i) => ev.push([b(17, i * 0.5), f, 0.4]));
    // bar21-25 旋转展示：琶音
    const arp = [N.C5, N.E5, N.G5, N.C6, N.G5, N.E5];
    for (let i = 0; i < 20; i++) ev.push([b(21, i * 0.5), arp[i % 6], 0.3]);
    // bar26-30 片尾：慢速回落 + 末音
    const outro = [N.A4, N.G5, N.E5, N.D5, N.C5, N.D5, N.E5, N.D5, N.C5];
    outro.forEach((f, i) => ev.push([b(26, i), f, 0.7]));
    return ev;
  }

  // 打击事件表
  function percEvents() {
    const kicks = [0.1];
    // 荣誉贴纸 5 slam + 计数 tick×10 + ×11 重音
    for (let i = 0; i < 5; i++) kicks.push(b(4, i * 2));
    for (let i = 0; i < 10; i++) kicks.push(10.5 + i * 0.25);
    kicks.push(13.0);
    // 盖章 ×3
    kicks.push(b(8, 2), b(8, 4), b(8, 6));
    // 贴纸雨密集连打（每拍两响）
    for (let i = 0; i < 8; i++) { kicks.push(b(14, i * 0.5)); if (i % 2) kicks.push(b(14, i * 0.5) + 0.22); }
    // 最后贴纸 / 合上 / 定格
    kicks.push(b(17, 5), b(17, 8) + 0.0, b(26, 7));
    const claps = [];
    for (let bar = 2; bar <= 30; bar++) if (!(bar >= 15 && bar <= 16)) claps.push(b(bar)); // 静默小节不拍
    const swishes = [b(2), b(4), b(8), b(11), b(14), b(17, 8), b(21, 1), b(26, 1), 59.4];
    const shimmers = [b(20, 3), b(26, 1), 59.5];
    // 静默半拍：29.0-29.5 全部静音（旋律表已避开）
    return { kicks: kicks.filter(k => !(k >= 29.0 && k < 29.5)).map(t => +t.toFixed(3)),
             claps: claps.map(t => +t.toFixed(3)),
             swishes: swishes.map(t => +t.toFixed(3)),
             shimmers };
  }

  async function render() {
    const dur = 60.5;
    const ctx = new OfflineAudioContext(2, Math.ceil(SR * dur), SR);
    const master = ctx.createGain(); master.gain.value = 0.85;
    // 轻混响感：双 delay
    const dl = ctx.createDelay(); dl.delayTime.value = 0.23;
    const dg = ctx.createGain(); dg.gain.value = 0.16;
    master.connect(dl); dl.connect(dg); dg.connect(master);
    master.connect(ctx.destination);

    for (const [t, f, d] of melodyEvents()) marimba(ctx, master, t, f, d, 0.42);
    const { kicks, claps, swishes, shimmers } = percEvents();
    kicks.forEach(t => kick(ctx, master, t, 0.6));
    claps.forEach(t => clap(ctx, master, t, 0.26));
    swishes.forEach(t => swish(ctx, master, t, 0.22));
    shimmers.forEach(t => shimmer(ctx, master, t, 1568, 0.2));
    // 低音垫（每小节根音）
    const bass = [N.C4, N.C4, N.A4, N.A4, N.C4, N.E4, N.C4, N.G4,
                  N.C4, N.A4, N.C4, N.G4, N.A4, N.C4, N.C4, N.C4,
                  N.A4, N.C4, N.E4, N.C4, N.A4, N.C4, N.G4, N.C4,
                  N.C4, N.A4, N.C4, N.G4, N.C4, N.C4];
    bass.forEach((f, i) => { const t = b(i + 1); if (!(t >= 29.0 && t < 29.5)) marimba(ctx, master, t, f / 2, 1.6, 0.16); });

    const buf = await ctx.startRendering();
    // 编码 WAV（PCM16 立体声）
    const nCh = 2, nFrames = buf.length;
    const bytes = 44 + nFrames * nCh * 2;
    const ab = new ArrayBuffer(bytes), dv = new DataView(ab);
    const ws = (o, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(o + i, s.charCodeAt(i)); };
    ws(0, 'RIFF'); dv.setUint32(4, bytes - 8, true); ws(8, 'WAVE'); ws(12, 'fmt ');
    dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, nCh, true);
    dv.setUint32(24, SR, true); dv.setUint32(28, SR * nCh * 2, true);
    dv.setUint16(32, nCh * 2, true); dv.setUint16(34, 16, true);
    ws(36, 'data'); dv.setUint32(40, nFrames * nCh * 2, true);
    let off = 44;
    for (let i = 0; i < nFrames; i++) {
      for (let c = 0; c < nCh; c++) {
        const v = Math.max(-1, Math.min(1, buf.getChannelData(c)[i]));
        dv.setInt16(off, v < 0 ? v * 32768 : v * 32767, true); off += 2;
      }
    }
    return new Uint8Array(ab);
  }

  return { render };
})();
