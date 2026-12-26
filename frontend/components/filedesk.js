import {api, collection, esc, toast, totals} from './plugin-workspace.js';
import {reviewFileName} from './file-naming.js';

const groups={all:'全部',images:'照片',duplicates:'重复内容',names:'同名',rename:'待命名',unverified:'未核对'};
function bytes(size){
  return size>=1048576?(size/1048576).toFixed(1)+' MB':size>=1024?(size/1024).toFixed(1)+' KB':size+' B';
}
function render(root,data,query,load){
  const t=data.totals;
  root.querySelector('.pw-totals').innerHTML=totals([['可用附件',t.all+' 份','含 '+t.images+' 张照片'],
    ['内容相同',t.groups+' 组',t.duplicates+' 份已核对文件'],['建议完善名称',t.rename+' 份','同名文件 '+t.names+' 份']]);
  const grouped=['duplicates','names'].includes(query.group);
  const tools=root.querySelector('.pw-tools');
  tools.innerHTML=`<nav aria-label="筛选文件">${Object.entries(groups).map(([k,v])=>`<button data-act="group" data-id="${k}" aria-pressed="${query.group===k}">${v}</button>`).join('')}</nav>
    ${grouped?'<small>相同的项目排在一起</small>':'<select aria-label="文件排序"><option value="recent">最近登记</option><option value="size">从大到小</option></select>'}`;
  const order=tools.querySelector('select');
  if(order){order.value=query.order;order.onchange=()=>load({order:order.value,offset:0});}
  root.querySelector('.pw-list').innerHTML=data.items.map(f=>`<article class="pw-doc">
    ${f.thumbnail?`<img loading="lazy" src="${esc(f.thumbnail)}" alt="">`:`<span class="pw-ext">${esc(f.suffix.slice(1,5).toUpperCase()||'文件')}</span>`}
    <div><h3>${esc(f.filename)}</h3>
    <p>${bytes(f.size)} · ${new Date(f.created_at).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'})} 登记</p>
    <div class="pw-meta">${f.flags.duplicates?`<span class="pw-tag">同内容 ${f.copies} 份 · ${esc(f.sha256.slice(0,8))}</span>`:''}
    ${f.flags.names?'<span class="pw-tag">同名</span>':''}${f.flags.rename?'<span class="pw-tag">待命名</span>':''}
    ${f.flags.unverified?'<span class="pw-tag">未核对</span>':''}</div>
    ${f.description?`<p>${esc(f.description.slice(0,140))}</p>`:''}
    <footer><a href="${esc(f.download)}" class="pw-export" download>下载原件</a>
    <button data-act="rename" data-id="${f.id}">修改名称</button>
    ${f.flags.unverified?`<button data-act="check" data-id="${f.id}">核对内容</button>`:''}
    ${f.suffix.toLowerCase()==='.pdf'?`<a class="pw-export" target="_blank" rel="noopener" href="/api/file-resources/${f.id}/preview?version=${f.version}">预览 PDF</a>`:''}</footer></div></article>`).join('')||
    `<div class="pw-empty"><img src="/static/assets/library-reference/memory-box.png" alt=""><h3>${t.all?'没有符合条件的附件':'暂时没有登记附件'}</h3>
    <p>${t.all?'试试其他关键词或重置筛选。':'已有附件可点击同步，或先在对话中上传文件。'}</p><button data-act="${t.all?'reset':'chat'}">${t.all?'重置筛选':'打开对话'}</button></div>`;
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>整理清单</h2>
    ${['rename','names','duplicates','unverified'].map(k=>`<div class="pw-stat"><button data-act="group" data-id="${k}">${groups[k]}</button><b>${t[k]} 份</b></div>`).join('')}
    <small>已跳过 ${t.skipped} 个不可用附件。</small></section>
    <section class="pw-panel"><h2>如何核对</h2><p>只有已核对且内容摘要相同的文件才会归为一组。名称相同也可能是不同版本。</p>
    <p>同步只检查当前账号的上传目录。改名保留扩展名及原名索引，文件不会自动删除。</p>
    <button data-act="reload">刷新列表</button></section>`;
}
export function mount(view){
  return collection(view,'filedesk',{group:'all',order:'recent',limit:30},render,async(act,id,data,query,load)=>{
    if(act==='group')return load({group:id,offset:0});
    if(act==='chat')return window.switchView('chat');
    if(act==='primary'){
      const result=await api('filedesk/refresh',{});
      toast('已核对目录中的 '+result.indexed+' 份附件，跳过 '+result.skipped+' 份','ok');
      return load({offset:0});
    }
    const row=data.items.find(r=>r.id===id);
    if(!row)return;
    if(act==='rename')await reviewFileName(row,{force:true});
    if(act==='check')await api('filedesk/'+id+'/check',{version:row.version});
    await load();
  });
}
