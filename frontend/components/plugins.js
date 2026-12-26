import {esc,toast} from './ui.js';
import {bundles, bundleOf, matchesTool, groups} from './tool-map.js';
import {initHub,syncHub} from './tool-hub.js';
import {routeViews} from './navigation-state.js';

const official = {
  quicknotes: {nav:'灵感速记', icon:'document-orange', styles:['quicknotes'], before:'stats'},
  readinglist: {nav:'稍后阅读', icon:'document-blue', styles:['readinglist'], before:'stats'},
  decisions: {nav:'决策日志', icon:'document-green', styles:['decisions'], before:'stats'},
  priorities: {nav:'今日三件事', icon:'target', styles:['priorities'], before:'stats'},
  focus: {nav:'番茄专注', icon:'timeline-clock', styles:['focus'], before:'stats'},
  playbooks: {nav:'清单模板', icon:'tasks', styles:['playbooks'], before:'stats'},
  timeline: {nav:'记忆时间轴', icon:'timeline-clock', styles:['timeline'], before:'stats'},
  expiry: {nav:'到期提醒', icon:'expiry-bell', styles:['expiry'], before:'stats'},
  journal: {nav:'每日复盘', icon:'document-green', styles:['journal'], before:'stats'},
  atlas: {nav:'知识图谱', icon:'target', styles:['atlas'], before:'stats'},
  minutes: {nav:'会议纪要', icon:'document-blue', styles:['minutes'], before:'stats'},
  roadmap: {nav:'长期目标', icon:'document-green', styles:['roadmap'], before:'stats'},
  filedesk: {nav:'文件管家', icon:'folder', styles:['filedesk'], before:'stats'},
  reviewcards: {nav:'复习助手', icon:'cap', styles:['reviewcards'], before:'stats'},
  organizer: {nav:'资料归档', icon:'document-green', styles:['organizer'], before:'stats'},
  habits: {icon:'target', styles:['habits'], before:'stats'},
  agenda: {icon:'interview', styles:['agenda'], before:'stats'},
  weekly: {icon:'document-blue', styles:['weekly'], before:'stats'},
  inbox: {nav:'消息中心', icon:'chat', styles:['inbox'], before:'stats'},
  ledger: {icon:'stats', styles:['ledger'], before:'stats'},
  diet: {icon:'diet', styles:['diet','diet-reference','diet-secondary'], before:'stats'},
  career: {icon:'resume', styles:['career','career-reference'], before:'skills'},
  ppt: {icon:'cap', styles:['ppt-reference','ppt-academic-reference'], before:'settings'}
};
let layout={classic:false,pinned:[]};
export let requestTool;
const mounted = new Map();
for(const id of Object.keys(official))routeViews.add(id);
const enabled = new Map();
const center = document.querySelector('#plugin-center');
const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('pm-plugins') : null;
export const isPlugin = id => Object.hasOwn(official,id) || id.startsWith('ext-');
export const isEnabled = id => enabled.has(id);

async function api(path='', options) {
  const r = await fetch('/api/plugins'+path,options);
  const data = await r.json().catch(()=>({}));
  if(!r.ok) throw Error(typeof data.detail==='string' ? data.detail : r.status===413?'插件包超过服务器上传限制':'无法完成插件操作，请重试');
  return data;
}
const put = value => ({method:'PUT',headers:{'content-type':'application/json'},body:JSON.stringify(value)});
const size = bytes => bytes && bytes<104858 ? Math.ceil(bytes/1024)+' KB' : bytes ? (bytes/1048576).toFixed(1)+' MB' : '';

function card(p) {
  const builtin=p.source==='builtin';
  const status = builtin&&!p.installed?'内置':p.outdated?'需更新':p.enabled?'已启用':p.installed?'已停用':'未安装';
  const source=p.source==='online'?'在线安装':p.source==='local'?'本机安装':'导入安装包';
  const btn=(action,label,strong=false)=>'<button type="button" class="sb-btn '+(strong?'primary':'')+'" data-do="'+action+'">'+label+'</button>';
  const buttons=p.installed ? (p.outdated?btn(p.source?'install':'file','更新插件',true):(p.enabled?btn('open','打开',true)+(layout.classic?btn('sidebar',p.hidden?'显示到侧栏':'收起入口'):'')+btn('access','权限')+btn('off','停用'):btn('access','启用',true)))+(!builtin||layout.classic?btn('remove','卸载'):'')
    :builtin?btn('activate','启用',true):btn(p.source?'install':'file',source,true);
  return `<article class="plugin-card" data-plugin="${esc(p.id)}">
    <span class="plugin-symbol ${esc(p.id)}">${p.official?'<img alt="" src="/static/assets/icons/'+official[p.id].icon+'.svg">':'☑'}</span>
    <div><div class="plugin-title"><h3>${esc(p.name)}</h3><span class="plugin-status ${p.enabled?'on':''}">${status}</span></div>
    <p>${esc(p.description)}</p>
    <small>${builtin?'内置工具':p.official?'官方组件':'第三方清单'} · v${esc(p.version)} ${p.size?' · '+size(p.size):''}${p.enabled && p.agent?' · AI 已授权':''}</small></div>
    <div class="plugin-ops">${buttons}</div></article>`;
}

function sync(plugins) {
  const nav=document.getElementById('view-tabs');
  const prior=new Map(enabled);
  enabled.clear();
  for(const p of plugins) if(p.enabled) enabled.set(p.id,p);
  for(const id of ['weekly','inbox','minutes']){
    const grants=p=>JSON.stringify(p?.sources?.filter(s=>s.granted&&s.available).map(s=>s.id));
    if(prior.has(id)&&(!enabled.has(id)||grants(prior.get(id))!==grants(enabled.get(id)))){
      const view=document.getElementById('view-'+id);
      view?.querySelector('.pw')?.dispatchEvent(new Event('workspace-release'));
      view?.replaceChildren();
      mounted.delete(id);
      if(id!=='weekly')document.querySelectorAll('dialog[data-activity-editor]').forEach(d=>d.close());
      if(enabled.has(id)&&document.body.dataset.view===id)window.switchView?.(id);
    }
  }
  for(const button of nav.querySelectorAll('[data-plugin-nav]')){
    if(enabled.has(button.dataset.view)){
      button.hidden=enabled.get(button.dataset.view).hidden;
      continue;
    }
    if(document.body.dataset.view===button.dataset.view) window.switchView?.('settings');
    const id=button.dataset.view;
    button.remove();
    const view=document.getElementById('view-'+id);
    if(view) view.hidden=true;
    if(id.startsWith('ext-')) {view?.remove();routeViews.delete(id);}
    for(const sheet of document.querySelectorAll('[data-plugin-style="'+id+'"]')) sheet.disabled=true;
  }
  for(const [id,p] of enabled) {
    routeViews.add(id);
    if(!document.getElementById('view-'+id)){
      const view=document.createElement('section');
      view.className='view';view.id='view-'+id;view.hidden=true;
      document.querySelector('.app-main').append(view);
    }
    for(const sheet of document.querySelectorAll('[data-plugin-style="'+id+'"]')) sheet.disabled=false;
    if(nav.querySelector('[data-view="'+id+'"]'))continue;
    const button=document.createElement('button');
    button.hidden=!!p.hidden;button.title=p.name;button.type='button';button.className='side-item';button.dataset.view=id;button.dataset.pluginNav='';
    button.innerHTML='<img class="nav-ico" src="/static/assets/icons/'+(official[id]?.icon||'tasks')+'.svg" alt=""><span>'+esc(official[id]?.nav||p.name)+'</span>';
    nav.querySelector('[data-view="'+(official[id]?.before||'settings')+'"]').before(button);
  }
  for(const [id,field] of Object.entries({diet:'diet',career:'resume',ppt:'ppt',inbox:'inbox',ledger:'ledger',habits:'habits',reviewcards:'reviewcards',minutes:'minutes',journal:'journal','priorities':'priorities','focus':'focus',playbooks:'playbooks',quicknotes:'quicknotes',readinglist:'readinglist',decisions:'decisions'})){
    const box=document.getElementById('bk-'+field);
    if(!box)continue;
    box.closest('label').hidden=!enabled.has(id);
    if(!enabled.has(id))box.checked=false;
    else if(box.disabled&&!['inbox','ledger','habits','reviewcards','minutes','journal','priorities','focus','playbooks','quicknotes','readinglist','decisions'].includes(id))box.checked=true;
    box.disabled=!enabled.has(id);
  }
  window.pmEnabledPlugins = new Set(enabled.keys());
  window.pmAgentPlugins = new Set(plugins.filter(p=>p.enabled&&p.agent).map(p=>p.id));
  syncHub(plugins,layout,official);
}

async function nativeView(id){
  const {html}=await api('/'+id+'/view');
  const view=document.getElementById('view-'+id);
  const template=document.createElement('template');
  template.innerHTML=html;
  const content=template.content.querySelector('#view-'+id);
  if(!content || !enabled.has(id))throw Error('插件不可用');
  const previous=view.querySelector('.view-load-status');
  view.replaceChildren(...content.childNodes);
  if(previous)view.append(previous);
  for(const node of template.content.querySelectorAll('dialog[id]')) document.getElementById(node.id)?.remove();
  content.remove();view.after(template.content);
  document.querySelectorAll('[data-plugin-style="'+id+'"]').forEach(link=>link.remove());
  await Promise.all(official[id].styles.map(name=>new Promise((resolve,reject)=>{
    const link=document.createElement('link');
    link.dataset.pluginStyle=id;link.rel='stylesheet';link.href='/static/'+name+'.css';
    link.onload=resolve;link.onerror=()=>reject(new Error('插件样式加载失败'));
    document.querySelector('link[href*="responsive.css"]')?.before(link);
    if(!link.isConnected)document.head.append(link);
  })));
  if(['inbox','ledger','habits','agenda','weekly','filedesk','reviewcards','organizer','atlas','minutes','roadmap','timeline','expiry','journal','priorities','focus','playbooks','quicknotes','readinglist','decisions'].includes(id)){
    const module=await import('./'+id+'.js');
    return module.mount(view);
  }
  if(id==='diet'){
    const diet=await import('./diet.js');
    diet.initDiet(); return key=>diet.refreshDiet(key);
  }
  if(id==='ppt'){
    const ppt=await import('./ppt.js');
    ppt.initPptView();return ()=>ppt.loadPptView();
  }
  const [resume,job,interview,career]=await Promise.all([
    import('./resume.js?v=pm54'),import('./job-agent.js?v=pm54'),
    import('./interview-agent.js?v=pm54'),import('./career.js?v=reference1')]);
  resume.initResumeView();job.initJobAgent();interview.initInterviewAgent();career.initCareer();
  return (key,target)=>target?career.openCareer(target,key):career.loadCareer();
}

export async function showPlugin(id,key,target){
  if(!enabled.has(id))return false;
  if(official[id]){
    if(!mounted.has(id)) mounted.set(id,nativeView(id).catch(e=>{mounted.delete(id);throw e;}));
    const render=await mounted.get(id);
    if(!enabled.has(id))return;
    if(await render(key,target)===false)return false;
    if(key?.create&&enabled.has(id)&&document.body.dataset.view===id){
      const root=document.getElementById('view-'+id);
      if(id==='minutes')root.querySelector('[data-act=primary]')?.click();
      if(id==='inbox')root.querySelector('[data-act=paste]')?.click();
    }
    if(id==='minutes'&&key?.meetingText&&enabled.has(id)&&document.body.dataset.view==='minutes'&&
        (!key.inbox||enabled.has('inbox'))){
      const root=document.getElementById('view-minutes');
      if(!root.querySelector('.pw-totals strong'))throw Error('纪要尚未加载');
      root.querySelector('.pw').dispatchEvent(new CustomEvent('meeting-draft',{detail:key}));
    }
    return;
  }
  const p=enabled.get(id), path='/'+id+'/checklist';
  const {items,done}=await api(path);
  const view=document.getElementById('view-'+id);
  if(!view||!enabled.has(id))return;
  const section=document.createElement('div');
  section.className='panel plugin-list';
  section.innerHTML='<h2>'+esc(p.name)+'</h2><p>'+esc(p.description)+'</p>';
  for(const item of items){
    const label=document.createElement('label'), box=document.createElement('input');
    box.type='checkbox';box.checked=done.includes(item);
    box.onchange=async()=>{
      box.disabled=true;
      try{await api(path,put({item,checked:box.checked}));}
      catch(e){box.checked=!box.checked;toast(e.message,'err');}
      finally{box.disabled=false;}
    };
    label.append(box,document.createTextNode(item));section.append(label);
  }
  view.replaceChildren(section);
}

function confirmAccess(p,remove=false){
  return new Promise(resolve=>{
    const d=document.createElement('dialog');
    d.className='agent-tool-dialog plugin-consent';
    d.innerHTML=`<form method="dialog"><h2>${remove?'卸载':'启用'}「${esc(p.name)}」</h2>
      ${remove?'<p>从当前账号移除插件并撤销授权。已保存的记录会保留，重新安装后可继续使用。</p>':
      '<p>启用后，此插件可在当前账号内使用以下权限。</p><ul>'+p.permissions.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>'+
      (p.sources||[]).map(s=>'<label><input type="checkbox" name="source" value="'+esc(s.id)+'" '+(!s.available?'disabled':s.granted?'checked':'')+'> '+esc(s.label)+(s.available?'':'（请先启用来源插件）')+'</label>').join('')+
      (p.link_label?'<label><input type="checkbox" name="share" '+(p.share?'checked':'')+'> '+esc(p.link_label)+'</label>':'')+
      (p.official?'<label><input type="checkbox" name="agent" '+(p.agent?'checked':'')+'> 允许对话中的 AI 调用此插件</label><small>自动模式可直接保存清楚的个人记录，包括餐食照片和收支。删除和重要覆盖仍需确认。官方组件与主程序在同一进程运行。</small>':'<small>清单由主程序渲染，不执行第三方脚本。</small>')}
      <div class="plugin-ops"><button class="sb-btn" value="cancel">取消</button>
      <button class="sb-btn primary" value="ok">${remove?'确认卸载':p.enabled?'保存权限':'授权并启用'}</button></div></form>`;
    d.onclose=()=>{resolve(d.returnValue==='ok'?{enabled:true,permissions:p.permissions,sources:[...d.querySelectorAll('[name=source]:checked')].map(s=>s.value),share:!!d.querySelector('[name=share]')?.checked,agent:!!d.querySelector('[name=agent]')?.checked}:null);d.remove();};
    document.body.append(d);d.showModal();
  });
}

export async function initPlugins(){
  center.innerHTML=`<div class="plugin-head"><div><h2>插件中心</h2><p>按需添加功能，随时停用。卸载后保留个人记录。</p></div>
    <button type="button" class="sb-btn primary" data-do="file">＋ 导入插件</button></div>
    <input type="file" accept=".pmplugin,.json" hidden>
    <div class="hub-modes"><button type="button" data-mode="plugins">独立插件</button>
      <button type="button" data-mode="core">内置工具</button>
      <button type="button" data-mode="custom">自定义清单</button>
      <button type="button" data-layout></button></div>
    <div class="plugin-summary"><strong></strong><button type="button" class="sb-btn" data-do="refresh">刷新</button></div>
    <div class="plugin-filters">
      <input type="search" placeholder="搜索插件名称、功能或包名" aria-label="搜索插件" maxlength="120">
      <select aria-label="按插件状态筛选"><option value="">全部状态</option><option value="on">已启用</option>
      <option value="off">已停用</option><option value="available">未安装</option><option value="outdated">需更新</option><option value="agent">AI 已授权</option><option value="hidden">侧栏已收起</option></select>
      <button class="sb-btn" type="button" data-clear>清空筛选</button>
    </div><div role="status"></div><div data-cards></div>
    <p class="plugin-foot">支持当前版本的官方 .pmplugin 安装包和第三方 JSON 清单。安装后需单独授权。停用不影响已保存的记录。</p>`;
  const status=center.querySelector('[role=status]'), picker=center.querySelector('input[type=file]');
  let plugins=[], busy=false;
  const search=center.querySelector('input[type=search]'),filter=center.querySelector('select');
  let mode='plugins';
  const layoutButton=center.querySelector('[data-layout]');
  function bundleCard(id,children){
    const active=children.some(p=>p.enabled);
    const pinned=layout.pinned.includes(id);
    const pin=active||pinned?`<button class="sb-btn" type="button" data-pin="${id}">${pinned?'取消固定':'固定到侧栏'}</button>`:'';
    const title={life:'生活管理',career:'求职工作台',ppt:'学术 PPT'}[id];
    return `<section class="hub-bundle" data-bundle="${id}">
      <header><h3>${title}</h3>${pin}</header>
      ${id==='life'?'<p>记账和饮食可以分别安装与授权。停用一项，不影响另一项的记录。</p>':''}
      ${children.map(card).join('')}</section>`;
  }
  function draw(){
    center.classList.toggle('classic',layout.classic);
    layoutButton.textContent=layout.classic?'使用精简导航':'切回经典导航';
    for(const button of center.querySelectorAll('[data-mode]')){
      button.hidden=layout.classic;
      button.setAttribute('aria-pressed',String(!search.value.trim()&&button.dataset.mode===mode));
    }
    const hiddenFilter=filter.querySelector('[value="hidden"]');
    hiddenFilter.hidden=!layout.classic;
    if(!layout.classic&&filter.value==='hidden')filter.value='';
    const term=search.value.trim().toLowerCase();
    const matches=plugins.filter(p=>{
      const state=p.outdated?'outdated':p.enabled?'on':p.installed?'off':'available';
      const allowed=filter.value==='hidden'?p.enabled&&p.hidden:filter.value==='agent'?p.enabled&&p.agent:!filter.value||state===filter.value;
      const section=!p.official?'custom':bundleOf(p.id)?'plugins':'core';
      return allowed&&(layout.classic||term||section===mode)&&matchesTool({...p,short:official[p.id]?.nav},term);
    });
    const summary=center.querySelector('strong'),box=center.querySelector('[data-cards]');
    if(!layout.classic){
      const cards=Object.entries(bundles).map(([id,ids])=>{
        const children=matches.filter(p=>ids.includes(p.id));
        return children.length?bundleCard(id,children):'';
      }).filter(Boolean);
      const others=matches.filter(p=>!bundleOf(p.id));
      summary.textContent=term?'匹配 '+matches.length+' 项功能':mode==='plugins'?
        '独立插件 '+cards.length+' 项 · 侧栏固定 '+layout.pinned.length+' / 3':mode==='custom'?'自定义清单 '+others.length+' 项':'内置工具 '+others.length+' 项 · 按需授权';
      const sections=groups.map(g=>{
        const ids=g.sections.flatMap(s=>s[1]);
        const rows=others.filter(p=>ids.includes(p.id));
        return rows.length?`<h3 class="hub-category">${g.name}</h3>`+rows.map(card).join(''):'';
      });
      box.innerHTML=[...cards,...sections,...others.filter(p=>!p.official).map(card)].join('')||
        '<p class="plugin-foot">暂无匹配项目。可以清空筛选或导入清单。</p>';
      return;
    }
    summary.textContent=enabled.size+' 个已启用 · 显示 '+matches.length+' / '+plugins.length;
    center.querySelector('[data-cards]').innerHTML=matches.map(card).join('')||'<p class="plugin-foot">没有匹配的插件，请清空筛选或换个关键词。</p>';
  }
  function section(next,term=''){
    mode=next;search.value=term;filter.value='';draw();center.scrollTop=0;
  }
  function manage(id=''){
    window.switchView('settings');
    document.querySelector('[data-sblock="plugins"]').click();
    section('plugins',id?id+'.pmplugin':'');
  }
  const toggle=()=>run(async()=>{
    await api('/navigation/layout',put({...layout,classic:!layout.classic}));
    const text=layout.classic?'已切换到精简导航':'已恢复经典导航';
    toast(text);return text;
  });
  requestTool=(id,key='')=>{
    const p=plugins.find(row=>row.id===id);
    if(!p||((p.outdated||!p.installed)&&p.source!=='builtin'))return manage(id);
    return run(()=>activate(p,true,key));
  };
  window.pmToolAccess=async(id,source)=>{
    const current=()=>plugins.find(p=>p.id===id);
    const granted=()=>current()?.enabled&&current().sources.some(s=>s.id===source&&s.granted&&s.available);
    if(source&&granted())return true;
    if(busy||!current())return false;
    await run(()=>activate(current()));
    return source?granted():current()?.enabled;
  };
  initHub({manage,toggle,request:requestTool});
  search.oninput=filter.onchange=draw;
  center.querySelector('[data-clear]').onclick=()=>{search.value='';filter.value='';draw();search.focus();};
  async function refresh(){
    const result=await api();
    plugins=result.plugins;layout=result.navigation||layout;sync(plugins);
    draw();
  }
  async function run(fn){
    if(busy)return;
    busy=true;center.setAttribute('aria-busy','true');
    status.textContent='正在处理，请稍候…';
    try{const note=await fn();await refresh();status.textContent=note||'';if(note)channel?.postMessage(window.pmAccount.id);}
    catch(e){status.textContent=e.message;toast(e.message,'err');}
    finally{busy=false;center.removeAttribute('aria-busy');}
  }
  async function activate(p,open=false,key=''){
    const access=await confirmAccess(p);
    if(!access)return '';
    if(!p.installed||p.outdated)await api('/'+p.id+'/install',{method:'POST'});
    await api('/'+p.id,put(access));
    if(open){await refresh();window.switchView(p.id,key);}
    return p.name+' 已启用，权限已保存';
  }
  async function installed(p){
    await refresh();
    return (await activate(p)) || p.name+' 已安装，尚未授权';
  }
  picker.onchange=()=>{
    const file=picker.files[0];if(!file)return;
    const body=new FormData();body.append('file',file);picker.value='';
    run(async()=>installed(await api('/import',{method:'POST',body})));
  };
  center.onclick=event=>{
    if(busy)return;
    const button=event.target.closest('button');
    if(button?.dataset.mode)return section(button.dataset.mode);
    if(button===layoutButton)return toggle();
    if(button?.dataset.pin)return run(async()=>{
      const key=button.dataset.pin;
      const pinned=layout.pinned.includes(key)?layout.pinned.filter(v=>v!==key):[...layout.pinned,key];
      await api('/navigation/layout',put({...layout,pinned}));
      return pinned.includes(key)?'已固定到侧栏':'已取消固定';
    });
    const b=event.target.closest('[data-do]');if(!b)return;
    const action=b.dataset.do;
    if(action==='file'){picker.click();return;}
    if(action==='refresh'){run(async()=>'');return;}
    const p=plugins.find(p=>p.id===b.closest('[data-plugin]').dataset.plugin);
    if(action==='open'){window.switchView(p.id);return;}
    run(async()=>{
      if(action==='activate')return activate(p);
      if(action==='sidebar'){
        await api('/'+p.id+'/sidebar',put({hidden:!p.hidden}));
        return p.name+(p.hidden?' 已显示到侧栏':' 入口已收起，仍可在插件中心打开');
      }
      if(action==='install')return installed(await api('/'+p.id+'/install',{method:'POST'}));
      if(action==='access')return activate(p);
      if(action==='off'){await api('/'+p.id,put({enabled:false}));return p.name+' 已停用';}
      if(action==='remove'&&await confirmAccess(p,true)){
        await api('/'+p.id,{method:'DELETE'});return '已卸载，历史数据已保留';
      }
    });
  };
  if(channel)channel.onmessage=e=>{if(e.data===window.pmAccount.id&&!busy)run(async()=>'');};
  sync([]);
  try{await refresh();}catch(e){status.textContent=e.message;}
}
