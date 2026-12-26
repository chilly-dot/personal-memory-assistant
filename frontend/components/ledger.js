import {actions,api,categories,dialog,esc,money,options,today,toast} from './plugin-workspace.js';
const amountInput=(value,min='0.01')=>`<input name="amount" type="number" min="${min}" max="99999999.99" step="0.01" inputmode="decimal" required placeholder="0.00" value="${esc(value)}">`;
const btn=(act,row,text,strong=false)=>`<button data-act="${act}" data-id="${row.id}" class="${strong?'pw-primary':''}">${text}</button>`;
const value=r=>`<strong class="${r.kind}">${r.kind==='income'?'+':'−'}${money(Math.round(Number(r.amount)*100))}</strong>`;
function line(row,linked){
  const draft=row.status==='draft';
  return `<article class="pw-line"><span class="pw-tag">${esc(row.category)}</span><div><h3>${esc(row.merchant)}</h3>
    <small>${esc(row.day.slice(5))} · ${esc(row.origin)}${draft?' · 待核对':''}</small>
    ${row.note?'<p>'+esc(row.note)+'</p>':''}</div>${value(row)}
    <footer>${!draft&&row.kind==='expense'?btn('renew',row,'每月提醒'):''}${linked&&!draft&&row.category==='餐饮'&&row.kind==='expense'?btn('meal',row,'记饮食'):''}
    ${btn('edit',row,draft?'核对入账':'编辑',draft)}${btn('delete',row,'删除')}</footer></article>`;
}
export function mount(view){
  const root=view.querySelector('.pw'),find=s=>root.querySelector(s);
  const picker=find('[type=month]'),file=find('[type=file]'),search=find('[type=search]');
  let month=today().slice(0,7),state,serial=0,filter='all',limit=40,deleted=null;
  function render(){
    const {entries,totals,linked}=state;
    const suspects=new Set(state.possible_duplicates||[]);
    if(!suspects.size&&filter==='duplicates')filter='all';
    const review=suspects.size?[['duplicates','疑似重复 '+suspects.size]]:[];
    find('nav').innerHTML=[['all','全部'],['posted','已入账'],['draft','待核对 '+totals.drafts],...review].map(([id,label])=>
      `<button aria-pressed="${filter===id}" data-act="filter" data-id="${id}">${label}</button>`).join('');
    const rows=entries.filter(r=>(filter==='all'||filter===r.status||(filter==='duplicates'&&suspects.has(r.id)))&&(r.merchant+r.category+r.note).toLowerCase().includes(search.value.trim().toLowerCase()));
    find('.pw-items').innerHTML=(deleted?`<div class="pw-notice">已删除「${esc(deleted.merchant)}」 <button data-act="undo">撤销</button></div>`:'')+
      (filter==='duplicates'?'<div class="pw-notice">这些账目日期、收支方向、金额和用途相同。请核对后再删除，多次真实消费可保留。合计仍包含所有已入账记录。</div>':'')+
      (rows.slice(0,limit).map(row=>line(row,linked)).join('')||`<div class="pw-empty"><img src="/static/assets/stats-reference/header-cat.png" alt="">
       <h2>${entries.length?'没有匹配的账目':'这个月还没有账目'}</h2><p>只统计已确认的收支，待核对的草稿可以随时修改。</p><button data-act="new">记一笔</button></div>`)+
      (rows.length>limit?'<button data-act="more">查看更多</button>':'');
  }
  async function refresh(target){
    const selected=/^\d{4}-(0[1-9]|1[0-2])$/.test(target)?target:month;
    const request=++serial;
    const data=await api('ledger?month='+selected);
    if(request!==serial)return;
    if(month!==selected){filter='all';search.value='';limit=40;deleted=null;}
    state=data;month=selected;picker.value=month;
    find('a').href='/api/ledger/export.csv?month='+month;
    const {totals:t,groups,budget}=state;
    const cap=Math.round(Number(budget.amount)*100),left=cap-t.expense;
    find('.pw-totals').innerHTML=[['本月支出',t.expense],['本月收入',t.income],['本月结余',t.income-t.expense]].map(([label,n])=>
      `<div><span>${label}</span><strong>${money(n)}</strong></div>`).join('');
    find('.pw-budget').innerHTML=`<div class="pw-bar"><h2>月度预算</h2><button data-act="budget">${cap?'调整':'设置'}</button></div>${cap?
      `<p class="${left<0?'expense':''}">${left<0?'已超出':'还可用'} <b>${money(Math.abs(left))}</b></p><progress value="${Math.min(t.expense,cap)}" max="${cap}"></progress><small>已支出 ${money(t.expense)} / ${money(cap)}</small>`:
      '<p>设置本月可用金额，随时查看剩余预算。</p>'}`;
    find('.pw-groups').innerHTML=Object.entries(groups).sort((a,b)=>b[1]-a[1]).map(([cat,n])=>
      `<div class="pw-bar"><span>${esc(cat)}</span><b>${money(n)}</b></div><progress value="${n}" max="${t.expense}"></progress>`).join('')||'<p>入账后显示各类支出占比。</p>';
    const peak=Math.max(1,...Object.values(data.trend));
    find('.pw-trend').innerHTML=Object.entries(data.trend).map(([period,n])=>
      `<div class="pw-bar"><span>${period}</span><b>${money(n)}</b></div><progress value="${n}" max="${peak}"></progress>`).join('');
    find('.pw-link').innerHTML=data.linked?'已允许从餐饮支出生成饮食草稿':'<button data-act="plugins">设置饮食联动 →</button>';
    render();
  }
  const reload=target=>refresh(target).catch(e=>{picker.value=month;toast(e.message,'err');});
  search.oninput=()=>{limit=40;if(state)render();};
  picker.onchange=()=>{if(picker.value&&picker.validity.valid)reload(picker.value);else picker.value=month;};
  function edit(row){
    const token=crypto.randomUUID();
    const draft=row?.status==='draft';
    const day=row?.day||(today().startsWith(month)?today():month+'-01');
    const form=dialog(!row?'记一笔':draft?'核对记账草稿':'编辑账目',`<div class="pw-pair">
      <label>收支<select name="kind">${options(['支出','收入'],row?.kind==='income'?'收入':'支出')}</select></label>
      <label>金额（元）${amountInput(row?.amount||'')}</label></div>
      <label>商户或摘要<input name="merchant" required maxlength="100" placeholder="例如，米村拌饭" value="${esc(row?.merchant)}"></label>
      <div class="pw-pair"><label>分类<select name="category">${options(categories,row?.category||'餐饮')}</select></label>
      <label>日期<input type="date" required min="1900-01-01" max="2099-12-31" name="day" value="${day}"></label></div>
      <label>备注<input name="note" maxlength="200" placeholder="可选" value="${esc(row?.note)}"></label>
      <small class="pw-duplicate"></small><label data-separate style="display:none"><input type="checkbox" name="separate"> 确认是另一笔收支</label>`,row&&!draft?'保存修改':'确认入账',async v=>{
        v.kind=v.kind==='收入'?'income':'expense';
        v.separate=v.separate==='on';
        try{
          if(row)await api('ledger/entries/'+row.id,{...v,revision:row.revision},'PUT');
          else await api('ledger/entries',{...v,token});
        }catch(error){
          if(error.message.includes('未重复保存'))form.querySelector('[data-separate]').style.display='flex';
          throw error;
        }
        filter='all';search.value='';toast('账目已保存','ok');reload(v.day.slice(0,7));
      });
    function check(){
      const v=Object.fromEntries(new FormData(form));
      const same=state.entries.some(r=>r.id!==row?.id&&r.status==='posted'&&r.day===v.day&&r.merchant===v.merchant.trim()&&Number(r.amount)===Number(v.amount)&&r.kind===(v.kind==='收入'?'income':'expense'));
      form.querySelector('.pw-duplicate').textContent=same?'当天已有相同商户和金额，请确认是否重复。':'';
    }
    form.oninput=e=>{
      if(e.target.name==='separate')return;
      form.elements.separate.checked=false;
      form.querySelector('[data-separate]').style.display='none';
      check();
    };check();
  }
  file.onchange=async()=>{
    const selected=file.files[0];file.value='';
    if(!selected)return;
    try{
      const data=new FormData();data.append('file',selected);
      const {items,skipped}=await api('ledger/preview',data);
      if(!items.length)throw Error('没有可导入的收支，已跳过 '+skipped+' 行');
      const months=[...new Set(items.map(r=>r.day.slice(0,7)))].sort().reverse();
      dialog('核对导入范围',`<p>识别到 ${items.length} 笔，跳过无效或重复行 ${skipped} 条。共 ${months.length} 个月。</p>
        <div class="pw-quote">${items.map(r=>`<p>${r.day}　${esc(r.merchant)}　${value(r)}</p>`).join('')}</div><small>仅加入对应月份的待核对列表。重复导入同一账单不会重复生成草稿。</small>`,'导入草稿',async()=>{
          const result=await api('ledger/import',{items});
          toast('已添加 '+result.created+' 笔草稿，跳过 '+result.skipped+' 笔重复记录','ok');
          await refresh(months[0]);filter='draft';search.value='';render();
        });
    }catch(e){toast(e.message,'err');}
  };
  actions(root,async(act,id)=>{
    if(act==='new')return edit();
    if(act==='plugins'){window.switchView('settings');document.querySelector('[data-sblock=plugins]').click();return;}
    if(act==='import')return dialog('导入 CSV 账单','<p>支持常见微信、支付宝 CSV 表头和自制表格。金额单位为元，收支列填写「收入」或「支出」。</p><p class="pw-quote">日期,收支,商户,金额,分类,备注<br>2026-12-19,支出,米村拌饭,26.00,餐饮,午餐</p><small>每次最多 4 MB、3000 行。选取后预览，不会调用模型。</small>','选择 CSV 文件',()=>file.click());
    if(act==='today')return refresh(today().slice(0,7));
    if(['prev','next'].includes(act)){
      const dt=new Date(month+'-01T00:00:00Z');
      dt.setUTCMonth(dt.getUTCMonth()+(act==='next'?1:-1));
      const next=dt.toISOString().slice(0,7);
      if(next>='1900-01'&&next<='2099-12')return refresh(next);
      return;
    }
    if(!state)return;
    if(act==='filter'){filter=id;limit=40;return render();}
    if(act==='more'){limit+=40;return render();}
    if(act==='budget')return dialog('设置 '+month+' 预算',`<label>月预算（元）${amountInput(state.budget.amount,'0')}</label><small>设为 0 可关闭本月预算。</small>`,'保存预算',async v=>{
      await api('ledger/budget',{...v,month,revision:state.budget.revision},'PUT');reload();
    });
    if(act==='undo'&&deleted){
      await api('ledger/entries/'+deleted.id+'/undo',{revision:deleted.revision});deleted=null;return refresh();
    }
    const row=state.entries.find(r=>r.id===id);
    if(!row)return;
    if(act==='edit')return edit(row);
    if(act==='delete')return dialog('删除这笔记录？',`<p>${esc(row.merchant)}　${value(row)}</p>`,'删除',async()=>{
      deleted=await api('ledger/entries/'+id+'/delete',{revision:row.revision});reload();
    });
    if(act==='renew'){
      const request_id=crypto.randomUUID().replaceAll('-','');
      return dialog('固定支出提醒',`<label>待办名称<input name="title" value="核对 ${esc(row.merchant)} 续费" required maxlength="180"></label>
        <label>首次提醒时间<input type="datetime-local" name="due_at" required min="${today()}T00:00"></label>
        <small>创建每月重复的待办。完成本期后生成下期，可在待办事项中取消。不会自动付款或记账。</small>`,'创建每月待办',async v=>{
          await api('todos',{...v,request_id,repeat:'monthly'});
          toast('已添加每月重复待办','ok');
        });
    }
    if(act==='meal')return dialog('生成饮食草稿',`<p>${row.day} · ${esc(row.merchant)}</p>
      <label>食物名称<input name="name" required maxlength="100" placeholder="例如，照烧鸡腿饭"></label>
      <label>餐次<select name="meal">${options(['早餐','午餐','晚餐','加餐'],'午餐')}</select></label>
      <small>优先匹配常吃食物。请在饮食记录中填写份量、核对营养并确认，不会发送金额。</small>`,'生成并查看',async v=>{
        const draft=await api('ledger/meal/'+id,{name:v.name,meal:({早餐:'breakfast',午餐:'lunch',晚餐:'dinner',加餐:'snack'})[v.meal],revision:row.revision});
        window.switchView('diet',draft.day);
      });
  });
  return key=>refresh(key?.slice?.(0,7));
}
