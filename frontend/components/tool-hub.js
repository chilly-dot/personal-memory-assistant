import {esc} from './ui.js';
import {updateActivity,renderActivity} from './activity-center.js';
import {workspaces, meetingText, groups, defaults, destinations, bundles, activeNav, matchesTool} from './tool-map.js';

let layout={classic:false,pinned:[]}, tools=new Map(), handlers, modal, group='', active='chat';
const byId=id=>document.getElementById(id);
const icon=name=>`<img src="/static/assets/icons/${name}.svg" alt="">`;
const label=id=>groups.find(g=>g.id===id)?.name||tools.get(id)?.name||'工具';
const optional=id=>bundles[id]?.some(k=>tools.get(k)?.enabled);
export function selectedTab(id){return activeNav(id,layout);}
function sections(area,id){
  const nav=byId('workspace-sections');
  if(!nav)return;
  const rows=!layout.classic&&workspaces[area];
  nav.hidden=!rows;
  if(!rows)return;
  nav.setAttribute('aria-label',label(area)+'分区');
  const current=rows.findIndex(([,ids])=>ids.includes(id));
  nav.innerHTML=rows.map(([name,ids],i)=>`<button type="button" data-part="${i}" aria-current="${i===current?'page':'false'}" ${ids.length>1?'aria-haspopup="dialog"':''}>${name}${ids.length>1?' ▾':''}</button>`).join('')+
    `<select aria-label="切换${label(area)}分区"><option value="" hidden>${rows[current]?.[0]||"分区"}</option>${rows.map(([name],i)=>`<option value="${i}">${name}</option>`).join('')}</select>`;
  function go(index){
    const [title,ids]=rows[index];
    if(ids[0]==='reviewWeek')return openReview();
    if(ids.length===1)window.switchView(ids[0]);
    else openTools(area,{title,ids});
  }
  nav.onclick=e=>{if(e.target.dataset.part)go(e.target.dataset.part);};
  nav.onchange=e=>{const index=e.target.value;e.target.selectedIndex=0;if(index!=='')go(index);};
}
export function setToolContext(id){
  active=id;
  const area=destinations[id]?.group;
  const button=byId('context-tools');
  if(!button)return;
  groupLabel(button,area);
  sections(area,id);
  if(id==='chat'&&meetingText(byId('chat-input')?.value||'')){
    button.textContent='整理纪要';
    button.setAttribute('aria-label','将输入的文字带入会议纪要');
  }
  const current=selectedTab(id);
  for(const b of document.querySelectorAll('#view-tabs .side-item')){
    const on=b.dataset.view===current&&!b.hidden;
    b.classList.toggle('active',on);
    if(on)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
  }
}
function groupLabel(button,area){
  button.hidden=layout.classic||!area;
  if(!button.hidden){
    const title=area==='life'?'生活管理':area==='messages'?'消息中心':area==='professional'?'专业工具':
      ({library:'记忆工具',chat:'对话工具',todos:'任务工具',stats:'统计工具'})[area];
    button.textContent=title+' ▾';
    button.setAttribute('aria-label','打开'+title);
  }
}
export function syncHub(plugins,nav,official){
  layout=nav;
  tools=new Map(Object.entries(defaults).map(([id,[name,description]])=>[id,{id,name,description,enabled:true}]));
  for(const p of plugins)tools.set(p.id,{...p,short:official[p.id]?.nav,icon:official[p.id]?.icon});
  for(const b of document.querySelectorAll('#view-tabs [data-plugin-nav]')){
    const id=b.dataset.view;
    b.hidden=layout.classic?!!tools.get(id)?.hidden:!layout.pinned.includes(id);
  }
  const life=byId('life-nav');
  life.hidden=layout.classic||!layout.pinned.includes('life')||!optional('life');
  const bell=byId('shell-notifications');
  bell.title=layout.classic?'查看待办提醒':'消息中心与待办提醒';
  bell.setAttribute('aria-label',bell.title);
  updateActivity(tools,layout.classic);
  setToolContext(document.body.dataset.view);
  if(modal?.open)draw();
}
let subsection=null;
function draw(){
  const term=modal.querySelector('input').value;
  const sections=[...groups];
  const custom=[...tools.values()].filter(p=>p.id.startsWith('ext-')).map(p=>p.id);
  if(custom.length)sections.push({id:'custom',name:'自定义',icon:'tasks',sections:[['自定义清单',custom]]});
  const items=sections.filter(g=>!group||group===g.id).map(g=>g.sections.map(([title,ids])=>{
    const nested=['roadmap','filedesk'];
    const rows=ids.map(id=>tools.get(id)).filter(p=>p&&(!subsection||subsection.ids.includes(p.id))&&matchesTool(p,term)&&
      (term||subsection||!group||!nested.includes(p.id)));
    if(!rows.length)return '';
    return `<section><h3>${esc(title)}</h3><div class="hub-grid">${rows.map(p=>
      `<button type="button" data-target="${esc(p.id)}" aria-current="${p.id===active?'page':'false'}">
      ${icon(p.icon||g.icon)}<span><b>${esc(p.name)}</b><small>${esc(p.description)}</small></span>
      <em>${p.enabled?(p.id===active?'当前':'›'):p.outdated?'更新':p.installed||p.source==='builtin'?'启用':'安装'}</em></button>`).join('')}</div></section>`;
  }).join('')).join('');
  modal.querySelector('h2').textContent=subsection?.title||(group?label(group):'全部工具');
  modal.querySelector('[data-all]').hidden=!group;
  const status=[...byId('status-bar').querySelectorAll('.status-pill')].map(p=>{
    const text=(p.querySelector('.status-full')||p).textContent.trim();
    return '<span class="'+(p.classList.contains('warn')?'warn':'ok')+'">'+esc(text)+'</span>';
  }).join('');
  modal.querySelector('.hub-results').innerHTML=(!group&&!term?'<div class="hub-status">'+status+'</div>':'')+
    (items||'<p>没有找到相关工具，试试原来的名称。</p>');
  if(group==='messages'&&!layout.classic&&!term)renderActivity(modal.querySelector('.hub-results'),tools);
  modal.querySelector('[data-layout]').textContent=layout.classic?'使用精简导航':'切回经典导航';
}
export function openTools(area='',part=null){
  subsection=part;
  group=area;
  const field=modal.querySelector('input');
  field.value='';
  draw();
  modal.querySelector('.hub-results').scrollTop=0;
  if(!modal.open)modal.showModal();
  if(matchMedia('(pointer:fine)').matches)field.focus();
}
function openReview(){
  window.switchView('routines');
  document.querySelector('[data-routine-tab=review]')?.click();
}
export function initHub(callbacks){
  handlers=callbacks;
  modal=document.createElement('dialog');
  modal.className='tool-hub';
  modal.setAttribute('aria-labelledby','tool-hub-title');
  modal.innerHTML=`<header><button type="button" data-all>‹ 全部</button><h2 id="tool-hub-title"></h2>
    <button type="button" data-close aria-label="关闭">×</button></header>
    <input type="search" aria-label="搜索工具" placeholder="搜索工具、旧名称或功能" maxlength="120">
    <div class="hub-results"></div>
    <footer><button type="button" data-layout></button><button type="button" data-manage>管理工具与插件 ›</button></footer>`;
  document.body.append(modal);
  modal.querySelector('input').oninput=()=>{group='';subsection=null;draw();modal.querySelector('.hub-results').scrollTop=0;};
  modal.querySelector('input').onkeydown=e=>{
    if(e.key==='Enter'&&!e.isComposing)modal.querySelector('[data-target]')?.click();
  };
  modal.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.hasAttribute('data-all'))return openTools();
    modal.close();
    if(b.hasAttribute('data-layout'))return handlers.toggle();
    if(b.hasAttribute('data-manage'))return handlers.manage();
    const id=b.dataset.target;
    if(!id)return;
    if(id==='reminders')return reminders();
    if(id==='files')return byId('chat-file-library').click();
    if(id==='reviewWeek')return openReview();
    if(id==='minutes'&&b.closest('.activity-grid')&&Number(b.querySelector('strong').textContent)>0)return window.switchView(id,{follow:'pending'});
    if(b.hasAttribute('data-paste')||b.hasAttribute('data-create'))return window.switchView(id,{create:true});
    if(!tools.get(id)?.enabled)return handlers.request(id);
    window.switchView(id);
  };
  function reminders(){window.switchView('todos');window.pmCheckDailyReminders?.();}
  byId('shell-notifications').onclick=()=>layout.classic?reminders():openTools('messages');
  byId('all-tools').onclick=()=>openTools();
  const chat=byId('chat-input'),context=byId('context-tools');
  let pasted='';
  chat.addEventListener('paste',e=>{
    const text=e.clipboardData?.getData('text/plain')||'';
    pasted=meetingText(text)&&chat.selectionEnd-chat.selectionStart===chat.value.length?text:'';
  });
  chat.form?.addEventListener('submit',()=>{
    pasted='';
    if(active==='chat')groupLabel(context,'chat');
  });
  chat.addEventListener('input',e=>{
    if(e.inputType!=='insertFromPaste')pasted='';
    if(active==='chat')setToolContext('chat');
  });
  byId('context-tools').onclick=()=>{
    if(active==='chat'&&meetingText(chat.value)){
      const text=pasted&&pasted.replace(/[\r\n]/g,'')===chat.value?pasted:chat.value;
      pasted='';
      window.switchView('minutes',{meetingText:text});
      return;
    }
    openTools(destinations[active]?.group);
  };
  document.addEventListener('click',e=>{
    const button=e.target.closest('[data-workspace-go]');
    if(!button)return;
    button.closest('dialog')?.close();
    window.switchView(button.dataset.workspaceGo);
  });
  document.addEventListener('keydown',e=>{
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!e.altKey&&!e.isComposing&&
      !document.querySelector('dialog[open],.modal-wrap:not([hidden])')&&!e.target.closest('input,textarea,[contenteditable=true]')){
      e.preventDefault();openTools();
    }
  });
}
