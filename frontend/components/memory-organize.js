import {esc,toast} from './ui.js';

export function organizeMemories(items) {
  if(items.length<2){toast('至少需要两条记忆才能分析合并建议','warn');return;}
  const dialog=document.createElement('dialog');dialog.className='memory-organize';document.body.append(dialog);
  let offset=0,plan=null,busy=false;
  dialog.addEventListener('close',()=>dialog.remove());
  dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
  const shell=content=>{dialog.innerHTML=`<header><div><span class="memory-eyebrow">记忆整理</span><h2>让零散信息回到同一主题</h2></div><button class="sb-btn" data-close ${busy?'disabled':''}>关闭</button></header><p>先分析并预览，再由你确认。合并保留完整原文、来源和变更历史；有冲突的说法继续标记待核对。</p>${content}`;dialog.querySelector('[data-close]').onclick=()=>dialog.close();};
  async function analyze(){
    busy=true;const ids=items.slice(offset,offset+120).map(it=>it.id);
    shell(`<p role="status">正在请模型分析第 ${offset+1}–${offset+ids.length} 条记忆（共 ${items.length} 条），尚未修改记忆…</p>`);
    try {
      const r=await fetch('/api/memory/organize/preview',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({item_ids:ids})});
      const j=await r.json();if(!r.ok)throw new Error(typeof j.detail==='string'?j.detail:'分析失败');plan=j;busy=false;render();
    } catch(e){busy=false;shell(`<p role="alert">${esc(e.message)}</p><button class="sb-btn" data-retry>重新分析</button>`);dialog.querySelector('[data-retry]').onclick=analyze;}
  }
  function render(){
    shell(`<p>本批 ${Math.min(120,items.length-offset)} 条 · ${plan.groups.length} 组合并建议${offset+120<items.length?' · 后面还有下一批':''}</p><div class="memory-merge-groups">${plan.groups.map(g=>`<article><label class="memory-merge-choice"><input type="checkbox" name="group" value="${esc(g.id)}" ${g.conflict?'':'checked'}><strong>${esc(g.title)}</strong>${g.conflict?'<span class="memory-conflict">可能冲突，默认不选</span>':''}</label><p>${esc(g.reason)}</p><details><summary>原来的 ${g.before.length} 条记忆</summary>${g.before.map(it=>`<section><b>${esc(it.metadata?.title||it.id)}</b><p class="memory-raw">${esc(it.text)}</p></section>`).join('')}</details><details><summary>合并后全文预览</summary><p class="memory-raw">${esc(g.preview_text)}</p></details></article>`).join('')||'<p>本批没有适合合并的同主题记忆。</p>'}</div><div class="agent-actions"><button class="sb-btn primary" data-apply ${!plan.groups.length?'disabled':''}>确认合并所选</button>${offset+120<items.length?'<button class="sb-btn" data-next>分析下一批</button>':''}</div><p role="status" data-status></p>`);
    dialog.querySelector('[data-next]')?.addEventListener('click',()=>{offset+=120;analyze();});
    dialog.querySelector('[data-apply]').onclick=async()=>{
      const ids=[...dialog.querySelectorAll('input[name="group"]:checked')].map(el=>el.value);if(!ids.length){toast('请先勾选要合并的分组','warn');return;}
      busy=true;dialog.querySelectorAll('button,input').forEach(el=>el.disabled=true);dialog.querySelector('[data-status]').textContent='正在合并，保留来源与历史…';
      try {
        const r=await fetch(`/api/memory/organize/${plan.id}/apply`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({group_ids:ids})});const j=await r.json();if(!r.ok)throw new Error(j.detail||'合并失败');
        window.refreshLibrary?.();toast(`已合并 ${j.merged.length} 组记忆，原文历史已保留`,'ok');
        plan.groups=plan.groups.filter(g=>!ids.includes(g.id));busy=false;render();
      }catch(e){busy=false;dialog.querySelectorAll('button,input').forEach(el=>el.disabled=false);dialog.querySelector('[data-status]').textContent=e.message;}
    };
  }
  dialog.showModal();analyze();
}
