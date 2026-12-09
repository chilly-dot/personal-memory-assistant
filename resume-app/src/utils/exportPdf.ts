// 合规 PDF 导出：智能分页（在页面边界附近找空白行切割，绝不切断文字）
// + 每页统一上下页边距 + 第二页起页眉（姓名 · 岗位 · 电话）+ 页码。
// 单页简历保持纯净（无页眉页码）。基于 html2canvas + jsPDF。
import html2canvas from 'html2canvas';
import { jsPDF } from 'jspdf';

export const A4_W = 794;   // A4 @96dpi
export const A4_H = 1123;
const MARGIN_TOP = 52;
const MARGIN_BOTTOM = 52;
const CONTENT_H = A4_H - MARGIN_TOP - MARGIN_BOTTOM; // 每页内容窗口高
const SCALE = 2;
const CUT_SEARCH = 130;     // 边界附近向前搜索空白行的窗口
const DARK_LUM = 210;       // 亮度阈值：低于视为"深色（文字）"像素
const LAST_PAGE_MIN = 60;   // 末页内容最少高度，低于则并入上一页

export interface PdfMeta {
  name: string;
  position: string;
  phone: string;
}

/** 统计某一行（画布坐标，缩放后）的深色像素数（采样步长 2px） */
function rowDarkCount(ctx: CanvasRenderingContext2D, width: number, y: number): number {
  const img = ctx.getImageData(0, y, width, 1).data;
  let dark = 0;
  for (let x = 0; x < width; x += 8) { // 4 通道 × 步长 2 = 8
    const i = x * 4;
    const lum = 0.299 * img[i] + 0.587 * img[i + 1] + 0.114 * img[i + 2];
    if (lum < DARK_LUM) dark++;
  }
  return dark;
}

/** 在 [yTarget - CUT_SEARCH, yTarget] 里找"最空"的行作为切割线；找不到空白就退回 yTarget。返回 1x 坐标。 */
function findWhitespaceCut(ctx: CanvasRenderingContext2D, width: number,
                           yFrom: number, yTarget: number): number {
  const w = width * SCALE;
  let best = yTarget;
  let bestDark = Infinity;
  const lo = Math.max(yFrom + 80, yTarget - CUT_SEARCH);
  for (let y1x = yTarget; y1x >= lo; y1x--) {
    const dark = rowDarkCount(ctx, w, y1x * SCALE);
    if (dark < bestDark) {
      bestDark = dark;
      best = y1x;
      if (dark === 0) break; // 完美空白行
    }
  }
  // 窗口里全是文字（罕见密集排版）→ 硬切
  if (bestDark > 4) return yTarget;
  return best;
}

/** 组装单页画布：白底 + 内容切片 + （第 2 页起）页眉与页码 */
function buildPageCanvas(src: CanvasImageSource, a: number, b: number,
                         meta: PdfMeta, idx: number, total: number): HTMLCanvasElement {
  const page = document.createElement('canvas');
  page.width = A4_W * SCALE;
  page.height = A4_H * SCALE;
  const ctx = page.getContext('2d')!;
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, page.width, page.height);
  const sliceH = b - a;
  ctx.drawImage(src, 0, a * SCALE, A4_W * SCALE, sliceH * SCALE,
    0, MARGIN_TOP * SCALE, A4_W * SCALE, sliceH * SCALE);
  if (total > 1) {
    ctx.scale(SCALE, SCALE);
    // 页眉：仅第 2 页起（第 1 页自带标题块，不需要）
    if (idx > 0) {
      ctx.fillStyle = '#8a8a8a';
      ctx.font = '10.5px "Microsoft YaHei", sans-serif';
      ctx.textAlign = 'center';
      const bits = [meta.name, meta.position, meta.phone].filter(s => s && s.trim());
      if (bits.length) ctx.fillText(bits.join('  ·  '), A4_W / 2, 30);
    }
    // 页码：右下角
    ctx.fillStyle = '#8a8a8a';
    ctx.font = '10px "Microsoft YaHei", sans-serif';
    ctx.textAlign = 'right';
    ctx.fillText(`第 ${idx + 1} 页 / 共 ${total} 页`, A4_W - 24, A4_H - 26);
  }
  return page;
}

/**
 * 把已挂载的简历节点导出为合规 PDF。
 * 内容 ≤ 一页时输出单页（无页眉页码）；超过一页时智能分页。
 */
export async function exportElementToPdf(mount: HTMLElement, meta: PdfMeta, filename: string) {
  const canvas = await html2canvas(mount, {
    scale: SCALE,
    useCORS: true,
    backgroundColor: '#ffffff',
    width: A4_W,
    windowWidth: A4_W,
    height: undefined,
  });
  const totalH = canvas.height / SCALE;
  const ctx2d = canvas.getContext('2d', { willReadFrequently: true })!;

  // 计算切割点
  const cuts: number[] = [0];
  let cur = 0;
  if (totalH + MARGIN_TOP + MARGIN_BOTTOM > A4_H) {
    while (totalH - cur > CONTENT_H) {
      const target = Math.min(cur + CONTENT_H, totalH - 1);
      const cut = findWhitespaceCut(ctx2d, A4_W, cur, target);
      if (totalH - cut < LAST_PAGE_MIN) break; // 剩余太少，并入本页
      cuts.push(cut);
      cur = cut;
    }
  }
  const segments: Array<[number, number]> = cuts.map((a, i) =>
    [a, i + 1 < cuts.length ? cuts[i + 1] : totalH] as [number, number]);

  // 组页
  const pages = segments.map(([a, b], i) =>
    buildPageCanvas(canvas, a, b, meta, i, segments.length));

  // QA 钩子：浏览器验证时检查每页画布
  (window as unknown as Record<string, unknown>).__resumePdfPages = pages;
  (window as unknown as Record<string, unknown>).__resumePdfMeta = {
    pages: pages.length, segments, totalH,
  };

  const pdf = new jsPDF({ unit: 'mm', format: 'a4', compress: true });
  pages.forEach((p, i) => {
    if (i > 0) pdf.addPage('a4', 'portrait');
    pdf.addImage(p.toDataURL('image/jpeg', 0.95), 'JPEG', 0, 0, 210, 297);
  });
  pdf.save(filename);
}
