import {api, collection, dialog, esc, toast, totals} from './plugin-workspace.js';

const clock=t=>new Date(t).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
const modes={due:'待复习',all:'全部卡片',archived:'已归档'};
function render(root,data,query,load){
  const t=data.totals;
  root.querySelector('.pw-totals').innerHTML=totals([['到期待复习',t.due+' 张'],['今天已复习',t.studied+' 张'],['学习中',t.active+' 张']]);
  const tools=root.querySelector('.pw-tools');
  tools.innerHTML=`<nav aria-label="卡片状态">${Object.entries(modes).map(([k,v])=>`<button data-act="mode" data-id="${k}" aria-pressed="${query.mode===k}">${v}</button>`).join('')}</nav>
    <select aria-label="卡组"><option value="">所有卡组</option>${data.decks.map(d=>`<option value="${esc(d)}">${esc(d)}</option>`).join('')}</select>`;
  const select=tools.querySelector('select');
  select.value=query.deck;
  select.onchange=()=>load({offset:0,deck:select.value});
  const due=query.mode==='due';
  root.querySelector('.pw-list').innerHTML=data.items.map(r=>`<article class="pw-doc"><div>
    <div class="pw-meta"><span class="pw-tag">${esc(r.deck)}</span>已练习 ${r.reviews} 次
    <time>${r.archived?'已归档':r.due<=data.now?'待复习':clock(r.due)+' 复习'}</time></div>
    <h3 class="pw-question">${esc(r.question)}</h3>
    <details><summary>查看答案</summary><div class="pw-note pw-answer">${esc(r.answer)}</div>
    ${due?`<footer>${[['again','忘了'],['hard','有点难'],['good','记住了'],['easy','很熟悉']].map(([k,v])=>`<button data-act="grade" data-id="${r.id}" data-grade="${k}" class="${k==='good'?'pw-primary':''}">${v}</button>`).join('')}</footer>`:''}</details>
    <footer>${r.archived?'':`<button data-act="edit" data-id="${r.id}">编辑</button>`}
      <button data-act="archive" data-id="${r.id}">${r.archived?'恢复':'归档'}</button></footer></div></article>`).join('')||
      `<div class="pw-empty"><img src="/static/assets/library-reference/sleeping-books.png" alt="">
      <h3>${query.q?'没有匹配的问题':due&&t.active?'当前卡组暂无到期卡片':query.mode==='archived'?'暂时没有归档卡片':'从一个问题开始'}</h3>
      <p>${due&&data.next?'下一次复习在 '+clock(data.next):'可以手动创建，或从记忆库挑选资料。'}</p>
      <button data-act="${query.q?'reset':'primary'}">${query.q?'重置筛选':'新建卡片'}</button></div>`;
  root.querySelector('.pw-side').innerHTML=`<section class="pw-panel"><h2>把记忆变成练习</h2>
    <p>选一条记忆作为答案，自己写下想记住的问题。</p><button class="pw-primary" data-act="memory">从记忆库选取</button></section>
    <section class="pw-panel"><h2>下次复习</h2><p>${data.next?clock(data.next)+'（北京时间）':'暂无后续安排'}</p>
    <p>忘了会在 10 分钟后重试。记住后，复习间隔依次为 1、3、7、14、30、60 天。很熟悉可前进两级，有点难则回退一级，最短 1 天。</p>
    <button data-act="reload">刷新到期卡片</button></section>`;
}

function edit(row,deck,load,source){
  return dialog(row?'编辑卡片':'新建卡片',`<label>卡组<input name="deck" required maxlength="40" value="${esc(row?.deck||deck||'默认卡组')}"></label>
    <label>问题<input name="question" maxlength="280" required placeholder="例如，实验的关键结论是什么？" value="${esc(row?.question||'')}"></label>
    <label>答案<textarea name="answer" rows="6" required maxlength="6000">${esc(row?.answer||source?.text||'')}</textarea></label>
    <small>${source?(source.truncated?'只带入前 6000 字。':'')+'保存后是独立副本，原记忆修改或删除不会同步到卡片。':row?'修改问答内容后，将重新安排复习。':'保存后即可开始复习。'}</small>`,'保存卡片',async v=>{
      if(row)await api('reviewcards/'+row.id,{...v,revision:row.revision},'PUT');
      else await api('reviewcards',v);
      await load({mode:'due',offset:0,q:'',deck:''});
    });
}

function pick(deck,load){
  let matches=[],serial=0;
  const form=dialog('选取记忆',`<label>搜索记忆<input name="q" maxlength="100" placeholder="输入关键词"></label>
    <div class="pw-picks"></div><small>最多展示最近更新的 12 条。点击一条，核对答案后再保存。</small>`,'搜索',async()=>{});
  const box=form.querySelector('.pw-picks');
  async function search(){
    const token=++serial;
    try{
      const result=await api('reviewcards/sources?q='+encodeURIComponent(form.elements.q.value));
      if(token!==serial)return;
      matches=result.items;
      box.innerHTML=matches.map((s,i)=>`<button type="button" data-pick="${i}">${esc((s.title||s.text).slice(0,80))}</button>`).join('')||'<p>没有匹配的记忆</p>';
    }catch(e){box.textContent=e.message;}
  }
  form.onsubmit=e=>{e.preventDefault();search();};
  box.onclick=e=>{
    const b=e.target.closest('[data-pick]');if(!b)return;
    form.closest('dialog').close();edit(null,deck,load,matches[b.dataset.pick]);
  };
  search();
}

export function mount(view){
  return collection(view,'reviewcards',{mode:'due',deck:''},render,async(act,id,data,query,load,b)=>{
    if(act==='primary')return edit(null,query.deck,load);
    if(act==='memory')return pick(query.deck,load);
    if(act==='mode')return load({mode:id,offset:0});
    const row=data.items.find(r=>r.id===id);
    if(!row)return;
    if(act==='edit')return edit(row,query.deck,load);
    if(act==='archive')await api('reviewcards/'+id+'/archive',{revision:row.revision,archived:!row.archived});
    if(act==='grade'){
      const next=await api('reviewcards/'+id+'/grade',{revision:row.revision,rating:b.dataset.grade});
      toast('下一次复习 · '+clock(next.due),'ok');
    }
    await load();
  });
}
