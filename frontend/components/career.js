import {esc, toast} from './ui.js';
import {careerCounts} from './career-dashboard-model.js';
import {roleReview, roleSelection} from './resume-role-review.js?v=pm54';
import {loadResumeView} from './resume.js?v=pm54';
import {setJobContext, loadJobAgent, openJobAgent} from './job-agent.js?v=pm54';
import {setInterviewContext, loadInterviewAgent, openInterviewAgent} from './interview-agent.js?v=pm54';

const $ = id => document.getElementById(id);
const status = {running:'执行中',completed:'已完成',waiting_input:'等待回答',waiting_review:'查看反馈',failed:'执行失败',interrupted:'可继续',paused:'已暂停',cancelled:'已取消',created:'已创建'};
let jobs = [], unlinked = [], selected = '', current = null, tab = 'overview', ready = false;
let editing = '', request = 0, busy = false, loadingJob = false, openResume = '', pendingSource = '', feedback = null;
const selections = new Map();
const upgrade = '当前后台尚未加载求职工作台，请手动重启本地后台后刷新；已有简历与面试记录仍保存在本机。';

async function api(path, body, method = 'POST') {
  const response = await fetch('/api/career' + path, body === undefined ? {} : {method,headers:{'content-type':'application/json'},body:JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(response.status === 404 && data.detail === 'Not Found' ? upgrade : typeof data.detail === 'string' ? data.detail : '请求失败，请检查输入');
  return data;
}
const options = (resumes, empty) => `<option value="">${esc(empty)}</option>${resumes.map(r=>`<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('')}`;

function dashboardMetrics() {
  const values=ready?careerCounts(jobs):['—','—','—','—'];
  $('career-dashboard-metrics').innerHTML=[['send','目标岗位'],['calendar','面试练习'],['star','已分析岗位'],['check','准备记录']].map(([icon,label],i)=>`<div class="career-dashboard-metric metric-${i}"><div><img src="/static/assets/career-reference/metric-${icon}.png" alt=""><span><strong>${values[i]}</strong><small>${label}</small></span></div></div>`).join('');
}

function welcome() {
  return `<div class="career-dashboard-grid"><section class="career-welcome"><img src="/static/assets/career-reference/welcome-cat.png" alt="" aria-hidden="true"><h2>还没有岗位准备记录</h2><p>从添加第一个目标岗位开始，整理求职素材、制作简历并练习面试。</p><button class="sb-btn primary" data-career-action="new">＋ 添加岗位</button>${unlinked.length?'<button class="career-link" data-career-action="resume">继续编辑历史简历</button>':''}</section><aside class="career-dashboard-side"><section class="career-quick"><h3><span aria-hidden="true">ϟ</span> 快速开始</h3><div>${[['resume','管理简历','resume'],['skills','完善技能','skills'],['target','设置求职目标','goal'],['interview','面试题准备','interview']].map(([icon,label,action])=>`<button data-career-action="${action}"><img src="/static/assets/career-reference/quick-${icon}.png" alt="">${label}</button>`).join('')}</div></section><section class="career-reminders"><header><h3><span aria-hidden="true">♧</span> 近期计划</h3><button class="career-link" data-career-action="todos">查看待办 ›</button></header><div><img src="/static/assets/career-reference/reminder.png" alt=""><p>添加岗位后，准备计划会汇总在这里</p></div></section></aside></div>`;
}

function controls() {
  for (const id of ['career-analyze','career-research','career-prepare','interview-start','career-resume-generate','career-resume-blank']) $(id).disabled = busy || loadingJob || !ready || !current;
  $('career-resume-clone').disabled = busy || loadingJob || !ready || !current || !current.resumes.some(r=>r.id === openResume);
  $('career-new').disabled = !ready || busy || loadingJob;
  $('career-job-list').querySelectorAll('button').forEach(b=>b.disabled = busy || loadingJob);
  for (const id of ['career-resume-manage','career-resume-export']) $(id).disabled = busy || loadingJob || !ready || !openResume || !!$('resume-frame').dataset.commandBusy || !!$('resume-frame').dataset.loading;
}

function rail() {
  dashboardMetrics();
  $('career-job-count').textContent = `${jobs.length} 个`;
  $('career-job-list').innerHTML = jobs.map(j=>`<button class="career-job ${j.id===selected?'selected':''}" data-career-job="${esc(j.id)}"><span class="career-job-mark">${esc(j.input.title.slice(0,1))}</span><span><strong>${esc(j.input.title)}</strong><small>${j.resume_count ?? j.resume_ids.length} 个简历版本 · ${j.interview_ids.length} 场面试</small></span></button>`).join('') || '<p class="agent-caption">新建一个岗位，或先打开历史简历。</p>';
  $('career-unlinked-count').textContent = `(${unlinked.length})`;
  $('career-unlinked-list').innerHTML = unlinked.map(r=>`<article class="career-library-item"><button class="career-link" data-career-resume="${esc(r.id)}">${esc(r.name)}</button>${current?`<button class="sb-btn" data-career-link="${esc(r.id)}">关联到本岗位</button>`:''}</article>`).join('') || '<p class="agent-caption">历史简历均已关联到岗位。</p>';
}

function versionOptions() {
  const rows = current ? current.resumes : unlinked;
  const select = $('career-resume-version');
  select.innerHTML = rows.map(r=>`<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('') || '<option value="">暂无简历版本</option>';
  select.value = rows.some(r=>r.id===openResume) ? openResume : rows[0]?.id || '';
  for (const [id, empty] of [['interview-resume','不选简历，使用岗位相关经历'],['career-analysis-resume','仅从记忆库与本岗位准备材料中筛选']]) {
    const el = $(id), previous = el.value;
    el.innerHTML = options(current?.resumes || [], empty);
    el.value = rows.some(r=>r.id===previous) ? previous : current?.selected_resume_id || '';
  }
}

function context() {
  $('career-context').innerHTML = `<h2>${esc(current?.input.title || '选择或新建岗位')}</h2>`;
  $('career-jd-preview').textContent = current?.input.jd || '暂未提供职责，可选择公开调查并核对资料。';
  $('career-research').hidden = !!current?.input.jd.trim();
  $('career-analyze').textContent = current?.plan ? '↻ 重新分析' : '↻ 分析岗位与素材';
  const candidates = current?.plan?.candidates || [];
  $('career-source-summary').innerHTML = [['folder','合并候选素材',candidates.length],['resume','深入准备记录',current?.jobs.length || 0],['resume','已有简历',current?.resumes.length || 0]].map(([icon,title,count])=>`<div class="career-source-row"><img src="/static/assets/icons/${icon}.svg" alt=""><b>${title}</b><span>${count ? `${count} ${title==='已有简历'?'份':'项'}` : title==='合并候选素材' && !current?.plan ? '分析后显示' : '暂无'}</span></div>`).join('');
}

function recordDate(date) {
  if (!date) return '';
  const value = new Date(typeof date==='number' ? date*1000 : date); return Number.isNaN(value.valueOf()) ? '' : value.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});
}
function overview() {
  const box = $('career-overview');
  if (!current) {
    box.innerHTML = welcome();
    return;
  }
  const latest = current.resumes[0], completed = current.interviews.filter(t=>t.status==='completed');
  const gaps = current.plan?.gaps || current.jobs.at(-1)?.materials?.gaps || latest?.career?.gaps || [];
  const next = !latest ? ['把相关经历放到合适的位置','核对职责与素材后生成独立岗位版，也可以关联、编辑已有简历。','analysis','分析岗位与素材'] : !completed.length ? ['用一次面试，检验简历里的表达','岗位信息自动复用，你可以指定参考版本、从任何一步开始。','interview','开始面试练习'] : ['把练习中的发现，带回下一份版本','回看反馈，修改真实经历的表达，再安排接下来的练习。','feedback','查看改进建议'];
  const metrics = [['document-blue','岗位材料',current.plan?'已分析':'待梳理',current.selection?'素材取舍已确认':'查看匹配与取舍','analysis'],['document-green','简历版本',`${current.resumes.length} 份`,latest?.name || '制作或关联岗位版','resume'],['interview','面试练习',`${current.interviews.length} 场记录`,`${completed.length} 场已完成 · 查看练习记录`,'interview']];
  const progress = [['document-blue','岗位要求',!!current.input.jd,'整理核心职责与要求','查看','edit'],['document-orange','素材分析',!!current.selection,'筛选相关经历与原始素材','去分析','analysis'],['document-green','岗位简历',!!latest,'已创建的简历可继续编辑','编辑','resume'],['interview','模拟面试',!!completed.length,'结合岗位练习，逐题核对反馈','开始练习','interview']];
  const timestamp = date=>typeof date==='number' ? date*1000 : Date.parse(date)||0;
  const records = [...current.resumes.map(r=>({kind:'resume',id:r.id,title:'编辑了简历版本',text:r.name,date:r.updated_at})),...current.interviews.map(t=>({kind:'interview',id:t.id,title:status[t.status] === '已完成'?'完成了一次模拟面试':`面试 · ${status[t.status]||t.status}`,text:`${t.practice_only?'重答练习':'标准练习'} · ${t.input.rounds} 题`,date:t.updated_at||t.created_at}))].sort((a,b)=>timestamp(b.date)-timestamp(a.date)).slice(0,3);
  box.innerHTML = `<div class="career-next"><img src="/static/assets/icons/target.svg" alt=""><div><span class="agent-eyebrow">下一步</span><h2>${next[0]}</h2><p>${next[1]}</p></div><button class="sb-btn primary" data-career-action="${next[2]}">${next[3]} →</button></div>
    <div class="career-metrics">${metrics.map(([icon,label,value,note,action])=>`<button data-career-action="${action}"><div class="metric-icon"><img src="/static/assets/icons/${icon}.svg" alt=""></div><div class="metric-copy"><small>${label}</small><strong>${esc(value)}</strong><span>${esc(note)}</span></div><span class="metric-arrow">›</span></button>`).join('')}</div>
    <div class="career-overview-grid"><div class="career-overview-column"><section class="agent-card career-progress-card"><div class="career-card-heading"><h3><span class="career-heading-icon">☑</span>准备进度</h3><button class="career-link" data-career-action="analysis">查看全部 →</button></div>${progress.map(([icon,title,done,note,action,target],i)=>`<div class="career-progress-row"><img src="/static/assets/icons/${icon}.svg" alt=""><strong>${title}</strong><p>${done && i===0?'已保存岗位要求，'+note:note}</p><span class="career-pill ${done?'done':i===3?'wait':''}">${done?'✓ 已完成':i===0?'待补充':i===1?'◷ 待确认':i===2?'待创建':'▶ 待练习'}</span><button class="sb-btn" data-career-action="${target}">${action}</button></div>`).join('')}</section>
    <section class="agent-card career-plan-card"><div class="career-card-heading"><h3><span class="career-heading-icon">☑</span>准备计划 ${current.plans.length?`(${current.plans.reduce((n,p)=>n+p.items.length,0)})`:''}</h3><button class="sb-btn" data-career-action="todos">打开待办</button></div>${current.plans.map(plan=>`<details open><summary>${esc(plan.title)} · ${plan.items.length} 项${plan.saved?' · 已加入待办':''}</summary><div class="agent-plan">${plan.items.map(p=>`<article><span>${plan.kind==='job'?`第 ${Number(p.day)} 天`:`第 ${Number(p.round)} 题`}</span><strong>${esc(p.title)}</strong><p>${esc(p.notes)}</p></article>`).join('')}</div><button class="sb-btn" data-career-plan="${esc(plan.id)}" data-kind="${esc(plan.kind)}">${plan.saved?'再次核对待办':'添加到待办'}</button></details>`).join('') || '<p class="agent-caption">深入准备和面试总结的计划会汇总在这里。</p><button class="sb-btn" data-career-action="analysis">开始准备</button>'}</section></div>
    <div class="career-overview-column"><section class="agent-card"><div class="career-card-heading"><h3><span class="career-heading-icon">◷</span>最近记录</h3><button class="career-link" data-career-action="interview">查看全部 →</button></div>${records.map(r=>`<button class="career-record" data-career-${r.kind}="${esc(r.id)}"><img src="/static/assets/icons/${r.kind==='interview'?'interview':'document-blue'}.svg" alt=""><div><strong>${esc(r.title)}</strong><small>${esc(r.text)}</small></div><time>${esc(recordDate(r.date))}</time></button>`).join('') || '<p class="agent-caption">准备材料、简历和面试记录会集中显示在这里。</p>'}</section>
    <section class="agent-card"><div class="career-card-heading"><h3><span class="career-heading-icon">▣</span>待补充素材</h3><button class="career-link" data-career-action="analysis">查看全部 →</button></div>${gaps.length?gaps.slice(0,3).map(g=>`<div class="career-gap-row"><img src="/static/assets/icons/resume.svg" alt=""><div>${esc(g)}</div><button class="sb-btn" data-career-action="materials">补充经历</button></div>`).join(''):'<p class="agent-caption">分析岗位后展示缺口；无需补充与职责无关的项目。</p>'}${completed.at(-1)?.report?.gaps?.slice(0,2).map(g=>`<div class="career-gap-row"><img src="/static/assets/icons/interview.svg" alt=""><div>${esc(g.topic)}：${esc(g.improvement)}</div><button class="sb-btn" data-career-action="feedback">查看建议</button></div>`).join('') || ''}</section></div></div>`;
}

function review() {
  const box = $('career-role-review'), plan = current?.plan;
  if (plan && box.dataset.plan === plan.id) return;
  box.dataset.plan = plan?.id || '';
  box.innerHTML = plan ? `${roleReview(plan,{compact:true})}<div class="career-confirm"><p>已选 <b data-role-count></b> 项 · 可随时调整</p><button id="career-confirm-resume" class="sb-btn primary">确认素材，制作岗位简历 →</button></div>` : '<div class="career-review-header"><h3>匹配与取舍</h3><span>等待分析</span></div><div class="agent-empty"><img src="/static/assets/memory-book.svg" alt="" width="100"><h3>从真实经历中找到岗位需要的素材</h3><p>点击“分析岗位与素材”，核对职责、来源和取舍建议，再制作独立岗位简历。</p></div>';
  const chosen = plan && (selections.get(plan.id) || current.selection);
  if (chosen) {
    box.querySelectorAll('[data-role-material]').forEach(el=>el.checked = chosen.selected_ids.includes(el.dataset.roleMaterial));
    const checkbox = box.querySelector('[data-role-research]'); if (checkbox) checkbox.checked = chosen.confirmed_research;
  }
  updateSelectionCount();
}

function updateSelectionCount() {
  const count = $('career-role-review').querySelectorAll('[data-role-material]:checked').length;
  $('career-role-review').querySelectorAll('[data-role-count]').forEach(el=>el.textContent=count);
}

function remember() {
  if (current?.plan && $('career-role-review').querySelector('[data-role-review]')) selections.set(current.plan.id, roleSelection($('career-role-review')));
}

async function refreshList(sync = false) {
  if (sync) await api('/sync', {});
  const result = await api('/jobs'); jobs = result.jobs; unlinked = result.unlinked_resumes;
  rail();
}

async function selectJob(id) {
  remember();
  const ticket = ++request;
  selected = id; loadingJob = true; controls();
  try {
  const row = id ? await api('/jobs/' + encodeURIComponent(id)) : null;
  if (ticket !== request) return;
  const changed = current?.id !== id;
  current = row;
  if (changed) { feedback = null; $('career-feedback').hidden = true; $('career-role-review').dataset.plan = ''; }
  setJobContext(row?.job_ids || []); setInterviewContext(row?.interview_ids || []);
  context(); versionOptions(); overview(); review(); rail(); controls();
  if (tab==='resume' && changed) openVersion($('career-resume-version').value);
  if (tab==='interview') await loadInterviewAgent();
  if (tab==='analysis') await loadJobAgent();
  } finally {if(ticket===request){loadingJob=false;controls();}}
}

async function setTab(name) {
  if (!['overview','analysis','resume','interview'].includes(name)) return;
  if (!current && ['analysis','interview'].includes(name)) { toast('先选择或新建岗位，岗位信息只需填写一次','err'); return; }
  remember(); tab = name;
  document.querySelectorAll('[data-career-tab]').forEach(b=>{b.classList.toggle('active',b.dataset.careerTab===tab);b.setAttribute('aria-current',b.dataset.careerTab===tab?'page':'false');});
  document.querySelectorAll('.career-pane').forEach(p=>p.hidden=p.id!==`career-pane-${tab}`);
  if (name==='resume') { if (!openResume || !current?.resumes.some(r=>r.id===openResume)) openVersion($('career-resume-version').value); else loadResumeView(openResume, selected, current?.input.jd || ''); }
  if (name==='analysis') { review(); await loadJobAgent(); }
  if (name==='interview') await loadInterviewAgent();
  if (name==='overview' && selected) await selectJob(selected);
}

function openVersion(id) {
  openResume = id || '';
  const empty = current && !id;
  $('career-resume-empty').hidden = !empty;
  $('resume-frame').parentElement.hidden = !!empty;
  if (empty) {controls();return;}
  if (id) $('career-resume-version').value = id;
  loadResumeView(id || '', selected, current?.input.jd || ''); controls();
  $('career-save-status').textContent = '正在打开简历…';
}

function resumeCommand(action, route = '') {
  const frame = $('resume-frame');
  if (frame.dataset.loading) {toast('简历仍在打开，请稍候','err');return;}
  if (!openResume || !frame.src || frame.parentElement.hidden) {toast('先打开或新建简历版本','err');return;}
  frame.contentWindow.postMessage({type:'pm:resume-command',action,route,resumeId:openResume},location.origin);
  document.querySelector('.career-resume-more').open = false;
}

function jobDialog(id = '', defaults = {}) {
  if (!ready || busy || loadingJob) return;
  editing = id;
  const form = $('career-job-form'); form.reset();
  const input = id ? current.input : defaults;
  for (const key of ['title','jd','direction','goal']) if (input[key] != null) form.elements[key].value = input[key];
  $('career-dialog-title').textContent = id ? '编辑本岗位' : '新建岗位';
  $('career-dialog-error').hidden = true;
  $('career-job-dialog').showModal(); form.elements.title.focus();
}

async function run(fn) {
  if (busy || loadingJob || !ready) return;
  busy = true; controls();
  try { await fn(); }
  catch (error) { toast(error.message,'err'); }
  finally { busy = false; controls(); }
}

async function analyze(research = false) {
  if (!selected) return;
  remember(); const identity = selected;
  await run(async()=>{
    const plan = await api(`/jobs/${identity}/analyze`, {research,resume_id:$('career-analysis-resume').value});
    if (identity !== selected) return;
    current.plan = plan; current.selection = null;
    context();
    $('career-role-review').dataset.plan = ''; review(); overview();
    toast('岗位与素材已分析，请核对一次取舍后生成','ok');
  });
}

async function generate() {
  if (!selected || !current?.plan) return;
  const identity = selected, selection = roleSelection($('career-role-review'));
  if (current.plan.research && !selection.confirmed_research) { toast('请先核对调查来源并确认采用岗位要求','err'); return; }
  await run(async()=>{
    await $('resume-frame').contentWindow?.pmFlushAccount?.();
    const result = await api(`/jobs/${identity}/resume`, selection);
    await refreshList();
    if (selected === identity) { await selectJob(identity); await setTab('resume'); openVersion(result.resume_id); }
    toast('岗位简历已保存为独立版本','ok');
  });
}

async function showFeedback(interviewId = '') {
  if (!current) return;
  await $('resume-frame').contentWindow?.pmFlushAccount?.();
  await selectJob(selected); await setTab('interview');
  const completed = current.interviews.filter(t=>t.status==='completed');
  if (!completed.length || !current.resumes.length) { toast('完成一场面试并关联简历后，可核对改进建议','err'); return; }
  const box = $('career-feedback'); box.hidden = false;
  box.innerHTML = `<h2>把面试反馈带回简历</h2><p class="agent-caption">选择目标版本，核对反馈并修改真实经历的表达，确认后另存新版本。</p><div class="agent-answer-options"><label>面试记录<select id="career-feedback-interview">${completed.map(t=>`<option value="${esc(t.id)}">${esc(t.created_at.slice(0,16).replace('T',' '))}${t.practice_only?' · 重答':''}</option>`).join('')}</select></label><label>需要改进的简历<select id="career-feedback-resume">${current.resumes.map(r=>`<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('')}</select></label></div><button class="sb-btn career-actions" id="career-feedback-load">加载改进建议</button><div id="career-feedback-preview"></div>`;
  $('career-feedback-interview').value = interviewId || completed.at(-1).id;
  $('career-feedback-resume').value = current.resumes.some(r=>r.id===openResume) ? openResume : current.selected_resume_id || current.resumes[0].id;
  box.scrollIntoView({behavior:'smooth',block:'start'});
}

async function loadFeedback() {
  const identity = selected, interviewId = $('career-feedback-interview').value, resumeId = $('career-feedback-resume').value;
  await run(async()=>{
    await $('resume-frame').contentWindow?.pmFlushAccount?.();
    const result = await api(`/jobs/${identity}/feedback/${encodeURIComponent(interviewId)}/${encodeURIComponent(resumeId)}`);
    if (identity !== selected) return;
    feedback = result;
    $('career-feedback-preview').innerHTML = `<p>${esc(result.note)}</p>${result.gaps.map(g=>`<article class="agent-point"><strong>第 ${Number(g.round)} 题 · ${esc(g.topic)}</strong><p>${esc(g.improvement)}</p><details><summary>查看回答依据</summary>${g.evidence.map(e=>`<blockquote>${esc(e.quote)}</blockquote><p>${esc(e.comment)}</p>`).join('')}</details></article>`).join('') || '<p>本次未发现明显薄弱维度，可结合逐题反馈继续精炼表达。</p>'}
      <label>选择要修改的表达<select id="career-feedback-field"><option value="">请选择与反馈相关的经历栏目</option>${result.fields.map((f,i)=>`<option value="${i}">${esc(f.label)}</option>`).join('')}</select></label><div id="career-feedback-editor" hidden><h4>原始表达</h4><pre id="career-feedback-before"></pre><label>核对并修改<textarea id="career-feedback-after" rows="7" maxlength="20000"></textarea></label><label class="career-check"><input type="checkbox" id="career-feedback-confirm">我已核对修改内容，全部来自真实经历</label><button id="career-feedback-save" class="sb-btn primary">确认并另存面试改进版</button></div>${!result.fields.length?'<p>这份版本暂无可修改的经历描述，请先在简历编辑器补充真实素材。</p>':''}`;
  });
}

export function initCareer() {
  $('career-resume-manage').onclick = ()=>resumeCommand('manage');
  $('career-resume-export').onclick = ()=>resumeCommand('pdf');
  $('career-role-review').addEventListener('change',updateSelectionCount);
  document.addEventListener('click',event=>{
    if (!event.target.closest('.career-picker')) $('career-picker').open=false;
    if (!event.target.closest('.career-library')) document.querySelector('.career-library').open=false;
    if (!event.target.closest('.career-resume-more')) document.querySelector('.career-resume-more').open=false;
  });
  $('career-new').onclick = ()=>jobDialog();
  $('career-refresh').onclick = ()=>loadCareer().catch(e=>toast(e.message,'err'));
  $('career-dialog-cancel').onclick = ()=>$('career-job-dialog').close();
  $('career-job-dialog').addEventListener('close', ()=>pendingSource = '');
  $('career-job-form').addEventListener('submit', async event=>{
    event.preventDefault(); const form = event.currentTarget, payload = Object.fromEntries(new FormData(form)); delete payload[''];
    const source = pendingSource;
    await run(async()=>{
      const row = await api(editing ? `/jobs/${editing}` : '/jobs', payload, editing ? 'PUT' : 'POST');
      if (source) await api(`/jobs/${row.id}/link-resume`, {resume_id:source});
      window.pmMarkClean?.(form);
      $('career-job-dialog').close(); await refreshList(); await selectJob(row.id);
      await setTab('analysis');
    });
  });
  $('career-jd-file').addEventListener('change', async event=>{
    const file = event.target.files[0]; if (!file) return;
    await run(async()=>{
      const body = new FormData(); body.append('file',file);
      const response = await fetch('/api/job-agent/extract-jd',{method:'POST',body}); const result = await response.json();
      if (!response.ok) throw new Error(result.detail || '岗位文档解析失败');
      $('career-job-form').elements.jd.value = result.text; toast('岗位文字已填入，请核对后保存','ok');
    }); event.target.value = '';
  });
  $('career-analyze').onclick = ()=>analyze(); $('career-research').onclick = ()=>analyze(true);
  $('career-resume-generate').onclick = ()=>setTab('analysis');
  $('career-resume-version').onchange = event=>openVersion(event.target.value);
  $('career-resume-blank').onclick = ()=>run(async()=>{
    const identity = selected;
    const result = await api(`/jobs/${identity}/blank-resume`,{});
    await refreshList();if(selected===identity){await selectJob(identity);openVersion(result.resume_id);}
  });
  $('career-resume-clone').onclick = ()=>run(async()=>{
    const identity = selected, source = openResume;
    await $('resume-frame').contentWindow?.pmFlushAccount?.();
    const result = await api(`/jobs/${identity}/clone-resume`,{resume_id:source});
    await refreshList(); if (selected===identity) {await selectJob(identity); openVersion(result.resume_id);}
  });
  $('interview-resume').onchange = event=>run(async()=>{const result = await api(`/jobs/${selected}/reference`,{resume_id:event.target.value});current.selected_resume_id=result.selected_resume_id;});
  $('career-prepare').onclick = ()=>run(async()=>{
    const identity = selected, task = await api(`/jobs/${identity}/prepare`,{});
    await refreshList(); if (selected===identity) {await selectJob(identity); $('career-advanced')?.setAttribute('open',''); await openJobAgent(task.id);}
  });
  $('interview-start').onclick = ()=>run(async()=>{
    const identity = selected, task = await api(`/jobs/${identity}/interview`,{rounds:Number($('career-rounds').value),resume_id:$('interview-resume').value});
    await refreshList(); if (selected===identity) {await selectJob(identity); await openInterviewAgent(task.id);}
  });
  $('view-career').addEventListener('click', async event=>{
    const button = event.target.closest('button'); if (!button || button.disabled) return;
    try {
      if (button.dataset.resumeRoute) resumeCommand('route',button.dataset.resumeRoute);
      if (button.dataset.resumeCommand) resumeCommand(button.dataset.resumeCommand);
      if (button.dataset.careerTab) await setTab(button.dataset.careerTab);
      if (button.dataset.careerJob) {$('career-picker').open=false;await selectJob(button.dataset.careerJob);}
      if (button.dataset.careerResume) await openCareer('resume',button.dataset.careerResume);
      if (button.dataset.careerInterview) {await setTab('interview'); await openInterviewAgent(button.dataset.careerInterview);}
      if (button.dataset.careerLink) await run(async()=>{await api(`/jobs/${selected}/link-resume`,{resume_id:button.dataset.careerLink});await refreshList();await selectJob(selected);});
      if (button.dataset.careerAction==='new') jobDialog();
      if (button.dataset.careerAction==='edit' && current) jobDialog(selected);
      if (button.dataset.careerAction==='materials') {await setTab('analysis');const advanced=document.querySelector('.career-advanced');advanced.open=true;advanced.scrollIntoView({block:'start',behavior:'smooth'});}
      if (button.dataset.careerAction==='skills') window.gotoLibrary('archive');
      if (button.dataset.careerAction==='goal') {jobDialog();$('career-job-form').elements.goal.focus();}
      if (['analysis','resume','interview'].includes(button.dataset.careerAction)) {
        if(!current&&button.dataset.careerAction!=='resume') {jobDialog();toast('先添加目标岗位，再为这个岗位准备面试');}
        else await setTab(button.dataset.careerAction);
      }
      if (button.dataset.careerAction==='feedback') await showFeedback();
      if (button.dataset.careerAction==='todos') window.dispatchEvent(new CustomEvent('open-agent-tool',{detail:{view:'todos'}}));
      if (button.dataset.careerPlan) await run(async()=>{
        const prefix = button.dataset.kind==='job'?'job-agent':'interview-agent';
        const response = await fetch(`/api/${prefix}/tasks/${encodeURIComponent(button.dataset.careerPlan)}/todos`,{method:'POST',headers:{'content-type':'application/json'},body:'{}'});
        const result = await response.json(); if (!response.ok) throw new Error(result.detail || '保存待办失败');
        toast('计划已加入待办，重复保存不会重复创建','ok');window.dispatchEvent(new Event('todo-changed'));await selectJob(selected);
      });
      if (button.id==='career-confirm-resume') await generate();
      if (button.id==='career-feedback-load') await loadFeedback();
      if (button.id==='career-feedback-save') await run(async()=>{
        const field = feedback?.fields[Number($('career-feedback-field').value)];
        if (!field || !feedback) return;
        await $('resume-frame').contentWindow?.pmFlushAccount?.();
        const result = await api(`/jobs/${selected}/feedback`,{...feedback,fields:undefined,gaps:undefined,note:undefined,confirmed:$('career-feedback-confirm').checked,edits:[{path:field.path,before:field.before,after:$('career-feedback-after').value}]});
        await refreshList();await selectJob(selected);await setTab('resume');openVersion(result.resume_id);toast('改进版已保存，源版本保留','ok');
      });
    } catch (error) {toast(error.message,'err');}
  });
  $('career-feedback').addEventListener('change',event=>{
    if (['career-feedback-resume','career-feedback-interview'].includes(event.target.id)) {feedback=null;$('career-feedback-preview').innerHTML='';}
    if (event.target.id==='career-feedback-field') {
      const field = event.target.value===''?null:feedback?.fields[Number(event.target.value)];
      $('career-feedback-editor').hidden = !field;
      if (field) {$('career-feedback-before').textContent=field.before;$('career-feedback-after').value=field.before;$('career-feedback-confirm').checked=false;}
    }
  });
  window.addEventListener('start-job-interview',event=>openCareer('agent',event.detail.id,'interview').catch(e=>toast(e.message,'err')));
  window.addEventListener('career-request-analysis',event=>openCareer('agent',event.detail.id,'analysis').catch(e=>toast(e.message,'err')));
  window.addEventListener('career-request-feedback',event=>showFeedback(event.detail.id).catch(e=>toast(e.message,'err')));
  window.addEventListener('career-record-changed',async()=>{
    if (!ready) return;
    const identity = selected;
    try {
      await refreshList(true);
      if (current && identity === selected) {
        const value = await api('/jobs/'+identity);
        if (identity === selected) {current=value;overview();}
      }
    } catch(error) {toast(error.message,'err');}
  });
  window.addEventListener('message',async event=>{
    const frame = $('resume-frame');
    if (event.origin!==location.origin || event.source!==frame.contentWindow) return;
    if (event.data?.type==='pm:resume-save-status' && event.data.resumeId===openResume) {
      const labels={pending:'保存中…',saved:'✓ 已自动保存',error:'保存失败 · 请重试'};
      $('career-save-status').textContent=labels[event.data.status] || '编辑后自动保存';
      $('career-save-status').classList.toggle('saved',event.data.status==='saved');
      return;
    }
    if (event.data?.type==='pm:resume-route') {
      document.querySelectorAll('[data-resume-route]').forEach(b=>b.classList.toggle('active',b.dataset.resumeRoute===event.data.route));
      return;
    }
    if (event.data?.type==='pm:resume-command-state') {
      if (event.data.busy) frame.dataset.commandBusy='true'; else delete frame.dataset.commandBusy;
      controls();return;
    }
    if (event.data?.type==='pm:resume-result' && !event.data.error) {
      $('career-save-status').textContent='编辑后自动保存';
      controls();
    }
    if (event.data?.type==='pm:resume-mutated') {
      try {
        const {jobId,resumeId,action}=event.data;
        if (action==='created'&&jobId) await api(`/jobs/${encodeURIComponent(jobId)}/link-resume`,{resume_id:resumeId});
        await refreshList();if(current)await selectJob(selected);
        if (action==='created' && (!jobId||jobId===selected)) openVersion(resumeId);
        if (action==='deleted') openVersion($('career-resume-version').value);
      } catch(error){toast(error.message,'err');}
      return;
    }
    if(event.data?.type!=='pm:career-action')return;
    if(document.body.dataset.view !== 'career') document.querySelector('.side-item[data-view="career"]').click();
    if (event.data.action==='interview') {
      await refreshList(true);
      const owner = jobs.find(j=>j.resume_ids.includes(event.data.resumeId));
      if (owner) {await selectJob(owner.id);await setTab('interview');$('interview-resume').value=event.data.resumeId;}
      else toast('请先将这份简历关联到岗位，再开始面试','err');
      return;
    }
    if (event.data.action==='analyze') {
      const rid = event.data.resumeId;
      await refreshList(true);
      const owner = jobs.find(j=>j.resume_ids.includes(rid));
      if (owner) {await selectJob(owner.id);$('career-analysis-resume').value=rid;await setTab('analysis');}
      else {pendingSource=rid;jobDialog('',{title:event.data.title || '',jd:event.data.jd || ''});}
    }
  });
  context();overview();dashboardMetrics();controls();
}

export async function loadCareer() {
  try {
    const cap = await api('/capabilities'); ready = !!cap.workspace;
    if (!ready) throw new Error(upgrade);
    $('career-notice').hidden = true;
    await refreshList(true);
    const id = jobs.some(j=>j.id===selected) ? selected : jobs[0]?.id || '';
    await selectJob(id);
  } catch (error) {ready=false;dashboardMetrics();$('career-notice').hidden=false;$('career-notice').textContent=error.message;}
  controls();
}

export async function openCareer(view = 'career', identity = '', target = '') {
  await loadCareer();
  if (!ready) return;
  const key = view==='agent'?'job_ids':view==='interview'?'interview_ids':'resume_ids';
  const owner = identity && jobs.find(j=>j[key].includes(identity) || (view==='career'&&j.id===identity));
  if (owner) await selectJob(owner.id);
  else if (identity && view==='resume') await selectJob('');
  if (view==='resume') {await setTab('resume');if (identity) openVersion(identity);}
  if (view==='agent') {await setTab(target || 'analysis');if(identity&&!target){document.querySelector('.career-advanced').open=true;await openJobAgent(identity);}}
  if (view==='interview') {await setTab('interview');if(identity)await openInterviewAgent(identity);}
  if (view==='career'&&target) await setTab(target);
}
