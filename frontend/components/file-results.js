import { esc } from './ui.js';
import {fileMatchDetails} from './file-naming.js';

// File cards are independent of model prose and the collapsed execution trace.
export function fileResults(task) {
  const unique=new Map();
  for(const file of Object.values(task.file_results||{})){
    const key=file.resource_id||file.download,previous=unique.get(key);
    if(!previous||Number(file.version||0)>=Number(previous.version||0))unique.set(key,file);
  }
  const files=[...unique.values()].filter(f=>
    typeof f.download==='string'&&f.download.startsWith('/api/'));
  if(!files.length)return '';
  return `<section class="agent-sources" aria-label="找到的文件"><strong>找到的文件 · 点击下载</strong><div class="agent-actions">${files.map(f=>{
    const size=Number.isFinite(f.size)?` · ${f.size>=1048576?(f.size/1048576).toFixed(1)+' MB':Math.ceil(f.size/1024)+' KB'}`:'';
    const failed=task.acceptance?.checks?.some(c=>c.kind==='file'&&c.id===f.resource_id&&!c.passed);
    if(failed)return `<span>${esc(f.filename)}${size} · 文件需重新核对</span>`;
    const href=typeof f.resource_download==='string'&&f.resource_download.startsWith('/api/')?f.resource_download:f.download;
    return `<article class="file-result-card">${fileMatchDetails(f)}<a class="sb-btn" href="${esc(href)}" download>${esc(f.filename)}${size}${f.version?` · 版本 ${Number(f.version)}`:''}</a></article>`;
  }).join('')}</div></section>`;
}
