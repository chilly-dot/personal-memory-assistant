import { esc, toast } from './ui.js';

async function request(path, body, method='POST') {
  const options={method,cache:'no-store'};
  if(body instanceof FormData) options.body=body;
  else if(body!==undefined){options.headers={'Content-Type':'application/json'};options.body=JSON.stringify(body);}
  const r=await fetch('/api/teams'+path,options);
  if(!r.ok){const value=await r.json().catch(()=>({}));throw new Error(typeof value.detail==='string'?value.detail:'操作未完成，请检查输入后重试');}
  return r;
}

function modal(title,html,submit,label) {
  const node=document.createElement('dialog');node.className='team-dialog team-operations';node.setAttribute('aria-label',title);
  node.innerHTML=`<form><header><h2>${esc(title)}</h2><button type="button" class="sb-btn" data-close>关闭</button></header>${html}${submit?`<button class="sb-btn primary" type="submit">${esc(label)}</button>`:''}<p role="status" aria-live="polite"></p></form>`;
  document.body.append(node);let busy=false;
  node.querySelector('[data-close]').onclick=()=>node.close();
  node.addEventListener('cancel',e=>{if(busy)e.preventDefault();});
  node.addEventListener('close',()=>{node.querySelectorAll('input[type=password]').forEach(i=>i.value='');window.pmMarkClean?.(node);node.remove();});
  if(submit)node.querySelector('form').onsubmit=async e=>{
    e.preventDefault();if(busy)return;const values=new FormData(e.currentTarget);busy=true;
    const controls=[...node.querySelectorAll('button,input,select')];controls.forEach(b=>b.disabled=true);
    const status=node.querySelector('[role=status]');status.textContent='正在处理，请稍候…';
    try{await submit(values,node);node.close();}catch(err){status.textContent=err.message;}finally{busy=false;controls.forEach(b=>b.disabled=false);}
  };
  node.showModal();return node;
}

function save(blob,name){
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);
}

export function backupTeam(active){
  modal('导出加密团队备份',`<p>包含团队资料、附件和最近 1,000 条操作记录；不包含账号密码、会话、邀请码或个人记忆。单次最多 128 MB，可按空间分别导出。</p><label>备份范围<select name="scope"><option value="all">整个团队</option><option value="space">当前空间：${esc(active.name)}</option></select></label><label>备份密码<input type="password" name="password" required minlength="10" maxlength="128" autocomplete="new-password"></label><label>再次输入密码<input type="password" name="repeat" required minlength="10" maxlength="128" autocomplete="new-password"></label><p>密码需为 10～128 个字符；请另行保管，丢失后无法恢复。导出记录仅代表文件已生成，请确认下载成功。</p>`,async f=>{
    if(f.get('password')!==f.get('repeat'))throw new Error('两次密码不一致');
    const r=await request(`/organizations/${active.org}/backups/export`,{password:f.get('password'),space_ids:f.get('scope')==='space'?[active.id]:[]});
    save(await r.blob(),'team-backup-'+new Date().toISOString().slice(0,10)+'.zip');toast('加密备份已生成，请确认浏览器下载完成');
  },'生成并下载备份');
}

export function restoreTeam(onRestored){
  modal('恢复团队备份 · 先预览','<p>上传本软件导出的加密备份；检查通过后，再确认恢复为新的团队副本。</p><label>加密备份文件<input type="file" name="file" required accept=".zip,application/zip"></label><label>备份密码<input type="password" name="password" required minlength="10" maxlength="128" autocomplete="off"></label>',async f=>{
    const file=f.get('file');if(file.size>129*1024*1024)throw new Error('备份文件超过大小上限');
    let secret=f.get('password');const preview=await(await request('/backups/preview',f)).json();let completed=false;
    const node=modal('确认恢复为新团队',`<div class="team-operation-note"><strong>校验已通过</strong><p>原团队保持原样；成员、邀请和原有权限不恢复，你将成为新团队的唯一负责人。</p></div><dl class="team-metrics"><div><dt>共享空间</dt><dd>${preview.counts.spaces}</dd></div><div><dt>资料</dt><dd>${preview.counts.documents}</dd></div><div><dt>附件</dt><dd>${preview.counts.files}</dd></div></dl><p>来源团队：${esc(preview.organization_name)}<br>备份时间：${esc(new Date(preview.created_at).toLocaleString())}<br>资料保留原版本，原作者记录作为来源信息保留；操作历史保留在备份中，不写入新团队日志。预览 15 分钟后过期。</p><label>新团队名称<input name="name" required maxlength="80" value="${esc(preview.suggested_name)}"></label><label class="team-confirm"><input type="checkbox" name="confirmed" required>我已查看预览，同意创建独立副本</label>`,async values=>{
      const restored=await(await request('/backups/restore',{preview_id:preview.preview_id,password:secret,name:values.get('name'),confirmed:true})).json();
      completed=true;secret='';await onRestored(restored);toast('恢复完成，已创建独立团队副本');
    },'确认恢复');
    node.addEventListener('close',()=>{secret='';if(!completed)request('/backups/previews/'+preview.preview_id,undefined,'DELETE').catch(()=>{});});
  },'检查备份并预览');
}

export async function teamDiagnostics(active){
  const value=await(await request(`/organizations/${active.org}/diagnostics`,undefined,'GET')).json(),r=value.requests,i=value.integrity;
  const ms=n=>!r.available?'采集暂不可用':n==null?'暂无样本':`${n.toFixed(1)} ms`;
  const node=modal('团队运行诊断',`<p>当前团队的最近 24 小时、最多 5,000 条请求样本；不采集资料正文、密码或查询内容。耗时包含响应传输，适合观察趋势。</p><dl class="team-metrics"><div><dt>资料 / 附件</dt><dd>${value.counts.documents} / ${value.counts.files}</dd></div><div><dt>请求样本</dt><dd>${r.samples}</dd></div><div><dt>服务错误 / 请求错误</dt><dd>${r.server_errors} / ${r.client_errors}</dd></div><div><dt>P50 耗时</dt><dd>${ms(r.p50_ms)}</dd></div><div><dt>P95 耗时</dt><dd>${ms(r.p95_ms)}</dd></div><div><dt>资料结构检查</dt><dd>${i.healthy?'通过':'需检查'}</dd></div></dl><p>缺失索引 ${i.index_missing} 条，孤立索引 ${i.index_orphans} 条，附件长度异常 ${i.file_size_mismatches} 个。此处为结构检查，附件完整哈希在导出备份时验证。</p><p>最近备份生成：${value.last_backup_prepared_at?esc(new Date(value.last_backup_prepared_at).toLocaleString()):'尚无记录'}；生成记录不等于已下载或已验证可恢复。</p><div class="team-buttons"><button type="button" class="sb-btn" data-refresh>刷新诊断</button><button type="button" class="sb-btn" data-diagnostics-export>下载诊断报告</button></div>`,null);
  node.querySelector('[data-refresh]').onclick=async()=>{try{await teamDiagnostics(active);node.close();}catch(e){node.querySelector('[role=status]').textContent=e.message;}};
  node.querySelector('[data-diagnostics-export]').onclick=async e=>{e.currentTarget.disabled=true;try{save(await(await request(`/organizations/${active.org}/diagnostics/export`,undefined,'GET')).blob(),'team-diagnostics.zip');}catch(err){node.querySelector('[role=status]').textContent=err.message;}finally{e.target.disabled=false;}};
}

export function teamOperations(active){
  const node=modal('团队备份与诊断','<p>负责人和管理员可以导出当前团队备份、查看运行情况。恢复会创建独立副本。</p><div class="team-buttons"><button class="sb-btn primary" type="button" data-backup>导出加密备份</button><button class="sb-btn" type="button" data-diagnostics>查看运行诊断</button></div>',null);
  node.querySelector('[data-backup]').onclick=()=>{node.close();backupTeam(active);};
  node.querySelector('[data-diagnostics]').onclick=async()=>{try{await teamDiagnostics(active);node.close();}catch(e){node.querySelector('[role=status]').textContent=e.message;}};
}
