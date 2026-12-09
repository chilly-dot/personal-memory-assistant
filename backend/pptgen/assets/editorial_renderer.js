'use strict';
// Academic editorial composition; evidence stays editable and traceable.
const fs = require('fs');
const path = require('path');
const { imageSize } = require('image-size');
const PALETTES = {
  ivory: { bg: 'FAF9F6', ink: '152D3D', body: '3C4F5A', muted: '788187', accent: '943D46', line: 'DADDDC', soft: 'F5ECEC', surface: 'FFFFFF' },
  'deep-blue': { bg: 'F8FAFC', ink: '153451', body: '344A5F', muted: '667A8A', accent: '256A91', line: 'D9E2E8', soft: 'EAF1F6', surface: 'FFFFFF' },
  'dark-tech': { bg: '101C28', ink: 'F0F5F8', body: 'D4DEE7', muted: '9AAEBE', accent: '70D7CD', line: '3A4A58', soft: '1C363B', surface: '192938' },
};
let C = PALETTES.ivory, serial = 0;
const FONT = 'Microsoft YaHei';
const W = 13.333, H = 7.5, M = 0.76;
const SCENARIO_LABELS = {literature:'文献汇报',defense:'学术答辩',progress:'研究进展',conference:'学术报告',general:'专题报告'};

function text(slide, value, x, y, w, h, size, options = {}) {
  if (!value) return;
  const runs = String(value).split(/(\*\*[^*]+\*\*)/g).filter(Boolean).map(v => ({
    text: v.startsWith('**') ? v.slice(2, -2) : v,
    options: v.startsWith('**') ? { bold: true, color: C.accent } : {},
  }));
  slide.addText(runs, { x, y, w, h, margin: 0, fontFace: FONT, fontSize: size,
    color: C.body, valign: 'top', breakLine: false, lineSpacingMultiple: 1.13,
    objectName: `ACADEMIC_${options.kind || 'BODY'}_${++serial}`, ...options });
}
function line(slide, x, y, w, color = C.line, width = 0.7) {
  slide.addShape('line', { x, y, w, h: 0, line: { color, width }, objectName: 'ACADEMIC_LABEL' });
}
function image(slide, filename, ctx, box, caption) {
  if (!filename || path.basename(filename) !== filename) throw new Error('图片引用不合法');
  const file = path.join(ctx.assetsDir, filename);
  if (!fs.existsSync(file)) throw new Error(`缺少论文图片：${filename}`);
  const dim = imageSize(fs.readFileSync(file));
  const s = Math.min(box.w / dim.width, box.h / dim.height);
  const w = dim.width * s, h = dim.height * s;
  slide.addImage({ path: file, x: box.x + (box.w - w) / 2, y: box.y + (box.h - h) / 2,
    w, h, altText: caption, objectName: 'ACADEMIC_FIGURE' });
}
function notes(slide, d) {
  slide.addNotes([d.source, d.caption, d.notes, ...(d.evidence || [])].filter(Boolean).join('\n\n'));
}
function header(slide, d, ctx) {
  text(slide, d.kicker, M, 0.34, 7.9, 0.23, 11, { color: C.accent, bold: true, kind: 'LABEL' });
  text(slide, SCENARIO_LABELS[ctx.deck.scenario] || 'RESEARCH REVIEW', 9.2, 0.34, 3.36, 0.23, 10,
    { color: C.muted, align: 'right', fontFace: 'Arial', kind: 'LABEL' });
  text(slide, d.title, M, 0.89, W - 2 * M, 0.72, 34, { color: C.ink, bold: true, kind: 'TITLE' });
  line(slide, M, 1.76, W - 2 * M);
  line(slide, M, 1.76, 0.48, C.accent, 2.7);
  line(slide, M, 6.97, W - 2 * M);
  text(slide, d.source, M, 7.08, 10.7, 0.2, 9.5, { color: C.muted, kind: 'SOURCE' });
  text(slide, String(ctx.pageIdx).padStart(2, '0'), 11.8, 7.04, 0.76, 0.28, 13,
    { color: C.accent, align: 'right', fontFace: 'Arial', kind: 'PAGE_NUMBER' });
  notes(slide, d);
}
function cover(slide, d, ctx) {
  text(slide, SCENARIO_LABELS[ctx.deck.scenario] || 'RESEARCH REVIEW', M, 0.45, 9, 0.29, 13,
    { fontFace: 'Arial', color: C.accent, bold: true, kind: 'LABEL' });
  text(slide, ctx.deck.date, 10.3, 0.45, 2.26, 0.29, 12, { color: C.muted, align: 'right', kind: 'LABEL' });
  line(slide, M, 1.00, W - 2 * M);
  const title=String(d.title || ctx.deck.title).replace(/[：:]/, '\n');
  text(slide, title, M, 1.73, d.figure ? 8.1 : 11.8, 1.8, 38,
    { color: C.ink, bold: true, kind: 'TITLE' });
  line(slide, M, 3.92, 0.66, C.accent, 2.2);
  const subtitle=ctx.deck.author || (String(d.subtitle||'').length<=50 ? d.subtitle : '');
  text(slide, subtitle, M, 4.15, 7.55, 0.82, 18, { color: C.body });
  if (d.figure) {
    image(slide, d.figure, ctx, { x: 9.18, y: 1.67, w: 3.38, h: 3.15 }, d.caption);
    text(slide, d.caption, 9.18, 4.98, 3.38, 0.43, 9.5, { color: C.muted, kind: 'CAPTION' });
  }
  text(slide, ctx.deck.paper_title, M, 5.54, 11.8, 0.72, 16.5,
    { fontFace: 'Georgia', color: C.body, italic: true });
  line(slide, M, 6.57, W - 2 * M);
  text(slide, ctx.deck.reference, M, 6.82, 11.8, 0.29, 10.5, { color: C.muted, kind: 'SOURCE' });
  notes(slide, { ...d, source: ctx.deck.reference });
}
function figurePage(slide, d, ctx) {
  header(slide, d, ctx);
  const top = d.layout === 'figureTop', right = d.layout === 'figureRight';
  const sidebar = (d.cols?.length || d.bullets?.length) && !top;
  const box = top || !sidebar ? {x:M,y:1.98,w:11.8,h:4.40} : {x:right?3.85:M,y:2.03,w:8.72,h:4.34};
  image(slide, d.figure, ctx, box, d.caption);
  const sx = right ? M : 10.03;
  const cols = d.cols?.length ? d.cols : (d.bullets || []).map(v => ({head:'',body:v}));
  if (top && d.bullets?.length) text(slide, d.bullets[0], M, 6.43, 11.8, 0.39, 18, {color:C.ink});
  if (sidebar) {
  cols.slice(0, 2).forEach((col, i) => {
    const y = 2.57 + i * 2.06;
    line(slide, sx, y-.2, .42, C.accent, 2.1);
    text(slide, col.head, sx, y, 2.53, 0.45, 22, { color: C.ink, bold: true });
    text(slide, col.body, sx, y + (col.head?.length ? .65 : 0), 2.53, col.head?.length?1.25:1.65, 18);
  });
  }
  if (!top || !d.bullets?.length) text(slide, d.caption, M, 6.63, 11.8, 0.22, 10, { color: C.muted, kind: 'CAPTION' });
}

function segments(a, b, down) {
  if (down) {
    const x1=a.x+a.w/2,y1=a.y+a.h,x2=b.x+b.w/2,y2=b.y,ym=(y1+y2)/2;
    return Math.abs(x1-x2)<.02? [[x1,y1,x2,y2]] : [[x1,y1,x1,ym],[x1,ym,x2,ym],[x2,ym,x2,y2]];
  }
  const x1=a.x+a.w,y1=a.y+a.h/2,x2=b.x,y2=b.y+b.h/2,xm=(x1+x2)/2;
  return Math.abs(y1-y2)<.02? [[x1,y1,x2,y2]] : [[x1,y1,xm,y1],[xm,y1,xm,y2],[xm,y2,x2,y2]];
}

function drawDiagram(slide, diagram) {
  if (!diagram || !Array.isArray(diagram.nodes) || !Array.isArray(diagram.edges)) throw new Error('结构图缺少节点与连接');
  const lookup = new Map(diagram.nodes.map(n => [n.id, n]));
  // Connections precede native boxes so arrow ends meet the box edges cleanly.
  diagram.edges.forEach(e => {
    const a = lookup.get(e.from), b = lookup.get(e.to);
    if (!a || !b) throw new Error('结构图引用不存在的节点');
    const down = e.direction === 'down';
    const parts=segments(a,b,down);
    parts.forEach(([x,y,x2,y2],i) => slide.addShape('line', {
      x:Math.min(x,x2),y:Math.min(y,y2),w:Math.abs(x2-x),h:Math.abs(y2-y),flipV:y2<y,flipH:x2<x,
      line: { color: C.muted, width: 1.3, endArrowType: i===parts.length-1?'triangle':'none' },
      objectName: `ACADEMIC_CONNECTOR_${++serial}` }));
  });
  (diagram.rows || []).forEach(r => {
    text(slide, r.title, M, r.y, 2.12, 0.42, 19, { color: C.ink, bold: true });
    text(slide, r.subtitle, M, r.y + 0.47, 2.12, 0.24, 11, { color: C.muted, fontFace: 'Arial' });
  });
  diagram.nodes.forEach(n => {
    const accent = n.tone === 'accent';
    slide.addShape('rect', { x: n.x, y: n.y, w: n.w, h: n.h,
      fill: { color: accent ? C.soft : C.surface }, line: { color: accent ? C.accent : C.line, width: 0.9 },
      objectName: 'ACADEMIC_DIAGRAM_NODE' });
    text(slide, wrapLabel(n).join('\n'), n.x + 0.08, n.y + 0.09, n.w - 0.16, n.h - 0.18,
      n.fontSize || 18, { color: accent ? C.accent : C.ink, bold: accent, align: 'center', valign: 'mid' });
  });
}
function wrapLabel(n) {
  const max=(n.w-.16)*72/(n.fontSize||18)*.97;
  return String(n.label).split('\n').flatMap(part=>{
    const rows=[];let row='',width=0;
    for(const ch of part){const cw=/[\x00-\x7F]/.test(ch)?.55:1;
      if(width+cw>max&&row){rows.push(row);row='';width=0;}
      row+=ch;width+=cw;
    }
    rows.push(row);return rows;
  });
}
function diagramPage(slide, d, ctx) {
  header(slide, d, ctx);
  text(slide, d.subtitle, M, 2.00, 11.8, 0.4, 18);
  drawDiagram(slide, d.diagram);
  line(slide, M, 6.25, 0.42, C.accent, 2.1);
  text(slide, d.emphasis, M + 0.62, 6.18, 11.15, 0.42, 17.5, { color: C.ink });
  text(slide, d.caption, M, 6.62, 11.8, 0.2, 10, { color: C.muted, kind: 'CAPTION' });
}
function xml(v) { return String(v).replace(/[<>&"']/g, v => ({ '<':'&lt;', '>':'&gt;', '&':'&amp;', '"':'&quot;', "'":'&apos;' }[v])); }
function diagramSvg(d) {
  const s = 100, nodes = new Map(d.nodes.map(n => [n.id, n]));
  let body = `<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10" fill="#${C.muted}"/></marker></defs>`;
  d.edges.forEach(e => {
    const a = nodes.get(e.from), b = nodes.get(e.to), down = e.direction === 'down';
    const parts=segments(a,b,down),points=[parts[0].slice(0,2),...parts.map(p=>p.slice(2))];
    body += `<polyline points="${points.map(p=>p.map(v=>v*s).join(',')).join(' ')}" fill="none" stroke="#${C.muted}" stroke-width="1.8" marker-end="url(#arrow)"/>`;
  });
  (d.rows || []).forEach(r => { body += `<text x="${M*s}" y="${(r.y+.25)*s}" font-size="25" font-weight="700" fill="#${C.ink}">${xml(r.title)}</text><text x="${M*s}" y="${(r.y+.65)*s}" font-size="14" fill="#${C.muted}">${xml(r.subtitle)}</text>`; });
  d.nodes.forEach(n => {
    const accent = n.tone === 'accent';
    body += `<rect x="${n.x*s}" y="${n.y*s}" width="${n.w*s}" height="${n.h*s}" fill="#${accent ? C.soft : C.surface}" stroke="#${accent ? C.accent : C.line}"/>`;
    const lines = wrapLabel(n),size=(n.fontSize||18)*s/72;
    const cy = (n.y + n.h/2)*s;
    lines.forEach((v,i) => { body += `<text x="${(n.x+n.w/2)*s}" y="${cy+(i-(lines.length-1)/2)*size*1.13}" text-anchor="middle" dominant-baseline="middle" font-size="${size}" fill="#${accent ? C.accent : C.ink}" font-weight="${accent?700:400}">${xml(v)}</text>`; });
  });
  return `<svg xmlns="http://www.w3.org/2000/svg" width="1333" height="750" viewBox="0 0 1333 750"><g font-family="Microsoft YaHei, sans-serif">${body}</g></svg>`;
}
function emphasis(slide,d) {
  if(!d.emphasis)return;
  line(slide,M,6.28,.45,C.accent,2.1);
  text(slide,d.emphasis,M+.65,6.21,11.15,.52,18,{color:C.ink});
}
function rows(slide,values,{size=23,top=2.12,height=4.40}={}) {
  if(!values?.length)throw new Error('正文页缺少内容');
  const step=height/values.length;
  values.forEach((v,i)=>{
    text(slide,String(i+1).padStart(2,'0'),M,top+i*step+.04,.6,.40,20,{fontFace:'Arial',color:C.accent,kind:'LABEL'});
    text(slide,v,M+.93,top+i*step,10.9,step-.3,size,{color:C.ink});
  });
}
function columns(slide,d,ctx,values) {
  header(slide,d,ctx);
  if(!values?.length)throw new Error('对比页缺少正文');
  const n=values.length,gap=.65,w=(11.8-gap*(n-1))/n;
  values.forEach((v,i)=>{
    const x=M+i*(w+gap);
    text(slide,String(i+1).padStart(2,'0'),x,2.05,w,.53,29,{fontFace:'Arial',color:C.accent,kind:'LABEL'});
    line(slide,x,2.77,w);
    text(slide,v.head,x,3.01,w,.90,n===2?25:22,{color:C.ink,bold:true});
    text(slide,v.body,x,4.07,w,1.72,n===2?22:20);
  });
  emphasis(slide,d);
}
function agenda(slide,d,ctx) {
  header(slide,d,ctx);
  const sections=ctx.deck.sections||[],step=Math.min(.78,4.6/Math.max(sections.length,1));
  sections.forEach((v,i)=>{
    const y=2.1+i*step;
    text(slide,String(i+1).padStart(2,'0'),M,y,.62,.43,21,{color:C.accent,fontFace:'Arial',kind:'LABEL'});
    text(slide,v,M+1.03,y-.02,10.6,.5,25,{color:C.ink});
  });
}
function section(slide,d,ctx) {
  const idx=(ctx.deck.sections||[]).indexOf(d.title)+1;
  line(slide,M,1,11.8);
  text(slide,idx>0?String(idx).padStart(2,'0'):'',M,1.85,3,1,55,{fontFace:'Arial',color:C.accent,kind:'LABEL'});
  text(slide,d.title,M,3.25,11.8,1.25,42,{color:C.ink,bold:true,kind:'TITLE'});
  line(slide,M,5.26,.7,C.accent,2.3);
  text(slide,ctx.deck.title,M,5.65,11.8,.67,16,{color:C.muted});
  notes(slide,d);
}
function saveSvg(ctx,diagram,d) {
  if(!ctx.diagramsDir)return;
  fs.mkdirSync(ctx.diagramsDir,{recursive:true});
  const svg=diagramSvg(diagram).replace('</svg>',`<title>${xml(d.title)}</title><desc>${xml(d.source||'')}</desc></svg>`);
  fs.writeFileSync(path.join(ctx.diagramsDir,`slide-${String(ctx.pageIdx).padStart(2,'0')}.svg`),svg,'utf8');
}
function flow(slide,d,ctx) {
  const steps=d.steps||[];
  if(!steps.length)throw new Error('流程页缺少步骤');
  header(slide,d,ctx);
  const n=steps.length,gap=.37,w=(11.8-gap*(n-1))/n;
  const nodes=steps.map((v,i)=>({id:`N${i}`,label:v.head,x:M+i*(w+gap),y:2.65,w,h:1.15,tone:i===n-1?'accent':'normal'}));
  const edges=nodes.slice(1).map((v,i)=>({from:nodes[i].id,to:v.id,direction:'right'}));
  drawDiagram(slide,{nodes,edges});
  steps.forEach((v,i)=>text(slide,v.body,nodes[i].x,4.28,w,1.45,n>4?16:19));
  emphasis(slide,d);saveSvg(ctx,{nodes,edges},d);
}
function table(slide,d,ctx) {
  header(slide,d,ctx);
  if(!d.table?.headers?.length||!d.table?.rows?.length)throw new Error('表格缺少真实数据');
  const n=d.table.headers.length;
  const data=[d.table.headers.map(t=>({text:String(t),options:{bold:true,color:C.ink,fill:C.soft}})),
    ...d.table.rows.map(row=>row.map(t=>({text:String(t),options:{color:C.body}})))];
  slide.addTable(data,{x:M,y:2.12,w:11.8,fontFace:FONT,fontSize:n>5?14.5:17.5,fill:C.bg,
    border:[{type:'solid',color:C.line,pt:.6},{type:'solid',color:C.bg,pt:0},{type:'solid',color:C.line,pt:.6},{type:'solid',color:C.bg,pt:0}],
    margin:[.12,.1,.12,.1],rowH:.52,autoPage:false,valign:'middle',objectName:'ACADEMIC_TABLE'});
  emphasis(slide,d);
}
function chart(slide,d,ctx) {
  header(slide,d,ctx);
  if(!d.chart?.series?.length)throw new Error('图表缺少真实数据');
  slide.addChart(d.chart.type==='line'?'line':'bar',d.chart.series.map(s=>({name:s.name,labels:d.chart.categories,values:s.values})),{
    x:M,y:2.05,w:11.8,h:4.1,catAxisLabelFontFace:FONT,valAxisLabelFontFace:FONT,
    catAxisLabelFontSize:15,valAxisLabelFontSize:13,chartColors:[C.accent,'267469',C.ink],
    showLegend:d.chart.series.length>1,legendFontFace:FONT,legendFontSize:13,
    showTitle:false,showValue:true,showBorder:false,dataLabelColor:C.body,dataLabelFormatCode:'0.##',dataLabelFormatCodeSourceLinked:false,
    valGridLine:{color:C.line,width:.5},showMarker:d.chart.type==='line',objectName:'ACADEMIC_CHART'});
  emphasis(slide,d);
}
function closing(slide,d,ctx) {
  line(slide,M,1.0,11.8);
  text(slide,d.title||'讨论与交流',M,2.36,11.8,1.25,44,{color:C.ink,bold:true,kind:'TITLE'});
  line(slide,M,4.15,.7,C.accent,2.3);
  text(slide,d.subtitle||ctx.deck.title,M,4.53,11.8,1.33,23,{color:C.body});
  text(slide,d.source||ctx.deck.reference,M,6.52,11.8,.36,11,{color:C.muted});
  notes(slide,d);
}
module.exports = {
  render(slide, d, ctx) {
    C=PALETTES[ctx.deck.theme]||PALETTES.ivory;serial=0;
    slide.background = { color: C.bg };
    if (d.layout === 'cover') cover(slide, d, ctx);
    else if (['figureLeft','figureRight','figureTop','illustration'].includes(d.layout)) figurePage(slide,d,ctx);
    else if (d.layout==='diagram'||(d.layout==='flow'&&d.diagram)) {diagramPage(slide,d,ctx);saveSvg(ctx,d.diagram,d);}
    else if (d.layout==='agenda') agenda(slide,d,ctx);
    else if (d.layout==='section') section(slide,d,ctx);
    else if (d.layout==='closing') closing(slide,d,ctx);
    else if (d.layout==='twoCol') columns(slide,d,ctx,d.cols);
    else if (d.layout==='cards3') columns(slide,d,ctx,d.cards);
    else if (d.layout==='flow') flow(slide,d,ctx);
    else if (d.layout==='table') table(slide,d,ctx);
    else if (d.layout==='chart') chart(slide,d,ctx);
    else if (d.layout==='bullets'||d.layout==='conclusion') {
      header(slide,d,ctx);rows(slide,d.layout==='conclusion'?(d.conclusions?.length?d.conclusions:d.bullets):d.bullets,{size:d.layout==='conclusion'?25:23,height:d.emphasis?3.8:4.4});emphasis(slide,d);
    }
    else if (d.layout==='quote') {
      header(slide,d,ctx);text(slide,d.quote_text,M+.3,2.65,11.2,2.43,29,{color:C.ink});text(slide,d.quote_source,M+.3,5.4,11.2,.65,15,{color:C.muted});
    }
    else throw new Error(`未支持的版式：${d.layout}`);
    return true;
  }, diagramSvg,
};
