import { esc, toast } from './ui.js';

const labels = {memory:'记忆与对话', todos:'待办', resumes:'简历与模板', presentations:'论文与PPT', llm_key:'模型设置与密钥', embedding:'Embedding配置'};

export function initLegacyMigration() {
  if (window.pmServerMode) {
    document.getElementById('legacy-migration').hidden = true;
    return;
  }
  const sourceInput = document.getElementById('legacy-source');
  const choices = document.getElementById('legacy-sources');
  const previewButton = document.getElementById('legacy-preview');
  const importButton = document.getElementById('legacy-import');
  const password = document.getElementById('legacy-password');
  const status = document.getElementById('legacy-status');
  const summary = document.getElementById('legacy-summary');
  const categories = document.getElementById('legacy-categories');
  const progress = document.getElementById('legacy-progress');
  let preview = null;
  document.getElementById('legacy-target').textContent = `导入目标：当前账号「${window.pmAccount.username}」`;
  const invalidate = () => { preview = null; importButton.disabled = true; summary.hidden = true; };
  sourceInput.addEventListener('input',invalidate);
  choices.addEventListener('change', () => { sourceInput.value = choices.value; invalidate(); });
  const jump = () => {
    document.querySelector('.side-item[data-view="settings"]').click();
    document.querySelector('[data-sblock="backup"]').click();
    document.getElementById('legacy-migration').scrollIntoView({block:'start',behavior:'smooth'});
    previewButton.focus({preventScroll:true});
  };
  const shortcut = document.createElement('button');
  shortcut.type = 'button'; shortcut.textContent = '迁移旧数据'; shortcut.onclick = jump;
  (document.querySelector('.account-menu')||document.querySelector('.account-tools')).append(shortcut);

  fetch('/api/backup/legacy/sources').then(async r => {
    if (!r.ok) throw new Error((await r.json()).detail || '无法扫描旧数据');
    const {sources} = await r.json();
    choices.innerHTML = `<option value="">手动填写其他旧版数据目录</option>` + sources.map(s => `<option value="${esc(s.source)}">${esc(s.label)} · ${s.counts.memory}条记忆 · ${s.counts.resumes}份简历 · ${s.counts.presentations}份PPT</option>`).join('');
    if (sources.length) {
      choices.value = sourceInput.value = sources[0].source;
      status.textContent = `检测到${sources.length}处旧版数据；请先预览，再确认归入当前账号。`;
      shortcut.classList.add('legacy-found');
    }
  }).catch(err => { status.textContent = err.message + '，也可以手动填写目录后预览。'; });

  previewButton.onclick = async () => {
    invalidate(); previewButton.disabled = true; status.textContent = '正在读取旧数据数量…';
    try {
      const r = await fetch('/api/backup/legacy/preview',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({source:sourceInput.value})});
      const data = await r.json(); if (!r.ok) throw new Error(data.detail || '预览失败');
      preview = data;
      const required={resumes:'career',presentations:'ppt'};
      const needsPlugin=key=>required[key]&&!window.pmEnabledPlugins?.has(required[key]);
      data.available_categories=data.available_categories.filter(key=>!needsPlugin(key));
      categories.innerHTML = Object.entries(labels).map(([key,label]) => `<label class="bk-check"><input type="checkbox" data-legacy-category="${key}" ${data.available_categories.includes(key) ? 'checked' : 'disabled'}> ${label}（${data.counts[key]}）${needsPlugin(key)?'需先启用插件':''}</label>`).join('');
      document.getElementById('legacy-details').textContent = `${data.attachments}个附件 · ${data.paper_groups}组论文素材 · ${data.templates}套模板 · ${(data.bytes/1048576).toFixed(1)} MB`;
      summary.hidden = false; importButton.disabled = !data.available_categories.length;
      status.textContent = data.available_categories.length ? '原文件会保留；合并时保留已有同ID记录，选中的模型设置会更新当前账号。' : '没有可直接迁移的数据，请检查目录或先在插件中心启用对应功能。';
    } catch(err) { status.textContent = err.message; }
    finally { previewButton.disabled = false; }
  };

  importButton.onclick = async () => {
    if (!preview) return;
    const cats = [...categories.querySelectorAll('[data-legacy-category]:checked')].map(input=>input.dataset.legacyCategory);
    if (!cats.length || !password.value) { toast('请选择迁移内容，并填写当前账号密码确认归属','err'); return; }
    const data = {source:preview.source, source_token:preview.source_token, target_account_id:window.pmAccount.id, password:password.value, categories:cats};
    const endTask = window.pmBeginTask('旧版数据迁移');
    importButton.disabled = previewButton.disabled = sourceInput.disabled = choices.disabled = true;
    categories.querySelectorAll('input').forEach(input=>input.disabled = true);
    progress.hidden = false; status.textContent = '正在核对旧数据、备份当前账号并合并导入，请等待…';
    try {
      await document.querySelector('#resume-frame')?.contentWindow?.pmFlushAccount?.();
      const r = await fetch('/api/backup/legacy/import',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(data)});
      const result = await r.json(); if (!r.ok) throw new Error(result.detail || '迁移失败');
      password.value = '';
      if (cats.includes('resumes') && result.resume_ids?.length) {
        window.pmStorage.setItem('currentResumeId',result.resume_ids[0]);
        window.pmStorage.removeItem('resumeStore');
        window.pmStorage.removeItem('resume');
      }
      status.textContent = `已导入账号「${result.target_account}」；旧文件保留，迁移前备份：${result.safety_backup}`;
      toast('旧数据已迁移，正在刷新各模块','ok');
      setTimeout(()=>location.reload(),1500);
    } catch(err) {
      status.textContent = '迁移未完成：' + err.message; toast(err.message,'err');
      preview = null; importButton.disabled = true;
      previewButton.disabled = sourceInput.disabled = choices.disabled = false;
    } finally { endTask(); progress.hidden = true; }
  };
}
