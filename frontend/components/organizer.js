import {api, collection, dialog, esc, toast, totals} from './plugin-workspace.js';

export function mount(view){
  let undo=null;
  function render(root,data,query,load){
    const t=data.totals;
    const labels=new Map(data.categories.map(c=>[c.id,c.name]));
    root.querySelector('.pw-totals').innerHTML=totals([['未分类记忆',t.pending+' 条'],['已有建议',t.suggested+' 条'],['需要判断',t.manual+' 条']]);
    const tools=root.querySelector('.pw-tools');
    tools.innerHTML=`<select aria-label="建议分类"><option value="">全部未分类</option><option value="manual">需要判断</option>
      ${data.categories.map(c=>`<option value="${esc(c.id)}">${esc(c.name)}（${data.counts[c.id]||0}）</option>`).join('')}</select>
      <button class="pw-primary" data-act="apply">归类所选</button>`;
    const select=tools.querySelector('select');
    select.value=query.category;
    select.onchange=()=>load({category:select.value,offset:0});
    const list=root.querySelector('.pw-list');
    list.innerHTML=data.items.length?`<label class="pw-choice"><input type="checkbox" data-all>选择当前页</label>`+data.items.map((r,i)=>`<article class="pw-doc">
      <input type="checkbox" aria-label="选择 ${esc(r.title)}" data-row="${i}">
      <div><h3>${esc(r.title)}</h3><p>${esc(r.excerpt)}</p>
      ${r.count?`<p>附件 ${r.count} 份 · ${r.files.map(esc).join('、')}</p>`:''}
      <div class="pw-meta"><span class="pw-tag">${esc(labels.get(r.target)||'需要判断')}</span>${esc(r.reason)}</div>
      <footer><button data-act="one" data-id="${i}">核对分类</button></footer></div></article>`).join(''):
      `<div class="pw-empty"><img src="/static/assets/library-reference/memory-box.png" alt=""><h3>${t.pending?'当前筛选没有结果':'没有待归档的记忆'}</h3>
      <p>只显示记忆库中尚未分类的条目。</p><button data-act="${t.pending?'reset':'primary'}">${t.pending?'重置筛选':'打开记忆库'}</button></div>`;
    list.onchange=e=>{
      const boxes=[...list.querySelectorAll('[data-row]')], all=list.querySelector('[data-all]');
      if(e?.target===all)boxes.forEach(b=>b.checked=all.checked);
      const n=boxes.filter(b=>b.checked).length;
      if(all){all.checked=n===boxes.length;all.indeterminate=n>0&&n<boxes.length;}
      const button=tools.querySelector('[data-act=apply]');
      button.textContent='归类所选（'+n+'）';button.disabled=!n;
    };
    list.onchange();
    root.querySelector('.pw-side').innerHTML=`${undo?`<section class="pw-panel"><h2>最近一次操作</h2><p>${undo.items.length} 条记忆已归入「${esc(undo.name)}」。</p>
        <button data-act="undo">撤销本批归档</button></section>`:''}
      <section class="pw-panel"><h2>按建议查看</h2>${data.categories.filter(c=>data.counts[c.id]).map(c=>`<div class="pw-stat"><button data-act="category" data-id="${esc(c.id)}">${esc(c.name)}</button><b>${data.counts[c.id]} 条</b></div>`).join('')}
        <div class="pw-stat"><button data-act="category" data-id="manual">需要判断</button><b>${t.manual} 条</b></div></section>
      <section class="pw-panel"><h2>归档规则</h2><p>根据标题、标签、附件名和正文关键词匹配已有分类。线索不足或冲突时，由你选择。</p>
      <p>一次可将当前页选中的记忆归入同一分类。只修改分类，保留原文与附件。刷新页面前可撤销最近一批。</p>
      <button data-act="reload">刷新建议</button></section>`;
  }
  return collection(view,'organizer',{category:''},render,async(act,id,data,query,load)=>{
    if(act==='primary')return window.switchView('library');
    if(act==='category')return load({category:id,offset:0});
    if(act==='undo'&&undo){
      const last=undo;
      return dialog('撤销本批归档',`<p>将刚归入「${esc(last.name)}」的 ${last.items.length} 条记忆恢复到未分类。</p>`,'确认撤销',async()=>{
        await api('organizer/undo',{items:last.items,category:last.category,confirmed:true});
        undo=null;await load({category:'',q:'',offset:0});
      });
    }
    const rows=act==='one'?[data.items[Number(id)]]:[...view.querySelectorAll('[data-row]:checked')].map(b=>data.items[Number(b.dataset.row)]);
    if(!rows.length)return toast('请先选择记忆','warn');
    const suggested=rows.every(r=>r.target===rows[0].target)?rows[0].target:null;
    dialog('核对 '+rows.length+' 条记忆',`<div class="pw-raw">${rows.map(r=>esc(r.title)).join('\n')}</div>
      <label>归入分类<select name="category" required><option value="">请选择分类</option>
      ${data.categories.map(c=>`<option value="${esc(c.id)}" ${suggested===c.id?'selected':''}>${esc(c.name)}</option>`).join('')}</select></label>
      <small>所选条目将一起归入该分类。需要新增分类时，请前往记忆库管理分类。</small>`,'确认归档',async v=>{
      const result=await api('organizer/apply',{category:v.category,confirmed:true,items:rows.map(({id,fingerprint})=>({id,fingerprint}))});
      undo={category:v.category,name:data.categories.find(c=>c.id===v.category).name,items:result.items};
      toast('已归档 '+result.updated+' 条记忆','ok');await load();
    });
  });
}
