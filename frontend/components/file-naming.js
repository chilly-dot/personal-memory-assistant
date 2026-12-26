import {esc} from './ui.js';
import {splitName,withSuffix} from './file-name-parts.js';

async function request(id,path,method='GET',body) {
  const response=await fetch(`/api/file-resources/${encodeURIComponent(id)}${path}`,{
    method,...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{}),
  });
  let value;
  try {value=await response.json();}catch {throw new Error('文件服务暂不可用，原件已保留');}
  if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:'文件操作未完成，原件已保留');
  return value;
}

// Resolves on confirm, cancel or Escape. No server rename happens on dismissal.
export function reviewFileName(file,{force=false}={}) {
  if(!file?.resource_id||!force&&!file.naming?.needs_review)return Promise.resolve(file);
  return new Promise(resolve=>{
    const opener=document.activeElement;
    const dialog=document.createElement('dialog');
    dialog.className='agent-tool-dialog file-name-dialog';
    const titleId='file-name-'+crypto.randomUUID();
    dialog.setAttribute('aria-labelledby',titleId);
    let current={...file},busy=false;
    dialog.innerHTML=`<form novalidate><header><h2 id="${titleId}">给文件一个好找的名字</h2><p>原件已保存。确认后更新显示名和下载名，原文件名仍可检索。</p></header>
      <p>当前名称：<strong data-current-name></strong></p>
      <p data-name-reason></p><label>文件名称<span class="file-name-editor"><input data-file-name maxlength="180" required autocomplete="off"><span data-name-suffix aria-label="固定后缀"></span></span></label>
      <p data-name-description class="file-name-description"></p><p data-name-status role="status"></p>
      <div class="agent-actions"><button type="button" class="sb-btn" data-name-analyze ${file.is_image?'':'hidden'}>分析照片内容并建议名称</button>
      <button type="button" class="sb-btn" data-name-restore hidden>恢复原名</button>
      <button type="button" class="sb-btn" data-name-keep>保留当前名称</button><button type="submit" class="sb-btn primary">确认改名</button></div>
      ${file.is_image?'<small>选择分析会把照片副本发给模型，单次预算最高 8 元。已有描述会直接复用。</small>':''}</form>`;
    const input=dialog.querySelector('[data-file-name]'),status=dialog.querySelector('[data-name-status]');
    function render() {
      dialog.querySelector('[data-current-name]').textContent=current.filename;
      dialog.querySelector('[data-name-reason]').textContent=current.naming?.reason||'可以按内容补充主题，便于以后查找。';
      const {suffix}=splitName(current.filename);
      dialog.querySelector('[data-name-suffix]').textContent=suffix;
      input.maxLength=Math.max(1,180-suffix.length);
      input.value=splitName(current.naming?.needs_review&&current.naming?.suggested_filename||current.filename).stem;
      const original=current.naming?.original_filename;
      const restore=dialog.querySelector('[data-name-restore]');
      restore.hidden=!original||original===current.filename;
      restore.title=original||'';
      dialog.querySelector('[data-name-description]').textContent=current.description?`内容描述（请核对）：${current.description}`:'';
      dialog.querySelector('[data-name-analyze]').hidden=!current.is_image||!!current.description;
    }
    function disabled(value){busy=value;dialog.querySelectorAll('button').forEach(b=>b.disabled=value);input.disabled=value;}
    dialog.querySelector('[data-name-keep]').onclick=()=>dialog.close();
    dialog.querySelector('[data-name-analyze]').onclick=async()=>{
      if(busy)return;disabled(true);status.textContent='正在分析照片内容，原件保持不变…';
      try {
        const result=await request(current.resource_id,'/analyze','POST',{version:current.version,use_model:true});
        current={...current,...result};render();status.textContent=result.warning||'已生成候选名称，请核对后确认。';
        window.dispatchEvent(new CustomEvent('file-resource-updated',{detail:current}));
      }catch(error){status.textContent=error.message;}finally{disabled(false);}
    };
    async function save(filename){
      if(busy)return;
      if(!filename){status.textContent='请填写文件名称';input.focus();return;}
      if(filename===current.filename){dialog.close();return;}
      disabled(true);status.textContent='正在保存确认的名称…';
      try {
        const result=await request(current.resource_id,'/rename','POST',{version:current.version,filename,confirmed:true});
        current={...current,...result};window.dispatchEvent(new CustomEvent('file-resource-updated',{detail:current}));dialog.close();
      }catch(error){status.textContent=error.message;}finally{disabled(false);}
    }
    dialog.querySelector('[data-name-restore]').onclick=()=>save(current.naming.original_filename);
    dialog.querySelector('form').onsubmit=event=>{
      event.preventDefault();void save(withSuffix(input.value,current.filename));
    };
    dialog.addEventListener('cancel',event=>{if(busy){event.preventDefault();status.textContent='操作仍在核对中，请稍等；原文件保持保留。';}});
    dialog.addEventListener('close',()=>{dialog.remove();if(opener?.isConnected)opener.focus();resolve(current);},{once:true});
    document.body.append(dialog);render();dialog.showModal();input.focus();input.select();
  });
}

export function fileMatchDetails(file) {
  const reasons=(file.match_reasons||[]).map(v=>`<span>${esc(v)}</span>`).join('');
  const image=file.thumbnail?.startsWith('/api/')?`<img class="file-result-thumbnail" src="${esc(file.thumbnail)}" alt="${esc(file.filename)}的缩略图" loading="lazy" decoding="async">`:'';
  const date=file.captured_at?`<small>拍摄日期（EXIF）：${esc(file.captured_at.replace('T',' '))}</small>`:'';
  return `${image}<div class="file-match-details">${date}${reasons}${file.description?`<small>${esc(file.description_source==='vision_model'?'AI辅助描述：':'内容标题：')}${esc(file.description)}</small>`:''}${file.index_truncated?'<small>仅索引了部分正文，未匹配不代表完整原文不存在。</small>':''}</div>`;
}
