import {api,collection,dialog,esc,totals,shiftDay,toast} from './plugin-workspace.js';

const states={active:'待办理',soon:'30 天内',late:'已过期',done:'已办理',all:'全部'};
function editor(r,today,load){
  const request_id=crypto.randomUUID().replaceAll('-','');
  const kinds=['证件','订阅','保修','合同','其他'];
  const name=r?.title.replace(/^【[^】]+到期】/,'')||'';
  const min=r?.day&&r.day>=today?shiftDay(r.day,1):today;
  const form=dialog(r?'办理续期':'新增到期提醒',`<label>事项名称<input name="title" required maxlength="110" placeholder="例如 家庭宽带" value="${esc(name)}"></label>
    <small>名称将显示在待办与提醒中，请勿填写证件号码或密码。</small>
    <label>类型<select name="kind">${kinds.map(k=>`<option ${k===r?.kind?'selected':''}>${k}</option>`).join('')}</select></label>
    <label>${r?'新':''}到期日<input name="day" type="date" required min="${min}" max="2099-12-31"></label>
    <label>提前办理<select name="advance">${[0,1,3,7,14,30,60,90].map(n=>`<option value="${n}" ${n===7?'selected':''}>${n?'提前 '+n+' 天':'仅到期日'}</option>`).join('')}</select></label>
    <div class="r5-box" role="status"></div>
    <small>${r?'将完成原待办并新增下一期。':'会创建一条待办。'}在个人记忆助手运行时，按北京时间提醒。</small>`,
    r?'确认续期':'确认创建待办',async v=>{
      const body={...v,advance:Number(v.advance),request_id,confirmed:true};
      await api(r?'expiry/'+r.id+'/renew':'expiry',r?{...body,revision:r.revision}:body);
      toast(r?'已续期，旧记录可在已办理中查看':'已添加到待办');
      await load({status:'active',offset:0,q:''});
    });
  function preview(){
    const {day,advance}=form.elements;
    const box=form.querySelector('[role=status]');
    if(!day.value||!day.validity.valid){box.textContent='选择到期日后可预览提醒日期。';return;}
    const early=shiftDay(day.value,-Number(advance.value));
    box.textContent=early<today?'提前提醒日已过，请缩短提前天数。':
      (advance.value==='0'?'':early+' 提前办理，')+day.value+' 到期，均在 09:00 提醒。';
  }
  form.onchange=preview;preview();
}

function render(root,{items,totals:t},q){
  root.querySelector('.pw-totals').innerHTML=totals([['待办理',t.active],['30 天内到期',t.soon],['已过期',t.late]]);
  root.querySelector('.pw-tools').innerHTML=`<nav>${Object.entries(states).map(([key,v])=>`<button data-act="filter" data-id="${key}" aria-pressed="${q.status===key}">${v}</button>`).join('')}</nav>`;
  root.querySelector('.pw-list').innerHTML=items.map(r=>{
    const done=r.status==='done';
    const when=done?'已办理':r.left===null?'日期待核对':r.left<0?'已过期 '+(-r.left)+' 天':r.left?'还有 '+r.left+' 天':'今天到期';
    return `<article class="pw-doc"><div><small class="r5-${r.status}">${when}</small><h2>${esc(r.title)}</h2>
      <p>${esc(r.day||'未设置日期')}${r.day?' 到期':''}${r.advance_at?' · '+esc(r.advance_at.replace('T',' '))+' 提前办理':''}${r.enabled?'':' · 闹钟已关闭'}</p>
      ${done?'':r.repeat?'<small>已设为重复待办，请在待办清单中管理。</small>':`<footer><button class="pw-primary" data-act="renew" data-id="${esc(r.id)}">办理续期</button>
        <button data-act="finish" data-id="${esc(r.id)}">标记已办理</button></footer>`}</div></article>`;
  }).join('')||'<p>当前没有符合条件的到期事项。</p>';
  root.querySelector('.pw-side').innerHTML='<section class="pw-panel"><h2>提醒规则</h2><p>到期日和提前办理日都会加入同一条待办。可在待办清单中修改日期、关键时间或关闭闹钟。</p><p>续期只更新提醒，不会代你付款或办理业务。</p><small>停用插件后，已创建的待办和提醒仍然有效。迁移时请备份待办。</small></section>';
}

export function mount(view){
  return collection(view,'expiry',{status:'active'},render,async(act,id,data,q,load)=>{
    if(act==='filter')return load({status:id,offset:0});
    const row=data.items.find(r=>r.id===id);
    if(act==='primary'||act==='renew')return editor(row,data.today,load);
    if(act==='finish'&&confirm('同步完成这条待办并结束本期提醒？')){
      await api('expiry/'+id+'/complete',{confirmed:true,revision:row.revision});await load();
    }
  });
}
