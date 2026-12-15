import {esc,toast,fmtFull} from './ui.js';
let dialog=null,busy=false,kind='all';
export async function requireRecycleBin(){
  const response=await fetch('/api/todos/save-capabilities');
  if(!response.ok||(await response.json()).recycle_bin!==1)throw Error('当前后台尚未支持回收站，请重启新版软件后再删除，记录已保留。');
}
async function api(path='',method='GET'){
  const r=await fetch('/api/recycle-bin'+path,{method});const data=await r.json();
  if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'回收站操作失败');return data;
}
function changed(){window.dispatchEvent(new Event('todo-changed'));window.refreshLibrary?.();}
export async function undoDelete(identity){
  try{await api('/'+encodeURIComponent(identity)+'/restore','POST');changed();toast('已恢复记录及其保留的附件','ok');}
  catch(error){toast('恢复结果待核对：'+error.message+'。可打开回收站刷新查看。','err');}
}
async function refresh(){
  const body=dialog.querySelector('[data-recycle-list]');body.setAttribute('aria-busy','true');
  try{
    const data=await api('?kind='+kind);
    body.innerHTML=data.items.length?data.items.map(r=>`<article class="recycle-row"><strong>${esc(r.title||'无标题记录')}</strong><p>${r.kind==='todo'?'待办':'记忆'} · ${esc(fmtFull(r.deleted_at))} · ${r.records} 条关联记录 · ${r.attachments} 个附件</p><div><button type="button" class="sb-btn primary" data-restore="${esc(r.id)}">恢复</button><button type="button" class="sb-btn" data-purge="${esc(r.id)}">永久清理</button></div></article>`).join(''):'<p class="recycle-empty">回收站为空。</p>';
  }catch(error){body.textContent=error.message+'，请点击刷新重试。';}
  finally{body.removeAttribute('aria-busy');}
}
export function openRecycleBin(filter='all'){
  kind=filter;
  if(!dialog){
    dialog=document.createElement('dialog');dialog.className='recycle-dialog';dialog.setAttribute('aria-labelledby','recycle-title');
    dialog.innerHTML='<header><h2 id="recycle-title">回收站</h2><button type="button" class="sb-btn" data-recycle-close>关闭</button></header><p>记录及附件保留到你手动清理。恢复关联记录时会一起还原；已有同标识内容时会停止，避免覆盖。</p><nav aria-label="回收站筛选"><button type="button" class="sb-btn" data-kind="all">全部</button><button type="button" class="sb-btn" data-kind="todo">待办</button><button type="button" class="sb-btn" data-kind="memory">记忆</button><button type="button" class="sb-btn" data-recycle-refresh>刷新</button></nav><div data-recycle-list role="region" aria-label="已删除记录"></div><p data-recycle-status role="status" aria-live="polite"></p>';
    document.body.append(dialog);
    dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
    dialog.addEventListener('click',async event=>{
      const b=event.target.closest('button');if(!b||busy)return;
      if(b.hasAttribute('data-recycle-close')){dialog.close();return;}
      if(b.dataset.kind){kind=b.dataset.kind;await refresh();return;}
      if(b.hasAttribute('data-recycle-refresh')){await refresh();return;}
      const identity=b.dataset.restore||b.dataset.purge;if(!identity)return;
      if(b.dataset.purge&&!window.confirm('永久清理后无法从回收站恢复。没有被其他记录引用的附件也会清理，确定继续吗？'))return;
      busy=true;dialog.setAttribute('aria-busy','true');dialog.querySelectorAll('button').forEach(x=>x.disabled=true);
      try{await api('/'+identity+(b.dataset.restore?'/restore':''),b.dataset.restore?'POST':'DELETE');changed();dialog.querySelector('[data-recycle-status]').textContent=b.dataset.restore?'已恢复。':'已永久清理。';await refresh();}
      catch(error){dialog.querySelector('[data-recycle-status]').textContent=error.message+'；如连接中断，请刷新核对结果。';}
      finally{busy=false;dialog.removeAttribute('aria-busy');dialog.querySelectorAll('button').forEach(x=>x.disabled=false);}
    });
  }
  dialog.querySelector('[data-recycle-status]').textContent='';
  if(!dialog.open)dialog.showModal();void refresh();
}
export function initRecycleBin(){
  for(const [selector,filter] of [['#todo-more .todo-alarm-tools','todo'],['#lib-add','memory']]){
    const host=document.querySelector(selector);if(!host)continue;
    const button=document.createElement('button');button.type='button';button.className='sb-btn';button.textContent='回收站';button.dataset.openRecycle=filter;
    button.onclick=()=>{const details=button.closest('details');if(details){details.open=false;details.querySelector('summary')?.focus();}openRecycleBin(filter);};
    if(filter==='todo')host.prepend(button);else host.before(button);
  }
}
