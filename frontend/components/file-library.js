import {esc,fmtSize,toast} from './ui.js';
import {reviewFileName,fileMatchDetails} from './file-naming.js';
const kinds={attachment:'上传附件',local:'本地文件',output:'对话输出',ppt:'学术PPT',resume:'简历输出'};
const states={available:'可下载',changed:'文件已变化，请重新查找',missing:'原文件已删除或移动',unavailable:'当前无法访问，请检查授权'};
const uses={memory:'记忆',todo:'待办',conversation:'对话'};
let dialog,offset=0,next=null,sequence=0,detailSequence=0;
let rows=new Map(),indexRun=0;

async function api(path='',method='GET',body) {
  const response=await fetch('/api/file-resources'+path,{method,...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
  let data;
  try {data=await response.json();}catch {throw new Error('文件资料服务暂不可用，请稍后重试');}
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'文件资料暂时无法读取');
  return data;
}

export function resourceRows(items) {
  return items.length?items.map(f=>`<article class="agent-point file-library-row"><div class="file-library-info"><strong>${esc(f.filename)}</strong><p>${esc(kinds[f.kind]||'文件')} · ${esc(fmtSize(f.size))} · 版本 ${Number(f.version)} · ${esc(states[f.status]||'待核对')}</p>${fileMatchDetails(f)}</div><div class="agent-actions">${f.status==='available'&&typeof f.download==='string'&&f.download.startsWith('/api/')?`<a class="sb-btn" href="${esc(f.download)}" download>下载原文件</a><button class="sb-btn" type="button" data-resource-name="${esc(f.id)}">${f.naming?.needs_review?'命名建议':'核对名称'}</button>`:''}<button class="sb-btn" type="button" data-resource-detail="${esc(f.id)}">来源与关联</button></div></article>`).join(''):'<p class="agent-notice">没有严格匹配的已登记文件。请调整条件；历史照片可先在下方建立本地索引，再通过「核对名称」分析照片内容。未读取到拍摄日期的照片不会混入拍摄日期筛选结果。</p>';
}

async function load() {
  const current=++sequence;
  detailSequence++;
  dialog.querySelector('[data-resource-detail-view]').hidden=true;
  const output=dialog.querySelector('[data-resource-list]');
  output.setAttribute('aria-busy','true');
  try {
    const form=new FormData(dialog.querySelector('form'));
    const query={query:form.get('query').trim(),file_type:form.get('file_type'),date_from:form.get('date_from')||null,date_to:form.get('date_to')||null,date_basis:form.get('date_basis'),offset,limit:20};
    if(query.date_from&&query.date_to&&query.date_from>query.date_to)throw new Error('开始日期不能晚于结束日期');
    const filtering=query.query||query.file_type!=='any'||query.date_from||query.date_to;
    const data=filtering?await api('/search','POST',query):await api(`?offset=${offset}&limit=20`);
    if(current!==sequence)return;
    rows=new Map(data.items.map(f=>[f.id,f]));next=data.next_offset;output.innerHTML=resourceRows(data.items);
    dialog.querySelector('[data-resource-count]').textContent=`共 ${data.total} 个${filtering?'严格匹配的':''}文件 · 每页最多 20 个${data.message?' · '+data.message:''}`;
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
  dialog.innerHTML=`<header class="agent-section-heading"><h2 id="file-library-title">文件资料</h2><div class="agent-actions"><button type="button" class="sb-btn" data-workspace-go="filedesk">重名与重复检查</button><button type="button" class="sb-btn" data-resource-close>关闭</button></div></header><p>搜索名称、原名和已索引内容；所有关键词同时匹配。照片内容需分析后才可检索，AI描述请结合原图核对。</p>
    <form class="file-search-form"><label class="file-search-query">名称或内容<input name="query" type="search" placeholder="例如：海边 合照" maxlength="400"></label>
    <label>类型<select name="file_type"><option value="any">全部文件</option><option value="image">照片与图片</option><option value="document">文档</option></select></label>
    <label>日期依据<select name="date_basis"><option value="auto">自动选择</option><option value="captured">拍摄日期</option><option value="uploaded">登记日期</option></select></label>
    <label>开始日期<input type="date" name="date_from"></label><label>结束日期<input type="date" name="date_to"></label>
    <div class="agent-actions"><button class="sb-btn primary" type="submit">搜索</button><button class="sb-btn" type="button" data-resource-clear>清空筛选</button></div></form>
    <div class="agent-actions file-index-actions"><button class="sb-btn" type="button" data-resource-refresh>更新附件与PPT目录</button><button class="sb-btn" type="button" data-resource-index>建立历史文件本地索引</button><small>自动选择时，照片按拍摄日期，其他文件按登记日期。本地索引免费。</small></div><p data-resource-index-status role="status"></p>
    <p data-resource-count role="status"></p><section class="agent-sources" data-resource-detail-view hidden></section><div data-resource-list aria-live="polite"></div><footer class="agent-actions"><button type="button" class="sb-btn" data-resource-prev disabled>上一页</button><button type="button" class="sb-btn" data-resource-next disabled>下一页</button></footer>`;
  document.body.append(dialog);
  dialog.querySelector('[data-resource-close]').onclick=()=>dialog.close();
  dialog.querySelector('form').onsubmit=e=>{e.preventDefault();offset=0;void load();};
  dialog.addEventListener('click',async event=>{
    const button=event.target.closest('button');if(!button)return;
    if(button.hasAttribute('data-resource-prev')){offset=Math.max(0,offset-20);void load();}
    if(button.hasAttribute('data-resource-next')&&next!==null){offset=next;void load();}
    if(button.dataset.resourceDetail)void detail(button.dataset.resourceDetail);
    if(button.hasAttribute('data-resource-clear')){dialog.querySelector('form').reset();offset=0;void load();}
    if(button.dataset.resourceName){
      const file=rows.get(button.dataset.resourceName);if(!file)return;
      button.disabled=true;
      try {await reviewFileName(file,{force:true});await load();}catch(error){toast(error.message,'err');}
      finally {if(button.isConnected)button.disabled=false;}
    }
    if(button.hasAttribute('data-resource-index')){
      const run=++indexRun;button.disabled=true;let start=0,total=0;
      const status=dialog.querySelector('[data-resource-index-status]');
      try {
        await api('/refresh','POST');
        do {
          if(run!==indexRun)return;
          const result=await api('/index','POST',{offset:start,limit:20});
          total+=result.indexed;start=result.next_offset;
          if(run!==indexRun)return;
          status.textContent=`已核对 ${total} 个历史文件；未调用模型。`;
        }while(start!==null);
        offset=0;await load();
      }catch(error){status.textContent=error.message;}
      finally{button.disabled=false;}
    }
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
  dialog.addEventListener('close',()=>{sequence++;detailSequence++;indexRun++;opener.focus();});
  window.addEventListener('file-resource-updated',()=>{if(dialog.open)void load();});
}
