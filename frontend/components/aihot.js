import {esc} from './ui.js';
import {normalizeNews,filterNews,newsTags,newsArt} from './aihot-model.js';
const $=id=>document.getElementById(id);
const labels={'24h':'综合 · 过去 24 小时','7d':'近 7 天',hot:'当前最热',daily:'AI 日报'};
let allItems=[],category='全部',topic='all',mode='24h',loadedMode='',requestId=0,controller=null,hasSnapshot=false;
export function initAihot(){
  $('ah-refresh').addEventListener('click',()=>load(true));
  $('ah-window').addEventListener('click',event=>{const b=event.target.closest('button');if(!b)return;if(b.dataset.w){mode=b.dataset.w;topic='all';$('ah-extra-mode').value='';syncButtons();load();}if(b.dataset.topic){topic=b.dataset.topic;syncButtons();renderItems();}});
  $('ah-extra-mode').addEventListener('change',event=>{if(!event.target.value)return;mode=event.target.value;topic='all';syncButtons();load();});
  $('ah-search').addEventListener('input',renderItems);
  $('ah-cats').addEventListener('click',event=>{const b=event.target.closest('[data-category]');if(!b)return;category=b.dataset.category;renderCats();renderItems();});
  $('ah-list').addEventListener('click',event=>{if(event.target.closest('[data-ah-clear]')){category='全部';topic='all';$('ah-search').value='';syncButtons();renderCats();renderItems();$('ah-search').focus();}});
  $('ah-retry').addEventListener('click',()=>load(true));
}
export function loadAihot(){return load();}
function syncButtons(){
  $('ah-window').querySelectorAll('button').forEach(b=>{const active=b.dataset.w?mode===b.dataset.w&&topic==='all':topic===b.dataset.topic;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));});
}
function endpoint(){return mode==='hot'||mode==='daily'?`/api/aihot/${mode}`:`/api/aihot/latest?window=${mode==='7d'?'7d':'24h'}`;}
async function load(force=false){
  const ticket=++requestId;controller?.abort();controller=new AbortController();
  $('ah-refresh').disabled=true;$('ah-refresh-label').textContent='刷新中…';$('ah-list').setAttribute('aria-busy','true');$('ah-notice').hidden=true;
  $('ah-updated').textContent='正在更新 '+labels[mode]+'…';
  if(!hasSnapshot)$('ah-list').innerHTML='<div class="ah-loading" role="status">正在查询 AIHOT…</div>';
  try{
    const path=endpoint(),response=await fetch(path+(force?(path.includes('?')?'&':'?')+'force=true':''),{signal:controller.signal});
    const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:`HTTP ${response.status}`);
    if(ticket!==requestId)return;if(!Array.isArray(data.items))throw new Error('资讯数据格式异常，请重试');
    allItems=normalizeNews(data.items);loadedMode=mode;hasSnapshot=true;
    if(category!=='全部'&&!allItems.some(item=>item.category===category))category='全部';
    $('ah-count').textContent=String(allItems.length);renderCats();renderItems();
    $('ah-updated').textContent=(typeof data.title==='string'?data.title:labels[mode])+' · '+new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})+' 更新';
  }catch(error){
    if(ticket!==requestId||error.name==='AbortError')return;
    $('ah-notice').hidden=false;$('ah-error').textContent=hasSnapshot?`刷新失败，仍显示上次成功获取的「${labels[loadedMode]}」内容。${error.message}`:`加载失败：${error.message}`;
    $('ah-updated').textContent=hasSnapshot?'上次成功数据 · '+labels[loadedMode]:'暂未获取到资讯';
    if(!hasSnapshot){$('ah-count').textContent='—';$('ah-list').innerHTML='<div class="ah-loading">暂时无法连接资讯源，请点击上方重试。</div>';}
  }finally{if(ticket===requestId){$('ah-refresh').disabled=false;$('ah-refresh-label').textContent='刷新';$('ah-list').removeAttribute('aria-busy');}}
}
function renderCats(){
  $('ah-cats').innerHTML=['全部',...new Set(allItems.map(item=>item.category).filter(Boolean))].map(cat=>`<button type="button" class="ah-cat${cat===category?' active':''}" data-category="${esc(cat)}" aria-pressed="${cat===category}">${esc(cat)}</button>`).join('');
}
function renderItems(){
  const items=filterNews(allItems,{category,topic,query:$('ah-search').value});$('ah-results').textContent=hasSnapshot?`显示 ${items.length} / ${allItems.length} 条`:'等待获取资讯';
  if(!items.length){$('ah-list').innerHTML=`<div class="ah-loading"><h3>${allItems.length?'没有匹配的热点':'该范围暂无资讯'}</h3><p>${allItems.length?'试试其他关键词，或清除筛选查看当前范围。':'可以切换时间范围或稍后刷新。'}</p>${allItems.length?'<button type="button" class="sb-btn" data-ah-clear>清除筛选</button>':''}</div>`;return;}
  $('ah-list').innerHTML=items.map(item=>{
    const art=newsArt(item),tags=newsTags(item);
    return `<article class="ah-card"><div class="ah-art ${art}" aria-hidden="true"><svg viewBox="0 0 64 64"><use href="/static/assets/aihot-icons.svg#${art}"></use></svg></div><div class="ah-card-copy"><header class="ah-card-head"><a class="ah-title" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a>${tags.length?`<div class="ah-tags">${tags.map(tag=>`<span>${esc(tag)}</span>`).join('')}</div>`:''}<span class="ah-meta">${esc([item.time,item.category].filter(Boolean).join(' · '))}</span></header>${item.summary?`<p class="ah-summary">${esc(item.summary)}</p>`:'<p class="ah-summary ah-no-summary">暂无摘要，可展开查看来源。</p>'}<details class="ah-details"><summary aria-label="展开或收起：${esc(item.title)}"><span aria-hidden="true">✦</span> AIHOT 精选 · <span class="ah-expand-label">展开</span><span class="ah-collapse-label">收起</span><span class="ah-chevron" aria-hidden="true">⌄</span></summary><div class="ah-detail-content">${item.reason?`<p class="ah-reason">推荐理由：${esc(item.reason)}</p>`:''}${item.source?`<p class="ah-source">来源：${esc(item.source)}</p>`:''}<footer class="ah-card-foot"><a class="ah-link" href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">AIHOT 阅读页 ↗</a>${item.original?`<a class="ah-link" href="${esc(item.original)}" target="_blank" rel="noopener noreferrer">原文 ↗</a>`:''}${item.story?`<a class="ah-link" href="${esc(item.story)}" target="_blank" rel="noopener noreferrer">来龙去脉 ↗</a>`:''}</footer></div></details></div></article>`;
  }).join('');
}
