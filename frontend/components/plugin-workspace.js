import {esc,toast} from './ui.js';
export {esc,toast};

export async function api(path,data,method='POST'){
  const form=data instanceof FormData;
  const response=await fetch('/api/'+path,data==null?{}:{method,body:form?data:JSON.stringify(data),
    headers:form?{}:{'Content-Type':'application/json'}});
  const result=await response.json().catch(()=>({}));
  if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:response.status===409?'这条记录已经变化，请刷新后重试。':response.status===422?'请检查填写内容、日期和金额。':'服务暂时无法访问，请稍后重试。');
  return result;
}
export function today(){
  return new Date(Date.now()+8*3600000).toISOString().slice(0,10);
}
export function options(items,selected){
  return items.map(item=>`<option ${item===selected?'selected':''}>${esc(item)}</option>`).join('');
}
export function shiftDay(day, delta){
  const d = new Date(day+'T00:00:00Z');
  d.setUTCDate(d.getUTCDate()+delta);
  return d.toISOString().slice(0,10);
}

export function weekStrip(days, selected, label){
  return '<div class="pw-week">'+days.map((d,i)=>`<button data-act="day" data-id="${d.day}" aria-pressed="${selected===d.day}" aria-label="${d.day} ${label(d)}">
    <span>周${'一二三四五六日'[i]}</span><b>${Number(d.day.slice(-2))}</b><span>${label(d)}</span></button>`).join('')+'</div>';
}

export function totals(pairs){
  return pairs.map(([title,value,detail])=>`<div><span>${esc(title)}</span><strong>${esc(String(value))}</strong>${detail?'<small>'+esc(detail)+'</small>':''}</div>`).join('');
}

export function calendar(view, id, render, act){
  const root=view.querySelector('.pw'), picker=root.querySelector('input[type=date]');
  let date=today(), state, serial=0, mode='calendar';
  async function load(next=date){
    const token=++serial;
    root.setAttribute('aria-busy','true');
    try{
      const response=await api(id+'?day='+encodeURIComponent(next)+(id==='weekly'?'&window='+mode:''));
      if(token!==serial)return;
      state=response;
      date=response.day||response.current.start;
      picker.value=date;
      picker.max=id==='weekly'?state.today:'2099-12-31';
      root.querySelector('[data-act=next]').toggleAttribute('data-limit',id==='weekly' && shiftDay(date,7)>state.today || shiftDay(date,7)>'2099-12-31');
      root.querySelector('[data-act=prev]').toggleAttribute('data-limit',shiftDay(date,-7)<'1900-01-01');
      for(const button of root.querySelectorAll('[data-act=next],[data-act=prev]')) button.disabled=button.hasAttribute('data-limit');
      render(root,state,date);
    }catch(e){
      if(token===serial){
        picker.value=date;
        root.querySelector('.pw-content').replaceChildren();
        root.querySelector('.pw-totals').replaceChildren();
        root.querySelector('.pw-export')?.removeAttribute('href');
        state=null;
        toast(e.message,'err');
      }
    }finally{if(token===serial)root.removeAttribute('aria-busy');}
  }
  picker.onchange=()=>{if(picker.value&&picker.validity.valid)load(picker.value);};
  actions(root,(name,key,b)=>{
    if(id==='weekly'&&name==='window'){
      const selected=state?.current.end||today();
      mode=key;
      return load(selected);
    }
    if(name==='today')return load(today());
    if(name==='refresh')return load();
    if(name==='prev'||name==='next')return load(shiftDay(date,name==='prev'?-7:7));
    if(name==='day')return load(key);
    if(state)return act(name,key,state,load,b);
  });
  return key=>{if(id==='weekly'&&key?.window){mode=key.window;return load(key.day||today());}return load(typeof key==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(key)?key:today());};
}

// Shared paging for the optional library workspaces. Discard stale responses on fast filter changes.
export function collection(view,id,initial,render,act){
  const root=view.querySelector('.pw'), form=root.querySelector('.pw-query');
  let serial=0, state, query={...initial,q:'',offset:0};
  async function load(patch={}){
    const next={...query,...patch}, token=++serial;
    if(id==='minutes'){
      if(!next.identity||(!patch.identity&&('q' in patch||'archived' in patch)))delete next.identity;
      if(!patch.start&&('archived' in patch||'identity' in patch)){delete next.start;delete next.end;}
    }
    root.setAttribute('aria-busy','true');
    try{
      const data=await api(id+'?'+new URLSearchParams(next));
      if(token!==serial)return;
      if(next.offset && !data.items.length)return load({...next,offset:0});
      state=data;query=next;
      form.elements.q.value=query.q;
      render(root,data,query,load);
      const pager=root.querySelector('.pw-pager');
      const end=query.offset+data.items.length;
      pager.innerHTML='<span>共 '+data.total+' 项</span>'+
        (query.offset?'<button data-act="prev">上一页</button>':'')+
        (end<data.total?'<button data-act="next">下一页</button>':'');
    }catch(e){
      if(token!==serial)return;
      state=null;
      root.querySelectorAll('.pw-tools,.pw-list,.pw-side,.pw-totals,.pw-pager').forEach(n=>n.replaceChildren());
      toast(e.message,'err');
    }finally{if(token===serial)root.removeAttribute('aria-busy');}
  }
  form.onsubmit=e=>{e.preventDefault();load({offset:0,q:form.elements.q.value.trim()});};
  form.elements.q.onsearch=()=>{if(!form.elements.q.value)load({offset:0,q:''});};
  actions(root,async(name,key,b)=>{
    if(name==='reload')return load();
    if(name==='reset')return load({...initial,q:'',offset:0});
    if(name==='prev'||name==='next'){
      await load({offset:Math.max(0,query.offset+(name==='prev'?-1:1)*(query.limit||20))});
      form.scrollIntoView({block:'nearest'});return;
    }
    if(state)return act(name,key,state,query,load,b);
  });
  return key=>id==='minutes' ? load({identity:key?.meetingId,follow:key?.follow||'all',archived:false,q:'',offset:0,...(key?.start&&key.end?{start:key.start,end:key.end}:{})}) : load();
}

export const categories=['餐饮','交通','购物','居住','学习','娱乐','医疗','工资','其他'];
export const money=cents=>(cents<0?'−¥':'¥')+(Math.abs(cents)/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
export function dialog(title,html,submit,callback){
  const d=document.createElement('dialog');
  d.className='pw-modal';
  d.innerHTML=`<form class="pw"><header><h2>${esc(title)}</h2><button type="button" data-dismiss aria-label="关闭">×</button></header>
    ${html}<p role="alert"></p><footer><button type="button" data-dismiss>取消</button><button class="pw-primary" type="submit">${esc(submit)}</button></footer></form>`;
  const form=d.firstElementChild;
  let saving=false;
  form.onsubmit=async e=>{
    e.preventDefault();
    if(saving)return;
    saving=true;
    const values=Object.fromEntries(new FormData(form));
    form.querySelectorAll('button').forEach(b=>b.disabled=true);
    try{await callback(values,form);d.close();}
    catch(error){form.querySelector('[role=alert]').textContent=error.message;}
    finally{saving=false;form.querySelectorAll('button').forEach(b=>b.disabled=false);}
  };
  d.onclick=e=>{if(e.target.closest('[data-dismiss]')&&!saving)d.close();};
  d.oncancel=e=>{if(saving)e.preventDefault();};
  d.onclose=()=>d.remove();
  document.body.append(d);
  d.showModal();
  return form;
}
export function actions(root,callback){
  root.addEventListener('click',async e=>{
    const b=e.target.closest('button[data-act]');
    if(!b || b.disabled)return;
    b.disabled=true;
    try{await callback(b.dataset.act,b.dataset.id,b);}
    catch(error){toast(error.message,'err');}
    finally{b.disabled=b.hasAttribute('data-limit');}
  });
}
