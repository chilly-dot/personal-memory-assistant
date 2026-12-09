import {esc,fmtSize,toast} from './ui.js';
const kinds={attachment:'上传附件',local:'本地文件',output:'对话输出',ppt:'学术PPT',resume:'简历输出'};
const states={available:'可下载',changed:'文件已变化，请重新查找',missing:'原文件已删除或移动',unavailable:'当前无法访问，请检查授权'};
const uses={memory:'记忆',todo:'待办',conversation:'对话'};
let dialog,offset=0,next=null,sequence=0,detailSequence=0;

async function api(path='',method='GET') {
  const response=await fetch('/api/file-resources'+path,{method});
  let data;
  try {data=await response.json();}catch {throw new Error('文件资料服务暂不可用，请稍后重试');}
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'文件资料暂时无法读取');
  return data;
}

export function resourceRows(items) {
  return items.length?items.map(f=>`<article class="agent-point file-library-row"><div><strong>${esc(f.filename)}</strong><p>${esc(kinds[f.kind]||'文件')} · ${esc(fmtSize(f.size))} · 版本 ${Number(f.version)} · ${esc(states[f.status]||'待核对')}</p></div><div class="agent-actions">${f.status==='available'&&typeof f.download==='string'&&f.download.startsWith('/api/')?`<a class="sb-btn" href="${esc(f.download)}" download>下载原文件</a>`:''}<button class="sb-btn" type="button" data-resource-detail="${esc(f.id)}">来源与关联</button></div></article>`).join(''):'<p class="agent-notice">没有匹配的已登记文件。可以更新附件与PPT目录，或在对话中查找授权目录内的文件。</p>';
}

async function load() {
  const current=++sequence;
  const output=dialog.querySelector('[data-resource-list]');
  output.setAttribute('aria-busy','true');
  try {
    const q=dialog.querySelector('input').value.trim();
    const data=await api(`?q=${encodeURIComponent(q)}&offset=${offset}&limit=20`);
    if(current!==sequence)return;
    next=data.next_offset;output.innerHTML=resourceRows(data.items);
    dialog.querySelector('[data-resource-count]').textContent=`共 ${data.total} 个文件 · 每页最多 20 个`;
    dialog.querySelector('[data-resource-prev]').disabled=offset===0;
    dialog.querySelector('[data-resource-next]').disabled=next===null;
  } catch(error){if(current===sequence)output.innerHTML=`<p class="agent-notice" role="alert">${esc(error.message)}</p>`;}
  finally {if(current===sequence)output.removeAttribute('aria-busy');}
}

async function detail(id) {
  const current=++detailSequence,box=dialog.querySelector('[data-resource-detail-view]');
  box.hidden=false;box.textContent='正在核对文件来源…';
  try {
    const file=await api('/'+encodeURIComponent(id));
    if(current!==detailSequence)return;
    box.innerHTML=`<strong>${esc(file.filename)}</strong><p>${esc(states[file.status])} · 版本 ${Number(file.version)}</p><p>文件编号：${esc(file.resource_id)}</p><strong>当前关联</strong>${file.references.length?`<ul>${file.references.map(r=>`<li>${esc(uses[r.kind]||r.kind)}：${esc(r.title)}</li>`).join('')}</ul>`:'<p>暂未发现记忆、待办或对话关联。</p>'}<details><summary>版本记录（${file.versions.length}）</summary><ul>${file.versions.map(v=>`<li>版本 ${Number(v.version)} · ${esc(fmtSize(v.size))} · ${esc(new Date(v.recorded_at).toLocaleString())}</li>`).join('')}</ul></details><p>核对重复内容会读取该文件，并与已经核对过的文件比较；不会删除或合并。</p><button type="button" class="sb-btn" data-resource-hash="${esc(file.id)}" ${file.status!=='available'?'disabled':''}>核对重复内容</button><p data-resource-hash-result role="status"></p>`;
  } catch(error) {if(current===detailSequence)box.textContent=error.message;}
}

export function initFileLibrary() {
  const opener=document.getElementById('chat-file-library');
  if(!opener||opener.dataset.initialized)return;
  opener.dataset.initialized='true';
  dialog=document.createElement('dialog');dialog.className='agent-tool-dialog file-library-dialog';
  dialog.setAttribute('aria-labelledby','file-library-title');
  dialog.innerHTML='<header class="agent-section-heading"><h2 id="file-library-title">文件资料</h2><button type="button" class="sb-btn" data-resource-close>关闭</button></header><p>统一查看当前账号的附件、找到的本地文件和落盘成果；文件变更后请重新查找核对版本。</p><form class="agent-actions"><label>文件名<input type="search" placeholder="搜索已登记文件" maxlength="300"></label><button class="sb-btn" type="submit">搜索</button><button class="sb-btn" type="button" data-resource-refresh>更新附件与PPT目录</button></form><p data-resource-count role="status"></p><section class="agent-sources" data-resource-detail-view hidden></section><div data-resource-list aria-live="polite"></div><footer class="agent-actions"><button type="button" class="sb-btn" data-resource-prev disabled>上一页</button><button type="button" class="sb-btn" data-resource-next disabled>下一页</button></footer>';
  document.body.append(dialog);
  dialog.querySelector('[data-resource-close]').onclick=()=>dialog.close();
  dialog.querySelector('form').onsubmit=e=>{e.preventDefault();offset=0;void load();};
  dialog.addEventListener('click',async event=>{
    const button=event.target.closest('button');if(!button)return;
    if(button.hasAttribute('data-resource-prev')){offset=Math.max(0,offset-20);void load();}
    if(button.hasAttribute('data-resource-next')&&next!==null){offset=next;void load();}
    if(button.dataset.resourceDetail)void detail(button.dataset.resourceDetail);
    if(button.hasAttribute('data-resource-refresh')){
      button.disabled=true;
      try {await api('/refresh','POST');offset=0;await load();toast('目录已更新','ok');}
      catch(error){toast(error.message,'err');}finally{button.disabled=false;}
    }
    if(button.dataset.resourceHash){
      button.disabled=true;
      const target=dialog.querySelector('[data-resource-hash-result]'),current=detailSequence;
      try {const value=await api('/'+button.dataset.resourceHash+'/fingerprint','POST');if(current===detailSequence&&target?.isConnected)target.textContent=value.duplicates.length?'已核对的相同内容文件：'+value.duplicates.map(f=>f.filename).join('、'):'已核对；暂未发现其他已核对文件与它相同。';}
      catch(error){toast(error.message,'err');}finally{if(button.isConnected)button.disabled=false;}
    }
  });
  opener.onclick=()=>{dialog.showModal();offset=0;dialog.querySelector('input').focus();void load();};
  dialog.addEventListener('close',()=>{sequence++;detailSequence++;opener.focus();});
}
