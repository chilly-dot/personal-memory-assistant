import {api,collection,esc,totals} from './plugin-workspace.js';

function render(root,data){
  const {chosen,items,totals:t}=data;
  root.querySelector('.pw-totals').innerHTML=totals([['今日重点',t.selected+' / 3'],['待推进',t.pending],['已完成',t.completed]]);
  const focus=window.pmEnabledPlugins?.has('focus');
  root.querySelector('.r6-stage').innerHTML=`<header><h2>今天的顺序</h2><small>${data.day}</small></header>
    <div class="r6-three">${Array.from({length:3},(_,i)=>{
      const r=chosen[i];
      if(!r)return `<article><small>第 ${i+1} 件</small><p>从下方选择一项待办</p></article>`;
      const button=(action,text,primary=false)=>`<button data-act="${action}" data-id="${esc(r.id)}" class="${primary?'pw-primary':''}">${text}</button>`;
      return `<article class="r6-${r.status}"><small>第 ${i+1} 件 · ${r.status==='completed'?'已完成':r.status==='missing'?'请移出':esc(r.due_at?.replace('T',' ')||'无截止日')}</small>
        <h3>${esc(r.title)}</h3><footer>${r.status==='pending'?(focus?button('focus','专注',true):'')+button('complete','完成'):''}
        ${i?button('up','前移'):''}${button('remove','移出')}</footer></article>`;
    }).join('')}</div>`;
  root.querySelector('.pw-tools').innerHTML='<h2>待选任务</h2><button data-act="reload">刷新</button>';
  root.querySelector('.pw-list').innerHTML=items.map(r=>`<article class="pw-doc"><div>
    <small>${r.yesterday?'昨天未完成 · ':''}${esc(r.due_at?.replace('T',' ')||'无截止日')}</small><h3>${esc(r.title)}</h3></div>
    ${chosen.length<3?`<button data-act="add" data-id="${esc(r.id)}">＋ 加入</button>`:''}</article>`).join('')||'<p>没有匹配的待办。可以先在待办清单中新建任务。</p>';
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>今日安排</h2>
    <p>${chosen.length===3?'今天已选满三项。可先移出一项再替换。':'昨天没做完的重点排在最前，其余按重要程度和截止时间排序。'}</p>
    <small>移出只改变今日顺序。完成会同步更新原待办，重复任务按原规则继续。</small>
    ${!focus?'<p>启用番茄专注后，可从重点任务开始计时。</p>':''}</section>`;
}

export function mount(view){
  return collection(view,'priorities',{},render,async(act,id,data,q,load)=>{
    if(act==='primary')return window.switchView('todos');
    if(act==='focus')return window.switchView('focus',id);
    const ids=data.chosen.map(r=>r.id),index=ids.indexOf(id);
    try{
      if(act==='complete'){
        if(!confirm('确认同步完成这条待办？'))return;
        await api('priorities/'+encodeURIComponent(id)+'/complete',{day:data.day,revision:data.revision,
          task_revision:data.chosen[index].revision,confirmed:true});
      }else{
        if(act==='add')ids.push(id);
        else if(act==='remove')ids.splice(index,1);
        else if(act==='up'&&index>0)[ids[index-1],ids[index]]=[ids[index],ids[index-1]];
        else return;
        await api('priorities',{id:data.day,ids,revision:data.revision});
      }
      await load();
      if(act==='add')view.scrollTo({top:0});
    }catch(e){await load();throw e;}
  });
}
