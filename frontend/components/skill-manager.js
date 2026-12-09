import { esc, toast } from './ui.js';
import { mdToHtml } from './markdown.js?v=table1';

const $ = id => document.getElementById(id);
let selected = '', directory = '', busy = false;
let loading = null;
const template = '---\nname: my-skill\ndescription: 描述这项技能的用途\n---\n\n# 使用步骤\n\n1. 明确用户目标。\n2. 调用适当工具完成任务。\n3. 检查结果并交付。\n';

async function api(path, options = {}) {
  const response = await fetch('/api/skills' + path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(response.status === 404 && data.detail === 'Not Found' ? '后台尚未加载Skill管理，请重启后台后刷新' : typeof data.detail === 'string' ? data.detail : '技能请求失败');
  return data;
}

function syncEditor() {
  $('skill-name-count').textContent = `${$('skill-name').value.length} / 64`;
  const input = $('skill-instructions');
  const count = input.value.split('\n').length;
  $('skill-line-numbers').textContent = Array.from({length:count}, (_, i) => i + 1).join('\n');
  $('skill-line-numbers').scrollTop = input.scrollTop;
  const preview = $('skill-editor-mode').value === 'preview';
  input.hidden = preview; $('skill-line-numbers').hidden = preview;
  $('skill-markdown-preview').hidden = !preview;
  if (preview) $('skill-markdown-preview').innerHTML = mdToHtml(input.value);
  $('skill-delete').disabled = busy || !selected;
  $('skill-export').hidden = !selected;
  $('skill-list').querySelectorAll('[data-skill-name]').forEach(button => {
    const active = button.dataset.skillName === selected;
    button.classList.toggle('selected', active); button.setAttribute('aria-pressed', String(active));
  });
}

function canReplace() {
  return !(window.pmHasUnsaved?.($('skill-form')) || window.pmHasUnsaved?.(document.querySelector('.skill-files-body'))) || confirm('当前 Skill 有未保存的编辑，是否放弃并继续？');
}

async function perform(label, action) {
  if (busy) return;
  busy = true;
  const finish = window.pmBeginTask?.(label);
  const controls = [...$('view-skills').querySelectorAll('input,textarea,select,button')];
  const previous = controls.map(node => node.disabled);
  controls.forEach(node => node.disabled = true);
  $('view-skills').setAttribute('aria-busy', 'true');
  try { await action(); }
  catch (error) { toast(error.message, 'err'); }
  finally {
    busy = false;
    controls.forEach((node, i) => { if (node.isConnected) node.disabled = previous[i]; });
    $('view-skills').removeAttribute('aria-busy'); finish?.(); syncEditor();
  }
}

async function select(name) {
  const item = await api('/' + encodeURIComponent(name));
  selected = name; $('skill-name').value = name; $('skill-name').readOnly = true;
  $('skill-instructions').value = item.instructions; $('skill-enabled').checked = item.enabled;
  $('skill-files').innerHTML = '<option value="">选择文件</option>' + item.files.map(file => `<option value="${esc(file)}">${esc(file)}</option>`).join('');
  $('skill-export').href = '/api/skills/' + encodeURIComponent(name) + '/download';
  $('skill-file-path').value = ''; $('skill-file-content').value = '';
  $('skill-editor-mode').value = 'markdown'; $('skill-instructions').scrollTop = 0;
  syncEditor(); window.pmMarkClean?.($('skill-form')); window.pmMarkClean?.(document.querySelector('.skill-files-body'));
}

function fresh() {
  selected = ''; $('skill-name').value = ''; $('skill-name').readOnly = false;
  $('skill-instructions').value = template; $('skill-enabled').checked = true;
  $('skill-files').innerHTML = '<option value="">选择文件</option>';
  $('skill-file-path').value = ''; $('skill-file-content').value = '';
  $('skill-editor-mode').value = 'markdown'; $('skill-instructions').scrollTop = 0;
  syncEditor(); window.pmMarkClean?.($('skill-form')); window.pmMarkClean?.(document.querySelector('.skill-files-body'));
}

export function loadSkillManager() {
  if (!loading) loading = refreshSkillList().finally(() => { loading = null; });
  return loading;
}

async function refreshSkillList() {
  try {
    const data = await api(''); directory = data.directory;
    $('skills-directory').textContent = directory;
    $('skills-directory').title = directory + '；本项目各账号共享技能定义，任务和执行记录按账号隔离。';
    $('skill-list').innerHTML = data.skills.length ? data.skills.map(skill => `<button type="button" class="agent-history-item" data-skill-name="${esc(skill.name)}"><strong>/${esc(skill.name)}</strong><span>${skill.enabled ? '已启用' : '已停用'}</span><small>${esc(skill.description)}</small></button>`).join('') : '<div class="skill-empty"><div class="skill-empty-art" aria-hidden="true"><img src="/static/assets/skill-reference/box-cat.png" alt=""></div><strong>还没有 Skill</strong><p>点击「新建 Skill」创建一个，或使用下方的导入功能<br>从本地文件导入。</p></div>';
    syncEditor(); return true;
  } catch (error) { toast(error.message, 'err'); return false; }
}

export function initSkillManager() {
  fresh();
  $('skill-name').addEventListener('input', syncEditor);
  $('skill-instructions').addEventListener('input', syncEditor);
  $('skill-instructions').addEventListener('scroll', () => $('skill-line-numbers').scrollTop = $('skill-instructions').scrollTop);
  $('skill-editor-mode').addEventListener('change', () => { syncEditor(); window.pmMarkClean?.($('skill-editor-mode')); });
  $('skill-editor-source').addEventListener('click', () => {
    $('skill-editor-mode').value = 'markdown'; syncEditor(); $('skill-instructions').focus();
    window.pmMarkClean?.($('skill-editor-mode'));
  });
  $('skill-copy-document').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText($('skill-instructions').value); toast('SKILL.md 内容已复制', 'ok'); }
    catch { toast('无法自动复制，请切换到 Markdown 后选中文字复制', 'warn'); }
  });
  $('skill-editor-expand').addEventListener('click', () => {
    const expanded = $('skill-code-editor').classList.toggle('expanded');
    $('skill-editor-expand').setAttribute('aria-expanded', String(expanded));
    $('skill-editor-expand').title = expanded ? '收起编辑器' : '展开编辑器';
    $('skill-editor-expand').setAttribute('aria-label', $('skill-editor-expand').title);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && $('skill-code-editor').classList.contains('expanded')) {
      $('skill-editor-expand').click(); $('skill-editor-expand').focus();
    }
  });
  $('skill-copy-directory').addEventListener('click', async () => {
    if (!directory) return;
    try { await navigator.clipboard.writeText(directory); toast('保存位置已复制', 'ok'); }
    catch { toast('无法自动复制，请选中保存位置后复制', 'warn'); }
  });
  $('skill-new').addEventListener('click', () => { if (!busy && canReplace()) { fresh(); $('skill-name').focus(); } });
  $('skill-refresh').addEventListener('click', () => perform('刷新 Skill 列表', loadSkillManager));
  $('skill-list').addEventListener('click', event => {
    const button = event.target.closest('[data-skill-name]');
    if (button && !busy && canReplace()) perform('读取 Skill', () => select(button.dataset.skillName));
  });
  $('skill-form').addEventListener('submit', event => {
    event.preventDefault();
    perform('保存 Skill', async () => {
      const name = $('skill-name').value.trim();
      const filesBody = document.querySelector('.skill-files-body');
      const referenceDraft = window.pmHasUnsaved?.(filesBody) ? {path:$('skill-file-path').value, content:$('skill-file-content').value} : null;
      await api('/' + encodeURIComponent(name), {method:'PUT', headers:{'content-type':'application/json'}, body:JSON.stringify({instructions:$('skill-instructions').value, enabled:$('skill-enabled').checked})});
      await loadSkillManager(); await select(name);
      if (referenceDraft) { $('skill-file-path').value = referenceDraft.path; $('skill-file-content').value = referenceDraft.content; window.pmMarkDirty?.(filesBody); }
      toast(referenceDraft ? 'Skill已保存，参考文件的草稿仍保留，请单独保存' : 'Skill已保存，可在对话中输入 / 选择', 'ok');
    });
  });
  $('skill-delete').addEventListener('click', () => {
    if (busy || !selected || !confirm(`删除项目技能 ${selected}？已有任务中的技能快照会保留。`)) return;
    perform('删除 Skill', async () => { await api('/' + encodeURIComponent(selected), {method:'DELETE'}); fresh(); await loadSkillManager(); toast('Skill已删除', 'ok'); });
  });
  $('skill-files').addEventListener('change', event => {
    if (busy || !selected || !event.target.value) return;
    if (window.pmHasUnsaved?.(document.querySelector('.skill-files-body')) && $('skill-file-path').value && !confirm('当前参考文件有未保存的编辑，是否放弃并打开其他文件？')) return;
    perform('读取 Skill 文件', async () => {
      const data = await api('/' + encodeURIComponent(selected) + '/file?path=' + encodeURIComponent(event.target.value));
      $('skill-file-path').value = data.path; $('skill-file-content').value = data.content;
      window.pmMarkClean?.(document.querySelector('.skill-files-body'));
    });
  });
  $('skill-file-save').addEventListener('click', () => {
    if (!selected) { toast('请先保存技能名称和SKILL.md', 'warn'); return; }
    if ($('skill-file-path').value === 'SKILL.md' && window.pmHasUnsaved?.($('skill-form')) && !confirm('保存该文件会替换主编辑器中的 SKILL.md，是否继续？')) return;
    perform('保存 Skill 文件', async () => {
      const path = $('skill-file-path').value, content = $('skill-file-content').value;
      await api('/' + encodeURIComponent(selected) + '/file', {method:'PUT', headers:{'content-type':'application/json'}, body:JSON.stringify({path, content})});
      // Keep unsaved edits to the main document when saving a reference file.
      const item = await api('/' + encodeURIComponent(selected));
      $('skill-files').innerHTML = '<option value="">选择文件</option>' + item.files.map(file => `<option value="${esc(file)}">${esc(file)}</option>`).join('');
      $('skill-files').value = path;
      if (path === 'SKILL.md') { $('skill-instructions').value = content; syncEditor(); window.pmMarkDirty?.($('skill-form')); }
      window.pmMarkClean?.(document.querySelector('.skill-files-body')); toast('技能文件已保存', 'ok');
    });
  });
  for (const [id, folder] of [['skill-import-zip', false], ['skill-import-folder', true]]) $(id).addEventListener('change', event => {
    const files = [...event.target.files]; if (!files.length || busy) return;
    const name = $('skill-import-name').value.trim();
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$/.test(name)) { toast('请填写有效的导入名称：英文、数字、下划线或连字符，最多64个字符', 'warn'); event.target.value = ''; return; }
    if (!canReplace()) { event.target.value = ''; return; }
    const body = new FormData(); body.append('name', name);
    for (const file of files) body.append(folder ? 'files' : 'file', file, folder ? file.webkitRelativePath : file.name);
    perform('导入 Skill', async () => {
      try {
        await api(folder ? '/import-folder' : '/import', {method:'POST', body});
        await loadSkillManager(); await select(name);
        window.pmMarkClean?.(document.querySelector('.skill-import')); toast('技能已导入，尚未执行任何脚本', 'ok');
      } finally { event.target.value = ''; }
    });
  });
}
