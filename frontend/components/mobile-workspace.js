import {esc} from './ui.js';

export function initMobileWorkspace() {
  const root=document.querySelector('[data-mobile-workspace]');if(!root)return;
  root.innerHTML=`<hr><h3>手机资料与打卡提醒</h3><p>PC与手机连接同一个云端账号后，共享这里的记录；手机离线饮食会出现在每日饮食的待确认草稿中。</p><div class="chat-actions"><button type="button" class="sb-btn" data-mobile-refresh>刷新资料</button><button type="button" class="sb-btn" data-mobile-add>添加打卡提醒</button></div><p role="status" data-mobile-status></p><div data-mobile-reminders></div><h3>通知收件箱</h3><p>只保存手机明确允许采集的应用通知，尚未自动执行任何操作。</p><div data-mobile-notifications></div>`;
  const status=root.querySelector('[data-mobile-status]');
  async function request(path,options={}) {
    const r=await fetch('/api/mobile-workspace/'+path,options);const d=await r.json();
    if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'资料操作未完成，请刷新后重试');return d;
  }
  async function operation(row,action,values={}) {
    return request('operations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
      operation_id:crypto.randomUUID().replaceAll('-',''),item_id:row?.id||crypto.randomUUID().replaceAll('-',''),kind:'reminder',action,version:row?.version||'',values})});
  }
  async function refresh() {
    try {
      const [reminders,notifications]=await Promise.all([request('records?kind=reminder'),request('records?kind=notification')]);
      const list=root.querySelector('[data-mobile-reminders]');list.replaceChildren();
      for(const row of reminders.items) {
        const card=document.createElement('article');card.className='device-row';
        const text=document.createElement('p');text.textContent=`${row.record.title} · 北京时间 ${row.record.time} · ${row.record.enabled?'已启用':'已暂停'} · 周${row.record.weekdays.map(d=>'一二三四五六日'[d]).join('、')}`;
        const button=document.createElement('button');button.type='button';button.className='sb-btn';button.textContent=row.record.enabled?'暂停提醒':'启用提醒';
        button.addEventListener('click',async()=>{button.disabled=true;try{const {title,time,weekdays,enabled}=row.record;await operation(row,'update',{title,time,weekdays,enabled:!enabled});await refresh()}catch(e){status.textContent=e.message;button.disabled=false}});
        card.append(text,button);list.append(card);
      }
      if(!reminders.items.length)list.textContent='还没有打卡提醒，可在PC或手机端添加。';
      const inbox=root.querySelector('[data-mobile-notifications]');inbox.replaceChildren();
      for(const row of [...notifications.items].reverse().slice(0,30)) {
        const card=document.createElement('article');card.className='device-row';
        const title=document.createElement('strong');title.textContent=row.record.title||'手机通知';
        const body=document.createElement('p');body.textContent=row.record.text;
        const source=document.createElement('small');source.textContent=`${row.record.package} · ${new Date(row.record.posted_at).toLocaleString('zh-CN')}`;
        card.append(title,body,source);inbox.append(card);
      }
      if(!notifications.items.length)inbox.textContent='尚无已授权采集的通知。请在手机上选择应用并授予通知读取权限。';
      status.textContent='已从当前账号读取资料；手机需联网同步后获取新计划。';
    }catch(e){status.textContent=e.message}
  }
  root.querySelector('[data-mobile-add]').addEventListener('click',()=>{
    const dialog=document.createElement('dialog');dialog.className='proactive-dialog';
    dialog.innerHTML=`<h3>添加打卡提醒</h3><form><label>名称<input name="title" maxlength="100" required placeholder="例如：晚间健身"></label><label>北京时间<input name="time" type="time" value="18:00" required></label><fieldset><legend>每周重复</legend>${[...'一二三四五六日'].map((v,i)=>`<label style="display:inline-flex;gap:4px;margin:4px"><input type="checkbox" name="weekday" value="${i}" checked>周${esc(v)}</label>`).join('')}</fieldset><p role="status"></p><button type="button" class="sb-btn" data-cancel>取消</button><button class="sb-btn primary" type="submit">保存提醒</button></form>`;
    dialog.querySelector('[data-cancel]').onclick=()=>dialog.close();dialog.onclose=()=>dialog.remove();
    dialog.querySelector('form').onsubmit=async event=>{
      event.preventDefault();const form=event.currentTarget;const button=form.querySelector('[type=submit]');button.disabled=true;
      try{const weekdays=[...form.querySelectorAll('[name=weekday]:checked')].map(e=>Number(e.value));if(!weekdays.length)throw Error('至少选择一天');await operation(null,'create',{title:form.elements.title.value.trim(),time:form.elements.time.value,weekdays,enabled:true});dialog.close();await refresh()}
      catch(e){form.querySelector('[role=status]').textContent=e.message;button.disabled=false}
    };
    document.body.append(dialog);dialog.showModal();
  });
  root.querySelector('[data-mobile-refresh]').addEventListener('click',refresh);
  document.querySelector('[data-sblock=devices]')?.addEventListener('click',refresh);
  let refreshTimer;
  window.addEventListener('memory-event',event=>{if(event.detail?.type==='mobile_sync'&&!document.querySelector('#device-settings').hidden){clearTimeout(refreshTimer);refreshTimer=setTimeout(refresh,200)}});
}
