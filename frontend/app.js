// 个人记忆助手 · 主入口
// 顶栏视图：对话、记忆库、待办、统计、AI 热点与设置。

import { initStatusBar, initClock } from './components/status-bar.js';
import { initEventStream } from './components/event-stream.js?v=lifecycle1';
import { initChat } from './components/chat.js?v=font1';
import { initLibrary, refreshLibrary, refreshStats } from './components/memory-browser.js?v=garden1';
import { initEntryForm } from './components/memory-form.js?v=categories1';
import { initDrawer } from './components/memory-detail.js?v=categories1';
import { initSettings, loadSettingsView } from './components/settings.js?v=ai-controls1';
import { toast } from './components/ui.js';
import { initThreeBg } from "./components/three-bg.js";
import { initTodos, refreshTodos } from './components/todos.js?v=checklist1';
import { initDiet, refreshDiet } from './components/diet.js';
import { initReminders } from './components/reminders.js?v=window1';
import { initAihot, loadAihot } from './components/aihot.js?v=reference1';
import { initStats, loadStats } from './components/stats.js?v=growth1';
import { initResumeView } from './components/resume.js?v=pm54';
import { initPptView, loadPptView } from './components/ppt.js?v=academic1';
import { initJobAgent } from './components/job-agent.js?v=pm54';
import { initInterviewAgent } from './components/interview-agent.js?v=pm54';
import { initCareer, loadCareer, openCareer } from './components/career.js?v=reference1';
import { initSkillManager, loadSkillManager } from './components/skill-manager.js?v=green1';

import { initDesktop } from './components/desktop.js?v=daily1';
import { initAccountGate, initBackupAccounts } from './components/accounts.js?v=pm42';
import { initTeams, loadTeams } from './components/teams.js';
import {initHelpCenter} from './components/help-center.js';
import {initTodoAlarms} from './components/todo-alarms.js';
import {initRecycleBin} from './components/recycle-bin.js';
import {viewFromHash,routeChange,routeViews} from './components/navigation-state.js';
import {initDailyHome,loadDailyHome,noteView} from './components/daily-home.js';
import {initProactive} from './components/proactive.js';
import {initGoals,loadGoals} from './components/goals.js';
import {initRoutines,loadRoutines} from './components/routines.js';
initDesktop();
await initAccountGate();
await initTeams().catch(error=>console.error('团队空间加载失败',error));
document.body.classList.remove('account-locked');
initBackupAccounts();

initClock();
initStatusBar();
initEventStream();
initDrawer();
initSettings();
initChat();
initProactive();
initEntryForm();
initLibrary();
initThreeBg();
initReminders();
document.getElementById('shell-notifications')?.addEventListener('click',()=>{window.switchView?.('todos');window.pmCheckDailyReminders?.();});
initTodoAlarms();
initAihot();
initStats();
initTodos();
initDiet();
initResumeView();
initPptView();
initJobAgent();
initInterviewAgent();
initCareer();
initSkillManager();
initRecycleBin();
initHelpCenter();
const preferredHome=initDailyHome();
initGoals();
initRoutines();

// 跨组件刷新入口（录入表单 / 导入入库后调用）
window.refreshLibrary = refreshLibrary;


/* ---------- 视图切换（侧栏导航） ---------- */
const tabsBox = document.getElementById('view-tabs');
const viewLoads = new Map();
function loadModule(name, loader) {
  if (viewLoads.has(name)) return viewLoads.get(name);
  const view = document.getElementById(`view-${name}`);
  let notice = view.querySelector('.view-load-status');
  if (!notice) {
    notice = document.createElement('div');
    notice.className = 'view-load-status';
    const label = document.createElement('span'); label.setAttribute('role', 'status');
    const retry = document.createElement('button'); retry.type = 'button'; retry.className = 'sb-btn'; retry.textContent = '重试';
    retry.addEventListener('click', () => loadModule(name, loader));
    notice.append(label, retry); view.append(notice);
  }
  notice.hidden = false; notice.firstChild.textContent = '正在加载…'; notice.lastChild.hidden = true;
  const request = Promise.resolve().then(loader).then(ok => {
    if (ok === false) throw new Error('加载未完成');
    notice.hidden = true;
  }).catch(() => {
    notice.firstChild.textContent = '加载未完成，已保留当前编辑内容'; notice.lastChild.hidden = false;
  }).finally(() => { viewLoads.delete(name); });
  viewLoads.set(name, request);
  return request;
}

function switchView(name, id = '', preserveEdits = false, historyMode='push') {
  if (name === 'import') name = 'chat';
  let careerTarget = '';
  if (['resume','agent','interview'].includes(name)) {
    careerTarget = name; name = 'career';
  }
  if(!routeViews.has(name))return;
  if(routeChange(viewFromHash(location.hash),name,historyMode)){const url=new URL(location.href);url.hash=name;history[historyMode==='replace'?'replaceState':'pushState']({view:name},'',url);}
  document.body.dataset.view = name;
  noteView(name);
  for (const section of document.querySelectorAll('.view')) {
    section.hidden = section.id !== `view-${name}`;
  }
  const btn = tabsBox.querySelector(`.side-item[data-view="${name}"]`);
  tabsBox.querySelectorAll('.side-item').forEach(b => b.classList.toggle('active', b === btn));
  if (name === 'library') refreshLibrary();
  if (name === 'settings' && !preserveEdits) loadSettingsView();
  if (name === 'stats') loadStats();
  if (name === 'aihot') loadAihot();
  if (name === 'todos') refreshTodos();
  if (name === 'diet') refreshDiet(id);
  if (name === 'home') loadDailyHome();
  if (name === 'goals') loadGoals();
  if (name === 'routines') loadRoutines();
  if (name === 'ppt') loadModule('ppt', loadPptView);
  if (name === 'career') {
    if (careerTarget) openCareer(careerTarget, id).catch(error=>toast(error.message,'err'));
    else loadCareer();
  }
  if (name === 'skills') loadModule('skills', loadSkillManager);
  if (name === 'teams') loadModule('teams', loadTeams);
}

tabsBox.addEventListener('click', (e) => {
  const btn = e.target.closest('.side-item[data-view]');
  if (btn) switchView(btn.dataset.view);
});

window.addEventListener('popstate',()=>{const modal=document.querySelector('dialog[open]');if(modal){const cancel=new Event('cancel',{cancelable:true});if(modal.dispatchEvent(cancel))modal.close();const current=document.body.dataset.view;if(routeViews.has(current)){const url=new URL(location.href);url.hash=current;history.pushState({view:current},'',url);}return;}switchView(viewFromHash(location.hash)||preferredHome,'',true,'none');});
window.addEventListener('hashchange',()=>{const name=viewFromHash(location.hash);if(name&&document.body.dataset.view!==name)switchView(name,'',false,'none');});
switchView(viewFromHash(location.hash)||preferredHome,'',false,'replace');
window.addEventListener('open-agent-tool', async event => {
  const {view,id}=event.detail;
  if (!['resume','ppt','agent','interview','career','aihot','todos','diet'].includes(view)) return;
  switchView(view, id);
});

/* ---------- 全局事件联动 ---------- */
// 聊天里固化了新记忆 → 刷新记忆库统计
window.addEventListener('memory-consolidated', () => document.body.dataset.view==='library'?refreshLibrary():refreshStats());
window.addEventListener('todo-changed', () => refreshTodos());
// 附件/条目变化 → 刷新（由各组件自行调用 window.refreshLibrary）

// 让「查看记忆库」之类跳转更容易
window.gotoLibrary = (mode) => {
  switchView('library');
  if (mode) {
    const btn = document.getElementById(mode === 'episodes' ? 'lib-mode-episodes' : 'lib-mode-archive');
    btn?.click();
  }
};
window.switchView=switchView;
