import { backupAccounts } from './accounts.js?v=pm42';
import { initLegacyMigration } from './legacy-migration.js?v=pm42';
// settings.js：设置视图（左侧选项卡：模型 API / 备份与恢复）。
// 已从弹窗改为独立视图（与待办事项同级），刷新数据用 refresh()。

import { toast } from './ui.js';
import { normalizeImageConfig } from './image-config.js?v=pm33';
import { loadStartupSetting } from './desktop.js?v=desktop1';
import { initRetrievalControls } from './retrieval-controls.js';
import {initEmbeddingSettings} from './embedding-settings.js';
import { initDevices } from './devices.js?v=devices3';
import {initPreferences} from './preferences.js';

let refreshRetrieval = async () => {};
let refreshEmbedding = async () => {};

function prepareImageFields(form) {
  const prepared = normalizeImageConfig({ base_url: form.image_base_url.value,
    model: form.image_model.value, size: form.image_size.value });
  for (const key of ['base_url', 'model', 'size']) form[`image_${key}`].value = prepared.config[key] || '';
  return prepared;
}

export function initSettings() {
  initPreferences();
  const build=document.createElement('p');build.id='settings-build-info';build.className='modal-foot';build.setAttribute('role','status');build.textContent='正在读取运行版本…';
  document.querySelector('.settings-block[data-block="api"] .settings-body-pad')?.prepend(build);
  fetch('/api/system/info').then(r=>{if(!r.ok)throw Error();return r.json();}).then(info=>{const b=info.build;build.textContent=b?`${b.channel==='development'?'源码开发版':'安装版'} · ${b.id} · 启动于 ${new Date(b.started_at).toLocaleString('zh-CN')}`:`当前版本 ${info.version}，后台未提供构建标识`;}).catch(()=>{build.textContent='无法读取运行版本，请重试连接后台。';});
  refreshEmbedding=initEmbeddingSettings();
  initDevices();
  refreshRetrieval = initRetrievalControls();
  const diagnosticsPanel=document.getElementById('diagnostics-summary')?.parentElement;
  if (diagnosticsPanel) {
    const button=document.createElement('button'); button.type='button'; button.className='sb-btn';
    button.id='ai-usage-refresh'; button.textContent='查看 AI 用量';
    const status=document.createElement('p'); status.id='ai-usage-summary'; status.setAttribute('role','status');
    button.addEventListener('click',async()=>{
      button.disabled=true;
      try {
        const r=await fetch('/api/diagnostics/ai-usage'); if(!r.ok) throw new Error('读取用量失败');
        const d=await r.json();
        const cost=d.groups.map(g=>`${g.kind}：${g.calls} 次，预估 ${g.estimated_cost==null?'未知':Number(g.estimated_cost).toFixed(6)} ${g.currency}，${g.unpriced} 次未定价，${g.uncertain} 次结果不明`).join('；');
        const successCost=(d.cost_per_success||[]).map(g=>`每个成功任务的已知费用 ${g.known_cost_per_success==null?'暂无':Number(g.known_cost_per_success).toFixed(6)} ${g.currency}${g.incomplete?'（缺少部分单价）':''}`).join('；');
        status.textContent=[`当前账号累计 ${d.requests} 次请求 · ${d.tokens} Token（含预估），${d.successful_tasks||0} 个成功任务`,cost,successCost,d.note].filter(Boolean).join('。');
      } catch(e) { status.textContent=e.message; }
      finally { button.disabled=false; }
    });
    diagnosticsPanel.append(button,status);
  }
  for (const action of ['refresh','export']) document.getElementById(`diagnostics-${action}`)?.addEventListener('click', async (event) => {
    const button=event.currentTarget, status=document.getElementById('diagnostics-summary');
    button.disabled=true;
    try {
      const response=await fetch('/api/diagnostics'+(action==='export'?'/export':''));
      if (!response.ok) throw new Error('诊断请求失败 · HTTP '+response.status);
      if (action==='export') {
        const url=URL.createObjectURL(await response.blob()), link=document.createElement('a');
        link.href=url; link.download='PersonalMemory-diagnostics.zip'; link.click();
        setTimeout(()=>URL.revokeObjectURL(url),30000);
        status.textContent='脱敏诊断包已下载，没有上传到服务器。';
      } else {
        const data=await response.json(), s=data.summary;
        status.textContent=`当前版本 ${data.app_version} · 最近 ${s.events} 条事件 · ${s.errors} 条错误 · 请求 P95 ${s.http_p95_ms==null?'暂无样本':s.http_p95_ms+' ms'}`;
      }
    } catch (error) { status.textContent=error.message; }
    finally { button.disabled=false; }
  });
  // 左侧选项卡切换
  document.querySelectorAll('#settings-tabs .st-item').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#settings-tabs .st-item').forEach(b => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.settings-block').forEach(b => b.hidden = b.dataset.block !== btn.dataset.sblock);
    });
  });

  // ---- 表单提交 ----
  const form = document.getElementById('settings-form');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { prepareImageFields(form); }
    catch (err) { toast(err.message, 'err'); return; }
    const fd = new FormData(form);
    const payload = {
      agent: {max_steps: Number(fd.get('agent_max_steps')), timeout_seconds: Number(fd.get('agent_timeout'))},
      ai_controls: {max_requests:Number(fd.get('ai_max_requests')),max_tokens:Number(fd.get('ai_max_tokens')),
        max_cost:Number(fd.get('ai_max_cost')),currency:fd.get('ai_currency'),input_price:Number(fd.get('ai_input_price')),
        output_price:Number(fd.get('ai_output_price')),embedding_price:Number(fd.get('ai_embedding_price'))},
      memory: {auto_semantic: fd.get('auto_semantic') === 'on'},
      llm: {
        base_url: fd.get('llm_base_url'),
        api_key:  fd.get('llm_api_key'),
        model:    fd.get('llm_model'),
      },
      embedding: {
        provider: fd.get('embed_provider') || 'api',
        base_url: fd.get('embed_base_url'),
        api_key:  fd.get('embed_api_key'),
        model:    fd.get('embed_model'),
        dimension: Number(fd.get('embed_dim')) || null,
      },
      image_gen: {
        base_url: fd.get('image_base_url'),
        api_key: fd.get('image_api_key'),
        model: fd.get('image_model'),
        size: fd.get('image_size') || '1536x1024',
      },
      vision: {
        base_url: fd.get('vision_base_url'), api_key: fd.get('vision_api_key'),
        model: fd.get('vision_model'), use_llm_credentials: fd.get('vision_reuse') === 'on',
      },
    };
    try {
      const r = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (r.ok) { window.pmMarkClean?.(form); toast('设置已保存 · 下次对话自动热加载', 'ok'); refresh(); }
      else toast('保存失败 · HTTP ' + r.status, 'err');
    } catch (err) { toast('保存失败：' + err.message, 'err'); }
  });

  // ---- 测试按钮 ----
  document.getElementById('image_seedream_preset')?.addEventListener('click', () => {
    form.image_base_url.value = 'https://ark.cn-beijing.volces.com/api/v3';
    form.image_model.value = 'doubao-seedream-5-0-260128';
    form.image_size.value = '2K';
    const result = document.getElementById('image-test-result');
    result.hidden = false;
    result.textContent = '已填入 Seedream 5.0 lite 参数，密钥保持原值；请测试联通，通过后点击“保存设置”。';
  });
  document.getElementById('test_llm')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget; btn.disabled = true; btn.textContent = '测试中…';
    try {
      const f = document.getElementById('settings-form');
      const body = {
        base_url: f?.llm_base_url?.value?.trim() || null,
        api_key:  f?.llm_api_key?.value?.trim() || null,
        model:    f?.llm_model?.value?.trim() || null,
      };
      const r = await fetch('/api/settings/test_llm', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      });
      const j = await r.json();
      toast(j.ok ? '✅ LLM 联通正常' : '❌ ' + (j.detail || r.status), j.ok ? 'ok' : 'err');
    } catch (err) { toast('❌ ' + err.message, 'err'); }
    finally { btn.disabled = false; btn.textContent = '测试联通'; }
  });

  document.getElementById('test_tools')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget; btn.disabled = true; btn.textContent = '测试中…';
    try {
      const f = document.getElementById('settings-form');
      const r = await fetch('/api/settings/test_tools', {
        method: 'POST', headers: {'content-type':'application/json'},
        body: JSON.stringify({base_url:f.llm_base_url.value.trim()||null,
          api_key:f.llm_api_key.value.trim()||null, model:f.llm_model.value.trim()||null}),
      });
      const j = await r.json();
      toast(j.ok ? j.note : j.detail||'工具调用测试失败',j.ok ? 'ok' : 'err');
    } catch (err) { toast(err.message,'err'); }
    finally { btn.disabled = false; btn.textContent = '测试工具调用'; }
  });

  document.getElementById('test_embed')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget; btn.disabled = true; btn.textContent = '测试中…';
    try {
      const f = document.getElementById('settings-form');
      const body = {
        provider: f?.embed_provider?.value || 'api',
        base_url: f?.embed_base_url?.value?.trim() || null,
        api_key:  f?.embed_api_key?.value?.trim() || null,
        model:    f?.embed_model?.value?.trim() || null,
        dimension: Number(f?.embed_dim?.value) || null,
      };
      if(body.provider==='local-e5')for(const key of ['base_url','api_key','model','dimension'])delete body[key];
      const r = await fetch('/api/settings/test_embed', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      });
      const j = await r.json();
      if (j.ok && j.mock) toast('⚠️ ' + (j.note || '未配置 embedding'), 'warn');
      else toast(j.ok ? '✅ ' + (j.note || 'Embedding 联通正常') : '❌ ' + (j.detail || r.status), j.ok ? 'ok' : 'err');
    } catch (err) { toast('❌ ' + err.message, 'err'); }
    finally { btn.disabled = false; btn.textContent = document.getElementById('settings-form').embed_provider.value==='local-e5'?'测试本地模型':'测试远程接口'; }
  });

  document.getElementById('test_image_gen')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget, result = document.getElementById('image-test-result');
    if (btn.disabled) return;
    btn.disabled = true; btn.textContent = '正在生成测试图…';
    result.hidden = false; result.textContent = '正在调用生图模型并校验图片，请稍候…';
    try {
      const f = document.getElementById('settings-form');
      const prepared = prepareImageFields(f);
      const adaptation = prepared.notes.length ? prepared.notes.join('；') + '。' : '';
      result.textContent = `${adaptation}正在测试 ${prepared.config.model || '当前模型'}（${prepared.config.size || '默认尺寸'}），请稍候…`;
      const r = await fetch('/api/settings/test_image_gen', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ base_url: f.image_base_url.value.trim() || null,
          api_key: f.image_api_key.value.trim() || null, model: f.image_model.value.trim() || null,
          size: f.image_size.value.trim() || null }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(typeof j.detail === 'string' ? j.detail : `生图测试失败（HTTP ${r.status}）`);
      result.textContent = (j.note || '生图联通正常') + (adaptation ? ` ${adaptation}` : '') + ' 测试未保存配置，点击“保存设置”后用于正式生成。';
      toast(result.textContent, 'ok');
    } catch (err) { result.textContent = err.message; toast('❌ ' + err.message, 'err'); }
    finally { btn.disabled = false; btn.textContent = '测试联通'; }
  });

  document.getElementById('test_vision')?.addEventListener('click', async (e) => {
    const btn=e.currentTarget; btn.disabled=true; btn.textContent='测试中…';
    try {
      const f=document.getElementById('settings-form');
      const r=await fetch('/api/settings/test_vision', {
        method:'POST', headers:{'content-type':'application/json'},
        body:JSON.stringify({base_url:f.vision_base_url.value.trim() || null,
          api_key:f.vision_api_key.value.trim() || null, model:f.vision_model.value.trim() || null,
          use_llm_credentials:f.vision_reuse.checked}),
      });
      const j=await r.json(); toast(j.ok ? j.note : (j.detail || `HTTP ${r.status}`), j.ok ? 'ok' : 'err');
    } catch(err) {toast(err.message,'err');}
    finally {btn.disabled=false;btn.textContent='测试图片输入';}
  });

  // ---- 备份与恢复 ----
  initBackupUI();
  initLegacyMigration();

  // ---- 危险操作 ----
  document.getElementById('sb-quick-clear')?.addEventListener('click', async () => {
    if (!confirm('将所有记忆（档案 / 摘要 / 工作记忆）移入回收站并清理派生向量索引？原文及附件可从回收站恢复。')) return;
    try {
      await (await import('./recycle-bin.js')).requireRecycleBin();
      const r = await fetch('/api/memory/reset', { method: 'POST' });
      if (r.ok) { toast('原记忆已移入回收站，可恢复', 'ok'); window.refreshLibrary?.(); }
      else toast('清空失败 · HTTP ' + r.status, 'err');
    } catch (err) { toast('清空失败：' + err.message, 'err'); }
  });
}

/* ---------- 刷新 ---------- */

async function refresh() {
  loadStartupSetting();
  if (window.pmHasUnsaved?.(document.getElementById('settings-form'))) return;
  try {
    const r = await fetch('/api/settings');
    const s = await r.json();
    const f = document.getElementById('settings-form');
    if (!f) return;
    if (s.llm) {
      f.llm_base_url.value = s.llm.base_url || '';
      f.llm_model.value    = s.llm.model || '';
      f.llm_api_key.value  = '';
      f.llm_api_key.placeholder = (s.llm.api_key && s.llm.api_key.includes('...'))
        ? '已保存 ' + s.llm.api_key + ' · 留空=保持不变'
        : '填入 api_key（留空=保持不变）';
    }
    if (s.embedding) {
      f.embed_provider.value = s.embedding.provider || 'api';
      f.embed_base_url.value = s.embedding.base_url || '';
      f.embed_model.value    = s.embedding.model || '';
      f.embed_dim.value      = s.embedding.dimension || '';
      f.embed_api_key.value  = '';
      f.embed_api_key.placeholder = (s.embedding.api_key && s.embedding.api_key.includes('...'))
        ? '已保存 ' + s.embedding.api_key + ' · 留空=保持不变'
        : '填入 api_key（留空=保持不变）';
    }
    if (s.image_gen) {
      f.image_base_url.value = s.image_gen.base_url || '';
      f.image_model.value = s.image_gen.model || '';
      f.image_size.value = s.image_gen.size || '1536x1024';
      f.image_api_key.value = '';
      f.image_api_key.placeholder = s.image_gen.api_key
        ? '已保存 ' + s.image_gen.api_key + ' · 留空=保持不变'
        : '填入 api_key（留空=保持不变）';
    }
    const v=s.vision || {};
    f.agent_max_steps.value=s.agent?.max_steps ?? 200;
    f.agent_timeout.value=s.agent?.timeout_seconds ?? 1800;
    if (['llm','embedding','image_gen','vision'].some(k=>s[k]?.key_protection_error)) toast('部分模型密钥无法由当前Windows账号读取，请重新填写并保存。', 'err');
    const defaults={max_requests:80,max_tokens:500000,max_cost:0,currency:'CNY',input_price:0,output_price:0,embedding_price:0};
    for(const [key,value] of Object.entries(defaults)) f[`ai_${key}`].value=s.ai_controls?.[key] ?? value;
    f.auto_semantic.checked=s.memory?.auto_semantic !== false;
    f.vision_base_url.value=v.base_url || ''; f.vision_model.value=v.model || '';
    f.vision_reuse.checked=!!v.use_llm_credentials; f.vision_api_key.value='';
    f.vision_api_key.placeholder=v.api_key ? `已保存 ${v.api_key} · 留空=保持不变` : '填入 api_key（留空=保持不变）';
    window.pmMarkClean?.(f);
    await refreshEmbedding();
    await refreshRetrieval();
  } catch (e) { console.warn('[settings refresh]', e); }
}
export { refresh as loadSettingsView };

/* ---------- 备份与恢复 ---------- */

function initBackupUI() {
  const llmChk = document.getElementById('bk-llm');
  const embChk = document.getElementById('bk-emb');
  const pwdInput = document.getElementById('bk-password');
  const exportFormat = document.getElementById('bk-export-format');
  if (window.pmCloudMode && exportFormat) {
    exportFormat.value = 'encrypted';
    exportFormat.disabled = true;
    pwdInput.placeholder = '至少 12 位，建议使用独立的长密码';
    document.getElementById('bk-format-hint').textContent = '云端加密保存文件内容和名称。请用新版助手恢复，单独保管备份密码。';
  }
  const cancelExport = document.getElementById('bk-export-cancel');
  let activeExportJob = null;
  let exportController = null;
  cancelExport?.addEventListener('click', async () => {
    if (!exportController) return;
    cancelExport.disabled = true;
    cancelExport.textContent = '正在取消…';
    try {
      if (activeExportJob) {
        const response = await fetch(`/api/backup/export/jobs/${activeExportJob}/cancel`, { method: 'POST' });
        if (!response.ok && response.status !== 409) throw new Error(await backupResponseError(response));
      } else exportController.abort();
    } catch (err) {
      toast('取消失败：' + err.message, 'err');
      cancelExport.disabled = false;
      cancelExport.textContent = '取消打包';
    }
  });
  const refreshBackupSource = async () => {
    const info = document.getElementById('bk-source-info');
    try {
      const r = await fetch('/api/backup/source-info');
      if (!r.ok) throw new Error('旧版后台');
      const data = await r.json();
      info.textContent = `当前来源：${data.data_dir} · 记忆 ${data.memory_items} 条 · 待办 ${data.todo_items} 条`;
    } catch {
      const health = await fetch('/health').then(r => r.ok ? r.json() : {}).catch(() => ({}));
      info.textContent = `当前服务：${location.origin}${health.version ? ` · 后台 v${health.version}` : ''}；当前后台不支持新版备份信息，请重启此服务后刷新页面。安装包更新不会更新已运行的源码服务。`;
    }
  };
  document.querySelector('[data-sblock="backup"]')?.addEventListener('click', refreshBackupSource);
  refreshBackupSource();
  exportFormat?.addEventListener('change', () => {
    document.getElementById('bk-format-hint').textContent = exportFormat.value === 'compatible'
      ? '记忆、待办和附件可直接解压查看；模型配置和密钥仍由备份密码单独保护。'
      : '设置密码后整包采用 AES 加密，可由本应用恢复；解压需使用支持 AES 的工具。';
  });
  const fileInput = document.getElementById('bk-file');
  const importPassword = document.getElementById('bk-import-password');
  const importButton = document.getElementById('bk-import');
  const previewButton = document.getElementById('bk-preview');
  const chooseButton = document.getElementById('bk-choose-file');
  const importStatus = document.getElementById('bk-import-status');
  let selectedBackupFile = null;
  let restoreBusy = false;
  let previewCache = null;
  const syncRestoreButtons = () => {
    importButton.disabled = previewButton.disabled = restoreBusy || !selectedBackupFile;
    chooseButton.disabled = importPassword.disabled = restoreBusy;
    document.querySelectorAll('#bk-import-area input').forEach(input => input.disabled = restoreBusy);
  };
  const invalidatePreview = () => {
    previewCache = null;
    document.getElementById('bk-preview-box').hidden = true;
    document.getElementById('bk-import-cats').hidden = true;
    document.getElementById('bk-import-cats').innerHTML = '';
  };
  const chooseFile = file => {
    selectedBackupFile = file;
    document.getElementById('bk-selected-file').textContent = file?.name || '尚未选择文件';
    invalidatePreview();
    importStatus.textContent = file ? '文件已选择；加密包请填写密码，再点击“开始导入”。' : '请先选择备份文件。';
    syncRestoreButtons();
  };
  fileInput?.addEventListener('change', () => chooseFile(fileInput.files?.[0] || null));
  document.getElementById('bk-choose-file')?.addEventListener('click', () => fileInput?.click());
  importPassword?.addEventListener('input', invalidatePreview);
  document.getElementById('bk-restore-accounts')?.addEventListener('input', invalidatePreview);
  syncRestoreButtons();
  const loadPreview = async (file, password) => {
    if (previewCache?.file === file && previewCache.password === password) return previewCache.data;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('password', password);
    const selectedAccounts = backupAccounts('restore');
    fd.append('account_ids', JSON.stringify(selectedAccounts.account_ids));
    fd.append('account_passwords', JSON.stringify(selectedAccounts.account_passwords));
    const r = await fetch('/api/backup/preview', { method: 'POST', body: fd });
    if (!r.ok) throw new Error(await backupResponseError(r));
    const data = await r.json();
    renderPreview(data);
    syncRestoreButtons();
    previewCache = { file, password, data };
    return data;
  };
  const syncPwdHint = () => {
    const needKey = true;
    if (!pwdInput) return;
    pwdInput.closest('.bk-line').style.opacity = needKey ? '1' : '.45';
  };
  llmChk?.addEventListener('change', syncPwdHint);
  embChk?.addEventListener('change', syncPwdHint);
  syncPwdHint();

  // 导出
  document.getElementById('bk-export')?.addEventListener('click', async () => {
    const categories = ['bk-memory', 'bk-todos', 'bk-resume', 'bk-ppt', 'bk-agent', 'bk-llm', 'bk-emb', 'bk-diet', 'bk-inbox', 'bk-ledger', 'bk-habits', 'bk-reviewcards', 'bk-minutes','bk-journal','bk-priorities','bk-focus','bk-playbooks','bk-quicknotes','bk-readinglist','bk-decisions']
      .map(id => document.getElementById(id)?.checked)
      .map((on, i) => (on ? ['memory', 'todos', 'resumes', 'presentations', 'agents', 'llm_key', 'embedding', 'diet','inbox','ledger','habits','reviewcards','minutes','journal','priorities','focus','playbooks','quicknotes','readinglist','decisions'][i] : null))
      .filter(Boolean);
    if (!categories.length) { toast('请至少选择一类数据', 'err'); return; }
    const password = document.getElementById('bk-password')?.value || '';
    const archiveFormat = exportFormat?.value || 'encrypted';
    if (window.pmCloudMode && password.trim().length < 12) {
      toast('云端备份密码至少需要 12 位', 'err'); return;
    }
    if (password.length < 4) {
      toast('账号备份需要设置至少 4 位备份密码', 'err'); return;
    }
    let selectedAccounts;
    try { selectedAccounts = backupAccounts('export'); } catch(err) { toast(err.message, 'err'); return; }
    // 浏览器要求文件选择器在点击事件内打开，不能等后台打包完成后再调用。
    let saveHandle = null;
    const suggestedName = backupSuggestedName();
    if (window.showSaveFilePicker) {
      try {
        saveHandle = await window.showSaveFilePicker({
          suggestedName,
          types: [{ description: 'ZIP 备份文件', accept: { 'application/zip': ['.zip'] } }],
        });
      } catch (err) {
        if (err.name === 'AbortError') return;
        toast('无法打开另存为窗口，将使用浏览器下载设置', 'warn');
      }
    }
    const btn = document.getElementById('bk-export');
    exportController = new AbortController();
    const signal = exportController.signal;
    btn.disabled = true; btn.textContent = '⏳ 打包中…';
    const endTask = window.pmBeginTask('备份导出');
    renderExportProgress({ stage: '正在扫描数据', percent: 1, eta_seconds: null });
    try {
      const r = await fetch('/api/backup/export/jobs', {
        method: 'POST', headers: { 'content-type': 'application/json' }, signal,
        body: JSON.stringify({ categories, password, archive_format: archiveFormat, ...selectedAccounts }),
      });
      if (r.status === 404) {
        if (archiveFormat === 'compatible') throw new Error('当前后台不支持通用 ZIP，请升级应用或重启源码后台后再导出');
        // 页面可能仍连着未重启的旧版服务：兼容原有导出接口。
        renderExportProgress({ stage: '旧版服务正在打包（重启后台可显示预计时间）', percent: 1, indeterminate: true });
        cancelExport.hidden = false;
        cancelExport.disabled = false;
        cancelExport.textContent = '取消导出';
        const legacy = await fetch('/api/backup/export', {
          method: 'POST', headers: { 'content-type': 'application/json' }, signal,
          body: JSON.stringify({ categories, password }),
        });
        if (legacy.status === 404) throw new Error('当前后台没有备份导出接口，请重启源码服务后再试');
        if (!legacy.ok) throw new Error(await backupResponseError(legacy));
        renderExportProgress({ stage: '打包完成，正在保存文件', percent: 100 });
        btn.textContent = '⏳ 保存中…';
        await saveBackupResponse(legacy, saveHandle, suggestedName, { signal });
      } else {
        if (!r.ok) throw new Error(await backupResponseError(r));
        const { job_id: jobId } = await r.json();
        activeExportJob = jobId;
        cancelExport.hidden = false;
        cancelExport.disabled = false;
        cancelExport.textContent = '取消打包';
        let status;
        do {
          await new Promise(resolve => setTimeout(resolve, 350));
          const check = await fetch(`/api/backup/export/jobs/${jobId}`, { signal });
          if (!check.ok) throw new Error(await backupResponseError(check));
          status = await check.json();
          renderExportProgress(status);
          btn.textContent = `⏳ 打包中 ${status.percent}%`;
          if (status.state === 'failed') throw new Error(status.error || '备份导出失败');
          if (status.state === 'cancelled') {
            renderExportProgress({ ...status, stage: '打包已取消' });
            toast('打包已取消，临时备份已清理', 'ok');
            return;
          }
        } while (status.state !== 'ready');

        activeExportJob = null;
        const url = `/api/backup/export/jobs/${jobId}/download`;
        if (saveHandle) {
          cancelExport.disabled = false;
          cancelExport.textContent = '取消保存';
          btn.textContent = '⏳ 保存中…';
          const download = await fetch(url, { signal });
          if (!download.ok) throw new Error(await backupResponseError(download));
          await saveBackupResponse(download, saveHandle, status.filename, { signal, totalBytes: status.packed_bytes });
        } else {
          triggerBackupDownload(url, status.filename);
        }
      }
      renderExportProgress({ stage: saveHandle ? '备份已保存' : '备份已打包，下载已开始', percent: 100 });
      toast(saveHandle ? '备份已保存 ✅ 请妥善保管' : '备份已打包，浏览器开始下载 ✅ 请妥善保管', 'ok');
    } catch (err) {
      if (err.name === 'AbortError') {
        renderExportProgress({ stage: '导出已取消', percent: 0 });
        toast('已取消导出；未完成的文件不能用于恢复', 'ok');
        return;
      }
      renderExportProgress({ stage: '导出失败', percent: 0, error: err.message });
      toast('导出失败：' + err.message, 'err');
    }
    finally {
      endTask();
      activeExportJob = null;
      exportController = null;
      cancelExport.hidden = true;
      btn.disabled = false; btn.textContent = '⬇ 导出备份';
    }
  });

  // 预览
  previewButton?.addEventListener('click', async () => {
    const file = selectedBackupFile;
    if (!file) { toast('请先选择备份 zip 文件', 'err'); return; }
    const password = document.getElementById('bk-import-password')?.value || '';
    restoreBusy = true;
    syncRestoreButtons();
    previewButton.textContent = '⏳ 解析中…';
    importStatus.textContent = '正在校验备份文件…';
    try {
      await loadPreview(file, password);
      importStatus.textContent = '校验成功，可选择要恢复的分类，再点击“开始导入”。';
      toast('解析成功，请确认要导入的内容', 'ok');
    } catch (err) {
      importStatus.textContent = '校验失败：' + err.message;
      toast('解析失败：' + err.message, 'err');
    }
    finally { restoreBusy = false; syncRestoreButtons(); previewButton.textContent = '🔍 预览内容（可选）'; }
  });

  // 导入
  document.getElementById('bk-import')?.addEventListener('click', async () => {
    const file = selectedBackupFile;
    if (!file) { toast('请先选择备份 zip 文件', 'err'); return; }
    const mode = document.querySelector('input[name="bk-mode"]:checked')?.value || 'merge';
    const password = document.getElementById('bk-import-password')?.value || '';
    const btn = document.getElementById('bk-import');
    restoreBusy = true;
    syncRestoreButtons();
    btn.textContent = '⏳ 校验中…';
    importStatus.textContent = '正在校验备份和密码，尚未写入数据…';
    try {
      await loadPreview(file, password);
      const categories = [...document.querySelectorAll('#bk-import-cats input:checked')].map(c => c.value);
      if (!categories.length) throw new Error('请至少勾选一类要导入的数据');
      if (mode === 'replace' && !confirm('⚠️ 覆盖替换会先清空所选分类的现有数据再导入，确定继续？')) {
        importStatus.textContent = '已取消覆盖导入，现有数据未改动。';
        return;
      }
      btn.textContent = '⏳ 导入中…';
      importStatus.textContent = '正在恢复备份数据，请稍候…';
      const fd = new FormData();
      fd.append('file', file);
      fd.append('password', password);
      fd.append('mode', mode);
      fd.append('categories', JSON.stringify(categories));
      const selectedAccounts = backupAccounts('restore');
      fd.append('account_ids', JSON.stringify(selectedAccounts.account_ids));
      fd.append('account_passwords', JSON.stringify(selectedAccounts.account_passwords));
      const r = await fetch('/api/backup/import', { method: 'POST', body: fd });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || 'HTTP ' + r.status);
      const reports = j.accounts ? Object.values(j.accounts) : [j];
      const conflicts = reports.flatMap(r => Object.values(r.conflicts || {})).reduce((a,b) => a+b,0);
      const message = conflicts ? `合并完成，有 ${conflicts} 条记录存在差异，已保留本机版本。请保留原备份以便核对。`
        : `导入完成（${mode === 'merge' ? '合并去重' : '覆盖替换'}）。`;
      toast(message, conflicts ? 'warn' : 'ok');
      importStatus.textContent = message;
      window.dispatchEvent(new Event('todo-changed'));
      refreshBackupSource();
      window.refreshLibrary?.();
      if (mode === 'replace') setTimeout(() => location.reload(), 1200);
    } catch (err) {
      importStatus.textContent = '导入失败：' + err.message;
      toast('导入失败：' + err.message, 'err');
    }
    finally { restoreBusy = false; syncRestoreButtons(); btn.textContent = '📥 开始导入'; }
  });
}

function backupSuggestedName() {
  const d = new Date();
  const pad = value => String(value).padStart(2, '0');
  return `personal-memory-backup-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}.zip`;
}

async function backupResponseError(response) {
  const body = await response.json().catch(() => ({}));
  return typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`;
}

function triggerBackupDownload(url, filename) {
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  setTimeout(() => a.remove(), 1000);
}

async function saveBackupResponse(response, handle, filename, { signal, totalBytes = 0 } = {}) {
  if (handle) {
    const writable = await handle.createWritable();
    let reader, timer;
    try {
      if (response.body) {
        reader = response.body.getReader();
        const total = Number(response.headers.get('content-length')) || Number(totalBytes) || 0;
        const started = performance.now();
        let done = 0, received = 0, lastUpdate = started, lastFlush = started, used = 0;
        // 旧 StreamingResponse 会按换行拆成几百字节，逐块调用文件 API 会产生大量 IPC。
        // 聚合为 1 MB 再写入，最多保留一个缓冲区，不把整个 ZIP 载入浏览器内存。
        const buffer = new Uint8Array(1024 * 1024);
        const checkCancelled = () => {
          if (signal?.aborted) throw new DOMException('导出已取消', 'AbortError');
        };
        const renderSaving = () => {
          const now = performance.now();
          const elapsed = Math.max(0.001, (now - started) / 1000);
          const speed = done / elapsed;
          renderExportProgress({ stage: '正在保存备份', phase: 'saving', current_file: filename,
            percent: total ? Math.min(99, Math.round(done / total * 1000) / 10) : null,
            processed_bytes: done, received_bytes: received, total_bytes: total,
            speed_bytes_per_second: speed, elapsed_seconds: Math.round(elapsed),
            last_update_seconds: Math.floor((now - lastUpdate) / 1000),
            eta_seconds: total && speed ? Math.ceil(Math.max(0, total - done) / speed) : null,
            indeterminate: !total });
        };
        const flush = async () => {
          if (!used) return;
          checkCancelled();
          await writable.write(buffer.subarray(0, used));
          done += used;
          used = 0;
          lastUpdate = performance.now();
          lastFlush = lastUpdate;
          renderSaving();
        };
        renderSaving();
        timer = setInterval(renderSaving, 500);
        while (true) {
          checkCancelled();
          const { done: ended, value } = await reader.read();
          if (ended) break;
          checkCancelled();
          received += value.byteLength;
          lastUpdate = performance.now();
          for (let offset = 0; offset < value.byteLength;) {
            const size = Math.min(buffer.byteLength - used, value.byteLength - offset);
            buffer.set(value.subarray(offset, offset + size), used);
            used += size;
            offset += size;
            if (used === buffer.byteLength) await flush();
          }
          if (used && performance.now() - lastFlush >= 1000) await flush();
        }
        await flush();
        checkCancelled();
        if (total && done !== total) throw new Error('备份传输不完整，请重新导出');
      } else {
        await writable.write(await response.blob());
      }
      clearInterval(timer);
      renderExportProgress({ stage: '正在完成文件保存', percent: 99, indeterminate: true });
      await writable.close();
    } catch (err) {
      await reader?.cancel().catch(() => {});
      await writable.abort().catch(() => {});
      throw err;
    } finally {
      clearInterval(timer);
      reader?.releaseLock();
    }
    return;
  }
  const url = URL.createObjectURL(await response.blob());
  triggerBackupDownload(url, filename);
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

function formatBackupBytes(value) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = Math.max(0, Number(value) || 0), unit = 0;
  while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit++; }
  return `${size.toFixed(unit ? 1 : 0)} ${units[unit]}`;
}

function renderExportProgress({ stage, percent, eta_seconds, error = '', indeterminate = false,
  phase, current_file = '', file_index = 0, files_done = 0, total_files = 0, scanned_files = 0,
  processed_bytes, received_bytes, total_bytes, packed_bytes, speed_bytes_per_second = 0, elapsed_seconds,
  last_update_seconds = 0, cancel_requested = false }) {
  const box = document.getElementById('bk-export-progress');
  if (!box) return;
  box.hidden = false;
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  const unknown = phase === 'saving' && !total_bytes;
  document.getElementById('bk-export-stage').textContent = cancel_requested && stage !== '打包已取消' ? '正在取消打包…' : stage;
  document.getElementById('bk-export-percent').textContent = unknown ? '总大小未知' : `${value}%`;
  document.getElementById('bk-export-fill').style.width = `${value}%`;
  if (unknown) document.getElementById('bk-export-bar').removeAttribute('aria-valuenow');
  else document.getElementById('bk-export-bar').setAttribute('aria-valuenow', String(value));
  document.getElementById('bk-export-bar').classList.toggle('is-indeterminate', indeterminate || phase === 'scanning' || phase === 'finalizing');
  const file = document.getElementById('bk-export-file');
  file.textContent = phase === 'scanning' ? `已扫描 ${scanned_files} 个文件${current_file ? ` · ${current_file}` : ''}`
    : current_file ? `${total_files ? `第 ${file_index} / ${total_files} 个文件 · ` : ''}${current_file}`
    : total_files ? `已完成 ${files_done} / ${total_files} 个文件` : '';
  const stats = [];
  if (processed_bytes != null) stats.push(total_bytes ? `${formatBackupBytes(processed_bytes)} / ${formatBackupBytes(total_bytes)}` : `已写入 ${formatBackupBytes(processed_bytes)} · 已接收 ${formatBackupBytes(received_bytes ?? processed_bytes)}`);
  if (phase === 'packing' || phase === 'saving') stats.push(`${formatBackupBytes(speed_bytes_per_second)}/秒`);
  if (elapsed_seconds != null) stats.push(`已用时 ${Math.floor(elapsed_seconds / 60)} 分 ${elapsed_seconds % 60} 秒`);
  if (packed_bytes != null && phase === 'packing') stats.push(`ZIP 已写入 ${formatBackupBytes(packed_bytes)}`);
  document.getElementById('bk-export-stats').textContent = stats.join(' · ');
  const eta = document.getElementById('bk-export-eta');
  if (error) eta.textContent = error;
  else if (stage === '导出已取消') eta.textContent = '已停止接收和保存；未完成的文件不能用于恢复。';
  else if (stage === '打包已取消') eta.textContent = '临时备份已清理；另存为窗口创建的空文件可删除。';
  else if (stage === '备份已保存') eta.textContent = '文件已写入所选位置';
  else if (stage === '备份已打包，下载已开始') eta.textContent = '请在浏览器下载列表确认文件已保存';
  else if (value === 100) eta.textContent = '打包完成，正在保存文件…';
  else if (last_update_seconds >= 10 && (phase === 'packing' || phase === 'saving')) eta.textContent = `已 ${last_update_seconds} 秒没有写入进展，正在等待文件或磁盘响应；可取消后重试。`;
  else if (unknown) eta.textContent = '当前后台未返回 ZIP 总大小，无法计算百分比和剩余时间；重启新版后台后可显示。';
  else if (phase === 'scanning') eta.textContent = '扫描完成后将显示总大小和预计剩余时间。';
  else if (phase === 'finalizing') eta.textContent = '文件数据已处理，正在完成 ZIP 目录。';
  else if (indeterminate) eta.textContent = phase === 'saving' ? '正在写入所选位置…' : '正在等待文件操作完成…';
  else if (eta_seconds == null) eta.textContent = '预计剩余时间：正在计算…';
  else if (eta_seconds <= 0) eta.textContent = '预计剩余时间：不到 1 秒';
  else {
    const minutes = Math.floor(eta_seconds / 60);
    const seconds = eta_seconds % 60;
    eta.textContent = `预计剩余时间：约 ${minutes ? `${minutes} 分 ` : ''}${seconds} 秒`;
  }
}

function renderPreview(preview) {
  const box = document.getElementById('bk-preview-box');
  const icon = { memory: '🗂', todos: '✅', resumes: '📄', presentations: '🎓', agents: '🤖', llm_key: '🔑', embedding: '🧭' };
  box.innerHTML = preview.categories.map(c => {
    let detail = '';
    if (c.requires_plugin) detail = '请先在插件中心启用「'+c.requires_plugin+'」再恢复这项数据';
    else if (c.key === 'memory') detail = `${c.semantic} 条档案 · ${c.episodic} 条摘要 · ${c.working || 0} 条对话 · ${c.attachments} 个附件`;
    else if (c.key === 'todos') detail = `${c.items} 条待办`;
    else if (c.record_plugin) detail = c.items+' 条记录'+(c.conflicts ? ' · '+c.conflicts+' 条内容不同，合并将保留本机版本' : '');
    else if (c.key === 'diet') detail = `${c.items} 条饮食、目标与体重数据`;
    else if (c.key === 'resumes') detail = c.items ? '1 份简历数据' : '空数据';
    else if (c.key === 'presentations') detail = `${c.items} 份学术PPT作品${c.material_groups ? ` · ${c.material_groups} 组论文与截图素材` : ''}`;
    else if (c.key === 'agents') detail = `${c.items} 个对话、求职或面试任务（恢复后需手动继续）`;
    else detail = '配置 + 密钥';
    return `<div class="bk-prev">
      <b>${icon[c.key] || '📦'} ${c.label}</b>
      <span>${detail}</span>
    </div>`;
  }).join('');
  // 分类只显示一组勾选，直接用于导入请求。
  const cats = document.getElementById('bk-import-cats');
  cats.innerHTML = preview.categories.map(c =>
    `<label class="bk-check"><input type="checkbox" value="${c.key}" ${c.requires_plugin?'disabled':'checked'}> ${c.label}</label>`).join('');
  cats.hidden = false;
  box.hidden = false;
}
