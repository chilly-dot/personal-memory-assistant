/**
 * 学术PPT子应用（原生 DOM 视图）。
 *
 * 流程：基本信息 + 素材（文件上传 / 记忆库选取）→ 生成大纲（可编辑）
 *      → 后台生成（轮询进度）→ 预览图 + QA 摘要 + 下载。
 * 后端：/api/ppt/*（见 backend/api/ppt.py）。esc/toast 复用 ui.js。
 */
import { esc, toast } from './ui.js?v=pm25';
import { initPptPresentation, syncPptPresentation, presentFiles, presentImages, presentOutline } from './ppt-presentation.js?v=pptref1';

const state = {
  ready: false,
  scenarios: [],
  pageTargets: [],
  layouts: [],
  themes: [],
  uploadId: '',
  uploadFiles: [],
  extractedImages: [],      // [{file, page, width, height}]
  selectedImages: new Set(),
  imageSelection: 'auto',
  uploading: false,
  planning: false,
  restored: false,
  memSelected: new Map(),   // id -> {title, summary}
  outlineId: '',
  outline: null,            // {theme, title, subtitle, sections, slides:[...]}
  generating: false,
  pollTimer: null,
  currentPid: '',
  step: 1,
  maxStep: 1,
  outlineStale: false,
  reviewed: false,
  outlineInputs: '',
  jobState: 'idle',
  viewingHistory: false,
};

const $ = (id) => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try { detail = (await res.json()).detail || detail; } catch { /* 忽略 */ }
    throw new Error(detail);
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// 初始化与加载
// ---------------------------------------------------------------------------

export function initPptView() {
  $('ppt-step-prev')?.addEventListener('click', () => setStep(state.step - 1));
  $('ppt-step-next')?.addEventListener('click', () => {
    if (state.step === 3) {
      if (outlineProblem()) return;
      state.reviewed = true;
      if (state.viewingHistory) {
        state.viewingHistory = false;
        $('ppt-progress-panel').hidden = true; $('ppt-result-panel').hidden = true;
      }
    }
    state.maxStep = Math.max(state.maxStep, Math.min(4, state.step + 1));
    setStep(state.step + 1);
  });
  document.querySelectorAll('.ppt-stepper [data-ppt-step]').forEach(button => button.addEventListener('click', () => setStep(Number(button.dataset.pptStep))));
  $('ppt-status-retry')?.addEventListener('click', () => {
    if (state.currentPid && state.generating) pollStatus(state.currentPid);
  });
  ['ppt-title', 'ppt-note', 'ppt-topic', 'ppt-audience', 'ppt-scenario', 'ppt-pages', 'ppt-theme', 'ppt-design', 'ppt-illustrations'].forEach(id => {
    $(id)?.addEventListener(id === 'ppt-title' || id === 'ppt-note' || id === 'ppt-topic' ? 'input' : 'change', () => {
      if (state.outline && basicInputs() !== state.outlineInputs) invalidateOutline();
    });
  });
  $('ppt-upload-btn')?.addEventListener('click', doUpload);
  $('ppt-image-import')?.addEventListener('click', () => uploadBatch($('ppt-image-files').files, $('ppt-image-files')));
  $('ppt-image-folder-btn')?.addEventListener('click', () => $('ppt-image-folder').click());
  $('ppt-image-folder')?.addEventListener('change', e => {
    const images=[...e.target.files].filter(f => /\.(png|jpe?g|webp|gif|bmp)$/i.test(f.name));
    uploadBatch(images,e.target);
  });
  $('ppt-material-select')?.addEventListener('change', async e => {
    const id=e.target.value;if (!id || state.uploading || state.planning || state.generating) return;
    setMaterialsBusy(true);
    try {
      const r=await api(`/api/ppt/upload_assets/${id}`);
      resetMaterials(true);restoreImageSelection(id);
      applyMaterials(r,false);await awaitMaterials(r);
    } catch(err) {toast(err.message,'err');}
    finally {setMaterialsBusy(false);}
  });
  $('ppt-new-materials')?.addEventListener('click', () => {
    if (state.uploading || state.planning || state.generating) return;
    if (state.outline && !confirm('新建素材组会清空当前素材选择和大纲，基本信息保留；是否继续？')) return;
    resetMaterials();
    toast('已新建素材组，基本信息保留；可导入新论文或选取记忆素材','ok');
  });
  $('ppt-delete-materials')?.addEventListener('click', deleteMaterials);
  $('ppt-images-select-all')?.addEventListener('click', () => selectAllImages(true));
  $('ppt-images-select-none')?.addEventListener('click', () => selectAllImages(false));
  $('ppt-outline-btn')?.addEventListener('click', makeOutline);
  $('ppt-generate-btn')?.addEventListener('click', startGenerate);
  $('ppt-mem-search-btn')?.addEventListener('click', searchMemories);
  $('ppt-mem-search')?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); searchMemories(); }
  });
  $('ppt-outline-add')?.addEventListener('click', () => {
    if (!state.outline) return;
    state.outline.slides.push({ title: '新页面', layout: 'bullets', section: state.outline.sections.at(-1) || '未分组', core: '' });
    outlineEdited();
    renderOutline();
  });
  $('ppt-history')?.addEventListener('click', onHistoryClick);
  initPptPresentation(state, { outlineEdited, renderOutline, uploadBatch, searchMemories });
  state.ready = true;
  syncWizard();
}

function basicInputs() {
  return JSON.stringify(['ppt-title', 'ppt-note', 'ppt-topic', 'ppt-audience', 'ppt-scenario', 'ppt-pages', 'ppt-theme', 'ppt-design', 'ppt-illustrations'].map(id => $(id)?.value || ''));
}

function outlineProblem() {
  if (!state.outline || !state.outlineId) return '请先生成大纲，再确认进入下一步。';
  if (state.outlineStale) return '基本信息或素材已更改，请重新生成大纲后继续。';
  const o = state.outline;
  if (!o.slides.length) return '大纲至少需要保留一页。';
  if (o.slides.some(s => !s.title?.trim() || !s.core?.trim())) return '请补齐每页的标题和核心信息。';
  const count = o.slides.filter(s => s.layout === 'illustration').length;
  if (o.illustration_mode === 'auto' ? count < 1 || count > o.illustration_limit : count !== (o.illustration_limit || 0)) return '概念配图页数与所选模式不符，请调整大纲后继续。';
  if (o.slides.some(s => s.layout === 'illustration' && !s.art_prompt?.trim())) return '请补齐概念配图描述。';
  return '';
}

function setStep(step) {
  if (step < 1 || step > state.maxStep || step > 4 || state.uploading || state.planning) return;
  state.step = step;
  syncWizard();
  $('ppt-step-content').scrollTop = 0;
  $('ppt-step-title-' + step)?.focus({preventScroll: true});
}

function syncWizard() {
  syncPptPresentation(state);
  const busy = state.uploading || state.planning;
  document.querySelectorAll('[data-ppt-panel]').forEach(panel => panel.hidden = Number(panel.dataset.pptPanel) !== state.step);
  document.querySelectorAll('.ppt-stepper [data-ppt-step]').forEach(button => {
    const step = Number(button.dataset.pptStep);
    button.disabled = busy || step > state.maxStep;
    button.classList.toggle('current', step === state.step);
    button.classList.toggle('complete', step < state.step || step === 4 && state.jobState === 'done' && !state.viewingHistory);
    if (step === state.step) button.setAttribute('aria-current', 'step'); else button.removeAttribute('aria-current');
    button.querySelector('.ppt-step-dot').textContent = step < state.step ? '✓' : String(step);
  });
  $('ppt-step-fill').style.width = ((state.step - 1) / 3 * 100) + '%';
  $('ppt-step-caption').textContent = `第 ${state.step} 步，共 4 步`;
  $('ppt-step-prev').hidden = state.step === 1;
  $('ppt-step-prev').disabled = busy;
  const next = $('ppt-step-next');
  next.hidden = state.step === 4;
  next.textContent = ['', '下一步：素材导入', '下一步：大纲检查', '下一步：生成PPT'][state.step] || '下一步';
  next.disabled = busy || state.step === 3 && (!!outlineProblem() || state.generating);
  $('ppt-step-feedback').textContent = busy ? (state.uploading ? '正在处理素材，请稍候。' : '正在生成大纲，请稍候。') :
    state.generating ? 'PPT正在后台生成，可返回查看；生成期间暂不能修改内容。' :
    state.step === 3 ? outlineProblem() || '大纲检查完成后，点击下一步确认。' : state.step === 2 ? '可跳过文件上传，直接使用记忆库素材。' : '';
  $('ppt-outline-change-note').hidden = !state.outlineStale;
  $('ppt-outline-empty').hidden = !!state.outline;
  $('ppt-outline-btn').textContent = state.planning ? '正在生成大纲…' : state.outline ? '✦ AI 优化大纲' : '✦ 生成大纲';
  const generate = $('ppt-generate-btn');
  generate.hidden = state.viewingHistory;
  generate.disabled = busy || state.generating || !state.reviewed || !!outlineProblem();
  generate.textContent = state.generating ? '正在生成PPT…' : state.jobState === 'failed' ? '重新生成PPT' : state.jobState === 'done' ? '再次生成PPT' : '开始生成PPT';
  $('ppt-generation-summary').textContent = state.viewingHistory ? '正在查看历史作品，当前制作内容仍保留。' :
    state.outline ? `${state.outline.title || '学术汇报'} · ${state.outline.slides.length} 页正文大纲已确认，点击下方按钮开始生成。` : '请先完成大纲检查。';
}

function outlineEdited() {
  state.reviewed = false;
  state.maxStep = Math.min(3, state.maxStep);
  state.viewingHistory = false;
  syncWizard();
}

let loadingView = null;
export function loadPptView() {
  if (!loadingView) loadingView = refreshPptView().finally(() => { loadingView = null; });
  return loadingView;
}

async function refreshPptView() {
  if (!state.scenarios.length) {
    try {
      const p = await api('/api/ppt/presets');
      state.scenarios = p.scenarios;
      state.pageTargets = p.page_targets;
      state.layouts = p.layouts;
      state.themes = p.themes || [];
      fillSelect('ppt-scenario', p.scenarios.map(s => ({ v: s.id, t: s.label })));
      fillSelect('ppt-pages', p.page_targets.map(t => ({ v: t.id, t: t.label })), 'medium');
      fillSelect('ppt-theme', state.themes.map(t => ({ v: t.id, t: t.label })), 'ivory');
    } catch (e) { toast(`预设加载失败：${e.message}`, 'err'); return false; }
  }
  if (!state.restored) {
    state.restored=true;
    resetMaterials(); // Historic papers enter this session only by explicit selection.
  }
  const results = await Promise.all([refreshHistory(), refreshMaterials()]);
  return results.every(value => value !== false);
}

function fillSelect(id, items, defVal) {
  const el = $(id);
  if (!el) return;
  el.innerHTML = items.map(i => `<option value="${esc(i.v)}">${esc(i.t)}</option>`).join('');
  if (defVal) el.value = defVal;
}

// ---------------------------------------------------------------------------
// 素材上传
// ---------------------------------------------------------------------------

async function doUpload() {
  await uploadBatch($('ppt-file').files,$('ppt-file'));
}

function invalidateOutline() {
  // Keep the user's edited outline visible until replacement succeeds.
  state.outlineStale = !!state.outline;
  outlineEdited();
}
function persistMaterials() {
  if (!state.uploadId) return;
  try {
    const saved=JSON.parse(window.pmStorage.getItem('pm-ppt-material-selections-v2') || '{}');
    saved[state.uploadId]={selectedImages:[...state.selectedImages],imageSelection:state.imageSelection};
    window.pmStorage.setItem('pm-ppt-material-selections-v2',JSON.stringify(saved));
  } catch {/* 禁用存储时仍可使用 */}
}
function restoreImageSelection(id) {
  try {
    const saved=JSON.parse(window.pmStorage.getItem('pm-ppt-material-selections-v2') || '{}')[id];
    const legacy=JSON.parse(window.pmStorage.getItem('pm-ppt-materials-v1') || 'null');
    const picks=saved || (legacy?.uploadId===id ? legacy : null);
    if (picks) {
      state.selectedImages=new Set(picks.selectedImages || []);
      state.imageSelection=picks.imageSelection || 'auto';
    }
  } catch {/* 历史选择无法读取时仍可手动载入素材 */}
}
function forgetImageSelection(id) {
  try {
    const saved=JSON.parse(window.pmStorage.getItem('pm-ppt-material-selections-v2') || '{}');delete saved[id];
    window.pmStorage.setItem('pm-ppt-material-selections-v2',JSON.stringify(saved));
    const legacy=JSON.parse(window.pmStorage.getItem('pm-ppt-materials-v1') || 'null');
    if (legacy?.uploadId===id) window.pmStorage.removeItem('pm-ppt-materials-v1');
  } catch {/* 不影响服务器上的删除 */}
}
function resetMaterials(keepOutline = false) {
  state.uploadId='';state.uploadFiles=[];state.extractedImages=[];state.selectedImages.clear();
  state.imageSelection='auto';state.memSelected.clear();
  if (!keepOutline) {
    state.outline = null; state.outlineId = ''; state.outlineStale = false;
    $('ppt-outline-list').innerHTML = ''; $('ppt-gen-row').hidden = true;
  }
  invalidateOutline();
  for (const id of ['ppt-file','ppt-image-files','ppt-image-folder','ppt-mem-search']) if ($(id)) $(id).value='';
  $('ppt-material-select').value='';$('ppt-mem-results').innerHTML='';renderMemChips();
  $('ppt-upload-progress').hidden=true;$('ppt-progress-panel').hidden=true;$('ppt-result-panel').hidden=true;
  state.currentPid='';if (state.pollTimer) clearTimeout(state.pollTimer);state.pollTimer=null;
  state.jobState = 'idle'; state.viewingHistory = false; $('ppt-status-retry').hidden = true;
  renderFiles();renderImageThumbs();syncMaterialControls();
}
async function deleteMaterials() {
  if (!state.uploadId || state.uploading || state.planning || state.generating) return;
  if (!confirm('删除当前素材组及其中的论文、截图和草稿？已经生成的 PPT 将保留。')) return;
  const id=state.uploadId;setMaterialsBusy(true);
  try {
    await api(`/api/ppt/materials/${id}`,{method:'DELETE'});
    forgetImageSelection(id);resetMaterials();await refreshMaterials();toast('素材组已删除','ok');
  } catch(e) {toast(e.message,'err');}
  finally {setMaterialsBusy(false);}
}
async function refreshMaterials() {
  try {
    const r=await api('/api/ppt/materials');
    fillSelect('ppt-material-select',[{v:'',t:'选择本机已有论文素材组'},...r.items.map(it => ({v:it.upload_id,t:`${it.label} · ${it.image_count} 张图 · ${it.upload_id}`}))]);
    $('ppt-material-select').value=state.uploadId;
  } catch(e) {console.warn('[ppt materials]',e.message);return false;}
}
function setMaterialsBusy(busy) {
  state.uploading=busy;syncMaterialControls();
}
function syncMaterialControls() {
  const busy=state.uploading || state.planning || state.generating;
  ['ppt-upload-btn','ppt-file','ppt-image-import','ppt-image-files','ppt-image-folder-btn',
   'ppt-image-folder','ppt-new-materials','ppt-material-select','ppt-outline-btn','ppt-generate-btn',
   'ppt-mem-search-btn','ppt-mem-search','ppt-illustrations','ppt-design'].forEach(id => {if ($(id)) $(id).disabled=busy;});
  ['ppt-title','ppt-note','ppt-topic','ppt-audience','ppt-scenario','ppt-pages','ppt-theme','ppt-outline-add','ppt-section-add'].forEach(id => {if ($(id)) $(id).disabled=busy;});
  $('ppt-outline-list').querySelectorAll('input,textarea,select,button').forEach(el => el.disabled=busy);
  $('ppt-delete-materials').disabled=busy || !state.uploadId;
  ['ppt-images-select-all','ppt-images-select-none'].forEach(id => $(id).disabled=busy || !state.extractedImages.length);
  $('ppt-files-list').querySelectorAll('button').forEach(el => el.disabled=busy);
  $('ppt-mem-results').querySelectorAll('input').forEach(el => el.disabled=busy);
  $('ppt-img-list').querySelectorAll('button,input,textarea,select').forEach(el => el.disabled=busy);
  if (state.outline) {
    const count = state.outline.slides.filter(s => s.layout === 'illustration').length;
    const valid = state.outline.illustration_mode === 'auto' ? count >= 1 && count <= state.outline.illustration_limit : count === (state.outline.illustration_limit || 0);
    $('ppt-generate-btn').disabled = busy || !valid;
  }
  syncWizard();
}
function showUploadProgress(message,pct,detail='') {
  $('ppt-upload-progress').hidden=false;$('ppt-upload-message').textContent=message;
  if (pct===null) $('ppt-upload-bar').removeAttribute('value'); else $('ppt-upload-bar').value=pct;
  $('ppt-upload-detail').textContent=detail;
}
const byteLabel = n => n>=1024*1024 ? `${(n/1024/1024).toFixed(2)} MB` : `${(n/1024).toFixed(1)} KB`;
function sendFiles(fd) {
  return new Promise((resolve,reject) => {
    const xhr=new XMLHttpRequest();xhr.open('POST','/api/ppt/upload?background=true');xhr.setRequestHeader('X-PM-Account', window.pmAccount.id);
    xhr.upload.onprogress=e => {
      const pct=e.lengthComputable ? Math.floor(100*e.loaded/e.total) : null;
      showUploadProgress(pct===100 ? '上传 100% · 等待服务器处理' : `上传中${pct===null ? '' : ` · ${pct}%`}`,pct,
        `${byteLabel(e.loaded)}${e.lengthComputable ? ` / ${byteLabel(e.total)}` : ''}`);
    };
    xhr.onerror=() => reject(new Error('网络连接失败，请检查后台服务'));
    xhr.onload=() => {
      let data;try {data=JSON.parse(xhr.responseText);} catch {reject(new Error('服务器返回内容无法读取'));return;}
      if (xhr.status<200 || xhr.status>=300) reject(new Error(data.detail || `HTTP ${xhr.status}`));else resolve(data);
    };
    xhr.send(fd);
  });
}
function applyMaterials(r,selectNew=true) {
  const previous=new Set(state.extractedImages.map(im => im.file));
  state.uploadId=r.upload_id;state.uploadFiles=r.files || [];state.extractedImages=r.extracted_images || [];
  $('ppt-material-select').value=state.uploadId;
  const known=new Set(state.extractedImages.map(im => im.file));
  state.selectedImages=new Set([...state.selectedImages].filter(f => known.has(f)));
  for (const im of state.extractedImages) {
    if (state.imageSelection==='auto' || (selectNew && state.imageSelection!=='none' && !previous.has(im.file))) state.selectedImages.add(im.file);
  }
  persistMaterials();renderFiles();renderImageThumbs();syncMaterialControls();
}
async function awaitMaterials(r) {
  while (r.status==='processing') {
    showUploadProgress(r.message || '处理素材',r.pct || 0,`正文与插图处理 · ${r.pct || 0}%`);
    await new Promise(resolve => setTimeout(resolve,800));
    r=await api(`/api/ppt/upload_status/${state.uploadId}`);
    applyMaterials(r);
  }
  if (r.status==='failed' || r.status==='interrupted') throw new Error(r.error || r.message || '素材处理失败');
  showUploadProgress('上传与素材处理完成',100,'可以生成大纲并核对配图');
  $('ppt-upload-progress').hidden = true;
  if (r.warnings?.length) toast(r.warnings.join('；'),'warn');
  return r;
}
async function uploadBatch(files,input) {
  if (state.uploading || state.planning || state.generating) return;
  if (!files?.length) {toast('请先选择要导入的文件','warn');return;}
  if (files.length>60) {toast('单次最多 10 份文档与 50 张图片，请分批导入','warn');return;}
  setMaterialsBusy(true);showUploadProgress('准备上传',0);
  const fd=new FormData();for (const f of files) fd.append('files',f);
  if (state.uploadId) fd.append('upload_id',state.uploadId);
  try {
    const r=await sendFiles(fd);if (r.changed!==false) invalidateOutline();applyMaterials(r);
    await awaitMaterials(r);input.value='';await refreshMaterials();
    if (r.duplicates?.length) toast(`已跳过 ${r.duplicates.length} 个重复文件：${r.duplicates.map(f => f.name).join('、')}`,'warn');
    if (r.changed!==false) toast('素材已保存到当前论文组','ok');
  } catch(e) {showUploadProgress('上传或处理未完成',null,e.message);toast(e.message,'err');}
  finally {setMaterialsBusy(false);}
}

function imageLabel(im) {
  return `${im.kind==='manual_image' ? '手动截图' : '论文图'}${im.figure_number ? ` · Fig. ${im.figure_number}` : ''}${im.page ? ` · P${im.page}` : ''} · ${im.caption || im.display_name || im.file}`;
}

function updateImageSummary() {
  const text=`共有 ${state.extractedImages.length} 张配图，选中 ${state.selectedImages.size} 张 · 按页面内容匹配，手动截图优先`;
  $('ppt-img-summary').textContent=text;
}
function selectAllImages(selected) {
  if (state.uploading || state.planning || state.generating || !state.extractedImages.length) return;
  state.selectedImages=new Set(selected ? state.extractedImages.map(im => im.file) : []);
  state.imageSelection='manual';
  $('ppt-img-list').querySelectorAll('input[data-img]').forEach(cb => cb.checked=selected);
  invalidateOutline();persistMaterials();updateImageSummary();
}

function renderImageThumbs() {
  const sec = $('ppt-img-section');
  const box = $('ppt-img-list');
  if (!sec || !box) return;
  updateImageSummary();
  if (!state.extractedImages.length) {
    sec.hidden = !state.uploadFiles.some(f => f.name.toLowerCase().endsWith('.pdf'));
    box.innerHTML = '<p class="ppt-hint">未取得可用论文图；可导入手动截图。</p>';
    syncMaterialControls();
    return;
  }
  sec.hidden = false;
  box.innerHTML = state.extractedImages.map(im => `
    <div class="ppt-img-thumb" data-file="${esc(im.file)}">
      <label class="ppt-image-pick"><input type="checkbox" data-img="${esc(im.file)}" ${state.selectedImages.has(im.file) ? 'checked' : ''}>参与配图</label>
      <img src="/api/ppt/upload_image/${esc(state.uploadId)}/${esc(im.file)}" alt="${esc(im.display_name || im.file)}" loading="lazy">
      <span class="ppt-image-label">${esc(imageLabel(im))}</span>
      ${im.kind==='manual_image' ? `<div class="ppt-image-metadata">
        <label>图号<input data-meta="figure_number" maxlength="20" value="${esc(im.figure_number || '')}" placeholder="例如 3 或 3(a)"></label>
        <label>所属论文<select data-meta="source_document"><option value="">未标记</option>${state.uploadFiles.filter(f => f.kind==='doc').map(f => `<option value="${esc(f.name)}" ${im.source_document===f.name ? 'selected' : ''}>${esc(f.name)}</option>`).join('')}</select></label>
        <label>论文页码<input data-meta="page" type="number" min="0" max="10000" value="${im.page || 0}" title="0 表示未知"></label>
        <label>图片说明<textarea data-meta="caption" maxlength="600" rows="2" placeholder="例如：方法框架、实验对比或消融结果">${esc(im.caption || '')}</textarea></label>
        ${im.vision_description ? `<p class="ppt-hint">图片理解：${esc(im.vision_description)}</p>` : ''}
        ${im.vision_error ? `<p class="ppt-hint">${esc(im.vision_error)}</p>` : ''}
        <div class="ppt-material-actions"><button type="button" class="sb-btn" data-save>保存标注</button><button type="button" class="sb-btn danger" data-delete>删除截图</button></div>
      </div>` : ''}
    </div>`).join('');
  box.querySelectorAll('input[data-img]').forEach(cb => {
    cb.addEventListener('change', () => {
      if (cb.checked) state.selectedImages.add(cb.dataset.img);
      else state.selectedImages.delete(cb.dataset.img);
      state.imageSelection = 'manual';
      invalidateOutline();persistMaterials();
      updateImageSummary();
    });
  });
  box.querySelectorAll('.ppt-img-thumb').forEach(card => {
    card.querySelector('[data-save]')?.addEventListener('click', () => mutateImage(card,false));
    card.querySelector('[data-delete]')?.addEventListener('click', () => mutateImage(card,true));
  });
  presentImages();
  syncMaterialControls();
}

async function mutateImage(card,remove) {
  if (state.uploading || state.planning || state.generating) return;
  const name=card.dataset.file;
  const patch={};card.querySelectorAll('[data-meta]').forEach(el => {patch[el.dataset.meta]=el.dataset.meta==='page' ? Number(el.value) : el.value.trim();});
  setMaterialsBusy(true);
  try {
    const r=await api(`/api/ppt/upload_assets/${state.uploadId}/${encodeURIComponent(name)}`, {
      method:remove ? 'DELETE' : 'PATCH',headers:{'Content-Type':'application/json'},body:remove ? undefined : JSON.stringify(patch),
    });
    if (remove) {state.extractedImages=state.extractedImages.filter(im => im.file!==name);state.selectedImages.delete(name);}
    else state.extractedImages=state.extractedImages.map(im => im.file===name ? r.image : im);
    invalidateOutline();persistMaterials();renderImageThumbs();toast(remove ? '截图已删除，请重新生成大纲' : '标注已保存，请重新生成大纲','ok');
  } catch(e) {toast(e.message,'err');}
  finally {setMaterialsBusy(false);}
}

function renderFiles() {
  $('ppt-material-status').textContent=state.uploadId ? `当前论文素材组：${state.uploadId} · 本次仅使用本组论文；刷新后可从历史列表主动载入` : '当前为独立制作；请上传论文，或主动选择历史素材组。';
  const box = $('ppt-files-list');
  if (!box) return;
  if (!state.uploadFiles.length) { box.innerHTML = '<p class="ppt-hint">尚未上传素材。支持论文 PDF / Word / Markdown / 图片。</p>'; return; }
  box.innerHTML = state.uploadFiles.map(f => `
    <div class="ppt-file-item">
      <span class="ppt-file-kind">${f.kind === 'image' ? '🖼' : '📄'}</span>
      <span class="ppt-file-name" title="${esc(f.name)}">${esc(f.name)}</span>
      <span class="ppt-file-meta">${f.kind === 'doc' ? `${f.chars} 字` : '图片资产'}</span>
      ${f.kind==='doc' ? `<button type="button" class="sb-btn danger" data-delete-paper="${esc(f.name)}">删除论文</button>` : ''}
    </div>`).join('');
  presentFiles(state.uploadFiles);
  box.querySelectorAll('[data-delete-paper]').forEach(btn => btn.addEventListener('click', () => deletePaper(btn.dataset.deletePaper)));
}

async function deletePaper(name) {
  if (state.uploading || state.planning || state.generating) return;
  if (!confirm(`删除论文“${name}”及其自动提取图片？手动截图和已经生成的 PPT 将保留。`)) return;
  setMaterialsBusy(true);
  try {
    const r=await api(`/api/ppt/upload_documents/${state.uploadId}/${encodeURIComponent(name)}`,{method:'DELETE'});
    invalidateOutline();applyMaterials(r,false);await refreshMaterials();toast('论文已删除，手动截图已保留，请重新生成大纲','ok');
  } catch(e) {toast(e.message,'err');}
  finally {setMaterialsBusy(false);}
}

// ---------------------------------------------------------------------------
// 记忆库选取
// ---------------------------------------------------------------------------

async function searchMemories() {
  const q = $('ppt-mem-search')?.value?.trim() || '';
  const box = $('ppt-mem-results');
  if (!box) return;
  box.innerHTML = '<p class="ppt-hint">搜索中…</p>';
  try {
    const r = await api(`/api/memory/entries?q=${encodeURIComponent(q)}`);
    const items = (r.items || r || []).slice(0, 30);
    if (!Array.isArray(items) || !items.length) { box.innerHTML = '<p class="ppt-hint">没有匹配的记忆</p>'; return; }
    box.innerHTML = items.map(it => {
      const on = state.memSelected.has(it.id);
      const title = (it.metadata && it.metadata.title) || it.summary || (it.text || '').slice(0, 40);
      return `<label class="ppt-mem-item">
        <input type="checkbox" data-mid="${esc(it.id)}" ${on ? 'checked' : ''}>
        <span class="ppt-mem-title" title="${esc(it.text || '')}">${esc(title)}</span>
      </label>`;
    }).join('');
    box.querySelectorAll('input[data-mid]').forEach(cb => {
      cb.addEventListener('change', () => {
        const id = cb.dataset.mid;
        const item = items.find(x => x.id === id);
        if (cb.checked && item) {
          state.memSelected.set(id, {
            title: (item.metadata && item.metadata.title) || item.summary || '',
            summary: item.summary || (item.text || '').slice(0, 200),
          });
        } else state.memSelected.delete(id);
        invalidateOutline();renderMemChips();
      });
    });
  } catch (e) { box.innerHTML = `<p class="ppt-hint">搜索失败：${esc(e.message)}</p>`; }
}

function renderMemChips() {
  const box = $('ppt-mem-chips');
  if (!box) return;
  if (!state.memSelected.size) { box.innerHTML = ''; return; }
  box.innerHTML = [...state.memSelected.values()]
    .map(m => `<span class="ppt-chip" title="${esc(m.summary)}">📌 ${esc(m.title || '记忆')}</span>`).join('');
}

// ---------------------------------------------------------------------------
// 大纲
// ---------------------------------------------------------------------------

async function makeOutline() {
  if (state.uploading || state.planning || state.generating) return;
  if (state.outline && !confirm('重新生成会替换当前大纲及手动编辑；若生成失败会保留当前大纲，是否继续？')) return;
  const scenario = $('ppt-scenario')?.value || 'literature';
  const pageTarget = $('ppt-pages')?.value || 'medium';
  const theme = $('ppt-theme')?.value || 'ivory';
  const titleHint = $('ppt-title')?.value?.trim() || '';
  const userNote = [($('ppt-topic')?.value?.trim() ? '研究主题：' + $('ppt-topic').value.trim() : ''), '受众层次：' + $('ppt-audience').value, $('ppt-note')?.value?.trim() || ''].filter(Boolean).join('；');
  const memoryIds = [...state.memSelected.keys()];
  if (!state.uploadId && !memoryIds.length) {
    toast('请先提供素材：上传论文/报告，或勾选记忆库条目', 'warn'); return;
  }
  const btn = $('ppt-outline-btn');
  state.planning=true;syncMaterialControls();btn.textContent = '识别选图并规划大纲…';
  try {
    if (state.uploadId && !state.extractedImages.length && state.imageSelection === 'auto') {
      const assets = await api(`/api/ppt/upload_assets/${encodeURIComponent(state.uploadId)}`);
      state.extractedImages = assets.extracted_images || [];
      state.selectedImages = new Set(state.extractedImages.map(im => im.file));
      renderImageThumbs();
    }
    const r = await api('/api/ppt/outline', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scenario, page_target: pageTarget, theme, title_hint: titleHint,
                             upload_id: state.uploadId, memory_ids: memoryIds,
                             selected_images: [...state.selectedImages], image_selection: state.imageSelection,
                             design_style: $('ppt-design')?.value || 'editorial',
                             illustration_limit: $('ppt-illustrations')?.value==='auto' ? 'auto' : Number($('ppt-illustrations')?.value || 0),
                             user_note: userNote }),
    });
    state.outlineId = r.outline_id;
    state.outline = r.outline;
    state.selectedImages = new Set((r.selected_images || []).map(im => im.file));
    if (r.available_images) state.extractedImages = r.available_images;
    persistMaterials();
    renderImageThumbs();
    if (!($('ppt-title')?.value || '').trim()) $('ppt-title').value = r.outline.title || '';
    state.outlineStale = false; state.outlineInputs = basicInputs();
    state.reviewed = false; state.maxStep = 3; state.viewingHistory = false;
    state.jobState = 'idle'; state.currentPid = '';
    $('ppt-progress-panel').hidden = true; $('ppt-result-panel').hidden = true; $('ppt-status-retry').hidden = true;
    renderOutline();
    if (r.warnings?.length) toast(r.warnings.join('；'), 'warn');
    toast(`大纲已生成：${r.outline.slides.length} 页，可编辑后生成`, 'ok');
  } catch (e) { toast(`大纲生成失败：${e.message}`, 'err'); }
  finally {state.planning=false;syncMaterialControls(); }
}

function renderOutline() {
  const box = $('ppt-outline-list');
  if (!box || !state.outline) return;
  $('ppt-gen-row').hidden = false;
  const o = state.outline;
  const concepts = o.slides.map((s, i) => ({...s, page: i + 1})).filter(s => s.layout === 'illustration');
  const invalidCount = o.illustration_mode === 'auto' ? concepts.length < 1 || concepts.length > o.illustration_limit : concepts.length !== (o.illustration_limit || 0);
  $('ppt-generate-btn').disabled = invalidCount || state.generating;
  box.innerHTML = `
    <p class="ppt-hint">${o.slides.length} 页 · ${o.slides.filter(s => s.figure).length} 页已安排论文图 · ${o.illustration_mode==='auto' ? `Auto 判定 ${concepts.length} 张（本次 1～${o.illustration_limit} 张）` : `固定 ${o.illustration_limit || 0} 张 · 已规划 ${concepts.length} 张`}<br>标题：${esc(o.title || '（待定）')}${o.subtitle ? ` · ${esc(o.subtitle)}` : ''}
      ｜章节：${o.sections.map(esc).join(' → ') || '（无）'}</p>
    ${concepts.length ? `<div class="ppt-concept-plan"><strong>将生成 ${concepts.length} 张 AI 概念图</strong><ul>${concepts.map(s => `<li>正文第 ${s.page} 页 · ${esc(s.title)}</li>`).join('')}</ul><p>页码对应下方大纲，导出时会加入封面等框架页；每张图与对应页面一起核对。</p></div>` : ''}
    ${invalidCount ? `<p class="ppt-err">${o.illustration_mode==='auto' ? `本次Auto必须保留1～${o.illustration_limit}页概念配图。` : `固定数量为${o.illustration_limit || 0}张，请将概念配图页恢复为该数量。`}请修改大纲或重新生成后继续。</p>` : ''}
    ${o.slides.map((s, i) => `
      <div class="ppt-outline-row" data-i="${i}">
        <div class="ppt-outline-top">
          <span class="ppt-page-no">${i + 1}</span>
          <input class="ppt-ol-title" value="${esc(s.title)}" placeholder="页面标题">
          <select class="ppt-ol-layout">${state.layouts.filter(l => l.id !== 'illustration' || o.illustration_limit > 0).map(l =>
            `<option value="${esc(l.id)}" ${l.id === s.layout ? 'selected' : ''}>${esc(l.label.split('：')[0])}</option>`).join('')}</select>
          <button type="button" class="sb-btn danger ppt-ol-del" title="删除本页">✕</button>
        </div>
        <textarea class="ppt-ol-core" rows="2" placeholder="本页核心信息（生成内容的依据）">${esc(s.core)}</textarea>
        ${s.layout === 'illustration' ? `<textarea class="ppt-ol-art" rows="2" placeholder="概念配图描述，不含实验数据">${esc(s.art_prompt || '')}</textarea>` : ''}
        <div class="ppt-ol-fig-row">
          <span class="ppt-ol-fig-label">配图</span>
          <select class="ppt-ol-figure">
            <option value="">（无）</option>
            ${[...state.selectedImages].map(f => {
              const im = state.extractedImages.find(v => v.file === f);
              const label = im ? imageLabel(im).slice(0,110) : f;
              return `<option value="${esc(f)}" ${s.figure === f ? 'selected' : ''}>${esc(label)}</option>`;
            }).join('')}
          </select>
        </div>
        ${s.figure ? `<img class="ppt-outline-figure" src="/api/ppt/upload_image/${esc(state.uploadId)}/${esc(s.figure)}" alt="本页论文配图">` : ''}
      </div>`).join('')}`;
  box.querySelectorAll('.ppt-outline-row').forEach(row => {
    const i = Number(row.dataset.i);
    row.querySelector('.ppt-ol-title').addEventListener('input', e => { state.outline.slides[i].title = e.target.value; outlineEdited(); });
    row.querySelector('.ppt-ol-title').addEventListener('change', renderOutline);
    row.querySelector('.ppt-ol-layout').addEventListener('change', e => {
      state.outline.slides[i].layout = e.target.value;
      outlineEdited();
      if (!['figureLeft', 'figureRight', 'figureTop'].includes(e.target.value)) state.outline.slides[i].figure = '';
      renderOutline();
    });
    row.querySelector('.ppt-ol-art')?.addEventListener('input', e => { state.outline.slides[i].art_prompt = e.target.value; outlineEdited(); });
    row.querySelector('.ppt-ol-core').addEventListener('input', e => { state.outline.slides[i].core = e.target.value; outlineEdited(); });
    row.querySelector('.ppt-ol-figure').addEventListener('change', e => {
      state.outline.slides[i].figure = e.target.value;
      outlineEdited();
      if (e.target.value && !['figureLeft', 'figureRight', 'figureTop'].includes(state.outline.slides[i].layout)) {
        state.outline.slides[i].layout = 'figureLeft';
      }
      renderOutline();
    });
    row.querySelector('.ppt-ol-del').addEventListener('click', () => {
      state.outline.slides.splice(i, 1);
      outlineEdited();
      renderOutline();
    });
  });
  presentOutline(state, { outlineEdited, renderOutline });
  syncMaterialControls();
}

// ---------------------------------------------------------------------------
// 生成与进度
// ---------------------------------------------------------------------------

async function startGenerate() {
  if (state.uploading || state.planning) return;
  if (state.generating) { toast('已有任务在生成中', 'warn'); return; }
  if (state.step !== 4 || !state.reviewed || state.viewingHistory || outlineProblem()) { toast('请先完成大纲检查并点击下一步确认。', 'warn'); return; }
  if (!state.outline || !state.outlineId) { toast('请先生成大纲', 'warn'); return; }
  const o = state.outline;
  if (!o.slides.length) { toast('大纲没有页面', 'warn'); return; }
  const conceptCount = o.slides.filter(s => s.layout === 'illustration').length;
  if (o.illustration_mode === 'auto' ? conceptCount < 1 || conceptCount > o.illustration_limit : conceptCount !== (o.illustration_limit || 0)) {
    toast('概念配图页数与所选模式不符，请调整大纲或重新生成。', 'warn'); return;
  }
  state.generating = true;
  state.jobState = 'running'; state.viewingHistory = false;
  $('ppt-status-retry').hidden = true;
  syncMaterialControls();
  $('ppt-generate-btn').disabled = true;
  const payload = {
    outline_id: state.outlineId,
    outline: {
      scenario: o.scenario, page_target: o.page_target, theme: $('ppt-theme')?.value || o.theme || 'ivory',
      title: ($('ppt-title')?.value || '').trim() || o.title,
      subtitle: o.subtitle, author: '', sections: o.sections, slides: o.slides,
      design_style: o.design_style, illustration_limit: o.illustration_limit, illustration_mode: o.illustration_mode,
      paper_title: o.paper_title, reference: o.reference,
    },
  };
  try {
    const r = await api('/api/ppt/generate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    state.currentPid = r.id;
    showProgress();
    pollStatus(r.id);
  } catch (e) {
    state.generating = false;
    state.jobState = 'failed';
    syncMaterialControls();
    $('ppt-progress-panel').hidden = false;
    renderStages('extract', 0, '未能启动生成', e.message);
    toast(`生成启动失败：${e.message}`, 'err');
  }
}

function showProgress() {
  $('ppt-progress-panel').hidden = false;
  $('ppt-result-panel').hidden = true;
  renderStages('extract', 5, '准备素材');
}

function renderContentReport(report, pid) {
  if (!report?.pages?.length) return '';
  const labels = { evidence: '原文依据', layout: '文字与排版', content: '版式内容', format: '回复格式', request: '模型连接' };
  const suggestions = { evidence: '核对本页对应的论文段落或表格，删去没有依据的数据，或补充对应素材。',
    layout: '缩短本页文字或拆分内容后重试。', content: '调整本页版式，或补齐表格、图表等内容。',
    format: '重新生成内容；若持续出现，检查文字模型返回格式。', request: '检查文字模型的连接、配置和服务状态后重试。' };
  const failed = report.pages.filter(p => ['failed', 'omitted'].includes(p.status));
  return `<details class="ppt-content-checks" open><summary>正文逐页核对：${Number(report.passed)||0}/${Number(report.total)||0} 页通过</summary>
    <p class="ppt-hint">这些页面未通过；请按具体原因处理。</p><ul>${failed.map(p => `<li><strong>第 ${Number(p.page)||0} 页 · ${esc(p.title)}</strong>
      ${(p.issues||[]).map(v => `<p><span>${esc(labels[v.category]||'内容核对')}</span>：${esc(v.reason)}</p><p class="ppt-hint">${esc(suggestions[v.category]||'核对本页内容后重试。')}</p>`).join('')}</li>`).join('')}</ul>
    ${pid ? `<a href="/api/ppt/file/${encodeURIComponent(pid)}/content-report.json" download>下载完整核对记录</a>` : ''}</details>`;
}

function renderStages(stage, pct, message, error, contentReport, pid = state.currentPid) {
  const order = ['extract', 'digest', 'content', 'art', 'write', 'render', 'qa', 'done'];
  const labels = { extract: '提取素材', digest: '提炼要点', content: '撰写内容',
                   art: '整理图形与配图', write: '生成 PPTX', render: '渲染预览', qa: '质检', done: '完成' };
  const idx = order.indexOf(stage);
  const box = $('ppt-progress-body');
  if (!box) return;
  const percent = Math.max(0, Math.min(error ? 99 : stage==='done' ? 100 : 99, Number(pct)||0));
  box.innerHTML = `<div class="ppt-generation-meter ${error ? 'failed' : ''}" role="status" aria-live="polite"><div><strong>${error ? '生成已停止' : stage==='done' ? '生成完成' : '正在生成'}</strong><span>${percent}%</span></div><progress id="ppt-generation-progress" max="100" value="${percent}" aria-label="PPT生成阶段进度"></progress></div>` + order.slice(0, 7).map((s, i) => {
    const cls = i < idx ? 'done' : (i === idx ? (error ? 'fail' : 'active') : '');
    const icon = i < idx ? '✓' : (i === idx ? (error ? '✕' : '⋯') : '');
    return `<div class="ppt-stage ${cls}"><span class="ppt-stage-icon">${icon}</span>${labels[s]}</div>`;
  }).join('') + `<p class="ppt-hint">${esc(message || '')}${pct ? ` · ${pct}%` : ''}</p>`;
  if (error) box.innerHTML += `<p class="ppt-err">${esc(error)}</p>`;
  if (error && contentReport) box.innerHTML += renderContentReport(contentReport, pid);
}

function pollStatus(pid) {
  if (state.pollTimer) clearTimeout(state.pollTimer);
  $('ppt-status-retry').hidden = true;
  const tick = async () => {
    try {
      const s = await api(`/api/ppt/status/${pid}`);
      if (pid !== state.currentPid) return;
      if (s.error) renderStages(s.failed_stage || 'failed', s.pct, s.message || '', s.error, s.content_report);
      else renderStages(s.stage, s.pct, s.message);
      if (s.done) {
        state.pollTimer = null;
        state.generating = false;
        state.jobState = s.error ? 'failed' : 'done';
        syncMaterialControls();
        if (s.stage === 'done' || !s.error) { showResult(pid); }
        refreshHistory();
      } else {
        state.pollTimer = setTimeout(tick, 2000);
      }
    } catch (e) {
      if (pid !== state.currentPid) return;
      state.pollTimer = null;
      // A lost connection does not prove the backend stopped: do not start duplicates.
      $('ppt-status-retry').hidden = false;
      $('ppt-progress-panel').hidden = false;
      renderStages('content', 0, '连接暂时中断，后台任务可能仍在继续；请重新连接进度。', e.message);
      syncMaterialControls();
      toast(`进度查询失败：${e.message}`, 'err');
    }
  };
  tick();
}

function showResult(pid) {
  const panel = $('ppt-result-panel');
  panel.hidden = false;
  panel.dataset.pid = pid;
  api(`/api/ppt/list`).then(r => {
    if (panel.dataset.pid !== pid) return;
    const meta = (r.items || []).find(x => x.id === pid);
    $('ppt-result-body').innerHTML = `
      <h3 class="ppt-result-title">${esc(meta?.title || '学术汇报')}</h3>
      <p class="ppt-hint">${esc(meta?.scenario_label || '')} · ${meta?.page_count ?? '?'} 页
        · QA：${meta?.qa?.errors ?? '?'} 个错误 / ${meta?.qa?.warnings ?? '?'} 个提醒</p>
      <p class="ppt-hint">论文图 ${meta?.paper_figure_pages ?? '—'} 页 · 可编辑结构图 ${meta?.diagram_files?.length ?? 0} 页 · AI 概念配图 ${meta?.generated_illustrations ?? 0} 张</p>
      ${meta?.content_report ? `<p class="ppt-hint"><a href="/api/ppt/file/${encodeURIComponent(pid)}/content-report.json" download>下载正文核对记录</a></p>` : ''}
      ${meta?.planned_illustrations ? `<p class="ppt-hint">概念配图：计划 ${meta.planned_illustrations} 张，已生成 ${meta.generated_illustrations ?? 0} 张</p>` : ''}
      ${meta?.illustration_warning ? `<p class="ppt-err">${esc(meta.illustration_warning)}</p>` : ''}
      ${meta?.has_preview
        ? `<img class="ppt-montage" src="/api/ppt/file/${pid}/montage.png" alt="全稿预览">`
        : '<p class="ppt-hint">（未生成预览图：本机缺少 LibreOffice/poppler 或渲染被跳过）</p>'}
      ${(meta?.warnings || []).length
        ? `<ul class="ppt-warns">${meta.warnings.map(w => `<li>${esc(w)}</li>`).join('')}</ul>`
        : ''}
      <div class="ppt-result-actions">
        <a class="sb-btn primary" href="/api/ppt/file/${pid}/deck.pptx" download>⬇ 下载 PPTX</a>
        <a class="sb-btn" href="/api/ppt/file/${pid}/qa-report.json" download>QA 报告</a>
        <a class="sb-btn" href="/api/ppt/file/${pid}/qa-note.md" download>QA 笔记</a>
        ${(meta?.diagram_files || []).map(f => `<a class="sb-btn" href="/api/ppt/file/${pid}/${esc(f)}" download>结构图 ${esc(f.split('/').pop().replace('.svg', ''))} SVG</a>`).join('')}
      </div>`;
  }).catch(e => toast(`结果加载失败：${e.message}`, 'err'));
}

// ---------------------------------------------------------------------------
// 历史作品
// ---------------------------------------------------------------------------

async function refreshHistory() {
  const box = $('ppt-history');
  if (!box) return;
  try {
    const r = await api('/api/ppt/list');
    const items = r.items || [];
    if (!items.length) { box.innerHTML = '<div class="ppt-history-empty"><img src="/static/assets/ppt-academic/history-empty.png" alt="" aria-hidden="true"><h3>还没有作品</h3><p>从左侧开始创建第一份学术汇报吧。</p></div>'; return; }
    const statusMap = { done: '', running: '⏳', failed: '❌', interrupted: '⚠️' };
    box.innerHTML = items.map(it => `
      <div class="ppt-hist-item" data-pid="${esc(it.id)}">
        <div class="ppt-hist-main">
          <b class="ppt-hist-title" title="${esc(it.title)}">${statusMap[it.status] ?? '📄'} ${esc(it.title)}</b>
          <span class="ppt-hist-meta">${esc(it.scenario_label || '')} · ${it.page_count ?? '?'} 页<span class="ppt-history-date-separator"> · </span><time datetime="${esc(it.created_at || '')}">${esc(it.created_at || '')}</time></span>
        </div>
        <div class="ppt-hist-actions">
          ${it.status === 'done' ? `
            <button type="button" class="sb-btn" data-action="view">预览</button>
            <a class="sb-btn primary" href="/api/ppt/file/${esc(it.id)}/deck.pptx" download>下载</a>` : ''}
          ${it.status === 'failed' ? '<button type="button" class="sb-btn" data-action="checks">查看原因</button>' : ''}
          ${it.status !== 'done' && it.has_pptx ? `<a class="sb-btn" href="/api/ppt/file/${esc(it.id)}/deck.pptx" download>下载已有PPT</a>` : ''}
          ${it.can_resume ? '<button type="button" class="sb-btn primary" data-action="resume">继续生成</button>' : ''}
          <button type="button" class="sb-btn danger" data-action="del">删除</button>
        </div>
      </div>`).join('');
    box.querySelectorAll('.ppt-hist-item').forEach((item,i) => item.hidden = box.dataset.expanded !== 'true' && i >= 3);
  } catch (e) { box.innerHTML = `<p class="ppt-hint">列表加载失败：${esc(e.message)}</p>`; return false; }
}

function onHistoryClick(e) {
  const btn = e.target.closest('[data-action]');
  if (!btn) return;
  const item = btn.closest('.ppt-hist-item');
  const pid = item?.dataset.pid;
  if (!pid) return;
  if (state.generating || state.uploading || state.planning) { toast('请等待当前任务完成后再查看其他作品。', 'warn'); return; }
  if (btn.dataset.action === 'view') {
    state.viewingHistory = true; state.maxStep = 4; setStep(4);
    $('ppt-progress-panel').hidden = true;
    $('ppt-result-panel').hidden = false;
    showResult(pid);
    window.scrollTo?.({ top: 0, behavior: 'smooth' });
  } else if (btn.dataset.action === 'checks') {
    state.viewingHistory = true; state.maxStep = 4; setStep(4);
    $('ppt-result-panel').hidden = true;
    api(`/api/ppt/status/${encodeURIComponent(pid)}`).then(s => {
      $('ppt-progress-panel').hidden = false;
      renderStages(s.failed_stage || 'content', s.pct, s.message, s.error, s.content_report, pid);
      if (!s.content_report) $('ppt-progress-body').innerHTML += '<p class="ppt-hint">这次任务未保存逐页核对记录；新版生成会保留具体原因。</p>';
      $('ppt-progress-panel').scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    }).catch(err => toast(`核对记录加载失败：${err.message}`, 'err'));
  } else if (btn.dataset.action === 'resume') {
    btn.disabled = true;
    api(`/api/ppt/retry/${encodeURIComponent(pid)}`, { method: 'POST' })
      .then(() => {
        state.currentPid = pid; state.generating = true; state.jobState = 'running';
        state.viewingHistory = true; state.maxStep = 4; setStep(4); showProgress(); syncMaterialControls();
        pollStatus(pid); refreshHistory(); toast('已从保存的检查点继续', 'ok');
      })
      .catch(err => { btn.disabled = false; toast(`继续生成失败：${err.message}`, 'err'); });
  } else if (btn.dataset.action === 'del') {
    if (!confirm('确定删除这份作品？此操作不可恢复。')) return;
    api(`/api/ppt/${pid}`, { method: 'DELETE' })
      .then(() => { toast('已删除', 'ok'); refreshHistory(); })
      .catch(err => toast(`删除失败：${err.message}`, 'err'));
  }
}
