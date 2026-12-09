// Statistics use account data only; illustration assets never provide chart values.
import {esc,loadCategories,CATEGORY_META} from './ui.js';
import {countValue,growthSeries,chartAxis,categoryDistribution,accessRanking} from './stats-model.js';

const $=id=>document.getElementById(id);
const asset=name=>'/static/assets/stats-reference/'+name;
const description='全面掌握你的记忆情况，发现知识积累与成长趋势。';
const colors={info:'#8bd359',honor:'#ffd02c',project:'#59a6ff',work:'#ae72f8',skill:'#4dbba4',preference:'#ffa17d',other:'#d6b3fb'};
const palette=['#8bd359','#ffd02c','#59a6ff','#ae72f8','#d6b3fb','#4dbba4','#ffa17d'];
const cards=[['folder-icon.png','folder-art.png','档案记忆','green'],['clock-icon.png','bubble-art.png','对话摘要','blue'],['paperclip-icon.png','documents-art.png','附件文件','violet'],['check-icon.png','clipboard-art.png','待办完成','amber']];
let snapshot=null,range=7,pending=null,plotPoints=[],plotWidth=900,resizeFrame=0;

export function initStats() {
  $('stats-refresh')?.addEventListener('click',loadStats);
  $('stats-range')?.addEventListener('click',event=>{
    const button=event.target.closest('[data-days]');
    if(!button)return;
    range=Number(button.dataset.days);
    $('stats-range').querySelectorAll('[data-days]').forEach(node=>{
      const active=Number(node.dataset.days)===range;
      node.classList.toggle('active',active);node.setAttribute('aria-pressed',String(active));
    });
    if(snapshot)renderGrowth(snapshot.growth);
  });
  for(const type of ['pointerover','focusin'])$('chart-growth')?.addEventListener(type,event=>{
    const point=event.target.closest('[data-growth-index]');
    if(point)highlightGrowth(Number(point.dataset.growthIndex));
  });
  for(const type of ['pointerleave','focusout'])$('chart-growth')?.addEventListener(type,()=>highlightGrowth(plotPoints.length-1));
  const resize=()=>{
    cancelAnimationFrame(resizeFrame);
    resizeFrame=requestAnimationFrame(()=>{if(snapshot&&!$('view-stats').hidden)renderGrowth(snapshot.growth);});
  };
  if(typeof ResizeObserver!=='undefined')new ResizeObserver(resize).observe($('chart-growth'));
  else window.addEventListener('resize',resize);
}

export function loadStats() {
  if(!$('stats-cards'))return Promise.resolve(false);
  if(pending)return pending;
  pending=refresh().finally(()=>{pending=null;});
  return pending;
}
async function refresh() {
  $('stats-refresh').disabled=true;
  $('stats-refresh').setAttribute('aria-busy','true');
  $('stats-refresh-label').textContent='刷新中…';
  $('stats-description').textContent='正在更新统计…';
  $('stats-description').classList.remove('is-error');
  $('stats-description').removeAttribute('title');
  $('stats-body').setAttribute('aria-busy','true');
  if(!snapshot)renderUnavailable('正在加载统计…');
  try {
    const [data]=await Promise.all([fetch('/api/stats').then(async response=>{
      const value=await response.json();
      if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:'读取统计失败');
      return value;
    }),loadCategories()]);
    snapshot=data;
    renderCards(data);renderGrowth(data.growth);renderCats(data.by_category);renderHot(data.top_accessed);
    $('stats-description').textContent=description;
    $('stats-refresh').title='更新于 '+new Date().toLocaleString('zh-CN');
    return true;
  } catch(error) {
    if(!snapshot)renderUnavailable('统计暂不可用，请点击刷新重试');
    $('stats-description').textContent=snapshot?'刷新失败，暂时显示上次数据。请重试。':'统计暂时无法加载，请点击刷新重试。';
    $('stats-description').classList.add('is-error');
    $('stats-description').title=String(error.message||error);
    return false;
  } finally {
    $('stats-refresh').disabled=false;$('stats-refresh').removeAttribute('aria-busy');
    $('stats-refresh-label').textContent='刷新';$('stats-body').removeAttribute('aria-busy');
  }
}
function renderCards(data) {
  const totals=data?.totals||{},todos=data?.todos||{};
  const values=data?[countValue(totals.semantic),countValue(totals.episodic),countValue(totals.attachments),`${countValue(todos.completed)}/${countValue(todos.total)}`]:['—','—','—','—'];
  $('stats-cards').innerHTML=cards.map(([icon,art,label,color],i)=>`<div class="stat-card ${color}"><div class="stat-card-inner"><img class="sc-icon" src="${asset(icon)}" alt=""><div class="sc-copy"><strong class="sc-num">${values[i]}</strong><span class="sc-label">${label}</span></div><img class="sc-art" src="${asset(art)}" alt="" aria-hidden="true"></div></div>`).join('');
}
function renderUnavailable(message) {
  renderCards(null);plotPoints=[];
  const {W,H}=chartCanvas();
  $('chart-growth').innerHTML=`<text x="${W/2}" y="${H/2}" text-anchor="middle" fill="#68755d" font-size="14">${esc(message)}</text>`;
  $('stats-growth-summary').textContent=message;
  for(const id of ['chart-cats','chart-hot'])$(id).innerHTML=`<div class="stats-empty">${esc(message)}</div>`;
}
function chartCanvas() {
  const svg=$('chart-growth'),rect=svg.getBoundingClientRect();
  const W=Math.max(280,Math.round(rect.width)||900),H=Math.max(190,Math.round(rect.height)||260);
  plotWidth=W;svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
  return {W,H};
}
function renderGrowth(raw) {
  const svg=$('chart-growth'),series=growthSeries(raw,range);
  const {W,H}=chartCanvas();
  plotPoints=[];
  if(!series.length) {
    svg.innerHTML=`<text x="${W/2}" y="${H/2}" text-anchor="middle" fill="#738466" font-size="15">还没有记忆数据</text>`;
    $('stats-growth-summary').textContent='添加档案记忆后，会在这里显示按录入日期累计的变化。';
    return;
  }
  const pad={l:W>650?58:39,r:W>650?28:19,t:30,b:32},font=W>650?14:12;
  const axis=chartAxis(Math.max(...series.map(row=>row.count)));
  const iw=W-pad.l-pad.r,ih=H-pad.t-pad.b;
  const x=i=>pad.l+i/(series.length-1)*iw,y=value=>pad.t+ih-value/axis.max*ih;
  plotPoints=series.map((row,i)=>({...row,x:x(i),y:y(row.count)}));
  const selected=new Set(series.map((_,i)=>i).filter(i=>i%Math.ceil((series.length-1)/6)===0||i===series.length-1));
  const points=plotPoints.map(row=>`${row.x.toFixed(2)},${row.y.toFixed(2)}`).join(' ');
  const grid=axis.ticks.map(value=>`<line x1="${pad.l}" y1="${y(value)}" x2="${W-pad.r}" y2="${y(value)}" stroke="#e9eee4"/><text x="${pad.l-11}" y="${y(value)+4}" text-anchor="end" fill="#384035" font-size="${font}">${value.toLocaleString('zh-CN')}</text>`).join('');
  svg.innerHTML=`<defs><linearGradient id="stats-growth-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#94d763" stop-opacity=".42"/><stop offset="1" stop-color="#dff0cb" stop-opacity=".18"/></linearGradient></defs>${grid}<polygon points="${pad.l},${pad.t+ih} ${points} ${W-pad.r},${pad.t+ih}" fill="url(#stats-growth-fill)"/><path d="M${pad.l},${pad.t}V${pad.t+ih}H${W-pad.r}" fill="none" stroke="#cfd9ca" stroke-width="1.5"/><polyline points="${points}" fill="none" stroke="#4db512" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>${plotPoints.map((row,i)=>`<circle data-growth-index="${i}" cx="${row.x}" cy="${row.y}" r="${i===series.length-1?7:selected.has(i)?4.5:2}" fill="#fff" stroke="#4db512" stroke-width="2.5" tabindex="${selected.has(i)?0:-1}" role="img" aria-label="${row.date}，累计 ${row.count} 条"><title>${row.date} · 累计 ${row.count} 条</title></circle>`).join('')}${[...selected].map(i=>`<text x="${x(i)}" y="${H-7}" text-anchor="middle" font-size="${font}" fill="#343c32">${series[i].date.slice(5).replace('-','/')}</text>`).join('')}<g id="stats-growth-marker" pointer-events="none" aria-hidden="true"><rect rx="6" height="30" fill="#54b800"/><text y="21" text-anchor="middle" fill="white" font-size="14" font-weight="700"></text></g>`;
  $('stats-growth-summary').textContent=`近 ${range} 天，现存档案按录入日期累计，从 ${series[0].count} 条变为 ${series.at(-1).count} 条。`;
  highlightGrowth(series.length-1);
}
function highlightGrowth(index) {
  const point=plotPoints[index],marker=$('stats-growth-marker');
  if(!point||!marker)return;
  const text=point.count.toLocaleString('zh-CN')+' 条',width=Math.max(68,text.length*9+18);
  marker.setAttribute('transform',`translate(${Math.max(4,Math.min(plotWidth-4-width,point.x-width/2))},${Math.max(0,point.y-46)})`);
  marker.querySelector('rect').setAttribute('width',String(width));
  marker.querySelector('text').setAttribute('x',String(width/2));marker.querySelector('text').textContent=text;
}
function catColor(id,index) {return colors[id]||palette[index%palette.length];}
function renderCats(raw) {
  const {entries,total}=categoryDistribution(raw),R=78,C=2*Math.PI*R;
  if(!total) {
    $('chart-cats').innerHTML='<div class="stats-category-empty"><div class="stats-empty-donut"><strong>0</strong><span>总记忆</span></div><p class="stats-empty">暂无分类数据</p></div>';
    return;
  }
  let offset=0;
  const segments=entries.map((row,i)=>{
    const length=row.share*C,color=catColor(row.id,i),name=CATEGORY_META[row.id]?.zh||row.id;
    const html=`<circle cx="110" cy="110" r="${R}" fill="none" stroke="${color}" stroke-width="34" stroke-dasharray="${Math.max(0,length-1)} ${C-Math.max(0,length-1)}" stroke-dashoffset="${-offset}" transform="rotate(-90 110 110)"><title>${esc(name)}：${row.count} 条（${row.percent}%）</title></circle>`;
    offset+=length;return html;
  }).join('');
  $('chart-cats').innerHTML=`<div class="stats-donut-wrap"><svg class="stats-donut" viewBox="0 0 220 220" role="img" aria-label="类别分布，共 ${total} 条记忆"><circle cx="110" cy="110" r="78" fill="none" stroke="#f1f4eb" stroke-width="34"/>${segments}<text x="110" y="109" text-anchor="middle" class="donut-total">${total.toLocaleString('zh-CN')}</text><text x="110" y="137" text-anchor="middle" class="donut-caption">总记忆</text></svg><ul class="stats-category-legend">${entries.map((row,i)=>`<li title="${esc(CATEGORY_META[row.id]?.zh||row.id)}：${row.count} 条（${row.percent}%）"><i style="--category-color:${catColor(row.id,i)}" aria-hidden="true"></i><span class="stats-category-name">${esc(CATEGORY_META[row.id]?.zh||row.id)}</span><span class="stats-category-count">${row.count.toLocaleString('zh-CN')} 条</span><span class="stats-category-percent">${row.percent}%</span></li>`).join('')}</ul></div>`;
}
function renderHot(raw) {
  const rows=accessRanking(raw),box=$('chart-hot');
  if(!rows.length) {box.className='';box.innerHTML='<div class="stats-empty">暂无访问记录</div>';return;}
  box.className='stats-hot-grid'+(rows.length<=4?' short':'');
  box.innerHTML=rows.map(row=>`<div class="stats-hot-row"><span class="stats-hot-rank rank-${row.rank}">${row.rank}</span><span class="stats-hot-title" title="${esc(row.title)}">${esc(row.title)}</span><span class="stats-hot-track" aria-hidden="true"><i style="width:${row.percent.toFixed(3)}%"></i></span><span class="stats-hot-count" aria-label="访问 ${row.count} 次">${row.count.toLocaleString('zh-CN')}</span></div>`).join('');
}
