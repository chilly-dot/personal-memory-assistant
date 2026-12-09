import { esc, toast } from './ui.js';
import { restoreTeam, teamOperations } from './team-operations.js';

const roles = {owner:'负责人',admin:'管理员',editor:'编辑者',viewer:'只读成员'};
const $ = id => document.getElementById(id);
let data = {organizations:[], spaces:[]}, space = '', current = null, epoch = 0;
async function api(path='', method='GET', body) {
  const options = {method};
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) { options.headers={'Content-Type':'application/json'}; options.body=JSON.stringify(body); }
  const r=await fetch('/api/teams'+path, options);
  if (!r.ok) { const e=await r.json().catch(()=>({})); throw new Error(e.detail && typeof e.detail==='string' ? e.detail : '操作未完成，请检查输入后重试'); }
  return r.json();
}
const active = () => data.spaces.find(s=>s.id===space);
const canEdit = () => ['owner','admin','editor'].includes(active()?.role);
const canManage = () => ['owner','admin'].includes(active()?.role);
const action = fn => async e => {
  e?.preventDefault(); const b=e?.currentTarget;
  if (b?.disabled) return;
  if (b) b.disabled=true;
  try { await fn(e); } catch(err) { toast(err.message,'err'); } finally { if(b) b.disabled=false; }
};

function dialog(title, html, submit, label='确认') {
  const node=document.createElement('dialog'); node.className='team-dialog';
  node.setAttribute('aria-label',title);
  node.innerHTML=`<form><header><h2>${esc(title)}</h2><button type="button" class="sb-btn" data-close aria-label="关闭对话框">关闭</button></header>${html}${submit?`<button class="sb-btn primary" type="submit">${esc(label)}</button>`:''}<p role="status" class="team-form-error"></p></form>`;
  document.body.append(node);
  node.querySelector('[data-close]').onclick=()=>node.close();
  node.addEventListener('close',()=>{window.pmMarkClean?.(node); node.remove();});
  if(submit) node.querySelector('form').onsubmit=async e=>{
    e.preventDefault(); const button=node.querySelector('[type=submit]'); if(button.disabled)return; button.disabled=true;
    try { await submit(new FormData(e.currentTarget),node); node.close(); }
    catch(err) { node.querySelector('[role=status]').textContent=err.message; }
    finally {button.disabled=false;}
  };
  node.showModal(); return node;
}

function editor(doc=null) {
  current=doc;
  $('team-document-title').value=doc?.title||'';
  $('team-document-body').value=doc?.body||'';
  $('team-version').textContent=doc?`版本 ${doc.version} · ${new Date(doc.updated).toLocaleString()}`:'新资料仅在点击发布后对团队成员可见';
  $('team-document-title').readOnly=!canEdit(); $('team-document-body').readOnly=!canEdit();
  $('team-save').hidden=!canEdit(); $('team-delete').hidden=!canEdit()||!doc;
  $('team-save').textContent=doc?'保存修改':'发布到团队';
  $('team-files').innerHTML=(doc?.files||[]).map(f=>`<a class="sb-btn" href="/api/teams/files/${f.id}/download">下载 ${esc(f.name)}（${(f.size/1024).toFixed(1)} KB）</a>`).join('');
  window.pmMarkClean?.($('team-editor'));
}

function discardAllowed() {
  return !window.pmHasUnsaved?.($('team-editor')) || confirm('资料尚未发布，确定放弃当前编辑吗？');
}

async function list(query='') {
  const request=++epoch;
  $('team-documents').textContent='正在读取共享资料…';
  try {
    const result=query?await api(`/spaces/${space}/search?q=${encodeURIComponent(query)}&k=20`):await api(`/spaces/${space}/documents`);
    if(request!==epoch) return;
    const rows=result.documents||result.results;
    $('team-documents').innerHTML=rows.length?rows.map(d=>`<button type="button" class="team-doc" data-document="${d.id}"><strong>${esc(d.title)}</strong><small>版本 ${d.version}${d.updated?' · '+esc(new Date(d.updated).toLocaleDateString()):''}</small>${d.text?`<span>${esc(d.text.slice(0,130))}</span>`:''}</button>`).join(''):'<p class="team-empty">'+(query?'没有匹配资料，可调整关键词后重试。':'团队中还没有资料；编辑者可发布笔记、上传文件或主动共享个人记忆。')+'</p>';
    $('team-list-caption').textContent=query?`找到 ${rows.length} 条（最多显示 20 条）`:`最近更新的 ${rows.length} 条资料（最多显示 200 条）`;
  } catch(err) { if(request===epoch) $('team-documents').textContent=err.message; }
}

async function choose(id) {
  space=id;
  const s=active(); $('team-space').value=space;
  $('team-workspace').hidden=!s; $('team-no-space').hidden=!!s;
  $('team-manage').hidden=!canManage();
  $('team-operations').hidden=!canManage();
  for (const id of ['team-new-doc','team-upload','team-share-memory']) $(id).hidden=!canEdit();
  if(!s) return;
  $('team-role').textContent=roles[s.role];
  $('team-space-heading').textContent=s.name;
  $('team-search-query').value=''; editor(); await list();
}

export async function loadTeams() {
  if (!window.pmServerMode) return;
  if (window.pmHasUnsaved?.($('team-editor'))) return;
  data=await api();
  const options=data.spaces.map(s=>`<option value="${s.id}">${esc(data.organizations.find(o=>o.id===s.org)?.name||'团队')} / ${esc(s.name)}</option>`).join('');
  $('team-space').innerHTML=options;
  const chat=$('chat-team-space'), old=chat.value;
  chat.innerHTML='<option value="">个人对话</option>'+options;
  if(data.spaces.some(s=>s.id===old)) chat.value=old;
  window.pmTeamSpace=chat.value;
  await choose(data.spaces.some(s=>s.id===space)?space:data.spaces[0]?.id||'');
}

async function manage() {
  const org=active().org, own=active().role;
  const rows=(await api(`/organizations/${org}/members`)).members;
  const node=dialog('团队成员与权限',`<p>空间内的资料归团队所有，移除成员不会删除其已发布资料。</p><div class="team-members">${rows.map(m=>`<article><strong>${esc(m.username)}</strong><span>${roles[m.role]}</span>${m.role!=='owner'&&(own==='owner'||m.role!=='admin')?`<select aria-label="${esc(m.username)}的角色" data-member="${m.account}">${Object.entries(roles).filter(([r])=>r!=='owner'&&(own==='owner'||r!=='admin')).map(([r,n])=>`<option value="${r}" ${m.role===r?'selected':''}>${n}</option>`).join('')}</select><button class="sb-btn" type="button" data-remove="${m.account}">移除</button>`:''}${own==='owner'&&m.role!=='owner'?`<button class="sb-btn" type="button" data-transfer="${m.account}">移交负责人</button>`:''}</article>`).join('')}</div><button type="button" class="sb-btn" data-invite>创建一次性邀请</button> <button type="button" class="sb-btn" data-revoke>撤销全部邀请</button><hr><button type="button" class="sb-btn" data-space>新建共享空间</button> <button type="button" class="sb-btn" data-audit>查看操作记录</button>`,null);
  const closeRefresh=async()=>{node.close();await loadTeams();};
  node.querySelectorAll('[data-member]').forEach(select=>select.onchange=action(async()=>{await api(`/organizations/${org}/members/${select.dataset.member}`,'PATCH',{role:select.value}); await closeRefresh();}));
  node.querySelectorAll('[data-remove]').forEach(b=>b.onclick=action(async()=>{if(confirm('移除后，该成员将无法继续读取、搜索或下载团队资料，确定移除吗？')){await api(`/organizations/${org}/members/${b.dataset.remove}`,'DELETE');await closeRefresh();}}));
  node.querySelectorAll('[data-transfer]').forEach(b=>b.onclick=action(async()=>{if(confirm('移交后，你将成为管理员，确定继续吗？')){await api(`/organizations/${org}/transfer`,'POST',{account:b.dataset.transfer});await closeRefresh();}}));
  node.querySelector('[data-invite]').onclick=()=>dialog('邀请成员',`<label>加入后的角色<select name="role">${Object.entries(roles).filter(([r])=>r!=='owner'&&(own==='owner'||r!=='admin')).map(([r,n])=>`<option value="${r}">${n}</option>`).join('')}</select></label><p>邀请有效期为 24 小时，只能使用一次，请通过你信任的方式交给成员。</p>`,async f=>{
    const invite=await api(`/organizations/${org}/invites`,'POST',{role:f.get('role')});
    dialog('邀请已创建',`<p>让对方先注册或登录，在“团队空间”中选择“使用邀请码加入”。</p><label>一次性邀请码<input readonly value="${esc(invite.token)}" aria-label="一次性邀请码"></label><p>请复制并妥善保管；关闭后不再显示。</p>`,null);
  },'生成邀请码');
  node.querySelector('[data-revoke]').onclick=action(async()=>{if(confirm('确定让所有尚未使用的邀请码失效吗？')){await api(`/organizations/${org}/invites`,'DELETE');toast('已撤销尚未使用的邀请');}});
  node.querySelector('[data-space]').onclick=()=>dialog('新建共享空间','<label>空间名称<input name="name" required maxlength="80"></label>',async f=>{await api(`/organizations/${org}/spaces`,'POST',{name:f.get('name')});await closeRefresh();},'创建空间');
  node.querySelector('[data-audit]').onclick=action(async()=>{
    const labels={'organization.create':'创建团队','space.create':'创建空间','invite.create':'创建邀请','invite.revoke_all':'撤销邀请','member.join':'加入团队','member.role':'调整角色','member.remove':'移除成员','ownership.transfer':'移交负责人','document.publish':'发布资料','document.update':'修改资料','document.delete':'删除资料','document.read':'读取资料','document.search':'搜索资料','file.download':'下载文件'};
    const events=(await api(`/organizations/${org}/audit`)).events;
    const audit=dialog('团队操作记录',`<p>仅负责人和管理员可查看；按时间倒序展示，每次最多 100 条。</p><div class="team-audit"></div><button type="button" class="sb-btn" data-older>查看更早记录</button>`,null);
    let cursor;
    const render=events=>{audit.querySelector('.team-audit').innerHTML=events.map(r=>`<article><strong>${esc(labels[r.action]||r.action)}</strong><time>${esc(new Date(r.created).toLocaleString())}</time><small>操作人：${esc(rows.find(m=>m.account===r.actor)?.username||r.actor)} · 对象：${esc(r.object)}</small></article>`).join('');cursor=events.at(-1)?.seq; audit.querySelector('[data-older]').hidden=events.length<100;};
    render(events);
    audit.querySelector('[data-older]').onclick=action(async()=>render((await api(`/organizations/${org}/audit?before=${cursor}`)).events));
  });
}

export async function initTeams() {
  if (!window.pmServerMode) return;
  document.body.classList.add('pm-server-mode');
  const css=document.createElement('link'); css.rel='stylesheet'; css.href='/static/components/teams.css'; document.head.append(css);
  const nav=document.createElement('button');nav.type='button';nav.className='side-item';nav.dataset.view='teams';
  nav.innerHTML='<img class="nav-ico" src="/static/assets/icons/folder.svg" alt=""><span>团队空间</span>';
  document.querySelector('[data-view="settings"].side-item').before(nav);
  const view=document.createElement('section');view.id='view-teams';view.className='view';view.hidden=true;
  view.innerHTML=`<section class="panel team-panel"><header class="panel-head"><h2 class="panel-title">团队空间</h2><div class="team-buttons"><button class="sb-btn" id="team-join" type="button">使用邀请码加入</button><button class="sb-btn primary" id="team-create" type="button">创建团队</button></div></header><p class="team-intro">个人记忆由你保管，主动发布的资料才会进入共享空间。</p><p id="team-no-space" class="team-empty">还没有加入团队。可以创建一个团队，或向管理员索取邀请码。</p><div id="team-workspace" hidden><div class="team-controls"><label>当前空间<select id="team-space"></select></label><span class="panel-badge" id="team-role"></span><button class="sb-btn" id="team-manage" type="button">成员与权限</button><button class="sb-btn" id="team-ask" type="button">基于此空间问 AI</button></div><div class="team-layout"><aside class="team-library"><h3 id="team-space-heading">共享知识库</h3><form id="team-search"><input id="team-search-query" maxlength="400" placeholder="搜索团队资料" aria-label="搜索团队资料"><button class="sb-btn" type="submit">搜索</button></form><div class="team-buttons"><button class="sb-btn" id="team-new-doc" type="button">写笔记</button><label class="sb-btn" id="team-upload">上传资料<input id="team-upload-file" type="file" accept=".pdf,.docx,.pptx,.txt,.md,.csv" hidden></label><button class="sb-btn" id="team-share-memory" type="button">共享个人记忆</button></div><small id="team-list-caption"></small><div id="team-documents"></div></aside><form id="team-editor" class="team-editor"><label>资料标题<input id="team-document-title" maxlength="200" required placeholder="为这份共享资料命名"></label><small id="team-version"></small><label>资料正文<textarea id="team-document-body" maxlength="100000" required placeholder="选择左侧资料查看，或填写内容后发布。"></textarea></label><div id="team-files"></div><div class="team-buttons"><button id="team-save" class="sb-btn primary" type="submit">发布到团队</button><button id="team-delete" class="sb-btn" type="button">删除资料</button></div><p class="team-help">资料只对本团队成员可见。负责人和管理员管理成员，编辑者维护资料，只读成员可查阅、搜索和下载。</p></form></div></div></section>`;
  document.querySelector('.app-main').append(view);
  const restoreButton=document.createElement('button');restoreButton.type='button';restoreButton.className='sb-btn';restoreButton.id='team-restore';restoreButton.textContent='恢复团队备份';
  $('team-join').before(restoreButton);
  restoreButton.onclick=()=>{if(discardAllowed())restoreTeam(async result=>{window.pmMarkClean?.($('team-editor'));space='';await loadTeams();const restoredSpace=data.spaces.find(s=>s.org===result.organization_id);if(restoredSpace)await choose(restoredSpace.id);});};
  const operationsButton=document.createElement('button');operationsButton.type='button';operationsButton.className='sb-btn';operationsButton.id='team-operations';operationsButton.textContent='备份与诊断';operationsButton.hidden=true;
  $('team-manage').after(operationsButton);operationsButton.onclick=()=>teamOperations({...active()});
  const scope=document.createElement('label'); scope.className='team-chat-scope';scope.innerHTML='资料范围<select id="chat-team-space"><option value="">个人对话</option></select>';
  document.querySelector('.chat-agent-toolbar').prepend(scope);
  $('chat-team-space').onchange=()=>{window.pmTeamSpace=$('chat-team-space').value;toast(window.pmTeamSpace?'已选择团队问答；请开始新对话提问':'已选择个人对话；请开始新对话提问');window.pmMarkClean?.($('chat-team-space'));};
  $('team-create').onclick=()=>dialog('创建团队','<label>团队名称<input name="name" required maxlength="80" placeholder="例如：雷达成像研究组"></label>',async f=>{const r=await api('/organizations','POST',{name:f.get('name')});space=r.space_id;await loadTeams();},'创建团队');
  $('team-join').onclick=()=>dialog('使用邀请码加入','<label>一次性邀请码<input name="token" required minlength="20" maxlength="100" autocomplete="off"></label>',async f=>{await api('/join','POST',{token:f.get('token').trim()});await loadTeams();},'加入团队');
  $('team-space').onchange=action(async()=>{if(discardAllowed())await choose($('team-space').value);else $('team-space').value=space;});
  $('team-manage').onclick=action(manage);
  $('team-ask').onclick=()=>{window.pmTeamSpace=space;$('chat-team-space').value=space;window.switchView('chat');toast('请开始新对话；助手仅检索所选团队空间，问答不会写入个人记忆');};
  $('team-new-doc').onclick=()=>{if(discardAllowed()){editor();$('team-document-title').focus();}};
  $('team-search').onsubmit=action(async()=>list($('team-search-query').value.trim()));
  $('team-documents').onclick=action(async e=>{const b=e.target.closest('[data-document]');if(b&&discardAllowed())editor(await api('/documents/'+b.dataset.document));});
  $('team-editor').onsubmit=action(async()=>{
    const payload={title:$('team-document-title').value,body:$('team-document-body').value};
    if(current)payload.version=current.version;
    const doc=await api(current?'/documents/'+current.id:`/spaces/${space}/documents`,current?'PUT':'POST',payload);
    editor(await api('/documents/'+doc.id));await list();toast('共享资料已保存');
  });
  $('team-delete').onclick=action(async()=>{if(current&&confirm('此操作会删除共享资料及附件，确定继续吗？')){await api(`/documents/${current.id}?version=${current.version}`,'DELETE');editor();await list();}});
  $('team-upload-file').onchange=action(async()=>{
    const input=$('team-upload-file'), file=input.files[0]; if(!file)return;
    try {if(!discardAllowed())return;if(file.size>20*1024*1024)throw new Error('文件不得超过 20 MB');const form=new FormData();form.append('file',file);const doc=await api(`/spaces/${space}/upload`,'POST',form);editor(await api('/documents/'+doc.id));await list();toast(doc.text_truncated?'已上传，检索正文保留前 10 万字，原文件可完整下载':'资料已发布到团队');}finally{input.value='';window.pmMarkClean?.(input);}
  });
  $('team-share-memory').onclick=action(async()=>{
    const r=await fetch('/api/memory/entries');if(!r.ok)throw new Error('个人记忆加载失败');const rows=await r.json();
    dialog('主动共享个人记忆',`<p>只复制选中条目的正文，不会开放个人记忆库或私人附件；共享后，团队成员可以保存副本。</p><label>选择一条记忆<select name="memory_id" required><option value="">请选择</option>${rows.map(m=>`<option value="${esc(m.id)}">${esc(m.title||m.text.slice(0,80))}</option>`).join('')}</select></label>`,async f=>{await api(`/spaces/${space}/share-memory`,'POST',{memory_id:f.get('memory_id')});await list();},'确认共享正文');
  });
  await loadTeams();
}
