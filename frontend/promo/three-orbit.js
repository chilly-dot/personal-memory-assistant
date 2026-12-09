// Deterministic adaptation of ThreeUI's OrbitalSphereBackground renderer.
// Original: https://github.com/MengTo/threeui/blob/main/src/shaders/orbital-sphere/orbitalSphereRenderer.ts
// Copyright (c) 2026 Meng To. MIT license: see THREEUI-LICENSE.txt.
// Changes: seeded geometry, amber palette, absolute-time motion, video-safe canvas.
import * as THREE from './three.module.js';

const TAU = Math.PI * 2;
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
let seed = 20261003;
const random = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;

export function createOrbit(canvas, pixelRatio = 1) {
  const renderer = new THREE.WebGLRenderer({
    canvas, alpha: true, antialias: true, preserveDrawingBuffer: true,
    powerPreference: 'high-performance',
  });
  renderer.setPixelRatio(pixelRatio);
  renderer.setClearColor(0x000000, 0);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, 1280 / 720, 0.1, 100);
  camera.position.z = 8.4;
  const group = new THREE.Group();
  scene.add(group);

  // Fibonacci sphere with the same noise-gated point topology as ThreeUI.
  const positions = [];
  const colors = [];
  const bright = new THREE.Color('#ffe0a0');
  const dim = new THREE.Color('#805123');
  for (let i = 0; i < 12500; i++) {
    const phi = Math.acos(-1 + 2 * i / 12500);
    const theta = Math.sqrt(12500 * Math.PI) * phi;
    const x = 2.05 * Math.cos(theta) * Math.sin(phi);
    const y = 2.05 * Math.sin(theta) * Math.sin(phi);
    const z = 2.05 * Math.cos(phi);
    const noise = Math.sin(x * 3.5) * Math.cos(y * 3.5) * Math.sin(z * 3.5) + Math.cos(x * 6) * 0.4;
    if (noise <= -0.1) continue;
    const stretch = 1 + noise * 0.1;
    positions.push(x * stretch, y * stretch, z * stretch);
    const color = dim.clone().lerp(bright, clamp(0.35 + noise * 0.5, 0, 1));
    colors.push(color.r, color.g, color.b);
  }
  const pointsGeometry = new THREE.BufferGeometry();
  pointsGeometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  pointsGeometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  const pointsMaterial = new THREE.PointsMaterial({
    size: 0.022, vertexColors: true, transparent: true, opacity: 0.92,
    blending: THREE.AdditiveBlending, depthWrite: false,
  });
  group.add(new THREE.Points(pointsGeometry, pointsMaterial));

  const orbitMaterial = new THREE.LineBasicMaterial({
    color: 0xffb74f, transparent: true, opacity: 0.30,
    blending: THREE.AdditiveBlending, depthWrite: false,
  });
  const orbits = [];
  const resources = [pointsGeometry, pointsMaterial, orbitMaterial];
  for (let i = 0; i < 6; i++) {
    const radius = 2.05 * (1.11 + random() * 0.22);
    const curve = [];
    for (let j = 0; j <= 128; j++) {
      const a = j / 128 * TAU;
      curve.push(Math.cos(a) * radius, Math.sin(a) * radius, Math.sin(a * 4) * 0.12);
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(curve, 3));
    resources.push(geometry);
    const line = new THREE.Line(geometry, orbitMaterial);
    const base = [(random() - 0.5) * Math.PI, random() * TAU, random() * TAU];
    line.rotation.set(...base);
    group.add(line);
    orbits.push({ line, base, direction: i % 2 ? -1 : 1 });
    if (i % 2 === 1) {
      const nodeGeometry = new THREE.SphereGeometry(0.035, 10, 10);
      const nodeMaterial = new THREE.MeshBasicMaterial({ color: 0xffdf9c });
      const node = new THREE.Mesh(nodeGeometry, nodeMaterial);
      const a = random() * TAU;
      node.position.set(Math.cos(a) * radius, Math.sin(a) * radius, 0);
      line.add(node);
      resources.push(nodeGeometry, nodeMaterial);
    }
  }

  let width = 0, height = 0;
  function resize() {
    const w = canvas.clientWidth || 1280;
    const h = canvas.clientHeight || 720;
    if (w === width && h === height) return;
    width = w; height = h;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }

  function render(t, { x = 0, y = 0, scale = 1, opacity = 1 } = {}) {
    resize();
    group.position.set(x, y, -0.1);
    group.scale.setScalar(scale);
    group.rotation.set(0.18 + 0.10 * Math.sin(t * 0.19), t * 0.115, -0.10);
    orbits.forEach(({ line, base, direction }, i) => {
      line.rotation.set(base[0], base[1], base[2] + direction * t * (0.035 + i * 0.008));
    });
    canvas.style.opacity = String(clamp(opacity, 0, 1));
    renderer.render(scene, camera);
  }

  return { render, dispose() { resources.forEach(resource => resource.dispose()); renderer.dispose(); } };
}
