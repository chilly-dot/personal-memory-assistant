/** Deterministic, editable academic typesetting. No decorative cards or artwork. */
'use strict';
const fs = require('fs');
const path = require('path');
let PptxGenJS;
try { PptxGenJS = require('pptxgenjs'); }
catch { PptxGenJS = require(path.join(require('child_process').execSync('npm root -g').toString().trim(), 'pptxgenjs')); }

const THEMES = {
  ivory: { bg: 'FAF9F6', ink: '152C3B', body: '344754', muted: '66747C', accent: '9B4148', secondary: '267469', line: 'D9DFDF', surface: 'FFFFFF' },
  'deep-blue': { bg: 'F8FAFC', ink: '153451', body: '344A5F', muted: '667A8A', accent: '256A91', secondary: '9A7141', line: 'D9E2E8', surface: 'FFFFFF' },
  'dark-tech': { bg: '101C28', ink: 'F0F5F8', body: 'D4DEE7', muted: '9AAEBE', accent: '70D7CD', secondary: 'EBC992', line: '3A4A58', surface: '192938' },
};
const W = 13.333, H = 7.5, M = 0.7;
let imageSize;
try { imageSize = require('image-size').imageSize; }
catch { imageSize = require(path.join(require('child_process').execSync('npm root -g').toString().trim(), 'image-size')).imageSize; }
const FONT = 'Microsoft YaHei';
let serial = 0;
const role = (name) => `${name}_${++serial}`;

function rich(value, T) {
  // Optional **emphasis** stays editable and uses weight and colour together.
  return String(value || '').split(/(\*\*[^*]+\*\*)/g).filter(Boolean).map(t => ({
    text: t.startsWith('**') ? t.slice(2, -2) : t,
    options: t.startsWith('**') ? { bold: true, color: T.accent } : {},
  }));
}
function text(slide, T, value, x, y, w, h, size = 21, opts = {}) {
  if (!value) return;
  slide.addText(rich(value, T), { x, y, w, h, fontFace: FONT, fontSize: size,
    color: T.body, margin: 0, breakLine: false, valign: 'top',
    paraSpaceAfterPt: 6, lineSpacingMultiple: 1.18,
    objectName: role('BODY'), ...opts });
}
function rule(slide, T, x, y, w, color = T.line, width = 0.6) {
  slide.addShape('line', { x, y, w, h: 0, line: { color, width }, objectName: role('LABEL') });
}
function footer(slide, T, d, ctx) {
  rule(slide, T, M, 6.98, W - 2 * M);
  const source = d.source || '';
  text(slide, T, source, M, 7.08, 10.7, 0.24, 10, { color: T.muted, objectName: role('SOURCE') });
  text(slide, T, `${String(ctx.pageIdx).padStart(2, '0')} / ${ctx.total}`, W - M - 1, 7.06, 1, 0.27, 11,
    { color: T.muted, align: 'right', fontFace: 'Arial', objectName: role('PAGE_NUMBER') });
  slide.addNotes([d.source || '', d.caption || '', ...(d.notes ? [d.notes] : [])].filter(Boolean).join('\n'));
}
function header(slide, T, d, ctx) {
  if (d.kicker) text(slide, T, d.kicker.replace(/^[一二三四五六七八九十]+、/, ''), M, 0.3, 10, 0.24, 11,
    { color: T.accent, bold: true, objectName: role('LABEL') });
  text(slide, T, d.title, M, 0.72, W - 2 * M, 0.67, 30,
    { color: T.ink, bold: true, objectName: role('TITLE') });
  footer(slide, T, d, ctx);
}
function items(slide, T, values, box, opts = {}) {
  const list = (values || []).filter(Boolean);
  if (!list.length) throw new Error('内容页缺少正文，请补充原文素材');
  const gap = opts.gap || 0.18;
  const step = (box.h + gap) / list.length;
  const size = opts.size || 22;
  list.forEach((v, i) => {
    const x = box.x + (opts.numbered ? 0.68 : 0);
    if (opts.numbered) text(slide, T, String(i + 1).padStart(2, '0'), box.x, box.y + i * step + 0.02, 0.53, 0.4, 19,
      { color: T.accent, fontFace: 'Arial', bold: true, objectName: role('LABEL') });
    text(slide, T, v, x, box.y + i * step, box.w - (x - box.x), step - gap, size);
  });
}
function emphasis(slide, T, value) {
  if (!value) return;
  rule(slide, T, M, 6.13, 1.0, T.accent, 1.6);
  text(slide, T, value, M, 6.32, W - 2 * M, 0.48, 18,
    { bold: true, color: T.accent });
}
function figure(slide, T, d, ctx, box) {
  const filename = path.basename(d.figure || '');
  if (!filename || filename !== d.figure) throw new Error('图片引用不合法');
  const file = path.join(ctx.assetsDir || '.', filename);
  if (!fs.existsSync(file)) throw new Error(`缺少论文图片：${filename}`);
  const dimensions = imageSize(fs.readFileSync(file));
  const scale = Math.min(box.w / dimensions.width, box.h / dimensions.height);
  const w = dimensions.width * scale, h = dimensions.height * scale;
  slide.addImage({ path: file, x: box.x + (box.w - w) / 2,
    y: box.y + (box.h - h) / 2, w, h,
    altText: d.caption || d.title, objectName: role('FIGURE') });
  if (d.caption) text(slide, T, d.caption, box.x, box.y + box.h + 0.12, box.w, 0.52, 11,
    { color: T.muted, objectName: role('CAPTION') });
}

const LAYOUTS = {
  cover(slide, T, d, ctx) {
    text(slide, T, ctx.deck.subtitle || '文献汇报', M, 0.73, 11.9, 0.35, 14,
      { color: T.accent, bold: true, objectName: role('LABEL') });
    const title = d.title || ctx.deck.title;
    text(slide, T, title, M, 1.68, 10.9, 2.05, title.length > 32 ? 36 : 42,
      { color: T.ink, bold: true, objectName: role('TITLE') });
    if (ctx.deck.paper_title) text(slide, T, ctx.deck.paper_title, M, 4.03, 10.6, 0.95, 19,
      { color: T.muted, fontFace: 'Georgia', italic: true });
    rule(slide, T, M, 5.51, W - 2 * M);
    text(slide, T, [ctx.deck.author, ctx.deck.date].filter(Boolean).join('   '), M, 5.83, 9, 0.4, 15,
      { color: T.muted });
    text(slide, T, ctx.deck.reference || '', M, 6.37, 10.9, 0.44, 11,
      { color: T.muted, objectName: role('SOURCE') });
    slide.addNotes(ctx.deck.reference || '');
  },
  agenda(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    const values = ctx.deck.sections || [];
    const n = values.length;
    values.forEach((v, i) => {
      const y = 1.85 + i * Math.min(0.73, 4.45 / Math.max(n, 1));
      text(slide, T, String(i + 1).padStart(2, '0'), M, y, 0.65, 0.45, 19,
        { fontFace: 'Arial', color: T.accent });
      text(slide, T, v, 1.62, y - 0.02, 10.5, 0.5, 23, { color: T.ink });
    });
  },
  section(slide, T, d, ctx) {
    text(slide, T, 'SAR ATR', M, 0.57, 10, 0.4, 13, { color: T.accent, fontFace: 'Arial' });
    text(slide, T, d.title, M, 2.75, 11.7, 1.5, 42, { color: T.ink, bold: true, objectName: role('TITLE') });
    footer(slide, T, d, ctx);
  },
  closing(slide, T, d, ctx) {
    text(slide, T, d.title || '讨论', M, 1.8, 11.7, 1, 42,
      { color: T.ink, bold: true, objectName: role('TITLE') });
    if (d.subtitle) text(slide, T, d.subtitle, M, 3.1, 11, 1.2, 25, { color: T.muted });
    footer(slide, T, d, ctx);
  },
  bullets(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    items(slide, T, d.bullets, { x: M, y: 1.93, w: 11.65, h: d.emphasis ? 3.95 : 4.67 }, { numbered: true, size: 24 });
    emphasis(slide, T, d.emphasis);
  },
  twoCol(slide, T, d, ctx) { columns(slide, T, d, ctx, d.cols, 2); },
  cards3(slide, T, d, ctx) { columns(slide, T, d, ctx, d.cards, 3); },
  flow(slide, T, d, ctx) { columns(slide, T, d, ctx, d.steps, d.steps.length, true); },
  figureLeft(slide, T, d, ctx) { figureSide(slide, T, d, ctx, false); },
  figureRight(slide, T, d, ctx) { figureSide(slide, T, d, ctx, true); },
  figureTop(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    figure(slide, T, d, ctx, { x: M, y: 1.68, w: 11.93, h: d.bullets.length ? 3.78 : 4.67 });
    if (d.bullets.length) items(slide, T, d.bullets, { x: M, y: 6.03, w: 11.9, h: 0.69 }, { size: 17.5 });
  },
  table(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    if (!d.table?.headers?.length || !d.table?.rows?.length) throw new Error('缺少真实表格数据');
    const headCells = d.table.headers.map(t => ({ text: String(t), options: { bold: true, color: T.ink, fill: T.bg } }));
    const rows = d.table.rows.map(r => r.map(v => ({ text: String(v), options: { color: T.body } })));
    const size = headCells.length > 5 ? 13.5 : 17;
    slide.addTable([headCells, ...rows], { x: M, y: 1.88, w: W - 2 * M,
      fontFace: FONT, fontSize: size, color: T.body, fill: T.bg,
      border: [{ type: 'solid', color: T.line, pt: 0.5 }, { type: 'solid', color: T.bg, pt: 0 },
        { type: 'solid', color: T.line, pt: 0.5 }, { type: 'solid', color: T.bg, pt: 0 }],
      margin: [0.13, 0.12, 0.13, 0.12], rowH: 0.65,
      autoPage: false, valign: 'middle', objectName: role('TABLE') });
    emphasis(slide, T, d.emphasis);
  },
  chart(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    if (!d.chart?.series?.length) throw new Error('缺少真实图表数据');
    slide.addChart(d.chart.type === 'line' ? 'line' : 'bar', d.chart.series.map(s => ({
      name: s.name, labels: d.chart.categories, values: s.values })), {
      x: M, y: 1.8, w: 11.9, h: 4.25, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT,
      catAxisLabelFontSize: 15, valAxisLabelFontSize: 13,
      chartColors: [T.accent, T.secondary, T.ink], showLegend: d.chart.series.length > 1,
      legendFontFace: FONT, legendFontSize: 13, showTitle: false,
      showValue: true, dataLabelColor: T.body, dataLabelFormatCode: '0.##', dataLabelFormatCodeSourceLinked: false,
      valGridLine: { color: T.line, width: 0.5 }, showCatName: false, showBorder: false,
      showCatName: false, showMarker: d.chart.type === 'line',
      objectName: role('CHART'), ...d.chart.options });
    emphasis(slide, T, d.emphasis);
  },
  quote(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    text(slide, T, d.quote_text, M + 0.3, 2.34, 10.9, 2.55, 30, { color: T.ink });
    text(slide, T, d.quote_source, M + 0.3, 5.29, 10.8, 0.64, 15, { color: T.muted, objectName: role('SOURCE') });
  },
  conclusion(slide, T, d, ctx) {
    header(slide, T, d, ctx);
    items(slide, T, d.conclusions?.length ? d.conclusions : d.bullets,
      { x: M, y: 1.96, w: 11.7, h: 4.55 }, { numbered: true, size: 25 });
  },
};
function columns(slide, T, d, ctx, values, n, numbered = false) {
  header(slide, T, d, ctx);
  if (!values?.length) throw new Error('缺少对应版式正文');
  const gap = n > 3 ? 0.28 : 0.62;
  const width = (W - 2 * M - gap * (n - 1)) / n;
  values.forEach((v, i) => {
    const x = M + i * (width + gap);
    text(slide, T, String(i + 1).padStart(2, '0'), x, 1.93, width, 0.6, 33,
      { color: T.accent, fontFace: 'Arial', objectName: role('LABEL') });
    rule(slide, T, x, 2.79, width);
    text(slide, T, v.head, x, 3.05, width, 0.85, n > 3 ? 18 : 23, { bold: true, color: T.ink });
    text(slide, T, v.body, x, 4.13, width, 1.9, n > 3 ? 16.5 : 20);
  });
  emphasis(slide, T, d.emphasis);
}
function figureSide(slide, T, d, ctx, right) {
  header(slide, T, d, ctx);
  const figX = right ? 4.0 : M;
  figure(slide, T, d, ctx, { x: figX, y: 1.68, w: 8.6, h: 4.64 });
  if (d.bullets?.length) items(slide, T, d.bullets,
    { x: right ? M : 9.65, y: 2.15, w: 2.93, h: 3.79 }, { size: 19 });
}

async function main() {
  const [, , specPath, outPath, assetsDir] = process.argv;
  if (!specPath || !outPath) throw new Error('用法：node deck_renderer.js spec.json out.pptx assetsDir');
  const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));
  const T = THEMES[spec.theme] || THEMES.ivory;
  const pptx = new PptxGenJS();
  pptx.defineLayout({ name: 'Academic16x9', width: W, height: H });
  pptx.layout = 'Academic16x9'; pptx.author = spec.author || 'Personal Memory'; pptx.title = spec.title;
  pptx.lang = 'zh-CN'; pptx.theme = { headFontFace: FONT, bodyFontFace: FONT, lang: 'zh-CN' };
  const total = spec.slides.length;
  const editorial = require('./editorial_renderer');
  spec.slides.forEach((d, i) => {
    serial = 0;
    const slide = pptx.addSlide(); slide.background = { color: T.bg };
    const ctx = { deck: spec, pageIdx: i + 1, total, assetsDir, pptx,
      diagramsDir: path.join(path.dirname(outPath),'diagrams') };
    if (spec.design_style === 'classic' && !['diagram','illustration'].includes(d.layout)) {
      (LAYOUTS[d.layout] || LAYOUTS.bullets)(slide, T, d, ctx);
    } else editorial.render(slide, d, ctx);
  });
  await pptx.writeFile({ fileName: outPath });
  console.log(`OK ${total} slides ${spec.theme}`);
}
main().catch(err => { console.error(err.message); process.exitCode = 1; });
