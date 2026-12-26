import { esc, CATEGORY_META } from './ui.js';

const kinds={category:'类别',topic:'主题',entity:'实体',tag:'标签',source:'来源',conflict:'待核对'};
const colors={category:'#e9a33d',topic:'#68a28e',entity:'#9b84bb',tag:'#92a66c',source:'#b8a69a'};
const short=(text,n=14)=>text.length>n?text.slice(0,n)+'…':text;

export function renderGraph(container,data,focus) {
  if(!data.nodes.length) { container.innerHTML='<div class="lib-empty"><b>这里还没有记忆关系</b><span>添加记忆，或调整类别和搜索条件。</span><button type="button" class="sb-btn" data-workspace-go="atlas">查关联路径</button></div>'; return; }
  const degree={}; for(const e of data.edges) { degree[e.source]=(degree[e.source]||0)+1; degree[e.target]=(degree[e.target]||0)+1; }
  // Overview shows shared hubs; focusing reveals every factual link of that neighborhood.
  const nodes=data.nodes.filter(n=>n.kind==='memory'||data.focus||n.kind==='category'||degree[n.id]>1);
  const byId=new Map(nodes.map(n=>[n.id,n]));
  const edges=data.edges.filter(e=>byId.has(e.source)&&byId.has(e.target));
  const center=byId.get(data.focus), groups=nodes.filter(n=>n.kind!=='memory'&&n!==center), memories=nodes.filter(n=>n.kind==='memory'&&n!==center);
  const cx=600,cy=470;
  if(center) Object.assign(center,{x:cx,y:cy});
  groups.forEach((n,i)=> { const a=2*Math.PI*i/Math.max(1,groups.length)-Math.PI/2; n.x=cx+Math.cos(a)*(center?220:170);n.y=cy+Math.sin(a)*(center?190:150); });
  // Concentric rings keep large collections bounded and deterministic.
  memories.forEach((n,i)=>{ const ring=Math.floor(i/20), count=Math.min(20,memories.length-ring*20), a=2*Math.PI*(i%20)/count-Math.PI/2+(ring%2)*.12;
    n.x=cx+Math.cos(a)*(center?440+ring*190:340+ring*190); n.y=cy+Math.sin(a)*(center?350+ring*140:290+ring*140); });
  let x0=Math.min(...nodes.map(n=>n.x))-120, y0=Math.min(...nodes.map(n=>n.y))-65;
  let width=Math.max(...nodes.map(n=>n.x))-x0+120,height=Math.max(...nodes.map(n=>n.y))-y0+65;
  container.innerHTML=`<div class="memory-network"><div class="memory-network-main"><div class="memory-network-tools"><div><strong>${data.focus?'这块记忆的关联网络':'记忆关系总览'}</strong><small>${data.visible_memories} / ${data.total_memories} 块记忆${data.truncated?' · 还有更多，可搜索或筛选':''}</small></div><div class="agent-actions"><button type="button" class="sb-btn" data-workspace-go="atlas">查关联路径</button><button class="sb-btn" data-zoom="in" aria-label="放大图谱">＋</button><button class="sb-btn" data-zoom="out" aria-label="缩小图谱">−</button><button class="sb-btn" data-zoom="fit">适应</button>${data.focus?'<button class="sb-btn" data-overview>总览</button>':''}</div></div>
    <svg class="memory-network-svg" viewBox="${x0} ${y0} ${width} ${height}" role="group" aria-label="记忆图谱，可拖动背景、滚轮缩放，点击或用键盘选择记忆块">
    ${edges.map(e=>{const a=byId.get(e.source),b=byId.get(e.target);return `<g class="memory-link ${e.kind==='conflict'?'conflict':''}"><line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}"/>${data.focus&&nodes.length<25?`<text x="${(a.x+b.x)/2}" y="${(a.y+b.y)/2-5}">${kinds[e.kind]||esc(e.kind)}</text>`:''}</g>`;}).join('')}
    ${nodes.map(n=>{ const chosen=n.id===data.focus, memory=n.kind==='memory', w=memory?(chosen?240:170):110, h=memory?(chosen?94:60):38, color=memory?(CATEGORY_META[n.category]||CATEGORY_META.other).color:colors[n.kind]||'#b8a69a';
      const label=n.kind==='category'?(CATEGORY_META[n.label]?.zh||n.label):n.label;
      return `<g class="memory-node${chosen?' selected':''}${memory?' is-memory':''}" data-node="${esc(n.id)}" role="button" tabindex="0" aria-label="${esc((memory?'记忆':kinds[n.kind])+'：'+label)}" transform="translate(${n.x},${n.y})"><title>${esc(label)}</title><rect x="${-w/2}" y="${-h/2}" width="${w}" height="${h}" rx="${memory?14:19}" fill="${chosen?'#574533':memory?'#fffaf0':color}" stroke="${color}"/><text y="${memory?-3:4}" class="node-title">${esc(short(label,chosen?18:memory?12:8))}</text>${memory?`<text y="20" class="node-meta">${n.conflict_pending?'待核对 · ':''}${n.confidence==null?'置信度未标注':Math.round(n.confidence*100)+'% 来源支持度'}</text>`:''}</g>`; }).join('')}
    </svg><p class="memory-graph-caption">连线表示共享的类别、主题、实体、标签、来源或待核对关系；点击记忆块放大关联网络。</p></div><aside class="memory-network-detail" aria-live="polite"><span class="memory-eyebrow">记忆线索</span><h3>${esc(center?.label||'选一块记忆，看看它的关联')}</h3><p>每块记忆保留原文与来源，合并后仍可追溯。</p><div data-focus-detail></div><div class="memory-legend">${Object.entries(kinds).map(([key,label])=>`<span><i style="background:${colors[key]||'#db8580'}"></i>${label}</span>`).join('')}</div></aside></div>`;
  const svg=container.querySelector('svg'),view=()=>svg.setAttribute('viewBox',`${x0} ${y0} ${width} ${height}`);
  const fit=[x0,y0,width,height];
  const zoom=factor=>{ const nw=Math.max(200,Math.min(9000,width*factor)),nh=height*nw/width;x0+=(width-nw)/2;y0+=(height-nh)/2;width=nw;height=nh;view(); };
  container.querySelectorAll('[data-zoom]').forEach(b=>b.onclick=()=>{ if(b.dataset.zoom==='fit'){[x0,y0,width,height]=fit;view();}else zoom(b.dataset.zoom==='in'?.8:1.25); });
  container.querySelector('[data-overview]')?.addEventListener('click',()=>focus(''));
  let drag=null,moved=false;
  svg.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY>0?1.12:.89);},{passive:false});
  svg.addEventListener('pointerdown',e=>{moved=false;if(e.target.closest('[data-node]'))return;drag={x:e.clientX,y:e.clientY,viewX:x0,viewY:y0};moved=false;svg.setPointerCapture(e.pointerId);});
  svg.addEventListener('pointermove',e=>{if(!drag)return;const box=svg.getBoundingClientRect();const scale=Math.max(width/box.width,height/box.height);x0=drag.viewX-(e.clientX-drag.x)*scale;y0=drag.viewY-(e.clientY-drag.y)*scale;moved=true;view();});
  svg.addEventListener('pointerup',()=>{drag=null;}); svg.addEventListener('pointercancel',()=>{drag=null;});
  container.querySelectorAll('[data-node]').forEach(el=>{
    const select=()=>{if(!moved)focus(el.dataset.node);moved=false;};
    el.addEventListener('click',select);el.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();focus(el.dataset.node);}});
  });
  if(center?.kind==='memory') {
    const detail=container.querySelector('[data-focus-detail]');
    detail.innerHTML='<p>正在读取原文…</p>';
    fetch('/api/memory/entries').then(r=>{if(!r.ok)throw new Error('读取失败');return r.json();}).then(items=>{
      if(!detail.isConnected)return;const item=items.find(it=>it.id===center.id);if(!item)throw new Error('记忆已变化，请刷新');
      detail.innerHTML=`<p class="memory-graph-text">${esc(item.text)}</p><p>${(item.metadata?.sources||[]).length} 个来源 · ${(item.metadata?.history||[]).length} 次变更</p>${center.conflict_pending?'<p class="memory-conflict">有不同说法等待核对</p>':''}<button class="sb-btn primary" data-details>原文、来源与历史</button>`;
      detail.querySelector('[data-details]').onclick=()=>window.openMemoryDrawer?.(item);
    }).catch(e=>{if(detail.isConnected)detail.textContent=e.message;});
  } else if(center) { container.querySelector('[data-focus-detail]').textContent=`当前显示与该${kinds[center.kind]}直接关联的记忆。`; }
}
