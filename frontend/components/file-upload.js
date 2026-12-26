// 附件上传与替换选择：原件分块落盘，页面通过 XHR 显示上传进度。
import { esc, fmtSize } from './ui.js';
import {reviewFileName} from './file-naming.js';

export const MAX_ATTACHED_FILES = 10;

function abortError() {
  const error = new Error('上传已取消');
  error.name = 'AbortError';
  return error;
}

export function uploadFormData(url, body, { onProgress, signal } = {}) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) { reject(abortError()); return; }
    const xhr = new XMLHttpRequest();
    const endTask = window.pmBeginTask('文件上传');
    let settled = false;
    let totalBytes = [...body.values()].reduce((sum, value) => sum + (value instanceof Blob ? value.size : 0), 0);
    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      endTask();
      signal?.removeEventListener('abort', abort);
      callback(value);
    };
    const abort = () => xhr.abort();
    xhr.open('POST', url);
    xhr.upload.addEventListener('progress', event => {
      if (event.lengthComputable && event.total > 0) {
        totalBytes = event.total;
        onProgress?.(Math.min(100, Math.round(event.loaded / event.total * 100)), event.loaded, event.total);
      }
    });
    xhr.addEventListener('load', () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || '{}'); } catch { /* HTTP 状态兜底 */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress?.(100, totalBytes, totalBytes);
        finish(resolve, data);
      } else {
        const detail = typeof data.detail === 'string' ? data.detail : `上传失败（HTTP ${xhr.status}）`;
        finish(reject, new Error(detail));
      }
    });
    xhr.addEventListener('error', () => finish(reject, new Error('网络连接中断，请重试')));
    xhr.addEventListener('abort', () => finish(reject, abortError()));
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) { finish(reject, abortError()); return; }
    onProgress?.(0, 0, totalBytes);
    xhr.setRequestHeader('X-PM-Account', window.pmAccount.id);
    xhr.send(body);
  });
}

export async function uploadAttachment(file, options = {}) {
  if (!file || !file.size) return Promise.reject(new Error('不能上传空文件'));
  const body = new FormData();
  body.append('file', file);
  const saved=await uploadFormData('/api/attachments/upload', body, options);
  if(options.deferNaming)return saved;
  try {return await reviewFileName(saved);}catch {
    // Naming is optional; a UI failure must never hide a durable original.
    return {...saved,naming_warning:'原件已保存，可稍后在文件资料中核对名称'};
  }
}

export function uploadProgressHTML(name, percent, loaded = 0, total = 0) {
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  const phase = value >= 100 ? '文件已传输，正在存档…' : '正在把文件送进记忆舱…';
  const size = total ? `${fmtSize(loaded)} / ${fmtSize(total)}` : '';
  return `<div class="upload-progress" role="status" aria-label="${esc(name)} 上传进度 ${value}%">
    <div class="upload-progress-head"><span>🚀 ${esc(name)}</span><strong>${value}%</strong>${value < 100 ? '<button type="button" data-upload-cancel title="取消上传">取消</button>' : ''}</div>
    <div class="upload-progress-track"><span style="width:${value}%"></span><i style="left:${value}%">✦</i></div>
    <small>${phase}${size ? ` · ${size}` : ''}</small>
  </div>`;
}

export function chooseAttachmentReplacement(current, incomingName) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'file-replace-overlay';
    overlay.innerHTML = `<div class="file-replace-dialog" role="dialog" aria-modal="true" aria-label="选择要替换的附件">
      <div class="file-replace-head"><span>📎</span><div><strong>选择要替换的旧附件</strong><small>每项最多保留 ${MAX_ATTACHED_FILES} 个文件；加入「${esc(incomingName)}」需要替换一个旧文件。</small></div></div>
      <div class="file-replace-options">${current.map((a, index) => `<button type="button" data-replace="${index}" title="替换 ${esc(a.filename)}"><span>⇄</span><b>${esc(a.filename)}</b><small>${fmtSize(a.size)}</small></button>`).join('')}</div>
      <button type="button" class="file-replace-cancel" data-replace-cancel>取消上传新文件</button>
    </div>`;
    const finish = index => {
      window.removeEventListener('keydown', onKey);
      overlay.remove();
      resolve(index);
    };
    const onKey = event => { if (event.key === 'Escape') finish(null); };
    overlay.addEventListener('click', event => {
      if (event.target === overlay || event.target.closest('[data-replace-cancel]')) return finish(null);
      const button = event.target.closest('[data-replace]');
      if (button) finish(Number(button.dataset.replace));
    });
    document.body.appendChild(overlay);
    window.addEventListener('keydown', onKey);
    overlay.querySelector('[data-replace-cancel]')?.focus();
  });
}
