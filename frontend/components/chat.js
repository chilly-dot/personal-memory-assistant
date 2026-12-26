// chat.js：对话面板。
//
// 特性：
//   - 用户/助手气泡 + 头像 + 时间戳
//   - 思考中：五阶段步进器（理解问题 → 检索记忆 → 生成回答 → 写入记忆 → 完成），
//     SSE 事件驱动 + 兜底定时推进
//   - 助手回复 Markdown 渲染（零依赖 markdown.js，先转义防 XSS）
//   - 每轮对话后端自动固化记忆（fact upsert / archive 新条目），前端展示固化结果
//   - 点回答里的档案引用 → 可跳转记忆库

import { uiIcon } from './icons.js';
import { esc, fmtHM, fmtSize, toast, fileIcon, CATEGORY_META } from './ui.js';
import { mdToHtml, linkMaterialTables } from './markdown.js?v=table1';
import { chooseAttachmentReplacement, uploadAttachment, uploadProgressHTML } from './file-upload.js?v=pm13';
import { reviewFileName } from './file-naming.js';
import { initConversationAgent } from './conversation-agent.js?v=ai-controls1';
import { initFileLibrary } from './file-library.js';
import {setAssistantActivity} from './assistant-animation.js';

const SUGGESTIONS = [
  '我获得过哪些荣誉？',
  '我的项目经历有哪些？',
  '我还有哪些没完成的事？',
  '记住：我最常用的编程语言是 Python',
  '我 2024 年都做了什么？',
];

export function initChat() {
  initFileLibrary();
  const form  = document.getElementById('chat-form');
  const input = document.getElementById('chat-input');
  const log   = document.getElementById('chat-log');
  const btn   = document.getElementById('chat-send');
  const fileInput = document.getElementById('chat-file');
  fileInput?.closest('label')?.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      if (!fileInput.disabled) fileInput.click();
    }
  });
  const fileList = document.getElementById('chat-attachment-list');
  if (!form || !log) return;
  input.disabled = btn.disabled = true;
  const historyReady=fetch('/api/chat/history').then(r => { if (!r.ok) throw new Error('历史记录加载失败'); return r.json(); }).then(items => {
    if (items.length) {
      clearEmpty(log);
      document.getElementById('chat-suggest')?.setAttribute('hidden', '');
    }
    for (const item of items) {
      const node = appendMsg(item.metadata?.role === 'assistant' ? 'assistant' : 'user', item.text, false, item.attachments || []);
      node.querySelector('.stamp').textContent = fmtHM(item.created_at);
      node.dataset.taskId=item.metadata?.agent_task_id||'';node.dataset.runId=item.metadata?.agent_run_id||'';
    }
  }).catch(err => toast(err.message, 'warn')).finally(() => { input.disabled = btn.disabled = false; });
  let attachments = [];
  let uploading = false;
  let uploadController = null;
  let uploadProgress = null;
  const uploadQueue = [];
  let sending = false;
  const isImage = file => /\.(png|jpe?g|webp|gif|bmp|tiff?)$/i.test(file.filename);

  function renderAttachments() {
    if (!fileList || !fileInput) return;
    fileList.hidden = !attachments.length && !uploading;
    fileList.innerHTML = attachments.map(a => `<span class="chat-file-chip">
      <a href="/api/attachments/${encodeURIComponent(a.file_id)}" target="_blank" rel="noopener" title="${esc(a.filename)} · ${fmtSize(a.size)}">${fileIcon(a.filename, a.mime)} ${esc(a.filename)}</a>
      <button type="button" data-file-id="${esc(a.file_id)}" aria-label="移除 ${esc(a.filename)}" ${sending || uploading ? 'disabled' : ''}>×</button>
    </span>`).join('') + (uploadProgress ? uploadProgressHTML(uploadProgress.name, uploadProgress.percent, uploadProgress.loaded, uploadProgress.total) : '');
    const disabled = sending;
    if (attachments.some(isImage) && !uploading) {
      const hint = document.createElement('small');
      hint.className = 'chat-image-hint';
      hint.textContent = '发送后将结合你的说明整理名称。识别会把图片副本发给模型。已授权饮食插件时，单张餐食照片可自动记餐。只想存图可输入“只保存原图”。';
      fileList.append(hint);
    }
    fileInput.disabled = disabled;
    fileInput.closest('label')?.classList.toggle('disabled', disabled);
    if(uploadProgress)fileList.scrollTop=fileList.scrollHeight;
  }

  async function addFiles(files) {
    if (!files.length) return;
    if (sending) { toast('请等当前操作完成', 'warn'); return; }
    for(const file of files)uploadQueue.push(file);
    if(uploading)return;
    uploading = true;
    try {
      for (let index=0;index<uploadQueue.length;index++) {
        const file=uploadQueue[index];
        const label = uploadQueue.length>1 ? `${index+1}/${uploadQueue.length} · ${file.name}` : file.name;
        uploadController = new AbortController();
        uploadProgress = { name: label, percent: 0, loaded: 0, total: file.size };
        // Refresh the full chip list once per batch, not once per progress event.
        const progress=fileList.querySelector('.upload-progress');
        if(index%12===0||!progress)renderAttachments();
        else progress.outerHTML=uploadProgressHTML(label,0,0,file.size);
        try {
          const saved = await uploadAttachment(file, {
            deferNaming: true,
            signal: uploadController.signal,
            onProgress: (percent, loaded, total) => {
              uploadProgress = { name: label, percent, loaded, total: total || file.size };
              const progress=fileList.querySelector('.upload-progress');
              if(progress)progress.outerHTML=uploadProgressHTML(label,percent,loaded,total);
            },
          });
          attachments.push(saved);
          window.pmMarkDirty?.(form);
        } catch (error) {
          if (error.name === 'AbortError') { toast('已取消剩余上传，已上传的附件继续保留', 'warn'); break; }
          toast(`${file.name} 上传失败，${error.message}`, 'err');
        } finally {
          uploadController = null;
          uploadProgress = null;
        }
      }
    } finally {
      uploadQueue.length=0;
      uploading = false;
      renderAttachments();
    }
  }
  fileInput?.addEventListener('change', event => {
    const files = [...event.target.files || []];
    event.target.value = '';
    void addFiles(files);
  });
  const chatPanel = form.closest('.panel');
  chatPanel?.addEventListener('dragover', event => {
    if ([...event.dataTransfer?.types || []].includes('Files')) {
      event.preventDefault();
      event.dataTransfer.dropEffect = sending ? 'none' : 'copy';
    }
  });
  chatPanel?.addEventListener('drop', event => {
    const files = [...event.dataTransfer?.files || []];
    if (!files.length) return;
    event.preventDefault();
    void addFiles(files);
  });
  input?.addEventListener('paste', event => {
    const clipboard = event.clipboardData;
    if (!clipboard) return;
    const files = [...clipboard.files];
    if (!files.length) for (const item of clipboard.items) {
      if (item.kind === 'file') { const file = item.getAsFile(); if (file) files.push(file); }
    }
    if (!files.length) return;
    event.preventDefault();
    const text = clipboard.getData('text/plain');
    if (text && !sending) input.setRangeText(text, input.selectionStart ?? input.value.length, input.selectionEnd ?? input.value.length, 'end');
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    void addFiles(files.map((file, index) => file.name === 'image.png'
      ? new File([file], `粘贴图片-${stamp}-${index + 1}.png`, { type: file.type, lastModified: file.lastModified }) : file));
  });
  fileList?.addEventListener('click', event => {
    if (event.target.closest('[data-upload-cancel]')) { uploadController?.abort(); return; }
    const remove = event.target.closest('button[data-file-id]');
    if (!remove || sending || uploading) return;
    attachments = attachments.filter(a => a.file_id !== remove.dataset.fileId);
    renderAttachments();
  });

  renderEmpty(log);
  function updateNames(entries) {
    const byId=new Map(entries.map(item=>[item.file_id,item]));
    for(const chip of log.querySelectorAll('[data-chat-file]')){
      const file=byId.get(chip.dataset.chatFile);
      if(!file||Number(chip.dataset.nameVersion||0)>Number(file.version||0))continue;
      chip.dataset.nameVersion=file.version;
      chip.dataset.resource=file.resource_id;
      const link=chip.querySelector('a'), button=chip.querySelector('button');
      link.textContent=file.filename;
      link.title=file.filename;
      button.textContent=file.reason?'核对名称':'改名';
      button.title=file.reason||'修改名称或恢复原名';
      button.classList.toggle('needs-review',Boolean(file.reason));
      button.setAttribute('aria-label',button.textContent+' '+file.filename);
    }
  }
  window.addEventListener('chat-file-names',event=>updateNames(event.detail));
  window.addEventListener('file-resource-updated',event=>{
    const file=event.detail;
    const matches=[...log.querySelectorAll('[data-chat-file]')].filter(c=>c.dataset.resource===file.resource_id);
    updateNames(matches.map(c=>({...file,file_id:c.dataset.chatFile})));
  });
  log.addEventListener('click',async event=>{
    const button=event.target.closest('[data-chat-rename]');
    if(!button||button.disabled)return;
    const chip=button.closest('[data-chat-file]');
    button.disabled=true;
    try {
      const response=await fetch('/api/attachments/'+encodeURIComponent(chip.dataset.chatFile)+'/name');
      if(!response.ok)throw Error('未能读取附件，请刷新后重试');
      const file=await response.json();
      chip.dataset.resource=file.resource_id;
      await reviewFileName(file,{force:true});
    }catch(error){toast(error.message,'err');}finally{button.disabled=false;}
  });
  renderSuggestions();
  const conversationAgent = initConversationAgent({input,button:btn,appendMsg,historyReady});

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    send(input.value.trim());
  });

  // 新对话：只清工作记忆（短期上下文），记忆库保留
  document.getElementById('chat-new')?.addEventListener('click', async () => {
    if (sending || uploading) { toast('请等当前操作完成', 'warn'); return; }
    try {
      if (!await conversationAgent.reset()) return;
      const response=await fetch('/api/memory/clear?mem_type=working', { method: 'POST' });
      if (!response.ok) throw new Error('暂时无法开启新对话，请稍后重试');
    } catch (err) { toast(err.message,'err'); return; }
    log.innerHTML = '';
    input.value = '';
    attachments = [];
    window.pmMarkClean?.(form);
    renderAttachments();
    renderEmpty(log);
    const sug = document.getElementById('chat-suggest');
    if (sug) { renderSuggestions(); sug.removeAttribute('hidden'); }
    toast('已开启新对话 · 记忆库保留', 'ok');
  });

  async function send(text) {
    if (btn.disabled) return;
    if (uploading) { toast('附件还在上传中，请稍等', 'warn'); return; }
    if (!text && attachments.length && attachments.every(isImage) && conversationAgent.enabled()) {
      text = '请逐张识别我上传的图片，描述实际画面并读出关键文字。';
    }
    if (!text) {
      if (attachments.length) toast('请写一句话说明要用这些文件做什么', 'warn');
      return;
    }
    if (conversationAgent.enabled()) {
      clearEmpty(log);
      document.getElementById('chat-suggest')?.setAttribute('hidden', '');
      sending = true;
      try {
        if (await conversationAgent.send(text,[...attachments])) { input.value=''; attachments=[]; window.pmMarkClean?.(form); window.dispatchEvent(new Event('personal-message-saved')); }
      } finally { sending=false; renderAttachments(); input.focus(); }
      return;
    }
    const sentAttachments = [...attachments];

    clearEmpty(log);
    document.getElementById('chat-suggest')?.setAttribute('hidden', '');

    appendMsg('user', text, false, sentAttachments);

    const typing = appendThinking();
    const progress = bindThinkingProgress(typing);
    btn.classList.add('loading');
    btn.disabled = true;
    sending = true;
    input.disabled = true;
    renderAttachments();

    try {
      let j;
      const replaceFileIds = [];
      let replaceTodoId = null;
      let canceledReplacement = false;
      for (let attempt = 0; attempt < 4; attempt++) {
        const r = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ text, attachments: sentAttachments, replace_file_ids: replaceFileIds, replace_todo_id: replaceTodoId }),
        });
        j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status));
        if (!j.replacement) break;
        if (attempt === 3) throw new Error('待办附件发生变化，请重新发送后再选择替换对象');
        replaceTodoId = j.replacement.todo_id;
        const remaining = (j.replacement.attachments || []).filter(a => !replaceFileIds.includes(a.file_id));
        for (let i = 0; i < j.replacement.required; i++) {
          const index = await chooseAttachmentReplacement(remaining, sentAttachments[Math.min(i, sentAttachments.length - 1)].filename);
          if (index === null) { canceledReplacement = true; break; }
          replaceFileIds.push(remaining.splice(index, 1)[0].file_id);
        }
        if (canceledReplacement) break;
      }
      progress.finish();
      setTimeout(() => typing.remove(), 650);
      if (canceledReplacement) {
        appendMsg('assistant', '已取消替换旧附件；新文件仍保留在输入区。');
        return;
      }
      appendMsg('assistant', j.answer || '(无回复)');
      appendRecallFiles(log, j.recall);
      appendConsolidationNote(log, j.consolidated);
      window.dispatchEvent(new CustomEvent('memory-consolidated', { detail: j.consolidated }));
      if (j.todo_changed) window.dispatchEvent(new Event('todo-changed'));
      if (!sentAttachments.length || j.attachments_consumed === true) {
        input.value = '';
        attachments = [];
        window.pmMarkClean?.(form);
      } else {
        toast('附件仍保留在输入区，可补充说明后再次发送', 'warn');
      }
    } catch (err) {
      console.error('[chat]', err);
      progress.cancel();
      typing.remove();
      appendMsg('assistant', '⚠ 请求失败：' + err.message + '\n文本和附件仍保留在输入区，可稍后重试。', true);
    } finally {
      btn.classList.remove('loading');
      btn.disabled = false;
      sending = false;
      input.disabled = false;
      renderAttachments();
      input.focus();
    }
  }

  form._send = send;
  renderAttachments();
}

/* ---------- 渲染 ---------- */

function renderEmpty(log) {
  const div = document.createElement('div');
  div.className = 'chat-empty';
  div.innerHTML = `
    <img class="chat-empty-art" src="/static/assets/sleepy-cat.png" alt="睡在云朵上的橘猫">
    <b>和我聊聊你的事</b>
    <span>可以查询你的荣誉、项目和经历，<br>也可以让我制作简历、PPT，或输入 / 选择本地 Skill</span>
  `;
  log.appendChild(div);
}

function clearEmpty(log) {
  log.querySelector('.chat-empty')?.remove();
}

function renderSuggestions() {
  const box = document.getElementById('chat-suggest');
  if (!box) return;
  box.innerHTML = '';
  const icons = ['star', 'folder', 'check', 'code', 'bulb'];
  for (const [index, s] of SUGGESTIONS.entries()) {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'suggest-chip';
    chip.innerHTML = uiIcon(icons[index]) + '<span>' + esc(s) + '</span>';
    chip.addEventListener('click', () => {
      const form = document.getElementById('chat-form');
      form._send?.(s);
    });
    box.appendChild(chip);
  }
}

function scrollChatToEnd(log) {
  const main = log.closest('.chat-main');
  const scroller = main && ['auto', 'scroll'].includes(getComputedStyle(main).overflowY) ? main : log;
  scroller.scrollTop = scroller.scrollHeight;
}

function appendMsg(role, text, isErr = false, attachments = []) {
  const log = document.getElementById('chat-log');
  const div = document.createElement('div');
  div.className = `msg ${role}` + (isErr ? ' err' : '');
  const isMd = role === 'assistant' && !isErr;
  const body = isMd ? mdToHtml(text) : esc(text).replace(/\n/g, '<br>');
  const files = attachments.length ? `<div class="chat-message-files">${attachments.map(a => `<span data-chat-file="${esc(a.file_id)}" data-resource="${esc(a.resource_id||'')}"><a href="/api/attachments/${encodeURIComponent(a.file_id)}" target="_blank" rel="noopener" title="${esc(a.filename)}">${fileIcon(a.filename, a.mime)} ${esc(a.filename)}</a><button type="button" data-chat-rename aria-label="改名 ${esc(a.filename)}">改名</button></span>`).join('')}</div>` : '';
  div.innerHTML = `
    <span class="avatar" aria-hidden="true">${uiIcon(role === 'user' ? 'user' : 'assistant')}</span>
    <div class="bubble-wrap">
      <div class="bubble${isMd ? ' md' : ''}">${body}${files}</div>
      <div class="stamp">${fmtHM(Date.now())}</div>
    </div>
  `;
  log.appendChild(div);
  if (isMd) void linkMaterialTables(div);
  scrollChatToEnd(log);
  return div;
}

/** 回答下方渲染本轮引用的记忆条目：附件可点击下载，条目可就地编辑 */
function appendRecallFiles(log, recall) {
  const items = (recall && recall.semantic) || [];
  if (!items.length) return;

  const div = document.createElement('div');
  div.className = 'msg assistant';
  const rows = items.map(it => {
    const cat = CATEGORY_META[it.category] || CATEGORY_META.other;
    const title = (it.metadata && it.metadata.title) || (it.text || '').slice(0, 18);
    const atts = (it.attachments || []).map(a => `
      <a class="rf-chip" href="/api/attachments/${esc(a.file_id)}" target="_blank" rel="noopener"
         title="${esc(it.text || a.filename)}">
        ${fileIcon(a.filename, a.mime)} <b>${esc(a.filename)}</b>
      </a>`).join('');
    return `
      <div class="rf-row">
        <span class="rf-dot" style="background:${cat.color}"></span>
        <b class="rf-title">${cat.icon} ${esc(title)}</b>
        ${atts}
        <span class="rf-ops">
          <button type="button" class="rf-entry" data-id="${esc(it.id)}" title="查看详情">详情</button>
          <button type="button" class="rf-entry rf-edit" data-id="${esc(it.id)}" title="编辑这条记忆">${uiIcon('pencil')} 编辑</button>
        </span>
      </div>`;
  }).join('');
  div.innerHTML = `
    <span class="avatar" aria-hidden="true">${uiIcon('folder')}</span>
    <div class="bubble-wrap">
      <div class="bubble note recall-files">
        <span class="rf-label">本次回答引用的记忆：</span>
        ${rows}
      </div>
    </div>
  `;
  div.querySelectorAll('.rf-entry[data-id]').forEach(btn => {
    btn.addEventListener('click', () => {
      const it = items.find(x => x.id === btn.dataset.id);
      if (!it) return;
      if (btn.classList.contains('rf-edit')) window.openEntryForm?.(it);
      else window.openMemoryDrawer?.(it);
    });
  });
  log.appendChild(div);
  if (isMd) void linkMaterialTables(div);
  scrollChatToEnd(log);
}

/** 固化结果小气泡：告诉用户这轮对话存了什么进记忆库 */
function appendConsolidationNote(log, c) {  if (!c || (!c.facts && !c.archive && !c.episodic)) return;
  const bits = [];
  if (c.archive) bits.push(`+${c.archive} 条档案`);
  if (c.facts) bits.push(`更新 ${c.facts} 条信息`);
  if (c.episodic) bits.push('1 段对话摘要');
  const div = document.createElement('div');
  div.className = 'msg assistant';
  div.innerHTML = `
    <span class="avatar">💾</span>
    <div class="bubble-wrap">
      <div class="bubble note">已存入记忆库：${bits.map(esc).join(' · ')}
        <button type="button" class="note-link" onclick="window.gotoLibrary()">查看 →</button>
      </div>
    </div>
  `;
  log.appendChild(div);
  if (isMd) void linkMaterialTables(div);
  scrollChatToEnd(log);
}

/* ---------- 思考中：五阶段步进器 ---------- */

const THINK_STAGES = [
  { ico: '🎯', lb: '理解问题' },
  { ico: '🔍', lb: '检索记忆' },
  { ico: '✍️', lb: '生成回答' },
  { ico: '💾', lb: '写入记忆' },
  { ico: '✅', lb: '完成' },
];
const LAST_STEP = THINK_STAGES.length - 1;

function appendThinking() {
  const log = document.getElementById('chat-log');
  const div = document.createElement('div');
  div.className = 'msg assistant';
  setAssistantActivity(div,true);
  const steps = THINK_STAGES.map((s, i) => `
          <li class="t-step${i === 0 ? ' active' : ''}" data-i="${i}">
            <span class="t-ico">${s.ico}</span><span class="t-lb">${s.lb}</span>
          </li>`).join('');
  div.innerHTML = `
    <span class="avatar">🧠</span>
    <div class="bubble-wrap">
      <div class="bubble thinking">
        <div class="think-stepper">
          <i class="think-rail"><i class="rail-fill"></i></i>
          <ol class="think-steps">${steps}
          </ol>
        </div>
        <div class="think-status">
          <span class="typing"><i></i><i></i><i></i></span>
          <span class="think-stage">🎯 理解问题…</span>
        </div>
      </div>
    </div>
  `;
  log.appendChild(div);
  scrollChatToEnd(log);
  return div;
}

const STAGE_ZH = { working: '工作', episodic: '情景', semantic: '档案' };

/**
 * 五阶段步进器：阶段信号来自后端 SSE（经 event-stream.js 派发的 window 'memory-event'）；
 * 阶段序号只进不退；迟迟没有事件时兜底定时推进，避免界面"假死"。
 */
function bindThinkingProgress(root) {
  const stageEl = root.querySelector('.think-stage');
  const fillEl  = root.querySelector('.rail-fill');
  const steps   = [...root.querySelectorAll('.t-step')];
  let stage = 0;
  let done = false;

  const paint = () => {
    steps.forEach((el, i) => {
      el.classList.toggle('done', done || i < stage);
      el.classList.toggle('active', !done && i === stage);
    });
    if (fillEl) fillEl.style.width = (done ? 100 : (stage / LAST_STEP) * 100) + '%';
  };

  const say = (label) => { if (!done && stageEl && label) stageEl.textContent = label; };

  const advance = (i, label) => {
    if (done) return;
    if (i >= stage) { stage = i; paint(); }
    say(label);
  };

  paint();

  // 兜底：SSE 没事件时缓慢推进
  const fb1 = setTimeout(() => advance(1, '🔍 检索记忆中…'), 2600);
  const fb2 = setTimeout(() => advance(2, '✍️ 生成回答中…'), 8000);

  const onEvent = (e) => {
    const ev = e.detail || {};
    const d = ev.data || {};
    switch (ev.type) {
      case 'retrieve':
        if (d.stage === 'build') {
          advance(1, '🔍 记忆检索完成 · 组装提示词…');
        } else if (ev.memory_type && STAGE_ZH[ev.memory_type]) {
          advance(1, `🔍 命中${STAGE_ZH[ev.memory_type]}记忆 ${d.count ?? ''} 条…`);
        } else if ('working' in d) {
          const total = (d.working || 0) + (d.episodic || 0) + (d.semantic || 0);
          advance(1, `🔍 共召回 ${total} 条记忆…`);
        }
        break;
      case 'llm.generate':
        if (d.stage === 'start') advance(2, '✍️ 结合记忆生成回答…');
        else if (d.stage === 'end') advance(3, '💾 固化新记忆…');
        break;
      case 'write':
        if (stage >= 3) advance(3, '💾 记忆写入完成');
        break;
    }
  };
  window.addEventListener('memory-event', onEvent);

  const teardown = () => {
    setAssistantActivity(root,false);
    done = true;
    clearTimeout(fb1);
    clearTimeout(fb2);
    window.removeEventListener('memory-event', onEvent);
  };

  return {
    finish() {
      if (done) return;
      teardown();
      paint();
      if (stageEl) stageEl.textContent = '✅ 回答就绪';
    },
    cancel() { if (!done) teardown(); },
  };
}
