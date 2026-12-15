// three-bg.js · ThreeUI CloudField 3D 全局背景
//
// 通过 importmap + esm.sh 免构建引入 threeui 官方 React 组件（CloudField，
// mode="light" + hue 调成暖金色调），渲染在内容层之下、CSS 光晕之上。
// 防线（任一命中即静默回退到现有 CSS 背景，页面功能不受影响）：
//   - 系统"减少动态"偏好 → 不加载
//   - WebGL 不可用 → 不加载
//   - CDN 加载失败 / React 渲染异常 → 捕获并隐藏容器
//   - 挂载后 4s 内没有 <canvas> 出现 → 判定渲染失败，隐藏容器
// 鼠标视差：容器整体 transform（rotateX/Y + translate），rAF 线性插值，不干扰组件内部。

let mounted = false;

export function initThreeBg() {
  const host = document.getElementById('threeui-bg');
  // The shared application theme hides this decoration. Do not allocate a
  // WebGL context or fetch React / the 5.47 MiB bundle for an invisible host.
  if (!host || host.hidden || getComputedStyle(host).display === 'none') return;
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  if (!webglAvailable()) return;
  const start = () => {
    mount().catch((err) => {
      console.warn('[three-bg] 加载失败，回退 CSS 背景:', err && err.message ? err.message : err);
      const host = document.getElementById('threeui-bg');
      if (host) host.style.display = 'none';
    });
  };
  if (document.readyState === 'complete') setTimeout(start, 300);
  else window.addEventListener('load', () => setTimeout(start, 300), { once: true });
}

function webglAvailable() {
  try {
    const c = document.createElement('canvas');
    return !!(c.getContext('webgl2') || c.getContext('webgl'));
  } catch {
    return false;
  }
}

async function mount() {
  if (mounted) return;
  const host = document.getElementById('threeui-bg');
  if (!host || host.hidden || getComputedStyle(host).display === 'none') return;

  // threeui 官方 bundle 已自托管（assets/vendor/threeui.mjs，MIT），
  // 内部 bare specifier 'react'/'three' 由 index.html 的 importmap 解析
  // （保证全局唯一 React / three 实例）。
  const [{ createRoot }, React, ui] = await Promise.all([
    import('react-dom/client'),
    import('react'),
    import('/static/assets/vendor/threeui.mjs'),
  ]);
  if (typeof ui.CloudField !== 'function' && !ui.CloudField) {
    throw new Error('CloudField 组件不存在于导出中');
  }

  createRoot(host).render(
    React.createElement(ui.NebulaBackground, {
      mode: 'light',
      hue: 110,         // 从粉色区再旋转至金琥珀区（实测调优）
      saturation: 1.25,
      brightness: 1.15,
      style: { width: '100%', height: '100%' },
    }),
  );
  mounted = true;
  bindParallax(host);

  // 渲染验证：CloudField 渲染的是自包含 iframe（场景在 iframe 文档内），
  // 8s 内应出现 iframe 或 canvas，否则视为失败回退
  setTimeout(() => {
    if (!host.querySelector('iframe, canvas')) {
      console.warn('[three-bg] CloudField 未渲染出 iframe/canvas，回退 CSS 背景');
      host.style.display = 'none';
    }
  }, 8000);
}

/** 鼠标视差：目标值随光标变化，rAF 内 4% 线性逼近（缓慢缓动）。 */
function bindParallax(host) {
  let tx = 0, ty = 0, cx = 0, cy = 0;
  window.addEventListener('mousemove', (e) => {
    tx = (e.clientX / window.innerWidth - 0.5) * 2;   // -1..1
    ty = (e.clientY / window.innerHeight - 0.5) * 2;
  }, { passive: true });

  const tick = () => {
    cx += (tx - cx) * 0.04;
    cy += (ty - cy) * 0.04;
    host.style.transform =
      `perspective(900px) rotateX(${(-cy * 1.2).toFixed(3)}deg) rotateY(${(cx * 1.6).toFixed(3)}deg)`;
    requestAnimationFrame(tick);
  };
  tick();
}
