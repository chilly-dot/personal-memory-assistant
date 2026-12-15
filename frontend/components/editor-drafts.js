// One entry per draft keeps independent windows from replacing a shared map.
export function createEditorDrafts(storage,now=()=>Date.now()){
  const prefix='personal-editor-draft-v1:';
  function ids(){if(!storage?.keys)throw Error('当前页面尚不支持草稿保存，请重启软件');return storage.keys().filter(k=>k.startsWith(prefix)).map(k=>k.slice(prefix.length));}
  function get(id){const raw=storage.getItem(prefix+id);if(!raw)return null;let row;try{row=JSON.parse(raw);}catch{throw Error('草稿损坏，请保留浏览器数据');}if(!row||row.id!==id||!Number.isFinite(row.at)||!row.value)throw Error('草稿格式不正确');return row;}
  return {
    get,
    list(kind){return ids().map(id=>{try{return get(id);}catch(error){return {id,at:0,value:{kind,label:'无法读取的草稿'},error:error.message};}}).filter(r=>r&&(!kind||r.value.kind===kind)).sort((a,b)=>b.at-a.at);},
    put(id,value){if(!ids().includes(id)&&ids().length>=30)throw Error('已有30份草稿，请先清理旧草稿');storage.setItem(prefix+id,JSON.stringify({id,at:now(),value}));},
    remove(id){if(!storage)throw Error('浏览器存储不可用');storage.removeItem(prefix+id);}
  };
}
export function changedFields(base,current){return Object.fromEntries(Object.entries(current).filter(([k,v])=>JSON.stringify(v)!==JSON.stringify(base?.[k])));}
