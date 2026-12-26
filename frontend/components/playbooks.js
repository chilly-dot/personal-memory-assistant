import {api,collection,dialog,esc,totals,toast,today} from './plugin-workspace.js';

const ideas=[
  {title:'出差准备',steps:[{title:'核对行程与票据',offset:0},{title:'检查证件和行李',offset:1},{title:'确认出发时间',offset:2}]},
  {title:'项目交付',steps:[{title:'确认交付清单',offset:0},{title:'完成测试和验收',offset:2},{title:'提交最终文件',offset:3}]}
];

function edit(row,load){
  const id=row?.id||crypto.randomUUID().replaceAll('-','');
  const form=dialog(row?.id?'编辑模板':'新建清单模板',`<label>模板名称<input required name="title" maxlength="100" placeholder="例如 每月报销" value="${esc(row?.title)}"></label>
    <small>用天数安排步骤。0 代表起始日，1 代表第二天。每份模板最多 12 项。</small>
    <div class="r6-steps"></div><button type="button" data-add>＋ 添加步骤</button>`,'保存模板',async v=>{
    const steps=Array.from(form.querySelectorAll('.r6-step'),el=>({
      title:el.querySelector('[type=text]').value.trim(),offset:Number(el.querySelector('[type=number]').value)
    }));
    if(!steps.length)throw Error('请至少保留一项任务');
    if(new Set(steps.map(s=>s.title.replace(/\s/g,''))).size!==steps.length)throw Error('步骤名称重复，请合并或区分任务');
    await api('playbooks',{id,revision:row?.revision||0,title:v.title,steps});
    await load({archived:false,offset:0,q:''});toast('模板已保存，尚未生成待办');
  });
  const box=form.querySelector('.r6-steps');
  function add(step={}){
    if(box.childElementCount>=12)return toast('每份模板最多 12 项','err');
    const el=document.createElement('div');el.className='r6-step';
    el.innerHTML=`<label>任务名称<input type="text" maxlength="180" required value="${esc(step.title)}"></label>
      <label>几天后<input type="number" step="1" min="0" max="365" required value="${step.offset??0}"></label><button type="button">移除</button>`;
    el.querySelector('button').onclick=()=>el.remove();box.append(el);
  }
  (row?.steps||[{}]).forEach(add);
  form.querySelector('[data-add]').onclick=()=>add();
}

function preview(row){
  dialog('选择起始日',`<strong>${esc(row.title)}</strong><label>起始日期<input name="day" type="date" required value="${today()}" min="1900-01-01" max="2099-12-31"></label>
    <small>同一模板和起始日只能生成一批待办。</small>`,'预览日期',async v=>{
    const body={day:v.day,revision:row.revision};
    const base='playbooks/'+row.id;
    const result=await api(base+'/preview',body);
    dialog('核对待办清单',`<strong>${esc(row.title)} · ${result.items.length} 项</strong>
      <div class="r6-check">${result.items.map(s=>`<p><b>${esc(s.due_at)}${s.due_at<today()?'（已过期）':''}</b> ${esc(s.title)}</p>`).join('')}</div>
      <small>确认后将按这些截止日创建待办。之后修改或归档模板不会改变已生成的任务。</small>`,'确认生成待办',async()=>{
      const result=await api(base+'/apply',{...body,confirmed:true});
      toast('已添加 '+result.created+' 项待办');
    });
  });
}

function render(root,{items,totals:t},q){
  root.querySelector('.pw-totals').innerHTML=totals([['可用模板',t.active],['模板步骤',t.steps],['已归档',t.archived]]);
  root.querySelector('.pw-tools').innerHTML=`<nav><button data-act="active" aria-pressed="${!q.archived}">常用模板</button>
    <button data-act="archived" aria-pressed="${q.archived}">已归档</button></nav><button data-act="todos">查看待办</button>`;
  root.querySelector('.pw-list').innerHTML=items.map(r=>`<article class="pw-doc"><div><h2>${esc(r.title)}</h2>
    <ol class="r6-check">${r.steps.map(s=>`<li><b>${s.offset?'＋'+s.offset+' 天':'起始日'}</b> ${esc(s.title)}</li>`).join('')}</ol>
    <footer>${r.archived?'':`<button data-id="${r.id}" class="pw-primary" data-act="preview">生成待办</button><button data-id="${r.id}" data-act="edit">编辑</button>`}
    <button data-act="archive" data-id="${r.id}">${r.archived?'恢复':'归档'}</button></footer></div></article>`).join('')||
    '<p>暂无匹配的模板。可以自己新建，也可从参考清单开始。</p>';
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>参考清单</h2><p>点选后可以修改，保存前不会写入数据。</p>
    <nav>${ideas.map((r,i)=>`<button data-act="idea" data-id="${i}">${r.title}</button>`).join('')}</nav>
    <p>生成清单后，在「今日三件事」里挑出优先任务。</p></section>`;
}

export function mount(view){
  return collection(view,'playbooks',{archived:false},render,async(act,id,data,q,load)=>{
    if(act==='todos')return window.switchView('todos');
    if(act==='active'||act==='archived')return load({archived:act==='archived',offset:0});
    const row=data.items.find(r=>r.id===id);
    if(act==='idea')return edit(ideas[id],load);
    if(act==='primary'||act==='edit')return edit(row,load);
    if(act==='preview')return preview(row);
    if(act==='archive'){
      await api('playbooks/'+id+'/archive',{revision:row.revision,archived:!row.archived});await load();
    }
  });
}
