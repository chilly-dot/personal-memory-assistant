import {esc} from './ui.js';

const labels={memory:'档案记忆',todos:'待办事项',reminders:'提醒计划',messages:'采集通知'};
const reasons={manual:'手动创建',guard:'恢复前保护',daily:'每日自动'};
const format=t=>new Date(t*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',year:'numeric'});
const json=(method,data)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});

export function centerOrigin(value) {
  const url=new URL(value);
  if(url.protocol!=='https:' || url.username || url.password || url.pathname!=='/' || url.search || url.hash)
    throw Error('请只填写 HTTPS 服务地址，不要包含路径或账号。');
  return url.origin;
}
export function reportSummary(reports) {
  return reports.reduce((a,r)=>({pending:a.pending+r.pending,conflicts:a.conflicts+r.conflicts}),{pending:0,conflicts:0});
}
export function initDataCenter(panel,api) {
  const root=panel.querySelector('[data-data-center]');
  if(!root)return;
  const $=s=>root.querySelector(s);
  root.innerHTML=`<section class="dc-head">
    <div class="dc-title"><strong data-origin>正在核对当前数据源…</strong><button type="button" class="sb-btn" data-reload>刷新状态</button></div>
    <div class="dc-grid" data-totals></div>
    <div data-overview></div>
    <details data-remote hidden><summary>在这台电脑上打开共享中心</summary>
    <p>请使用手机配对时的服务地址，进入后登录同一账号。本机资料不会自动上传，已有数据可通过加密备份迁移。</p>
    <form class="dc-title"><input aria-label="共享中心地址" type="url" required placeholder="https://你的域名"><button class="sb-btn">核对地址</button></form>
    <a hidden target="_blank" rel="noopener noreferrer" data-open></a></details>
  </section>
  <section class="dc-section"><div class="dc-title"><h3>同步与冲突</h3><small>最近一次设备上报</small></div>
    <div data-reports></div></section>
  <section class="dc-section"><div class="dc-title"><h3>加密恢复点</h3><button type="button" class="sb-btn primary" data-create>创建恢复点</button></div>
    <label><input type="checkbox" data-daily> 每日自动保护</label>
    <p>保存档案记忆与分类、待办、提醒、通知和提醒事件，保留最近 7 份。附件原件、对话、插件和密钥请另做完整备份。</p>
    <div data-points></div>
    <details><summary>恢复点的使用范围</summary><p>恢复点仅能在原服务和账号使用。开启后，间隔 24 小时在下次打开应用、设备同步或定时检查时创建。恢复前先保存当前版本。单次记录上限 32 MB。</p></details>
  </section>
  <p role="status" data-note></p>`;
  let serial=0,busy=false;
  const note=message=>{$('[data-note]').textContent=message};
  function render(data) {
    $('[data-origin]').textContent=`${data.server?'共享服务':'当前工作区'} · ${data.account} · ${location.host}`;
    $('[data-remote]').hidden=data.server;
    $('[data-totals]').innerHTML=Object.entries(labels).map(([key,label])=>`<div><b>${Number(data.counts[key])}</b>${label}</div>`).join('');
    const summary=reportSummary(data.reports);
    $('[data-overview]').textContent=`${data.devices} 台已授权设备 · ${summary.pending} 项待处理，其中 ${summary.conflicts} 项冲突`;
    $('[data-reports]').innerHTML=data.reports.map(r=>`<div class="dc-line">
      <span><b>${esc(r.name)}</b> · ${r.scope==='todos'?'待办':'共享资料'}<small>${esc(format(r.synced))}</small></span>
      <strong class="${r.conflicts?'dc-warn':''}">${r.conflicts?Number(r.conflicts)+' 项需核对':r.pending?Number(r.pending)+' 项待上传':'同步完成'}</strong></div>`).join('') ||
      '<p>暂无同步报告。请使用安卓 0.2.2 或更新版本，授权后执行一次同步。</p>';
    if(summary.conflicts)$('[data-reports]').insertAdjacentHTML('beforeend','<p class="dc-warn">请在对应手机的待办列表顶部或「离线记忆、饮食与打卡提醒」中逐项核对，保存后再次同步。此处只接收数量。</p>');
    $('[data-daily]').checked=data.automatic;
    const points=$('[data-points]');
    const signature=JSON.stringify(data.points);
    if(points.dataset.signature===signature)return;
    points.dataset.signature=signature;
    points.innerHTML=data.points.map(p=>`<div class="dc-line"><span>${esc(format(p.created))} · ${reasons[p.reason]}<small>${Math.ceil(p.bytes/1024)} KB</small></span>
      <button type="button" class="sb-btn" data-preview="${esc(p.id)}">预览恢复</button></div>`).join('')||'<p>还没有恢复点。建议在迁移或批量改动之前创建一份。</p>';
  }
  async function refresh() {
    const tick=++serial;
    try{const data=await api('/center');if(tick===serial)render(data)}
    catch(e){if(tick===serial)note(e.message)}
  }
  async function change(button,fn) {
    if(busy)return;
    busy=true;serial++;button.disabled=true;
    try{await fn()}catch(e){note(e.message)}
    finally{button.disabled=false;busy=false;await refresh()}
  }
  $('[data-reload]').onclick=refresh;
  $('[data-create]').onclick=e=>change(e.currentTarget,async()=>{
    note('正在加密并检查恢复点…');await api('/recovery',{method:'POST'});note('恢复点已创建并通过回读校验。');
  });
  $('[data-daily]').onchange=e=>{
    const enabled=e.target.checked;
    change(e.target,async()=>{await api('/recovery/automatic',json('PUT',{enabled}));note(enabled?'每日保护已启用，首份恢复点已创建。':'已暂停每日保护，保留已有恢复点。')});
  };
  const form=$('form');
  form.oninput=()=>{$('[data-open]').hidden=true};
  form.onsubmit=e=>{
    e.preventDefault();
    try {
      const origin=centerOrigin(form.querySelector('input').value);
      const link=$('[data-open]');link.href=origin;link.textContent='确认并打开 '+origin;link.hidden=false;note('');
    }catch{note('请填写完整的 HTTPS 服务地址，不含路径、账号或参数。')}
  };
  $('[data-points]').onclick=async e=>{
    const button=e.target.closest('[data-preview]');if(!button||busy)return;
    const path='/recovery/'+button.dataset.preview;
    const name=button.parentElement.querySelector('span').firstChild.textContent;
    button.disabled=true;
    try{
      const preview=await api(path);
      const dialog=document.createElement('dialog');dialog.className='proactive-dialog dc-dialog';
      dialog.innerHTML=`<h3>核对恢复差异</h3><p>${esc(name)}</p>
        <p>只替换勾选的类别。移除表示当前版本中的记录会从工作区消失。恢复前将自动保存当前版本。</p>
        ${Object.entries(labels).map(([k,l])=>{
          const {add,update,remove}=preview.changes[k];
          return `<label><input type="checkbox" value="${k}" ${add+update+remove?'':'disabled'}><span><b>${l}${k==='memory'?'与分类':k==='messages'?'与提醒事件':''}</b><br>新增 ${Number(add)} · 改写 ${Number(update)} · 移除 ${Number(remove)}</span></label>`;
        }).join('')}
        <p role="alert">请选择要恢复的类别。</p>
        <div class="dc-title"><button class="sb-btn" data-back>取消</button><button class="sb-btn primary" disabled data-confirm>确认恢复所选类别</button></div>`;
      document.body.append(dialog);dialog.onclose=()=>dialog.remove();
      const selected=()=>Array.from(dialog.querySelectorAll('input:checked'),i=>i.value);
      const submit=dialog.querySelector('[data-confirm]'),msg=dialog.querySelector('[role=alert]');
      dialog.onchange=()=>{submit.disabled=!selected().length;msg.textContent=`已选 ${selected().length} 类`};
      dialog.querySelector('[data-back]').onclick=()=>dialog.close();
      submit.onclick=async()=>{
        if(busy)return;
        busy=true;serial++;submit.disabled=true;
        const groups=selected();
        dialog.querySelectorAll('input,button').forEach(el=>el.disabled=true);
        dialog.oncancel=e=>e.preventDefault();
        try{
          await api(path,json('POST',{version:preview.version,groups,confirmed:true}));
          dialog.close();note('已恢复。若需撤回，可预览列表中最新的恢复前保护。');
          window.dispatchEvent(new Event('todo-changed'));window.refreshLibrary?.();
        }catch(err){msg.textContent=err.message;dialog.querySelector('[data-back]').disabled=false}
        finally{dialog.oncancel=null;busy=false;await refresh()}
      };
      dialog.showModal();
    }catch(err){note(err.message)}
    finally{button.disabled=false}
  };
  const visible=()=>!document.hidden&&!panel.hidden;
  const checkProtection=()=>api('/check-protection',{method:'POST'}).catch(e=>note(e.message));
  if(window.pmAccount?.id)checkProtection();
  setInterval(()=>{if(!document.hidden&&window.pmAccount?.id)checkProtection()},3600000);
  document.querySelector('[data-sblock="devices"]')?.addEventListener('click',refresh);
  panel.querySelector('[data-device-refresh]')?.addEventListener('click',refresh);
  window.addEventListener('memory-event',e=>{if(visible()&&!busy&&e.detail?.type==='mobile_sync')refresh()});
  setInterval(()=>{if(visible()&&!busy)refresh()},30000);
  if(visible())refresh();
  return refresh;
}
