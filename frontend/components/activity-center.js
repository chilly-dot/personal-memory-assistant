// Count-only requests. Raw notifications and meeting text stay in their workspaces.
let generation=0, timer, visible, enabled, classic;

async function number(path){
  const response=await fetch('/api/'+path,{cache:'no-store'});
  if(!response.ok)throw Error('unavailable');
  return response.json();
}
function badge(total){
  const bell=document.getElementById('shell-notifications');
  bell.querySelector('.activity-count')?.remove();
  if(classic)return;
  bell.setAttribute('aria-label',total?'消息中心，待处理 '+total+' 条':'消息中心与待办提醒');
  if(total){
    const count=document.createElement('span');
    count.className='activity-count';
    count.textContent=total>99?'99+':String(total);
    bell.append(count);
  }
}
const cards=[
  ['inbox','待处理消息','inbox/overview',r=>[r.pending,'今天收到且待处理 '+r.today+' 条']],
  ['todos','未完成待办','todos/stats',r=>[r.pending,'当前逾期 '+r.overdue+' 项']],
  ['minutes','会议待跟进','minutes/overview',r=>[r.pending,'未转待办的行动项 '+r.unassigned+' 个']]
];
export function updateActivity(tools,legacy){
  enabled=tools;
  classic=legacy;
  generation++;
  clearTimeout(timer);
  visible=null;
  badge(0);
  if(!legacy&&tools.get('inbox')?.enabled)schedule();
}
function schedule(){
  clearTimeout(timer);
  timer=setTimeout(()=>refresh(visible?.isConnected&&visible.closest('dialog[open]')?visible:null),180);
}
function refresh(panel){
  if(classic||!enabled)return;
  const version=++generation;
  for(const [id,,path,values] of cards){
    if((!panel&&id!=='inbox')||!enabled.get(id)?.enabled)continue;
    const tile=panel?.querySelector('[data-target='+id+']');
    number(path).then(data=>{
      if(generation!==version)return;
      const [n,info]=values(data);
      if(id==='inbox')badge(n);
      if(tile){
        tile.querySelector('strong').textContent=n;
        tile.querySelector('small').textContent=info;
      }
    }).catch(()=>{
      if(generation!==version)return;
      if(id==='inbox')badge(0);
      if(tile){
        tile.querySelector('strong').textContent='—';
        tile.querySelector('small').textContent='暂时无法获取，点击查看';
      }
    });
  }
}
export function renderActivity(container,tools){
  clearTimeout(timer);
  visible=document.createElement('section');
  visible.className='activity-center';
  visible.innerHTML=`<h3>今天要跟进的事</h3><div class="activity-grid">${cards.map(([id,label])=>{
    const p=tools.get(id);
    return `<button type="button" data-target="${id}"><b>${label}</b>
      <strong>${p.enabled?'…':'—'}</strong><small>${p.enabled?'正在核对':p.outdated?'更新后查看':'启用后查看'}</small></button>`;
  }).join('')}</div><h3>快捷操作</h3><div class="activity-shortcuts">
    <button data-target="inbox" data-paste>＋ 粘贴消息</button><button data-target="minutes" data-create>＋ 新建纪要</button>
    <button data-target="reminders">查看待办提醒</button><button data-target="weekly">查看周报</button></div>
    <p>仅汇总已启用工具。会议待跟进只包含未归档纪要中已转为待办、尚未完成的行动项。</p>`;
  container.replaceChildren(visible);
  refresh(visible);
}
window.addEventListener('memory-event',e=>{if(e.detail?.type==='mobile_sync')schedule();});
window.addEventListener('inbox-changed',schedule);
window.addEventListener('todo-changed',()=>{if(visible?.closest('dialog[open]'))schedule();});
window.addEventListener('focus',schedule);
