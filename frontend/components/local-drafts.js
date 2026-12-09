const ttl=7*86400000;
export function createDraftStore(storage,now=()=>Date.now()){
  const key='diet-unsent-v1';
  function read(){try{const value=JSON.parse(storage?.getItem(key)||'{}');return value&&typeof value==='object'&&!Array.isArray(value)?value:{};}catch{return {};}}
  return {
    get(id){const row=read()[id];return row&&now()-row.at<ttl&&now()>=row.at?row.value:null;},
    set(id,value){try{if(!storage)return false;const rows=read();for(const k of Object.keys(rows))if(now()-rows[k]?.at>=ttl)delete rows[k];rows[id]={at:now(),value};const keep=Object.entries(rows).sort((a,b)=>b[1].at-a[1].at).slice(0,30);storage.setItem(key,JSON.stringify(Object.fromEntries(keep)));return true;}catch{return false;}},
    remove(id){try{const rows=read();delete rows[id];storage?.setItem(key,JSON.stringify(rows));return true;}catch{return false;}},
  };
}
export function formValues(form){return [...form.elements].filter(e=>e.name&&!['password','file','submit','button'].includes(e.type)).map(e=>({name:e.name,type:e.type,choice:e.value,value:e.type==='checkbox'||e.type==='radio'?e.checked:e.value}));}
export function restoreValues(form,values){if(!Array.isArray(values))return;for(const row of values){for(const el of [...form.elements].filter(e=>e.name===row.name&&e.type===row.type&&(!['checkbox','radio'].includes(e.type)||e.value===row.choice))){if(el.readOnly||el.disabled)continue;if(['checkbox','radio'].includes(el.type))el.checked=!!row.value;else el.value=String(row.value??'');}}}
export function suggestedMeal(date=new Date()){const hour=date.getHours();return hour<10?'breakfast':hour<15?'lunch':hour<21?'dinner':'snack';}
