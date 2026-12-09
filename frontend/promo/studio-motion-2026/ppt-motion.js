import * as THREE from '../three.module.js';

// Three deterministic camera sequences. Actual slide pixels stay on the front
// of each paper slab; the deck is not substituted with an invented UI.
export function createPptMotion(images, width = 1920, height = 1080) {
  const renderer = new THREE.WebGLRenderer({
    alpha: true, antialias: true, preserveDrawingBuffer: true,
    powerPreference: 'high-performance',
  });
  renderer.setSize(width, height);
  renderer.setPixelRatio(1);
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, width / height, 5, 12000);
  const stage = new THREE.Group();
  scene.add(stage);
  scene.add(new THREE.AmbientLight(0xbed9ff, 2.0));
  const rim = new THREE.DirectionalLight(0xffc277, 3.0);
  rim.position.set(500, 1000, 1500);
  scene.add(rim);
  const clamp = (v, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, v));
  const mix = (a, b, p) => a + (b - a) * p;
  const smooth = v => { v = clamp(v); return v * v * (3 - 2 * v); };
  const ease = v => 1 - Math.pow(1 - clamp(v), 4);
  const pulse = v => Math.sin(Math.PI * clamp(v));
  const font = '"Microsoft YaHei UI","Microsoft YaHei",sans-serif';
  const resources = [];
  const getImage = k => images[k] || images[`${k}.png`] || images[k.replace('-', '')];
  const shadowCanvas = document.createElement('canvas');
  shadowCanvas.width = 512;
  shadowCanvas.height = 320;
  const shadowContext = shadowCanvas.getContext('2d');
  shadowContext.filter = 'blur(14px)';
  shadowContext.fillStyle = '#00040E';
  shadowContext.beginPath();
  shadowContext.roundRect(30, 30, 452, 260, 8);
  shadowContext.fill();
  const shadowTexture = new THREE.CanvasTexture(shadowCanvas);
  shadowTexture.colorSpace = THREE.SRGBColorSpace;
  resources.push(shadowTexture);

  function makePaper(image, w, h, index) {
    if (!image) throw new Error(`PPT motion: missing image ${index}`);
    const texture = new THREE.Texture(image);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.minFilter = THREE.LinearFilter;
    texture.magFilter = THREE.LinearFilter;
    texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    texture.needsUpdate = true;
    const group = new THREE.Group();
    const bodyMaterial = new THREE.MeshStandardMaterial({
      color: 0xe5e3df, roughness: .35, metalness: .12,
    });
    const bodyGeometry = new THREE.BoxGeometry(w + 8, h + 8, 10);
    const body = new THREE.Mesh(bodyGeometry, bodyMaterial);
    group.add(body);
    const faceGeometry = new THREE.PlaneGeometry(w, h);
    const faceMaterial = new THREE.MeshBasicMaterial({ map: texture, side: THREE.FrontSide });
    const face = new THREE.Mesh(faceGeometry, faceMaterial);
    face.position.z = 5.15;
    group.add(face);
    const edgeGeometry = new THREE.EdgesGeometry(bodyGeometry);
    const edgeMaterial = new THREE.LineBasicMaterial({ color: 0xeaba74, transparent: true, opacity: .50 });
    const edges = new THREE.LineSegments(edgeGeometry, edgeMaterial);
    group.add(edges);
    const shadowGeometry = new THREE.PlaneGeometry(w + 85, h + 85);
    const shadowMaterial = new THREE.MeshBasicMaterial({
      map: shadowTexture, transparent: true, opacity: .25, depthWrite: false,
    });
    const shadow = new THREE.Mesh(shadowGeometry, shadowMaterial);
    shadow.position.set(12, -26, -9);
    group.add(shadow);
    stage.add(group);
    resources.push(texture, bodyMaterial, bodyGeometry, faceGeometry,
      faceMaterial, edgeGeometry, edgeMaterial, shadowGeometry, shadowMaterial);
    return { group, w, h, index, edgeMaterial };
  }

  const slides = Array.from({ length: 6 }, (_, i) => makePaper(getImage(`slide-${i + 1}`), 1100, 618.75, i + 1));
  const figure = makePaper(getImage('figure'), 1400, 583.33, 'figure');

  function pose(paper, x, y, z, scale = 1, ry = 0, rx = 0, rz = 0) {
    const g = paper.group;
    g.visible = true;
    g.position.set(x, y, z);
    g.scale.setScalar(scale);
    g.rotation.set(rx, ry, rz);
  }

  function cameraTo(x, y, z, targetX = 0, targetY = -55, targetZ = 0) {
    camera.position.set(x, y, z);
    camera.lookAt(targetX, targetY, targetZ);
    camera.updateMatrixWorld();
    stage.updateMatrixWorld(true);
  }

  function project(paper, x, y, z = 7) {
    const v = new THREE.Vector3(x, y, z);
    v.applyMatrix4(paper.group.matrixWorld).project(camera);
    return { x: (v.x + 1) * width / 2, y: (1 - v.y) * height / 2 };
  }

  function text(ctx, str, x, y, size = 30, color = '#FFF8ED', weight = 500, align = 'left') {
    ctx.fillStyle = color;
    ctx.font = `${weight} ${size}px ${font}`;
    ctx.textAlign = align;
    ctx.textBaseline = 'middle';
    ctx.fillText(str, x, y);
  }

  function backdrop(ctx, t, strength = 1) {
    const grad = ctx.createLinearGradient(0, 0, width, height);
    grad.addColorStop(0, '#0B192A');
    grad.addColorStop(.55, '#111E30');
    grad.addColorStop(1, '#050C17');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, width, height);
    let glow = ctx.createRadialGradient(width * .62, height * .68, 0,
      width * .62, height * .68, width * .54);
    glow.addColorStop(0, `rgba(86,123,167,${.21 * strength})`);
    glow.addColorStop(.6, 'rgba(35,65,102,.08)');
    glow.addColorStop(1, 'rgba(10,20,30,0)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);
    glow = ctx.createRadialGradient(width * .17, height * .81, 0,
      width * .17, height * .81, width * .43);
    glow.addColorStop(0, 'rgba(230,145,49,.13)');
    glow.addColorStop(1, 'rgba(230,145,49,0)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);
    // A low-contrast moving horizon makes depth readable without decorating
    // the source illustrations or hiding the paper's text.
    ctx.save();
    ctx.strokeStyle = '#9FC7EC10';
    ctx.lineWidth = 1;
    const horizon = height * .81;
    for (let i = -8; i <= 8; i++) {
      ctx.beginPath();
      ctx.moveTo(width * .50 + i * 32 + Math.sin(t * .4) * 15, horizon);
      ctx.lineTo(width * .5 + i * 245, height);
      ctx.stroke();
    }
    for (let i = 0; i < 6; i++) {
      const y = horizon + 15 + i * i * 7;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke();
    }
    ctx.restore();
  }

  function heading(ctx, overline, headline, t, { size = 60, x = 98, y = 176 } = {}) {
    const p = ease(t / .52);
    ctx.save();
    ctx.globalAlpha *= p;
    text(ctx, overline, x, y - 58 + (1 - p) * 18, 19, '#E9B36E', 650);
    text(ctx, headline, x, y + (1 - p) * 26, size, '#FFF8EE', 650);
    ctx.restore();
  }

  function footer(ctx, words, t, at = .55) {
    const p = ease((t - at) / .65);
    ctx.save();
    ctx.globalAlpha *= p;
    let x = 100;
    words.forEach((word, i) => {
      text(ctx, word, x, 1003 + (1 - p) * 16, 24, i === 0 ? '#F5C286' : '#AABACD', 500);
      ctx.font = `500 24px ${font}`;
      x += ctx.measureText(word).width + 36;
      if (i < words.length - 1) {
        ctx.fillStyle = '#A37F50';
        ctx.beginPath(); ctx.arc(x - 18, 1003 + (1 - p) * 16, 2.3, 0, Math.PI * 2); ctx.fill();
      }
    });
    ctx.restore();
  }

  function render(ctx) {
    renderer.render(scene, camera);
    ctx.drawImage(renderer.domElement, 0, 0, width, height);
  }

  function orbit(ctx, t, duration) {
    const time = t * 6.1 / duration;
    backdrop(ctx, time);
    // Opening: a real six-page gallery passes a lateral camera. At 1.9 s,
    // the method page pulls out of the gallery and lands square to camera.
    const a = smooth(time / 2.05);
    const focus = smooth((time - 1.65) / 1.30);
    const breathe = smooth((time - 4.55) / 1.50);
    const hero = 2;
    for (let i = 0; i < slides.length; i++) {
      const offset = i - 2;
      const arcX = offset * 665;
      const arcZ = -Math.abs(offset) * 165 - 60;
      const arcY = -68 + Math.sin(i * .9 + time * .22) * 38;
      const endX = i === hero ? 0 : (i < hero ? -860 - i * 45 : 840 + (i - hero) * 65);
      const endY = i === hero ? -130 : -90 + (i % 2 ? 45 : -45);
      const endZ = i === hero ? 125 : -320 - Math.abs(offset) * 190;
      pose(slides[i], mix(arcX, endX, focus), mix(arcY, endY, focus), mix(arcZ, endZ, focus),
        i === hero ? mix(.84, 1.05, focus) : mix(.76, .66, focus),
        mix(-offset * .17, i === hero ? 0 : offset > 0 ? -.17 : .17, focus),
        mix(.035 * Math.cos(i), 0, focus), mix(offset * .018, 0, focus));
    }
    cameraTo(mix(-1120, 215, a) * (1 - focus),
      mix(120, 26, focus), mix(mix(2150, 1820, a), 1430 + 45 * breathe, focus),
      mix(-355, 0, focus), -86, 0);
    render(ctx);
    heading(ctx, 'ACADEMIC PRESENTATION / 真实成果', '你的研究，值得好好呈现。', time);
    footer(ctx, ['论文原图', '方法结构', '可编辑PPTX'], time, .65);
    // The rail glides rather than flickering; the hero index is the actual
    // source page shown on screen.
    const p = ease((time - 2.7) / .6);
    ctx.save(); ctx.globalAlpha *= p;
    text(ctx, '03', 1720, 1000, 38, '#F4C182', 650);
    text(ctx, '/ 06', 1785, 1000, 24, '#92A6BD', 500);
    ctx.restore();
  }

  function traceBox(ctx, paper, node, alpha, progress = 1) {
    const cx = ([162, 455, 748, 1041][node] / 1200 - .5) * paper.w;
    const cy = (.5 - 240 / 500) * paper.h;
    const halfW = 244 / 1200 * paper.w / 2 + 10;
    const halfH = 142 / 500 * paper.h / 2 + 8;
    const corners = [[cx - halfW, cy + halfH], [cx + halfW, cy + halfH],
      [cx + halfW, cy - halfH], [cx - halfW, cy - halfH]]
      .map(([x, y]) => project(paper, x, y, 12));
    ctx.save(); ctx.globalAlpha *= clamp(alpha);
    ctx.strokeStyle = '#ECA856'; ctx.lineWidth = 4;
    ctx.shadowColor = '#E9984F88'; ctx.shadowBlur = 18;
    ctx.beginPath();
    ctx.moveTo(corners[0].x, corners[0].y);
    let remaining = clamp(progress) * 4;
    for (let i = 0; i < 4; i++) {
      const a = corners[i], b = corners[(i + 1) % 4];
      const p = Math.min(1, remaining);
      if (p <= 0) break;
      ctx.lineTo(mix(a.x, b.x, p), mix(a.y, b.y, p));
      remaining--;
    }
    ctx.stroke();
    ctx.restore();
  }

  function focus(ctx, t, duration) {
    const time = t * 6.1 / duration;
    backdrop(ctx, time, .9);
    const emerge = smooth(time / 1.25);
    const land = smooth((time - 4.70) / 1.10);
    pose(slides[2], mix(0, -255, emerge), -90, mix(70, -500, emerge),
      mix(1.05, .89, emerge), mix(0, -.26, emerge), .015, -.01);
    // Extract the original embedded diagram as a separate physical layer.
    // Its pixels remain unchanged: orange tracing highlights existing nodes.
    pose(figure, mix(0, 90, emerge), mix(-90, -138, emerge), mix(82, 175, emerge),
      mix(.66, .90, emerge), mix(0, -.018, emerge), 0, 0);
    const move = smooth((time - 1.35) / 2.6);
    const cameraX = mix(-190, 205, move) * emerge * (1 - land);
    cameraTo(cameraX, mix(50, 25, emerge),
      mix(1515, 1330, emerge) + 80 * land,
      mix(-100, 100, move) * emerge * (1 - land), -107, 65);
    render(ctx);
    heading(ctx, '原始图示 / 方法解释', '让原图，成为论证的一部分。', time, { size: 57 });
    for (let i = 0; i < 4; i++) {
      const at = 1.3 + i * .72;
      const growth = ease((time - at) / .45);
      const linger = 1 - smooth((time - at - 1.0) / .85);
      traceBox(ctx, figure, i, growth * mix(linger, .32, land), growth);
      if (i < 3 && time > at + .40) {
        const a = project(figure, (285 + i * 293) / 1200 * figure.w - figure.w / 2,
          (.5 - 240 / 500) * figure.h, 14);
        const b = project(figure, (331 + i * 293) / 1200 * figure.w - figure.w / 2,
          (.5 - 240 / 500) * figure.h, 14);
        const p = ease((time - at - .40) / .22);
        ctx.save(); ctx.globalAlpha *= .8 * growth;
        ctx.strokeStyle = '#F6C383'; ctx.lineWidth = 5;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(mix(a.x, b.x, p), mix(a.y, b.y, p)); ctx.stroke();
        ctx.restore();
      }
    }
    const labels = ['定位问题', '检索资料', '组织证据', '生成并核对'];
    const active = clamp(Math.floor((time - 1.3) / .72), 0, 3);
    ctx.save(); ctx.globalAlpha *= ease((time - 1.05) / .6);
    text(ctx, labels[active], width / 2, 939, 34, '#F2BE7D', 650, 'center');
    ctx.restore();
    footer(ctx, ['原图与正文共存', '来源保留', '继续人工核对'], time, 1.0);
  }

  function wall(ctx, t, duration) {
    const time = t * 4.6 / duration;
    backdrop(ctx, time, 1.12);
    const expand = ease(time / 1.35);
    const fold = smooth((time - 2.6) / 1.30);
    const swing = pulse(time / 2.25);
    for (let i = 0; i < slides.length; i++) {
      const col = i % 3, row = Math.floor(i / 3);
      const spread = ease((time - i * .055) / 1.35);
      const localFold = smooth((time - 2.55 - (5 - i) * .045) / 1.1);
      const gridX = (col - 1) * 595;
      const gridY = row === 0 ? 120 : -245;
      const startX = (i - 2.5) * 31;
      const startZ = i === 2 ? 35 : -85 - Math.abs(i - 2) * 28;
      const x = mix(mix(startX, gridX, spread), i === 0 ? 0 : (i - 2.5) * 8, localFold);
      const y = mix(mix(-60 - i * 3, gridY, spread), -110 - i * 4, localFold);
      const z = mix(mix(startZ, row ? 14 : -18, spread), i === 0 ? 85 : 35 - i * 20, localFold);
      const scale = mix(mix(i === 2 ? 1 : .93, .475, spread), i === 0 ? 1.06 : 1.025 - i * .008, localFold);
      const ry = mix((col - 1) * .09 * (1 - spread) + .16 * pulse(time / 1.35),
        i === 0 ? 0 : -.015 * i, localFold);
      const rz = mix((i - 2.5) * .006 * (1 - spread), i === 0 ? 0 : .003 * i, localFold);
      pose(slides[i], x, y, z, scale, ry, (row ? -.045 : .045) * (1 - spread), rz);
    }
    cameraTo(-210 * swing * (1 - fold), 42 + 26 * swing,
      mix(mix(1480, 1520, expand), 1450, fold),
      -25 * swing * (1 - fold), mix(-65, -83, fold), 0);
    render(ctx);
    heading(ctx, '不是终点 / 成果仍可编辑', '从一篇资料，到一套完整表达。', time, { size: 57 });
    // Page indices attach to their physical slides, so they travel with the
    // gallery and disappear before the fold overlaps them.
    const labelAlpha = ease((time - .9) / .35) * (1 - smooth((time - 2.5) / .4));
    ctx.save(); ctx.globalAlpha *= labelAlpha;
    for (const slide of slides) {
      const p = project(slide, -slide.w / 2, -slide.h / 2 - 27);
      text(ctx, String(slide.index).padStart(2, '0'), p.x, p.y, 19, '#C2D0E0', 550);
    }
    ctx.restore();
    footer(ctx, ['下载PPTX', '改内容', '继续完善'], time, .4);
    ctx.save(); ctx.globalAlpha *= ease((time - 3.8) / .4);
    text(ctx, '一套完整汇报', 1675, 1003, 25, '#F4C286', 550, 'right');
    ctx.restore();
  }

  const draws = { 'ppt-orbit': orbit, 'ppt-focus': focus, 'ppt-wall': wall };
  return {
    draw(ctx, key, t, duration = key === 'ppt-wall' ? 4.6 : 6.1) {
      if (!draws[key]) throw new Error(`Unknown PPT motion scene: ${key}`);
      // Reset all visibility and transforms on every frame to make arbitrary
      // seeks, thumbnail capture, and parallel export reproducible.
      slides.forEach(p => { p.group.visible = false; });
      figure.group.visible = false;
      ctx.save();
      ctx.scale(width / 1920, height / 1080);
      // Stage geometry is designed for 1920 × 1080. The production renderer
      // uses this size, but labels can also scale for lower-resolution previews.
      if (width === 1920 && height === 1080) {
        draws[key](ctx, Math.max(0, t), duration);
      } else {
        ctx.restore();
        ctx.save();
        draws[key](ctx, Math.max(0, t), duration);
      }
      ctx.restore();
    },
    dispose() {
      resources.forEach(r => r.dispose());
      renderer.dispose();
    },
  };
}
