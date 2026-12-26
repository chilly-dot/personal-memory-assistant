import {api,collection,dialog,esc,totals,toast} from './plugin-workspace.js';

const clockChannel=typeof BroadcastChannel==='function'?new BroadcastChannel('pm-focus-clock'):null;
const notifyClock=()=>clockChannel?.postMessage(window.pmAccount?.id);

function start(load,task=null){
  const id=crypto.randomUUID().replaceAll('-','');
  const form=dialog('开始一轮专注',`<label>专注事项<input name="title" maxlength="180" required value="${esc(task?.title)}"
    placeholder="例如 整理本周实验记录" ${task?'readonly':''}></label>
    <label>时长（分钟）<input type="number" name="minutes" min="1" max="120" step="1" value="25" required></label>
    <nav>${[15,25,45,60].map(n=>`<button type="button" data-min="${n}">${n} 分钟</button>`).join('')}</nav>
    <small>完成记录会保留事项名称。专注结束后，关联待办仍需手动完成。</small>`,'开始计时',async v=>{
    await api('focus/start',{id,title:v.title,minutes:Number(v.minutes),todo_id:task?.id||null});
    notifyClock();await load({offset:0,q:''});
  });
  form.querySelectorAll('[data-min]').forEach(b=>b.onclick=()=>{form.elements.minutes.value=b.dataset.min;});
}

export function mount(view){
  let ticker,active,serial=0;
  const refresh=collection(view,'focus',{},(root,data,q,load)=>{
    clearInterval(ticker);
    const t=data.totals,r=data.active;
    active=r;
    root.querySelector('.pw-totals').innerHTML=totals([['今日专注',t.minutes+' 分钟'],['今日完成',t.count+' 轮'],['累计完成',t.total+' 轮']]);
    root.querySelector('.pw-hero button').textContent=r?'刷新计时':'新建专注';
    const stage=root.querySelector('.r6-stage');
    stage.innerHTML=`<div class="r6-clock"><div><small>${r?r.until?'正在专注':'已暂停':'准备开始'}</small><strong role="timer">25:00</strong></div></div>
      <div><h2>${esc(r?.title||'给自己一段不被打扰的时间')}</h2>
      <p>${r?'本轮 '+r.minutes+' 分钟 · 可以切换到其他页面':'可自定义 1 至 120 分钟，或从「今日三件事」选择任务。'}</p>
      <footer>${r?`<button class="pw-primary" data-act="${r.until?'pause':'resume'}">${r.until?'暂停':'继续'}</button>
        <button data-act="cancel">放弃本轮</button>`:'<button class="pw-primary" data-act="primary">开始专注</button>'}</footer></div>`;
    if(r){
      const delta=(r.until??0)-data.now;
      const started=Date.now();
      const tick=()=>{
        if(!window.pmEnabledPlugins?.has('focus')||!stage.isConnected){clearInterval(ticker);return;}
        const remain=r.until?Math.max(0,delta-(Date.now()-started)):r.remaining;
        const seconds=Math.ceil(remain/1000);
        const timer=stage.querySelector('[role=timer]');
        if(!timer){clearInterval(ticker);return;}
        timer.textContent=String(Math.floor(seconds/60)).padStart(2,'0')+':'+String(seconds%60).padStart(2,'0');
        stage.querySelector('.r6-clock').style.setProperty('--progress',Math.min(100,100-remain/(r.minutes*600))+'%');
        if(!seconds){
          clearInterval(ticker);
          load().then(()=>{if(!active&&window.pmEnabledPlugins?.has('focus'))toast('本轮专注已结束，休息一下吧。');});
        }
      };
      if(r.until)ticker=setInterval(tick,500);
      tick();
    }
    root.querySelector('.pw-tools').innerHTML='<h2>完成记录</h2><button data-act="reload">刷新</button>';
    root.querySelector('.pw-list').innerHTML=data.items.map(row=>`<article class="pw-doc"><div>
      <small>${esc(row.end)}</small><h3>${esc(row.title)}</h3></div><b>${row.minutes} 分钟</b></article>`).join('')||'<p>没有符合条件的完成记录。</p>';
    root.querySelector('.pw-side').innerHTML='<section class="pw-panel"><h2>计时说明</h2><p>同一账号只能进行一轮专注。暂停期间不计时，刷新页面会恢复进度。</p><small>关闭应用后不会弹出提醒，再次打开时按服务端时间结算。放弃的轮次不计入统计。备份仅包含完成记录。</small></section>';
  },async(act,id,data,q,load)=>{
    if(act==='primary')return data.active?load():start(load);
    if(act==='cancel'&&!confirm('放弃本轮专注？这段时间不会计入完成记录。'))return;
    const {revision,id:key}=data.active;
    try{await api('focus/control',{action:act,id:key,revision});notifyClock();}
    finally{await load();}
  });
  if(clockChannel)clockChannel.onmessage=e=>{
    if(e.data===window.pmAccount?.id&&window.pmEnabledPlugins?.has('focus'))refresh();
  };
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden&&!view.hidden&&window.pmEnabledPlugins?.has('focus'))refresh();
  });
  return async key=>{
    const token=++serial;
    await refresh();
    if(!key||token!==serial||view.hidden)return;
    if(active)return toast('请先结束当前专注，再选择另一件事。');
    const task=await api('focus/task/'+encodeURIComponent(key));
    if(token===serial&&!view.hidden&&window.pmEnabledPlugins?.has('focus'))start(refresh,{...task,id:key});
  };
}
