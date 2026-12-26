import {actions,api,categories,dialog,esc,options,toast} from './plugin-workspace.js';

const names={todo:'待办线索',change:'时间变更',bill:'消费与收款',other:'普通消息'};
const done={minutes:'已存纪要',todo:'已建待办',update:'已更新待办',bill:'已转草稿',ignore:'已忽略'};
const button=(act,id,label,strong=false)=>`<button data-act="${act}" data-id="${esc(id)}" class="${strong?'pw-primary':''}">${esc(label)}</button>`;
function card(row,linked){
  const {id,action:a,hint:h}=row;
  const controls=[];
  if(a){
    if(a.action==='minutes')controls.push(button('meeting',id,'查看纪要',true));
    if(a.action==='bill')controls.push(button('ledger',id,'查看记账'));
    if(['todo','update'].includes(a.action))controls.push(button('todos',id,'查看待办'));
  }else{
    if(row.matches.length)controls.push(button('update',id,'核对已有待办',true));
    if(linked&&h.kind==='bill')controls.push(button('bill',id,'转记账草稿',true));
    controls.push(button('todo',id,'建待办',h.kind!=='bill'&&!row.matches.length));
    if(linked&&h.kind!=='bill')controls.push(button('bill',id,'转记账草稿'));
    controls.push(button('draft',id,'整理为纪要'));
    controls.push(button('ignore',id,'忽略'));
  }
  const time=new Date(row.posted_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});
  return `<article class="pw-message"><div class="pw-meta"><span class="pw-tag">${a?(a.automatic?'自动 · ':'')+done[a.action]:names[h.kind]}</span>
    <span>${esc(row.package)}</span><time>${esc(time)}</time></div>
    ${row.title?'<h3>'+esc(row.title)+'</h3>':''}<p class="pw-raw">${esc(row.text)}</p>
    ${!a&&h.due?'<div class="pw-hint">提取时间　'+esc(h.due.replace('T',' '))+' · 请核对</div>':''}
    ${!a&&row.matches.length?'<p class="pw-notice">可能关联「'+esc(row.matches[0].title)+'」，请先核对，避免重复创建。</p>':''}
    ${a?.label?'<p>'+esc(a.label)+'</p>':''}
    <footer>${controls.join('')}${row.mobile?button('trust',id,'设置规则'):''}</footer></article>`;
}

export function mount(view){
  const root=view.querySelector('.pw'),find=s=>root.querySelector(s);
  let status='open',q='',offset=0,state,serial=0,range={};
  async function refresh(){
    const request=++serial;
    const data=await api('inbox?'+new URLSearchParams({status,q,offset,...range}));
    if(request!==serial||!root.isConnected)return;
    window.dispatchEvent(new Event('inbox-changed'));
    if(offset>0&&!data.items.length){offset=Math.max(0,offset-30);return refresh();}
    state=data;
    find('.activity-filter')?.remove();
    find('nav').innerHTML=[['open','待处理 '+data.pending],['done','已处理 '+data.done],['all','全部']]
      .map(([key,text])=>`<button aria-pressed="${status===key}" data-act="status" data-id="${key}">${text}</button>`).join('');
    if(range.start)find('nav').insertAdjacentHTML('afterend',`<div class="activity-filter">${esc(range.start)} 至 ${esc(range.end)} <button data-act="clear-period">清除日期</button></div>`);
    const rule=data.rule;
    find('.pw-rule').innerHTML=rule?`<p>来自 ${esc(rule.package)}，包含「${esc(rule.keyword)}」</p><p>只处理新通知中时间明确的单一事项。每天最多 10 条。</p><button data-act="off">关闭规则</button>`:
      '<p>当前关闭。在已同步的通知下点击「设置规则」，选择可信来源和关键词。变更或不确定的消息留给你核对。</p>';
    find('.pw-link').innerHTML=data.linked?'已允许转记账草稿 · 每笔都需核对':'<button data-act="plugins">设置记账联动 →</button>';
    find('.pw-items').innerHTML=data.items.map(row=>card(row,data.linked)).join('')||
      `<div class="pw-empty"><img src="/static/assets/todo-reference/checklist-cat.png" alt=""><h2>${q?'没有匹配的消息':status==='open'?'暂时没有待处理消息':'这里还没有消息'}</h2><p>可以粘贴一条通知，核对提取的时间和事项。</p><button data-act="paste">粘贴消息</button></div>`;
    if(offset||offset+30<data.total)find('.pw-items').insertAdjacentHTML('beforeend',
      `<footer>${offset?button('prev','','上一页'):''}${offset+30<data.total?button('next','','下一页'):''}</footer>`);
  }
  function reload(){refresh().catch(e=>toast(e.message,'err'));}
  find('.pw-search').onsubmit=e=>{e.preventDefault();q=find('input').value.trim();offset=0;reload();};
  find('input').onsearch=()=>find('.pw-search').requestSubmit();
  function onSync(e){
    if(root.isConnected&&!view.hidden&&e.detail?.type==='mobile_sync'&&!root.querySelector('input:focus'))reload();
  }
  window.addEventListener('memory-event',onSync);
  root.addEventListener('workspace-release',()=>{
    serial++;state=null;
    window.removeEventListener('memory-event',onSync);
  },{once:true});
  actions(root,async(act,id)=>{
    if(act==='clear-period'){range={};offset=0;return refresh();}
    if(act==='refresh')return refresh();
    if(act==='status'){status=id;offset=0;return refresh();}
    if(act==='next'||act==='prev'){offset+=act==='next'?30:-30;view.scrollTop=0;return refresh();}
    if(['devices','plugins'].includes(act)){
      window.switchView('settings');document.querySelector('[data-sblock='+act+']').click();return;
    }
    if(act==='paste')return dialog('粘贴消息',`<label>消息正文<textarea name="text" required maxlength="4000" rows="6" placeholder="例如，明天下午 5 点前提交开题报告"></textarea></label><small>本地提取，请勿粘贴验证码或口令。同一天相同的内容只保存一次。</small>`,'整理消息',async v=>{
      const saved=await api('inbox/paste',v);
      range={};status=saved.duplicate?'all':'open';offset=0;q='';find('input').value='';
      toast(saved.duplicate?'已有相同消息，未重复保存':'已加入待处理','ok');reload();
    });
    if(act==='off'){await api('inbox/rule',{},'PUT');return refresh();}
    const row=state.items.find(r=>r.id===id);
    if(!row)return;
    const h=row.hint;
    if(act==='ledger')return window.switchView('ledger',row.action.month);
    if(act==='todos')return window.switchView('todos',row.action.target);
    if(act==='meeting')return window.switchView('minutes',{meetingId:row.action.target});
    if(act==='draft'){
      if(!await window.pmToolAccess('minutes','inbox')){
        toast('未转入，请在会议纪要权限中勾选整理消息');return;
      }
      if(!root.isConnected||view.hidden)return;
      window.switchView('minutes',{meetingText:row.text,meetingTitle:(row.title||row.text.split(/[。；\n]/)[0]).slice(0,120),
        day:row.day,inbox:{id:row.id,posted_at:row.posted_at}});
      return;
    }
    if(act==='trust')return dialog('只信任指定来源',`<p>来源应用　${esc(row.package)}</p>
      <label>必须包含的关键词<input name="keyword" minlength="2" maxlength="40" required placeholder="例如，开题报告"></label>
      <small>替换已有规则。仅对今后由安卓同步、时间明确的通知自动新建本地待办。不会改期、记账或发送消息。应用内不同发件人也可能触发，每 24 小时最多 10 条。</small>`,
      '启用自动创建',async v=>{await api('inbox/rule',{source_id:id,...v},'PUT');reload();});
    async function decide(values){
      const receipt=await api('inbox/decide/'+id,{action:act,...values});
      if(['todo','update'].includes(receipt.action))window.dispatchEvent(new Event('todo-changed'));
      toast(receipt.duplicate?'这条消息已处理':done[receipt.action],'ok');reload();
    }
    if(act==='ignore')return decide({});
    const preview=`<p class="pw-quote">${esc(row.text)}</p>`;
    if(act==='bill'){
      const cat=/饭|餐|鸡腿|奶茶|咖啡|外卖/.test(row.text)?'餐饮':'其他';
      return dialog('转为记账草稿',preview+`<label>商户或摘要<input name="title" value="${esc(h.merchant)}" maxlength="100" required></label>
      <div class="pw-pair"><label>金额（元）<input name="amount" value="${esc(h.amount)}" type="number" min="0.01" step="0.01" required></label>
      <label>收支<select name="kind">${options(['支出','收入'],h.income?'收入':'支出')}</select></label></div>
      <label>分类<select name="category">${options(categories,cat)}</select></label><small>记账日期按消息时间 ${row.day} 填写，仅传递表单中的字段。草稿不计入收支。</small>`,'发送到智能记账',({kind,...v})=>decide({...v,income:kind==='收入'}));
    }
    const updating=act==='update',hasTime=h.due.includes('T');
    const form=dialog(updating?'核对待办时间':'创建待办',preview+(updating?
      `<label>要更新的待办<select name="target">${row.matches.map(t=>`<option value="${esc(t.id)}">${esc(t.title)} · ${esc(t.due||'未设时间')}</option>`).join('')}</select></label>`:
      `<label>待办标题<input name="title" value="${esc(h.title)}" maxlength="180" required></label>`)+
      `<div class="pw-pair"><label>截止日期<input type="date" name="day" value="${h.due.slice(0,10)}" ${updating?'required':''}></label>
       <label>具体时间<input type="time" name="time" value="${hasTime?h.due.slice(11):''}"></label></div>
       <small>使用北京时间。${updating?'仅修改截止时间，已有独立关键时间点请在待办页核对。':'没有明确日期时可留空。'}</small>`,
      updating?'确认改期':'确认创建',({day,time,...v})=>{
        if(time&&!day)throw Error('请填写截止日期');
        if(updating)v.revision=row.matches.find(t=>t.id===v.target).revision;
        return decide({...v,due:day+(time?'T'+time:'')});
      });
    return form;
  });
  return key=>{
    range=key?.start&&key.end?{start:key.start,end:key.end}:{};
    status=range.start?'all':'open';q='';offset=0;find('input').value='';
    return refresh();
  };
}
