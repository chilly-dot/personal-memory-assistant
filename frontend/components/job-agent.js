import { esc, toast } from './ui.js';

const $ = id => document.getElementById(id);
const statuses = {running:'执行中', completed:'材料已准备', waiting_input:'需要补充材料', failed:'执行失败', interrupted:'运行已中断', paused:'已暂停', cancelled:'已取消', created:'已创建'};
const tools = {search_memory:'检索记忆', build_materials:'生成材料', verify_materials:'核对引文', request_input:'询问用户', finish:'交付材料', 'tool.start':'开始步骤', validation:'修正输出', checkpoint:'保存进度', budget:'执行预算', cancel:'取消', error:'失败', save_resume:'保存简历', save_todos:'保存待办'};
const sections = {intro:'项目简介', work:'主要工作', challenge:'技术难题', results:'成果亮点', stack:'技术栈', role:'个人责任', skill:'技能', experience:'工作经历', honor:'荣誉'};
let selected = null;
let timer = null;
let busy = false;
let sequence = 0;
let allowed = [];

async function api(path, body) {
  const response = await fetch('/api/job-agent' + path, body === undefined ? {} : {
    method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请检查输入');
  return data;
}

function lines(values) {
  return `<ul>${values.map(value => `<li>${esc(value)}</li>`).join('')}</ul>`;
}

function render(task) {
  const box = $('agent-detail');
  const input = task.input;
  const materials = task.materials;
  const checked = task.verification?.passed;
  const pending = ['waiting_input', 'paused', 'failed', 'interrupted'].includes(task.status);
  const completed = task.status === 'completed';
  const actionable = task.status !== 'completed' && task.status !== 'cancelled';
  box.innerHTML = `<div class="agent-task-heading"><div><span class="agent-eyebrow">申请任务</span><h2>${esc(input.title)}</h2><p>${esc(statuses[task.status] || task.status)} · 已执行 ${Number(task.calls)} 次规划</p></div>
    <div class="agent-actions"><a class="sb-btn" href="/api/job-agent/tasks/${encodeURIComponent(task.id)}/download" download>下载任务记录</a>${actionable ? '<button class="sb-btn" data-action="cancel">取消任务</button>' : ''}</div></div>
    ${task.error ? `<p class="agent-notice" role="status">${esc(task.error)}</p>` : ''}
    ${pending ? `<form id="agent-answer-form" class="agent-answer"><h3>${esc(task.question || '检查执行记录后继续')}</h3>
      <label>补充真实经历（${task.status === 'waiting_input' ? '必填' : '可选'}）<textarea name="answer" rows="4" maxlength="6000" ${task.status === 'waiting_input' ? 'required' : ''}></textarea></label>
      <div class="agent-answer-options"><label>材料名称<input name="source_title" maxlength="100" value="用户补充材料"></label><label>材料类别<select name="category"><option value="project">项目经历</option><option value="work">工作经历</option><option value="other">学生工作 / 管理经历</option><option value="skill">技能</option><option value="honor">荣誉</option><option value="info">个人信息</option></select></label></div>
      <button class="sb-btn primary" type="submit">${task.status === 'waiting_input' ? '补充并继续' : '继续执行'}</button><small>补充内容仅保存在本任务；会随任务发送给你配置的模型。</small></form>` : ''}
    <div class="agent-events"><h3>执行记录</h3><ol>${task.events.slice(-16).map(e => `<li><span>${esc(tools[e.tool] || e.tool)}</span><div>${esc(e.message)}${e.reason ? `<small>${esc(e.reason)}</small>` : ''}</div></li>`).join('')}</ol></div>
    ${materials ? `<div class="agent-materials"><div class="agent-section-heading"><h3>岗位匹配分析</h3><span class="agent-badge">${checked ? '引文核对通过' : '草稿 · 引文待核对'}</span></div>
      <p class="agent-caption">引文可追溯到材料；匹配程度是模型建议，仍需你核对。</p>
      ${materials.requirements.map(r => `<article class="agent-match"><strong>${r.priority === 'must' ? '必须条件' : '加分条件'} · ${esc(r.quote)}</strong><p>${esc(r.assessment)}</p>${r.evidence.length ? r.evidence.map(e => `<blockquote>${esc(e.quote)}<small>来源：${esc(task.sources[e.source_id]?.title || e.source_id)}</small></blockquote>`).join('') : '<p class="agent-caption">尚无直接记忆证据</p>'}</article>`).join('')}
      <h3>岗位简历素材</h3>${materials.resume_points.length ? materials.resume_points.map(p => `<article class="agent-point"><span>${esc(task.sources[p.source_id]?.title || p.source_id)} · ${esc(sections[p.section] || p.section)}</span><p>${esc(p.quote)}</p></article>`).join('') : '<p>尚无适合写入简历的事实，请补充真实经历。</p>'}
      ${materials.gaps.length ? `<h3>待补充的事实</h3>${lines(materials.gaps)}` : ''}
      ${task.pending_projects?.length ? `<details><summary>技术项目素材待补充 · ${task.pending_projects.length} 项</summary><p>仅当本岗位需要并选择纳入技术项目时，才需完善这些栏目；管理经历可以独立展示。</p>${task.pending_projects.map(p => `<article class="agent-point"><strong>${esc(p.title)}</strong>${lines(p.missing)}</article>`).join('')}</details>` : ''}
      <h3>面试练习</h3>${lines(materials.interview_questions)}
      <h3>一周准备计划</h3><p class="agent-caption">日期以任务创建当天为第 1 天；这些是准备建议，不代表已有经历。</p><div class="agent-plan">${materials.preparation.map(p => `<article><span>第 ${Number(p.day)} 天</span><strong>${esc(p.title)}</strong><p>${esc(p.notes)}</p></article>`).join('')}</div>
      ${completed ? `<div class="agent-save"><button class="sb-btn primary" data-action="resume">${task.resume_id ? '简历已保存 · 制作新岗位版' : '选择素材并生成岗位简历'}</button><button class="sb-btn" data-action="todos">${task.todo_ids.length ? '待办已保存 · 再次核对' : '将计划加入待办'}</button><button class="sb-btn" data-action="interview">用此岗位模拟面试</button><p>岗位分析中核对一次素材后即可保存独立简历；只需完善本岗位实际采用的经历。</p></div>` : ''}</div>` : ''}
    <details class="agent-sources"><summary>查看 ${Object.keys(task.sources).length} 条来源材料</summary>${Object.values(task.sources).map(s => `<article><h4>${esc(s.title)}</h4><pre>${esc(s.text)}</pre></article>`).join('')}</details>`;
  box.querySelectorAll('[data-action]').forEach(button => { button.disabled = busy; });
  $('agent-answer-form')?.addEventListener('submit', async event => {
    event.preventDefault();
    const fd = new FormData(event.currentTarget);
    await action('continue', Object.fromEntries(fd));
  });
}

async function selectTask(id) {
  selected = id;
  await refreshDetail();
}

async function refreshDetail() {
  clearTimeout(timer);
  if (!selected) return;
  const id = selected, ticket = ++sequence;
  try {
    const task = await api('/tasks/' + encodeURIComponent(id));
    if (selected !== id || sequence !== ticket) return;
    // Preserve an answer being typed while a list refresh completes.
    if (!$('agent-answer-form') || task.status === 'running') render(task);
    if (task.status === 'running') {
      timer = setTimeout(refreshDetail, 1800);
    } else {
      await refreshList();
    }
  } catch (error) { if (selected === id) toast(error.message, 'err'); }
}

async function refreshList() {
  const data = await api('/tasks');
  data.tasks = data.tasks.filter(t => allowed.includes(t.id));
  $('agent-history').innerHTML = data.tasks.length ? data.tasks.map(t => `<button type="button" class="agent-history-item ${selected === t.id ? 'selected' : ''}" data-task="${esc(t.id)}"><strong>${esc(t.input.title)}</strong><span>${esc(statuses[t.status] || t.status)}</span><small>${esc(t.created_at.slice(0, 16).replace('T', ' '))}</small></button>`).join('') : '<p class="agent-caption">创建第一个申请任务，执行记录会保存在这台电脑。</p>';
  return data.tasks;
}

async function action(name, payload = {}) {
  if (busy || !selected) return;
  if (name === 'resume') { window.dispatchEvent(new CustomEvent('career-request-analysis', {detail:{id:selected}})); return; }
  if (name === 'interview') { window.dispatchEvent(new CustomEvent('start-job-interview', {detail:{id:selected}})); return; }
  busy = true;
  const id = selected;
  $('agent-detail').querySelectorAll('button').forEach(button => { button.disabled = true; });
  try {
    const result = await api(`/tasks/${encodeURIComponent(id)}/${name}`, payload);
    if (name === 'todos') { toast(`已保存 ${result.todo_ids.length} 项待办`, 'ok'); window.dispatchEvent(new Event('todo-changed')); }
    window.dispatchEvent(new Event('career-record-changed'));
    if (selected === id) { $('agent-detail').innerHTML = ''; await refreshDetail(); }
  } catch (error) { toast(error.message, 'err'); }
  finally { busy = false; $('agent-detail').querySelectorAll('button').forEach(button => { button.disabled = false; }); }
}

export function initJobAgent() {
  $('agent-refresh').addEventListener('click', () => loadJobAgent().catch(error => toast(error.message, 'err')));
  $('agent-history').addEventListener('click', event => {
    const button = event.target.closest('[data-task]');
    if (button) { $('agent-detail').innerHTML = ''; selectTask(button.dataset.task).catch(error => toast(error.message, 'err')); }
  });
  $('agent-detail').addEventListener('click', event => {
    const button = event.target.closest('[data-action]');
    if (button) action(button.dataset.action);
  });
}

export async function loadJobAgent() {
  try {
    const tasks = await refreshList();
    if (!selected && tasks.length) selected = tasks[0].id;
    await refreshDetail();
  } catch (error) { toast(error.message, 'err'); }
}

export async function openJobAgent(id) { $('agent-detail').innerHTML=''; await selectTask(id); }

export function setJobContext(ids) {
  allowed = ids;
  $('agent-history').querySelectorAll('[data-task]').forEach(el=>{if (!allowed.includes(el.dataset.task)) el.remove();});
  if (!allowed.includes(selected)) { selected = null; clearTimeout(timer); sequence++; $('agent-detail').innerHTML = '<p class="agent-caption">本岗位暂无准备记录，可直接制作简历或开始面试。</p>'; }
}
