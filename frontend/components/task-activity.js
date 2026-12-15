// Keep task controls in the existing sidebar; reuse the same DOM in a narrow-screen dialog.
let controller=null;
const labels={running:'执行中',waiting_approval:'待确认',waiting_input:'待补充',failed:'执行失败',paused:'已暂停',interrupted:'已中断',cancelled:'已取消',completed:'已结束'};
export function activityLabel(task){return task?labels[task.status]||'查看任务':'任务与事件';}
export function initTaskActivity(){
  if(controller)return controller;
  const panel=document.getElementById('events-panel'),host=panel?.parentElement;
  if(!host)return ()=>{};
  const narrow=matchMedia('(max-width:1100px)');
  const dialog=document.createElement('dialog');dialog.id='task-activity-dialog';dialog.className='task-activity-dialog';dialog.setAttribute('aria-label','任务与事件');document.body.append(dialog);
  const opener=document.createElement('button');opener.type='button';opener.className='sb-btn activity-opener';opener.id='chat-activity-open';
  opener.setAttribute('aria-haspopup','dialog');opener.setAttribute('aria-controls',dialog.id);opener.setAttribute('aria-expanded','false');opener.textContent='任务与事件';
  document.querySelector('.chat-agent-toolbar').append(opener);
  const tabs=[...panel.querySelectorAll('[data-activity-tab]')];
  function select(name){
    for(const tab of tabs){const active=tab.dataset.activityTab===name;tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;document.getElementById(tab.getAttribute('aria-controls')).hidden=!active;}
  }
  tabs.forEach((tab,index)=>{
    tab.addEventListener('click',()=>select(tab.dataset.activityTab));
    tab.addEventListener('keydown',event=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
      select(tabs[next].dataset.activityTab);tabs[next].focus();
    });
  });
  opener.onclick=()=>{if(!narrow.matches)return;dialog.append(panel);dialog.showModal();opener.setAttribute('aria-expanded','true');};
  panel.querySelector('[data-activity-close]').onclick=()=>dialog.close();
  dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
  dialog.addEventListener('close',()=>{host.append(panel);opener.setAttribute('aria-expanded','false');if(narrow.matches)opener.focus({preventScroll:true});});
  narrow.addEventListener('change',()=>{if(!narrow.matches&&dialog.open){dialog.close();host.append(panel);}});
  let previousId=null,previousStatus=null;
  controller=task=>{
    const attention=task&&['waiting_approval','waiting_input','failed','interrupted'].includes(task.status);
    opener.textContent=task?'任务与事件 · '+activityLabel(task):'任务与事件';opener.dataset.attention=String(Boolean(attention));
    document.getElementById('activity-task-empty').hidden=Boolean(task);
    const taskTab=document.getElementById('activity-task-tab');taskTab.textContent=task?'任务 · '+activityLabel(task):'任务';
    if(task&&(task.id!==previousId||(attention&&task.status!==previousStatus)))select('task');
    if(!task)select('events');
    previousId=task?.id;previousStatus=task?.status;
  };
  return controller;
}
