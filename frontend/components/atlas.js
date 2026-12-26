import {collection,esc,totals} from './plugin-workspace.js';

function node(n){
  return `<button data-act="focus" data-id="${esc(n.id)}" title="${esc(n.title)}"><small>${esc(n.why||n.kind)}</small><span>${esc(n.title)}</span></button>`;
}

function diagram(d){
  if(!d.focus)return '<p>没有匹配的记录。试试其他关键词，或先在记忆库添加带标签的记忆。</p>';
  const f=d.focus;
  const heading=`<h2>${esc(f.title)}</h2><p>${esc(f.kind)} · ${f.degree} 条关联</p>${f.detail?`<p class="pw-excerpt">${esc(f.detail)}</p>`:''}`;
  if(d.target)return heading+`<div class="pw-tools"><strong>到「${esc(d.target.title)}」${d.path.length?' · '+(d.path.length-1)+' 步':''}</strong><button data-act="focus" data-id="${esc(f.id)}">退出路径</button></div>`+
    (d.path.length?`<div class="pw-path">${d.path.map(node).join('')}</div>`:'<p>当前授权范围内没有找到连接路径。</p>');
  if(!f.degree)return heading+'<p>暂无关联。可以为记忆添加共同标签，或将待办关联到目标。</p>';
  const n=d.neighbors.length;
  const points=d.neighbors.map((r,i)=>{
    const angle=(i/n)*2*Math.PI;
    return {x:50+34*Math.cos(angle),y:50+38*Math.sin(angle),r};
  });
  return heading+`<div class="pw-network" data-count="${n}">
    <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">${points.map(p=>`<line x1="50" y1="50" x2="${p.x}" y2="${p.y}"/>`).join('')}</svg>
    <strong>${esc(f.title)}</strong>${points.map(p=>`<div style="left:${p.x}%;top:${p.y}%">${node(p.r)}</div>`).join('')}</div>
    <small>点击节点切换起点。${f.degree>n?'当前展示关联最多的 8 个邻居。':''}</small>`;
}

function render(root,d,q,load){
  const t=d.totals;
  root.querySelector('.pw-totals').innerHTML=totals([['图谱节点',t.nodes],['明确关联',t.links],['暂无关联',t.isolated]]);
  root.querySelector('.pw-tools').innerHTML=`<select aria-label="记录类型">${['','记忆','目标','待办','标签','附件',...(t.meetings?['会议']:[])].map(k=>`<option value="${k}" ${k===q.kind?'selected':''}>${k||'全部类型'}</option>`).join('')}</select><small>${t.meetings?'已关联会议标题':'可在插件中心授权关联会议'}</small>`;
  root.querySelector('select').onchange=e=>load({kind:e.target.value,offset:0});
  root.querySelector('.pw-list').innerHTML=diagram(d);
  const pager=root.querySelector('.pw-pager')||document.createElement('footer');
  pager.className='pw-pager';
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>选择记录</h2><p>先设起点，再搜索另一条记录查路径。</p>${d.items.map(r=>`<article class="pw-doc"><div><small>${esc(r.kind)} · ${r.degree} 条关联</small><h3>${esc(r.title)}</h3>
    <footer><button data-act="focus" data-id="${esc(r.id)}" aria-pressed="${r.id===d.focus?.id}">${r.id===d.focus?.id?'当前起点':'设为起点'}</button>
    ${r.id!==d.focus?.id?`<button data-act="path" data-id="${esc(r.id)}">查路径</button>`:''}</footer></div></article>`).join('')||'<p>没有匹配的记录。</p>'}<div class="pw-page-slot"></div></section>`;
  root.querySelector('.pw-page-slot').append(pager);
}

export function mount(view){
  return collection(view,'atlas',{focus:'',target:'',kind:''},render,async(act,id,d,q,load)=>{
    if(act==='primary')return load();
    await load({focus:act==='path'?d.focus.id:id,target:act==='path'?id:''});
    view.querySelector('.pw-tools').scrollIntoView({block:'nearest'});
  });
}
