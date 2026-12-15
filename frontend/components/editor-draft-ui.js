import {createEditorDrafts} from './editor-drafts.js';
import {esc,toast,fmtFull} from './ui.js';

export function mountEditorDrafts({kind,form,read,apply,active=()=>true,busy=()=>false}){
  const store=createEditorDrafts(window.pmStorage);let identity=crypto.randomUUID(),dirty=false,timer=null,dialog=null;
  const bar=document.createElement('aside');bar.className='editor-draft-bar';
  const status=document.createElement('span');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const button=document.createElement('button');button.type='button';button.className='sb-btn';button.textContent='恢复草稿';button.dataset.editorDrafts=kind;
  bar.append(status,button);form.prepend(bar);
  function count(){try{button.textContent=`恢复草稿（${store.list(kind).length}）`;}catch(error){status.textContent=error.message;}}
  function flush(){
    clearTimeout(timer);if(!dirty||busy()||!active())return;
    try{const value=read();if(value)store.put(identity,{...value,kind});else store.remove(identity);status.textContent=value?'草稿已保存到本机':'暂无未提交内容';count();}
    catch(error){status.textContent='草稿未保存：'+error.message;}
  }
  function touch(){dirty=true;clearTimeout(timer);status.textContent='正在保留草稿…';timer=setTimeout(flush,300);}
  form.addEventListener('input',touch);form.addEventListener('change',touch);
  window.addEventListener('pagehide',flush);window.addEventListener('beforeunload',flush);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)flush();});
  function renderList(){
    let rows;try{rows=store.list(kind);}catch(error){dialog.querySelector('[data-draft-list]').textContent=error.message;return;}
    dialog.querySelector('[data-draft-list]').innerHTML=rows.length?rows.map(r=>`<article class="recycle-row"><strong>${esc(r.value.label||'未命名草稿')}</strong><p>${esc(r.error||fmtFull(r.at))}</p><button type="button" class="sb-btn primary" data-draft-restore="${esc(r.id)}" ${r.error?'disabled':''}>恢复到编辑区</button><button type="button" class="sb-btn" data-draft-remove="${esc(r.id)}">删除草稿</button></article>`).join(''):'<p>暂无草稿。</p>';
  }
  button.addEventListener('click',()=>{
    flush();
    if(!dialog){
      dialog=document.createElement('dialog');dialog.className='recycle-dialog';dialog.innerHTML='<header><h2>恢复本机草稿</h2><button type="button" class="sb-btn" data-draft-close>关闭</button></header><p>草稿按账号隔离，保留到手动清理，最多30份。恢复不会直接保存到记忆库或待办；未完成上传的文件需重新选择。</p><div data-draft-list></div><p data-draft-error role="status"></p>';
      dialog.setAttribute('aria-label','恢复本机草稿');document.body.append(dialog);
      dialog.addEventListener('click',async event=>{
        const b=event.target.closest('button');if(!b)return;
        if(b.hasAttribute('data-draft-close')){dialog.close();return;}
        if(busy())return;
        const id=b.dataset.draftRestore||b.dataset.draftRemove;if(!id)return;
        try{
          if(b.dataset.draftRemove){if(!window.confirm('删除这份本机草稿？已经保存的正式记录不受影响。'))return;store.remove(id);if(id===identity){dirty=false;identity=crypto.randomUUID();}renderList();count();return;}
          const row=store.get(id);if(!row)throw Error('草稿已在另一窗口移除，请刷新草稿列表');
          b.disabled=true;flush();await apply(row.value);
          const newId=crypto.randomUUID();store.put(newId,{...read(),kind});store.remove(id);
          identity=newId;dirty=true;status.textContent='草稿已恢复，核对后点击保存';count();dialog.close();toast('草稿已恢复，请核对正式记录后再保存','ok');
        }catch(error){dialog.querySelector('[data-draft-error]').textContent=error.message;}
        finally{b.disabled=false;}
      });
    }
    dialog.querySelector('[data-draft-error]').textContent='';renderList();dialog.showModal();
  });
  status.textContent='未提交内容自动保存在本机';count();
  return {flush,touch,beforeChange(){flush();dirty=false;identity=crypto.randomUUID();count();},saved(){clearTimeout(timer);dirty=false;try{store.remove(identity);status.textContent='已保存，当前草稿已清除';}catch(error){status.textContent='记录已保存，但草稿清理失败：'+error.message;}identity=crypto.randomUUID();count();}};
}
