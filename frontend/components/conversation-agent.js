import { esc, toast } from './ui.js';
import { fileResults } from './file-results.js';
import { completionLabel, deliveryAcceptance,taskChecklist,executionHint } from './delivery-acceptance.js';
import {initTaskActivity} from './task-activity.js';
import {createStreamedReply,readTaskStream} from './streamed-reply.js';
import {createAgentStartIntent} from './agent-start-intent.js';
import {preferenceUseHTML,openPreferences} from './preferences.js';
import { citationSources, initCitationSources } from './citation-sources.js';
import {initConversationHistory} from './conversation-history.js';
import {feedbackButton,initFeedback} from './agent-feedback.js';
import { roleReview, roleSelection } from './resume-role-review.js';
import {parseTimePoints,formatTimePoints} from './todo-alarms.js';
import { mdToHtml, linkMaterialTables } from './markdown.js?v=table1';
import {taskIsProducing,setAssistantActivity,outputPlaceholder} from './assistant-animation.js';

const $=id=>document.getElementById(id);
const states={running:'正在执行',waiting_approval:'等待确认',waiting_input:'需要补充',completed:'已完成',failed:'执行失败',paused:'已暂停',interrupted:'运行中断',cancelled:'已取消'};
const labels={search_memory:'检索记忆',query_ai_news:'查询AI热点',list_todos:'查询待办',create_todo:'创建待办',create_todos:'创建通知待办',write_memory:'保存记忆',prepare_resume:'准备简历草稿',commit_resume:'保存简历',export_resume:'导出简历',prepare_ppt:'准备PPT大纲',generate_ppt:'生成PPT',start_job:'求职准备',start_interview:'模拟面试',read_skill_file:'读取技能资料',run_script:'执行技能脚本',save_skill:'保存新技能'};
Object.assign(labels,{update_memory:'修改记忆',delete_memory:'删除记忆',update_todo:'修改待办',complete_todo:'完成待办',delete_todo:'删除待办',read_attachment:'读取附件',list_resumes:'查询简历'});
Object.assign(labels,{web_search:'搜索互联网',read_webpage:'读取网页',list_files:'查找文件',search_files:'检索文件内容',read_file:'读取文本',write_file:'写入文件',edit_file:'修改文件',copy_file:'复制文件',move_file:'移动文件',make_directory:'创建目录',parse_document:'解析文档',run_python:'执行 Python',run_powershell:'执行 PowerShell',date_calculate:'计算日期'});
Object.assign(labels,{search_knowledge:'查找知识',create_document:'生成文档',read_image:'识别图片与文字',list_chat_files:'查看本轮附件'});
Object.assign(labels,{priorities_counts:'查看今日重点进度',focus_counts:'统计今日专注时长',quicknotes_counts:'查看灵感速记统计',readinglist_counts:'查看稍后阅读统计',decisions_counts:'查看决策日志统计',playbooks_counts:'查看清单模板数量',timeline_counts:'查看时间轴统计',expiry_counts:'查看到期提醒数量',journal_counts:'查看复盘天数',atlas_counts:'查看图谱统计',minutes_counts:'查看会议跟进情况',roadmap_progress:'查看目标进展',filedesk_counts:'统计附件整理进度',review_progress:'查看学习进度',organizer_counts:'查看归档进度',habit_progress:'查看打卡进度',agenda_summary:'查看日程概况',weekly_summary:'查看个人周报',inbox_count:'查看待处理消息数',ledger_summary:'查询收支汇总',draft_ledger_entry:'生成记账草稿',get_diet_summary:'查询饮食记录',search_diet_foods:'查询常吃食物',draft_diet_meal:'生成饮食待确认草稿'});
const phases={planning:'规划下一步',acting:'执行工具',observing:'观察结果',waiting_approval:'等待确认',waiting_input:'等待补充',completed:'已完成'};
labels.plan_task='整理任务清单';
labels.remember_fact='自主保存长期记忆';
labels.list_goals='查询个人目标';labels.read_goal='核对目标进展与依据';
labels.search_conversation_history='检索历史原话';labels.read_conversation_message='核对完整历史消息';
let selected=null,timer=null,ready=false,skill='',skills=[],sequence=0,busy=false,renderedStatus='';
let canEditTodos=false,pendingTodo=null;
const liveTasks=new Set(),replies=new Set(),expandedProcesses=new Set();
const processDetails=new Map();
let renderedTask=null;
let appendReply=null;
let updateActivity=()=>{};
let startIntent=null,startRecovery=null,canStartReceipts=false;
function renderStartRecovery(){try{startRecovery.hidden=!startIntent?.read();}catch(error){startRecovery.hidden=false;toast(error.message,'err');}}
const streamedReplies=new Map(),streams=new Map();
const taskRuns=new Map();
function streamView(id){if(!streamedReplies.has(id))streamedReplies.set(id,createStreamedReply(appendReply,{taskId:id,runId:taskRuns.get(id)||''}));return streamedReplies.get(id);}
function rememberActive(task){try{window.pmStorage?.setItem('active-conversation-task-v1',JSON.stringify({id:task.id,runId:task.stream_run_id||''}));return true;}catch{return false;}}
function connectStream(task){
 if(streams.has(task.id)||task.status!=='running'||!liveTasks.has(task.id))return;
 const controller=new AbortController();streams.set(task.id,controller);
 readTaskStream(task.id,controller.signal,value=>{if(selected===task.id&&streams.get(task.id)===controller){streamView(task.id)({...value,final:Boolean(value.final)});if(value.final)void detail().catch(showUpdateError);}})
 .catch(error=>{if(error.name!=='AbortError'&&streamedReplies.has(task.id))streamView(task.id)({error:true});})
 .finally(()=>{if(streams.get(task.id)===controller)streams.delete(task.id);});
}
const upgrade='当前后台尚未加载 ReAct 功能，请重启后台并刷新，再检查设置中的模型是否支持工具调用。';

async function api(path,body){
 const r=await fetch('/api/conversation-agent'+path,body===undefined?{}:{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
 const j=await r.json();if(!r.ok){const error=new Error(r.status===404&&j.detail==='Not Found'?upgrade:typeof j.detail==='string'?j.detail:'请求失败，请检查输入');error.status=r.status;throw error;}return j;
}

function links(result){
 if(!result||typeof result!=='object')return '';
 if(Array.isArray(result))return result.map(links).join('');
 const download=typeof result.download==='string'&&result.download.startsWith('/api/')?`<a class="sb-btn" href="${esc(result.download)}" download>下载成品</a>`:'';
 const view=result.view&&['resume','ppt','agent','interview','aihot','todos','diet','inbox','ledger'].includes(result.view)?`<button class="sb-btn" data-agent-view="${esc(result.view)}" data-id="${esc((['diet','ledger'].includes(result.view)?result.day:'')||result.resume_id||result.job_task_id||result.interview_task_id||'')}">${result.view==='resume'?'打开已保存简历 · 编辑岗位版本':result.view==='aihot'?'查看AI热点':result.view==='todos'?'查看已创建待办':result.view==='diet'?'打开饮食记录 · 核对草稿':result.view==='ledger'?'打开智能记账':result.view==='inbox'?'打开消息中心':'打开对应功能'}</button>`:'';
 const attachments=Array.isArray(result.attachments)?result.attachments.map(a=>typeof a.file_id==='string'?`<a class="sb-btn" href="/api/attachments/${encodeURIComponent(a.file_id)}" download>${esc(a.filename)}</a>`:'').join(''):'';
 return download+view+attachments+(Array.isArray(result.outputs)?result.outputs.map(o=>typeof o.download==='string'&&o.download.startsWith('/api/')?`<a class="sb-btn" href="${esc(o.download)}" download>${esc(o.name)}</a>`:'').join(''):'');
}

function todoPreview(args,editable=false){
 const items=Array.isArray(args.items)?args.items:[args];
 return items.map((item,index)=>`<article class="agent-point agent-todo-draft" data-todo-index="${index}">${editable?`<label>待办标题<input data-todo-field="title" maxlength="180" value="${esc(item.title)}"></label><label>详细要求<textarea data-todo-field="notes" rows="4" maxlength="2000">${esc(item.notes||'')}</textarea></label><label>截止日期（可留空）<input data-todo-field="due_at" value="${esc(item.due_at||'')}" placeholder="YYYY-MM-DD 或 YYYY-MM-DDTHH:MM"></label><label>关键时间点（每行：名称 | 日期或时间）<textarea data-todo-field="time_points" rows="3">${esc(formatTimePoints(item.time_points))}</textarea></label><label>优先级<select data-todo-field="priority">${[['critical','最高'],['normal','普通'],['high','高'],['low','低']].map(([v,t])=>`<option value="${v}" ${item.priority===v?'selected':''}>${t}</option>`).join('')}</select></label><label>重复<select data-todo-field="repeat">${[['none','不重复'],['daily','每天'],['weekly','每周'],['monthly','每月']].map(([v,t])=>`<option value="${v}" ${item.repeat===v?'selected':''}>${t}</option>`).join('')}</select></label>`:`<strong>${esc(item.title)}</strong><p style="white-space:pre-wrap">${esc(item.notes||'')}</p><small>${item.due_at?'截止：'+esc(item.due_at):'未设具体截止日期'} · ${item.repeat&&item.repeat!=='none'?'周期重复':'不重复'}</small>`}</article>`).join('');
}

function newsPreview(result){
 return `<section class="agent-notice"><strong>${esc(result.title)}</strong><p>来源：AIHOT · 获取时间：${esc(result.fetched_at?new Date(result.fetched_at).toLocaleString('zh-CN'):result.queried_at||'')}</p>${(result.items||[]).map(item=>{
  const url=[item.url,item.original,item.story].find(value=>typeof value==='string'&&/^https:\/\//.test(value));
  return `<article class="agent-point"><strong>${url?`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a>`:esc(item.title)}</strong><small>${esc([item.source,item.time].filter(Boolean).join(' · '))}</small><p>${esc(item.summary||item.reason||'')}</p></article>`;
 }).join('')||'<p>本次没有匹配资讯，可换关键词查询。</p>'}${links(result)}</section>`;
}

function draftPreview(draft){
 if(draft.kind==='resume_selection')return roleReview(draft.plan);
 if(draft.kind==='ppt')return `<h3>${esc(draft.outline.title||'PPT大纲')}</h3>`+(draft.outline.slides||[]).map((s,i)=>`<article class="agent-point"><strong>${i+1}. ${esc(s.title)}</strong><p>${esc(s.core||s.need||'')}</p></article>`).join('');
 const state=draft.state,info=state.personalInfo||{};
 let html=`<h3>${esc(info.name||'简历草稿')} · ${esc(info.applicationPosition||draft.name)}</h3>`;
 for(const [key,label] of [['education','教育'],['workExperience','工作经历'],['skills','技能'],['projects','项目'],['honors','荣誉']]){
  const items=Array.isArray(state[key])?state[key]:[];
  if(!items.length)continue;
  html+=`<h4>${label}</h4>`+items.map(item=>`<article class="agent-point"><strong>${esc(item.projectName||item.company||item.school||item.skillName||item.honorName||'')}</strong><p>${esc([item.position,item.role,item.description].filter(v=>typeof v==='string'&&v).join('\n'))}</p>${Array.isArray(item.blocks)?item.blocks.map(b=>`<p>${esc(b.label||b.key||'')}：${esc(b.text||'')}</p>`).join(''):''}</article>`).join('');
 }
 if(state.pendingProjects?.length)html+=`<p>还有 ${state.pendingProjects.length} 个项目需要补充真实事实，可保存后到简历工作台完善。</p>`;
 for(const section of state.customSections||[])html+=`<h4>${esc(section.title)}</h4>`+(section.items||[]).map(item=>`<article class="agent-point"><strong>${esc(item.title)}</strong><p>${esc(item.description)}</p></article>`).join('');
 return html;
}

function approvalArguments(pending){
 const args={...pending.arguments};delete args._expected;
 if(pending.tool==='run_python')delete args.code;
 if(pending.tool==='run_powershell')delete args.command;
 return JSON.stringify(args,null,2);
}

function categoryApproval(pending){
 const proposal=pending.category_proposal,args=pending.arguments;
 return `<section class="agent-answer agent-category-approval"><h3>是否新建“${esc(proposal.name)}”分类？</h3><p>创建理由：${esc(proposal.reason)}</p><details><summary>待保存的记忆：${esc(args.title||'查看内容')}</summary><p>${esc(args.text||(args.evidence||[]).map(e=>e.quote).join('\n'))}</p></details><p>拒绝后仍会保存这条记忆，并放入“未分类”。</p><div class="agent-actions"><button class="sb-btn primary" data-agent-action="approve">同意新建并保存</button><button class="sb-btn" data-agent-action="reject">拒绝新建，存入未分类</button></div></section>`;
}

function rememberProcessDetails(){
 const region=$('chat-agent-process');
 if(!renderedTask||!region?.childElementCount)return;
 processDetails.set(renderedTask.id,new Set([...region.querySelectorAll('details[data-process-key][open]')].map(el=>el.dataset.processKey)));
}

function processHTML(task){
 const open=key=>processDetails.get(task.id)?.has(key)?' open':'';
 const observation=o=>{
  const json=JSON.stringify(o.result,null,2);
  // The server retains only the latest 20 observations; keys must survive that window sliding.
  let hash=2166136261;
  const encoded=o.tool+'\n'+json;
  for(let i=0;i<encoded.length;i++)hash=Math.imul(hash^encoded.charCodeAt(i),16777619);
  const key='result-'+(hash>>>0).toString(36);
  return `<details class="agent-point" data-process-key="${key}"${open(key)}><summary>${esc(labels[o.tool]||o.tool)} · 查看结果</summary><pre>${esc(json)}</pre><div class="agent-actions">${links(o.result)}</div></details>`;
 };
 return `<a class="sb-btn" href="/api/conversation-agent/tasks/${encodeURIComponent(task.id)}/download" download>下载执行记录</a>
 <section class="agent-notice" aria-label="当前执行进度"><strong>${esc(phases[task.phase]||states[task.status])} · 第 ${Number(task.calls||0)} 轮</strong><p>${esc([...task.events].reverse().find(e=>e.tool==='plan')?.message||'根据你的要求选择下一步行动')}</p>${task.observations.length?`<p>最近观察：${esc(labels[task.observations.at(-1).tool]||task.observations.at(-1).tool)} · ${task.observations.at(-1).result?.error?esc(task.observations.at(-1).result.error):'已取得结果'}</p>`:''}</section>
 <p class="agent-caption">${esc(task.input.text)}${task.input.skill?` · Skill：${esc(task.input.skill)}`:''} · ${task.input.permission==='automatic'?'自动完成 · 敏感操作确认':'逐次确认（旧任务）'}</p>
 ${task.safety?`<p class="agent-caption">本次预算：${Number(task.safety.steps)} / ${Number(task.safety.max_steps)} 步 · 累计运行 ${Math.round(task.safety.elapsed_seconds||0)} / ${Number(task.safety.timeout_seconds)} 秒 · 完成即停止</p>`:''}
 ${task.ai_usage?.requests?`<p class="agent-caption">模型用量：${Number(task.ai_usage.requests)} 次请求 · ${Number(task.ai_usage.tokens)} Token（含预估）；费用可在设置 → 运行诊断查看。</p>`:''}
 ${task.quality?.needs_evidence_review?'<p class="agent-caption">本次答复未标注资料来源，涉及具体事实时请核对原文。</p>':''}
 ${task.observations.map(observation).join('')}
 <details class="agent-events" data-process-key="events"${open('events')}><summary>规划 → 执行 → 观察</summary><ol>${task.events.slice(-20).map(e=>`<li><div>${esc(e.message)}${e.reason?`<small>${esc(e.reason)}</small>`:''}${e.arguments!==undefined?`<pre>${esc(JSON.stringify(e.arguments,null,2))}</pre>`:''}</div></li>`).join('')}</ol></details>`;
}

function compactProgress(task){
 const status=task.status==='running'?(phases[task.phase]||'正在执行'):completionLabel(task,states[task.status]||task.status);
 return `${status} · 已执行 ${Number(task.safety?.steps||task.calls||0)} 步`;
}

function resultActions(task){
 // These tools already display their result links in the dedicated result cards.
 const shown=new Set(['query_ai_news','create_todo','create_todos','commit_resume']);
 return [...new Set(task.observations.filter(o=>!shown.has(o.tool)).map(o=>links(o.result)).filter(Boolean))].join('');
}

function showUpdateError(error){
 const box=$('chat-agent-task');
 setAssistantActivity(box,false);
 const pendingOutput=box.querySelector('.agent-output-pending');
 if(pendingOutput)pendingOutput.textContent='进度更新暂时中断，请重试查看。';
 let notice=$('chat-agent-update-error');
 if(!notice){
  notice=document.createElement('div');notice.id='chat-agent-update-error';notice.className='agent-notice agent-update-error';
  const text=document.createElement('span');text.setAttribute('role','alert');
  const retry=document.createElement('button');retry.type='button';retry.className='sb-btn';retry.textContent='重试更新';
  retry.addEventListener('click',()=>detail().catch(showUpdateError));notice.append(text,retry);box.append(notice);
 }
 notice.firstChild.textContent='进度更新失败，已保留当前画面：'+error.message;
}

function render(task){
 const naming=task.file_naming;
 if(naming?.entries?.length&&task.status!=='running'&&liveTasks.has(task.id)){
  window.dispatchEvent(new CustomEvent('chat-file-names',{detail:naming.entries}));
 }
 const box=$('chat-agent-task'),pending=task.status==='waiting_approval'?task.pending:null;
 const sameTask=renderedTask?.id===task.id, scroller=box.closest('.task-activity-content');
 const scrollTop=sameTask&&expandedProcesses.has(task.id)?scroller?.scrollTop:null;
 const preferenceOpen=sameTask&&box.querySelector('.preference-use')?.open;
 const focused=document.activeElement;
 const focusKey=box.contains(focused)?focused.closest('[data-process-key]')?.dataset.processKey:null;
 const focusToggle=box.contains(focused)&&focused.hasAttribute('data-agent-process');
 renderedStatus=task.status;
 pendingTodo=pending&&canEditTodos&&['create_todo','create_todos'].includes(pending.tool)?{id:task.id,tool:pending.tool,args:JSON.parse(JSON.stringify(pending.arguments))}:null;
 const resumable=['waiting_input','failed','paused','interrupted'].includes(task.status);
 const processExpanded=expandedProcesses.has(task.id);
 rememberProcessDetails();
 renderedTask=task;
 box.hidden=false;
 updateActivity(task);
 setAssistantActivity(box,taskIsProducing(task));
 box.innerHTML=`<div class="agent-section-heading agent-process-heading"><strong>智能助手 · ${esc(completionLabel(task,states[task.status]||task.status))}</strong><div class="agent-actions">${['running','waiting_approval','waiting_input'].includes(task.status)?'<button type="button" class="sb-btn" data-agent-action="cancel">停止执行</button>':''}${feedbackButton(task)}<button type="button" class="sb-btn" data-agent-process="${esc(task.id)}" aria-expanded="${processExpanded}" aria-controls="chat-agent-process">${processExpanded?'收起过程':'展开过程'}</button></div></div>
 <p class="agent-caption agent-compact-progress" role="status">${esc(compactProgress(task))}</p>
 ${task.phase==='naming'?`<p class="agent-caption" role="status">正在核对附件名称 · ${Number(naming?.done||0)} / ${Number(naming?.total||0)}，原件已保存</p>`:''}
 ${naming?.entries?.length&&task.status!=='running'?`<p class="agent-caption">已整理 ${Number(naming.renamed??0)} 个文件名${naming.review?'，另有 '+Number(naming.review)+' 个可在消息附件旁核对名称':''}。可随时改名或恢复原名。</p>`:''}
 <div id="chat-agent-process" role="region" aria-label="详细执行过程" ${processExpanded?'':'hidden'}>${processExpanded?processHTML(task):''}</div>
 ${fileResults(task)}
 ${task.reasoning&&!liveTasks.has(task.id)?`<details class="reply-thinking"><summary>思考过程</summary><div class="reply-reasoning">${esc(task.reasoning)}</div></details>`:''}
 ${task.error?`<p class="agent-notice" role="alert">${esc(task.error)}</p>`:''}
 ${task.reply&&!replies.has(task.id)?`<div class="agent-reply">${mdToHtml(task.reply)}</div>`:!replies.has(task.id)?`<div class="agent-reply agent-output-pending" role="status">${esc(outputPlaceholder(task))}</div>`:''}
 ${Object.values(task.web_sources||{}).length?`<section class="agent-sources"><strong>网络来源</strong><ul>${Object.values(task.web_sources).filter(s=>/^https?:\/\//i.test(s.url)).map(s=>`<li><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}</a> <small>${s.page_fetched?'已读取正文':'搜索摘要'}</small></li>`).join('')}</ul></section>`:''}
 ${task.observations.filter(o=>o.tool==='search_knowledge'&&o.result?.items?.length).map(o=>`<details class="agent-sources"><summary>个人知识来源 · ${o.result.items.length} 项</summary>${o.result.items.map(s=>`<p>${esc(s.source_label)}：${esc(s.title||s.text?.slice(0,80)||s.id)}</p>`).join('')}</details>`).join('')}
 ${deliveryAcceptance(task)}
 ${preferenceUseHTML(task)}
 ${executionHint(task)}
 ${taskChecklist(task)}
 ${(task.evidence_conflicts||[]).length?`<section class="agent-notice"><strong>资料存在不同说法，请核对适用版本</strong>${task.evidence_conflicts.map(c=>`<p>${esc(c.entity)} · ${esc(c.field)}</p><ul>${c.sources.map(s=>`<li>${esc(s.filename)}：${esc(s.value)}</li>`).join('')}</ul>`).join('')}</section>`:''}
 ${citationSources(task)}
 <div class="agent-actions agent-result-actions">${resultActions(task)}</div>
 ${task.observations.filter(o=>o.tool==='query_ai_news'&&o.result?.items).map(o=>newsPreview(o.result)).join('')}
 ${task.observations.filter(o=>o.tool==='remember_fact'&&o.result?.memory_id&&!o.result.deduplicated).map(o=>`<section class="agent-notice"><strong>已记住：${esc(o.result.title)}</strong><p>${o.result.merged?'已补充到同主题记忆':'已写入长期记忆'} · ${Math.round(o.result.confidence*100)}% 来源支持度${o.result.conflict_pending?' · 有不同说法待核对':''}</p><button class="sb-btn" data-memory-graph="${esc(o.result.memory_id)}">查看记忆与来源</button></section>`).join('')}
 ${task.observations.filter(o=>['create_todo','create_todos'].includes(o.tool)&&(o.result?.todo_ids||o.result?.todo_id)).map(o=>`<section class="agent-notice"><strong>已保存 ${(o.result.todo_ids||[o.result.todo_id]).length} 项待办</strong>${todoPreview(o.result)}${links(o.result)}</section>`).join('')}
 ${task.observations.filter(o=>o.tool==='commit_resume'&&o.result?.resume_id).map(o=>`<section class="agent-notice"><p>独立岗位版本已保存到当前账号的 AI 简历，可继续调整板块与内容。</p>${links(o.result)}</section>`).join('')}
 ${task.tool_progress?`<p class="agent-notice">${esc(task.tool_progress.message)} · ${Number(task.tool_progress.pct||0)}%</p>`:''}
 ${pending ? pending.category_proposal ? categoryApproval(pending) : `<section class="agent-answer"><h3>确认${esc(labels[pending.tool]||pending.tool)}</h3><p>${esc(pending.reason)}</p>${pending.review_reason?`<p class="agent-notice">${esc(pending.review_reason)}</p>`:''}${pending.requires_edit?`<div class="agent-notice"><strong>草稿尚未创建，请先修正以下字段</strong><ul>${(pending.validation_errors||[]).map(e=>`<li>${esc(e.field)}：${esc(e.hint)}</li>`).join('')}</ul><p>展开执行过程可查看原始通知；确认时将重新校验全部字段。</p></div>`:''}${pending.target?`<p>当前内容：${esc(pending.target.title||pending.target.text||'')}</p>`:''}${['create_todo','create_todos'].includes(pending.tool)?`<p>核对下面的待办；活动开始时间与报名截止时间分别保留，没有明确截止日期可留空。</p>${pending.arguments.attach_current_files?`<p>本次附件将关联到这些待办：${esc(task.input.attachments?.map(a=>a.filename).join('、')||'未附文件')}</p>`:''}${todoPreview(pending.arguments,canEditTodos)}`:`${pending.category_proposal ? `<article class="agent-point"><strong>${esc(pending.arguments.title || '待保存的记忆')}</strong><p>${esc(pending.arguments.text || (pending.arguments.evidence || []).map(e => e.quote).join('\n'))}</p></article>` : `<pre>${esc(approvalArguments(pending))}</pre>`}`}
 ${pending.preview?`<div class="agent-change-preview"><strong>${esc(pending.preview.path)}${pending.preview.destination?` → ${esc(pending.preview.destination)}`:''}</strong>${pending.preview.diff!==undefined?`<pre>${esc(pending.preview.diff||'内容没有变化')}</pre>${pending.preview.diff_truncated?'<p>差异较长，完整待写内容见上方参数。</p>':''}`:''}<p>执行前会核对文件是否变化；变化后需要重新确认。</p></div>`:''}
 ${['run_python','run_powershell'].includes(pending.tool)?`<p>本次工作目录：${esc(pending.arguments.cwd||'任务输出目录')} · 单次上限 ${Number(pending.arguments.timeout)} 秒</p><pre>${esc(pending.arguments.code||pending.arguments.command)}</pre><p>代码使用当前系统用户权限，可联网及访问授权目录之外的文件；请核对完整内容后确认本次执行。</p>`:''}
 ${pending.tool==='run_script'?`<p>脚本使用当前系统用户权限，可联网、安装依赖及访问项目之外的文件；此确认只针对本次脚本和参数。</p><p>任务技能版本：${esc(task.skill_info?.revision?.slice(0,12)||'')} <a class="sb-btn" href="/api/conversation-agent/tasks/${encodeURIComponent(task.id)}/skill-file?path=${encodeURIComponent(pending.arguments.path)}" download>查看本次脚本</a></p>`:''}
 ${task.draft?`${draftPreview(task.draft)}${task.draft.kind==='resume_selection'?'':`<details class="agent-sources"><summary>展开编辑草稿</summary><label>${task.draft.kind==='ppt'?'编辑大纲':'编辑简历草稿'}<textarea id="chat-agent-draft" rows="10">${esc(JSON.stringify(task.draft.kind==='ppt'?{outline:task.draft.outline}:{state:task.draft.state},null,2))}</textarea></label></details>`}`:''}

 <div class="agent-actions"><button class="sb-btn primary" data-agent-action="approve">确认并执行</button><button class="sb-btn" data-agent-action="reject">拒绝本次操作</button></div></section>`:''}
 ${resumable?`<form id="chat-agent-answer"><label>${task.question?esc(task.question):'补充要求或检查记录后继续'}<textarea name="answer" rows="3" maxlength="16000" ${task.status==='waiting_input'?'required':''}></textarea></label><button class="sb-btn" type="submit">继续任务</button></form>`:''}`;
 if(!sameTask&&scroller)scroller.scrollTop=0;
 if(pending?.category_proposal)requestAnimationFrame(()=>box.querySelector('.agent-category-approval')?.scrollIntoView({block:'nearest',behavior:'instant'}));
 void linkMaterialTables(box);
 box.querySelectorAll('button').forEach(b=>b.disabled=busy);
 box.querySelectorAll('[data-memory-graph]').forEach(b=>b.onclick=()=>window.openMemoryGraph?.(b.dataset.memoryGraph));
 box.querySelector('[data-open-preferences]')?.addEventListener('click',openPreferences);
 if(preferenceOpen&&box.querySelector('.preference-use'))box.querySelector('.preference-use').open=true;
 $('chat-agent-answer')?.addEventListener('submit',e=>{e.preventDefault();action('continue',Object.fromEntries(new FormData(e.currentTarget)));});
 if(sameTask){
  if(focusToggle)box.querySelector('[data-agent-process]')?.focus({preventScroll:true});
  else if(focusKey)box.querySelector(`[data-process-key="${focusKey}"]>summary`)?.focus({preventScroll:true});
  if(scrollTop!==null&&scroller)scroller.scrollTop=scrollTop;
 }
}

async function history(){
 const data=await api('/tasks');const previous=selected;
 $('chat-agent-history').innerHTML='<option value="">选择执行记录</option>'+data.tasks.map(t=>`<option value="${esc(t.id)}">${esc(states[t.status]||t.status)} · ${esc(t.input.text.slice(0,30))}</option>`).join('');
 if(previous)$('chat-agent-history').value=previous;
 return data.tasks;
}

function showReceipt(bubble,task){
 const saved=task.chat_record;
 if(!bubble||!saved?.undoable||bubble.querySelector('.chat-receipt'))return;
 const line=document.createElement('div'),label=document.createElement('span'),button=document.createElement('button');
 line.className='chat-receipt';label.setAttribute('role','status');
 button.type='button';button.className='sb-btn';button.textContent=saved.duplicate_removed?'撤销删除':saved.correction?'撤销本次更正':'撤销本次记录';
 function update(undone){
  if(saved.duplicate_removed)label.textContent=undone?'已恢复原支出':'已移除重复支出';
  else if(saved.correction)label.textContent=undone?'已恢复更正前的记录':saved.scopes.length>1?'饮食和支出已同步更正':'已更正';
  else label.textContent=undone?'本次记录已撤销':saved.scopes.length>1?'饮食和收支已同步保存':'已保存';
  button.hidden=undone;
 }
 button.addEventListener('click',async()=>{
  button.disabled=true;
  try{
   await api('/tasks/'+encodeURIComponent(task.id)+'/undo-record',{});
   saved.undone=true;update(true);
   window.dispatchEvent(new Event('personal-message-saved'));
  }catch(error){toast(error.message,'err');button.disabled=false;}
 });
 update(Boolean(saved.undone));
 line.append(label,button);bubble.append(line);
}

async function detail(force=false){
 clearTimeout(timer);if(!selected)return;
 const id=selected,ticket=++sequence;
 let task;
 try{task=await api('/tasks/'+encodeURIComponent(id));}
 catch(error){if(id!==selected||ticket!==sequence)return;throw error;}
 if(id!==selected||ticket!==sequence)return;
 const runId=task.stream_run_id||'';
 if(taskRuns.has(id)&&taskRuns.get(id)!==runId){streams.get(id)?.abort();streams.delete(id);streamedReplies.delete(id);replies.delete(id);}
 taskRuns.set(id,runId);
 if(liveTasks.has(id))rememberActive(task);
 connectStream(task);
 $('chat-agent-update-error')?.remove();
 if(renderedTask?.id===task.id)renderedTask=task;
 if(task.status==='completed'&&task.reply&&liveTasks.has(id)&&!replies.has(id)){
  replies.add(id);const row=streamView(id)({answer:task.reply,reasoning:task.reasoning||'',status:task.status,final:true});streams.get(id)?.abort();
  if(task.chat_record?.undoable){
   showReceipt(row.querySelector('.bubble'),task);
   window.dispatchEvent(new Event('personal-message-saved'));
   const log=row.closest('.chat-main');
   if(log&&log.scrollHeight-log.scrollTop-log.clientHeight<130)log.scrollTop=log.scrollHeight;
  }
  window.dispatchEvent(new Event('todo-changed'));
  window.dispatchEvent(new CustomEvent('memory-consolidated',{detail:{}}));
 }
 if(task.status!=='running'&&streamedReplies.has(id)&&!replies.has(id))streamView(id)({answer:task.reply||'',reasoning:task.reasoning||'',status:task.status,final:true});
 if(force||task.status!==renderedStatus||!$('chat-agent-answer')&&!$('chat-agent-draft')&&!$('chat-agent-task').querySelector('.agent-answer [data-todo-field], [data-role-review]')||task.status==='running')render(task);
 if(!liveTasks.has(id))showReceipt($('chat-agent-task').querySelector('.agent-reply'),task);
 if(task.status==='running')timer=setTimeout(()=>detail().catch(showUpdateError),1400);else await history();
}

async function action(name,payload={}){
 if(busy||!selected)return;
 if(name==='continue'){liveTasks.add(selected);replies.delete(selected);streamedReplies.delete(selected);streams.get(selected)?.abort();streams.delete(selected);}
 busy=true;$('chat-agent-task').querySelectorAll('button').forEach(b=>b.disabled=true);
 try{
  if(name==='approve'||name==='reject'){
   payload={approve:name==='approve'};
   if(name==='approve'&&pendingTodo?.id===selected){
    const args=JSON.parse(JSON.stringify(pendingTodo.args));
    const entries=Array.isArray(args.items)?args.items:[args];
    $('chat-agent-task').querySelectorAll('.agent-answer [data-todo-index]').forEach(row=>{
     const item=entries[Number(row.dataset.todoIndex)];
     row.querySelectorAll('[data-todo-field]').forEach(input=>{if(input.dataset.todoField==='priority'&&input.value!==item.priority)item.priority_mode='manual';item[input.dataset.todoField]=input.dataset.todoField==='time_points'?parseTimePoints(input.value,Array.isArray(item.time_points)?item.time_points:[]):input.dataset.todoField==='due_at'?(input.value.trim()||null):input.value;});
    });
    payload.arguments=args;
   }
   if(name==='approve'&&$('chat-agent-draft'))payload.draft=JSON.parse($('chat-agent-draft').value);
   if(name==='approve'&&$('chat-agent-task').querySelector('[data-role-review]'))payload.draft=roleSelection($('chat-agent-task'));
   name='approve';
  }
  await api(`/tasks/${encodeURIComponent(selected)}/${name}`,payload);await detail(true);
  window.dispatchEvent(new Event('todo-changed'));
  window.dispatchEvent(new CustomEvent('memory-consolidated',{detail:{}}));
 }catch(e){toast(e instanceof SyntaxError?'草稿JSON格式无效，请检查后再确认':e.message,'err');}
 finally{busy=false;$('chat-agent-task').querySelectorAll('button').forEach(b=>b.disabled=false);}
}

async function loadSkills(){
 const response=await fetch('/api/skills');if(!response.ok)throw new Error(upgrade);
 skills=(await response.json()).skills;
 if(skill&&!skills.some(s=>s.name===skill&&s.enabled)){skill='';$('chat-skill-selected').textContent='未选择 Skill';}
}

async function showTools(){
 const data=await api('/tools');
 $('chat-tool-project').value=data.directories.project_directory;
 $('chat-tool-roots').value=data.directories.allowed_directories.join('\n');
 $('chat-tool-saved').textContent='';
 $('chat-tool-catalog').innerHTML=`<h3>可调用工具 · ${data.tools.length} 项</h3>`+data.tools.map(tool=>`<details class="agent-point"><summary><strong>${esc(labels[tool.name]||tool.name)}</strong> · ${esc(tool.automatic?'自动执行（联网涉及隐私时确认）':data.permission_levels[tool.permission])}</summary><p>${esc(tool.description)}</p><small>${esc(tool.name)}</small><pre>${esc(JSON.stringify(tool.parameters,null,2))}</pre></details>`).join('');
 $('chat-tool-dialog').showModal();
}

function picker(input){
 const box=$('chat-skill-picker');const match=input.value.match(/^\/([\w-]*)\s*$/);
 if(!match){box.hidden=true;return;}
 const filtered=skills.filter(s=>s.name.toLowerCase().includes(match[1].toLowerCase()));
 box.hidden=false;
 box.innerHTML=filtered.map(s=>`<button type="button" data-skill="${esc(s.name)}" ${s.enabled?'':'disabled'}><strong>/${esc(s.name)}</strong><span>${esc(s.description)}${s.enabled?'':' · 已停用'}</span></button>`).join('')||'<p>还没有匹配的 Skill，请在「Skill 管理」中创建或导入。</p>';
}

export function initConversationAgent({input,button,appendMsg,historyReady=Promise.resolve()}){
 updateActivity=initTaskActivity();
 startIntent=createAgentStartIntent(window.pmStorage);
 startRecovery=document.createElement('span');startRecovery.className='agent-start-recovery';startRecovery.hidden=true;
 startRecovery.innerHTML='<button class="sb-btn" type="button" data-start-check>核对上次启动</button><button class="sb-btn" type="button" data-start-forget>移除提示</button>';
 $('chat-agent-history').after(startRecovery);
 startRecovery.querySelector('[data-start-check]').onclick=async event=>{
  const b=event.currentTarget;if(b.disabled)return;b.disabled=true;
  try{const pending=startIntent.read();if(!pending)return;
   let task;
   try{task=await api('/requests/'+encodeURIComponent(pending.id));}
   catch(error){if(error.status!==404)throw error;if(!window.confirm('尚未查到原任务。是否用原标识重试原内容？不会提交当前输入框中修改后的内容。'))return;task=await api('/tasks',{...pending.payload,request_id:pending.id});}
   liveTasks.add(task.id);selected=task.id;if(!startIntent.confirm(()=>rememberActive(task)))toast('任务已找到，但本机恢复标识未写入，请保留核对提示','warn');renderStartRecovery();await detail(true);await history();toast('已核对原任务，没有另建任务','ok');
  }catch(error){toast('启动结果待核对：'+error.message,'err');}finally{b.disabled=false;}
 };
 startRecovery.querySelector('[data-start-forget]').onclick=()=>{if(window.confirm('请先核对任务列表。移除此提示不会停止或删除任何任务，也不会重试原请求，确定移除吗？')){startIntent.clear();renderStartRecovery();}};
 renderStartRecovery();
 window.addEventListener('pm-open-task',async event=>{if(!event.detail?.id)return;selected=event.detail.id;try{await detail(true);}catch(error){toast(error.message,'err');}});
 appendReply=appendMsg;
 initCitationSources($('chat-agent-task'));
 initConversationHistory($('chat-agent-tools'));
 initFeedback($('chat-agent-task'));
 const toggle=$('chat-agent-mode');
 const hint=()=>{$('chat-mode-hint').textContent=ready?'自动执行 · 联网搜索 · 查找知识 · 文档处理':'正在检查智能助手能力';};
 toggle.addEventListener('change',hint);
 async function initialize(){
  let capabilityChanged=false;
  try{
   const previous=canEditTodos,capabilities=await api('/capabilities');
   if(capabilities.strategy!=='react'||!capabilities.automatic_workflow)throw new Error(upgrade);
   canEditTodos=Boolean(capabilities.version>=2&&capabilities.tools?.includes('create_todos'));
   canStartReceipts=capabilities.start_receipts===1;
   capabilityChanged=previous!==canEditTodos;
   $('chat-tools-upgrade').hidden=canEditTodos&&capabilities.tools?.includes('query_ai_news');
   ready=true;toggle.disabled=true;toggle.checked=true;$('chat-agent-unavailable').hidden=true;
   await loadSkills();const tasks=await history();
   await historyReady;
   if(!selected){
    let saved;try{saved=JSON.parse(window.pmStorage?.getItem('active-conversation-task-v1')||'null');}catch{}
    const restore=tasks.find(t=>t.id===saved?.id)||tasks.find(t=>t.status==='running');
    if(restore){selected=restore.id;liveTasks.add(restore.id);}else if(tasks.length)selected=tasks[0].id;
   }
  }catch(e){
   ready=false;toggle.checked=false;toggle.disabled=true;$('chat-agent-unavailable').hidden=false;$('chat-agent-unavailable').textContent=upgrade;
   hint();return;
  }
  // Valid capabilities stay valid when only the current progress request fails.
  // Keep the task and its explicit retry instead of reporting a missing backend.
  $('chat-agent-history').value=selected||'';
  try{await detail(capabilityChanged);}catch(error){showUpdateError(error);}
  hint();
 }
 void initialize();
 input.addEventListener('input',()=>picker(input));
 input.addEventListener('focus',()=>{loadSkills().then(()=>picker(input)).catch(()=>{});});
 input.addEventListener('keydown',e=>{
  const pickerBox=$('chat-skill-picker');if(pickerBox.hidden)return;
  if(e.key==='Escape'){pickerBox.hidden=true;e.preventDefault();}
  if(e.key==='ArrowDown'){pickerBox.querySelector('button:not(:disabled)')?.focus();e.preventDefault();}
  if(e.key==='Enter'){e.preventDefault();pickerBox.querySelector('button:not(:disabled)')?.click();}
 });
 $('chat-skill-picker').addEventListener('keydown',e=>{
  const buttons=[...e.currentTarget.querySelectorAll('button:not(:disabled)')],index=buttons.indexOf(document.activeElement);
  if(['ArrowDown','ArrowUp'].includes(e.key)){buttons[(index+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length]?.focus();e.preventDefault();}
  if(e.key==='Escape'){e.currentTarget.hidden=true;input.focus();}
 });
 $('chat-skill-picker').addEventListener('click',e=>{
  const b=e.target.closest('[data-skill]');if(!b||b.disabled)return;
  skill=b.dataset.skill;toggle.checked=true;hint();$('chat-skill-selected').textContent='/'+skill;input.value='';$('chat-skill-picker').hidden=true;input.focus();
 });
 $('chat-skill-clear').addEventListener('click',()=>{skill='';$('chat-skill-selected').textContent='未选择 Skill';});
 $('chat-agent-history').addEventListener('change',e=>{selected=e.target.value;if(!selected){clearTimeout(timer);sequence++;$('chat-agent-task').hidden=true;updateActivity(null);return;}detail(true).catch(e=>toast(e.message,'err'));});
 $('chat-agent-refresh').addEventListener('click',initialize);
 $('chat-agent-tools').addEventListener('click',()=>showTools().catch(e=>toast(e.message,'err')));
 $('chat-tool-close').addEventListener('click',()=>$('chat-tool-dialog').close());
 $('chat-tool-directories').addEventListener('submit',async e=>{
  e.preventDefault();const button=e.currentTarget.querySelector('button');button.disabled=true;
  try{const data=await api('/tool-directories',{allowed_directories:$('chat-tool-roots').value.split('\n').map(s=>s.trim()).filter(Boolean)});$('chat-tool-roots').value=data.allowed_directories.join('\n');window.pmMarkClean?.($('chat-tool-directories'));$('chat-tool-saved').textContent='目录授权已保存，下次工具调用生效';}
  catch(error){toast(error.message,'err');}finally{button.disabled=false;}
 });
 $('chat-agent-task').addEventListener('click',e=>{
  const process=e.target.closest('[data-agent-process]');
  if(process){
   const expanded=process.getAttribute('aria-expanded')!=='true';
   rememberProcessDetails();
   if(expanded)expandedProcesses.add(process.dataset.agentProcess);else expandedProcesses.delete(process.dataset.agentProcess);
   const region=$('chat-agent-process');
   if(expanded&&renderedTask?.id===process.dataset.agentProcess)region.innerHTML=processHTML(renderedTask);else region.replaceChildren();
   region.hidden=!expanded;process.setAttribute('aria-expanded',String(expanded));process.textContent=expanded?'收起过程':'展开过程';return;
  }
  const view=e.target.closest('[data-agent-view]');if(view){window.dispatchEvent(new CustomEvent('open-agent-tool',{detail:{view:view.dataset.agentView,id:view.dataset.id}}));return;}
  const b=e.target.closest('[data-agent-action]');if(b)action(b.dataset.agentAction);
 });
 return {
  enabled:()=>true,
  async reset(){
   if(ready){const rows=await api('/tasks');if(rows.tasks.some(t=>t.status==='running')){toast('助手仍在执行，请等待完成后再开始新对话','warn');return false;}}
   clearTimeout(timer);sequence++;streams.forEach(c=>c.abort());streams.clear();try{window.pmStorage?.removeItem('active-conversation-task-v1');}catch{}selected=null;skill='';$('chat-agent-task').hidden=true;updateActivity(null);$('chat-agent-history').value='';$('chat-skill-picker').hidden=true;$('chat-skill-selected').textContent='未选择 Skill';return true;
  },
  async send(text,attachments){
   if(busy)return false;
   if(!ready){toast('ReAct 后台尚未就绪，请点击「检查后台」；模型需在设置中支持工具调用','warn');return false;}
   busy=true;button.disabled=input.disabled=true;
   try{
    const current=selected?await api('/tasks/'+encodeURIComponent(selected)):null;
    let task;
    if(current&&['waiting_input','failed','paused','interrupted'].includes(current.status)&&!attachments.length&&(current.input.team_space||'')===(window.pmTeamSpace||'')){
     appendMsg('user',text,false,attachments);
     task=await api(`/tasks/${encodeURIComponent(selected)}/continue`,{answer:text});
    }else{
     if(current&&['running','waiting_approval'].includes(current.status))throw new Error(current.status==='waiting_approval'?'请先确认或拒绝当前操作':'当前任务仍在执行');
     if(!canStartReceipts)throw Error('当前后台尚未支持启动恢复，请重启新版后台后再发送');
     const payload={text,attachments,skill,permission:'automatic',team_space:window.pmTeamSpace||''};
     const pending=startIntent.prepare(payload);renderStartRecovery();
     if(!document.querySelector(`[data-start-id="${CSS.escape(pending.id)}"]`)){const node=appendMsg('user',text,false,attachments);node.dataset.startId=pending.id;}
     task=await api('/tasks',{...payload,request_id:pending.id});
     if(!startIntent.confirm(()=>rememberActive(task)))toast('任务已启动，但本机恢复标识未写入，请保留核对提示','warn');renderStartRecovery();
    }
    liveTasks.add(task.id);replies.delete(task.id);streamedReplies.delete(task.id);streams.get(task.id)?.abort();streams.delete(task.id);selected=task.id;await detail(true);await history();return true;
   }catch(e){renderStartRecovery();appendMsg('assistant','启动结果待核对：'+e.message);return false;}
   finally{busy=false;button.disabled=input.disabled=false;$('chat-agent-task').querySelectorAll('button').forEach(b=>b.disabled=false);}
  },
 };
}
