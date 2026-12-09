// Persist the original request BEFORE sending. Resume only by explicit user action.
export function createWriteIntents(api,storage,uuid=()=>crypto.randomUUID()){
 const key='diet-write-intents-v1',running=new Map();
 function read(){const raw=storage?.getItem(key);if(!raw)return [];let rows;try{rows=JSON.parse(raw);}catch{throw Error('待核对保存记录无法读取，请保留浏览器数据并检查备份');}if(!Array.isArray(rows))throw Error('待核对保存记录格式不正确');return rows;}
 function put(row){const rows=read(),i=rows.findIndex(r=>r.id===row.id);if(i<0){if(rows.length>=30)throw Error('已有30笔待核对保存，请先处理后再记录');rows.push(row);}else rows[i]=row;if(!storage)throw Error('无法保留保存凭据，尚未发送请求');storage.setItem(key,JSON.stringify(rows));}
 async function execute(row){
  if(running.has(row.id))return running.get(row.id);
  const work=(async()=>{
   if(row.phase==='done')return {row:row.draft,result:row.result,scope:row.scope};
   let draft;try{draft=await api('/drafts','POST',{...row.payload,client_token:row.id});}
   catch(error){if([400,404,422].includes(error.status))storage.setItem(key,JSON.stringify(read().filter(r=>r.id!==row.id)));throw error;}
   row={...row,draft,phase:row.confirm?'confirm':'done'};put(row);
   if(row.confirm){const result=await api('/drafts/'+draft.id+'/confirm','POST',{expected_revision:draft.revision});row={...row,result,phase:'done'};put(row);}
   return {row:draft,result:row.result,scope:row.scope};
  })();running.set(row.id,work);try{return await work;}finally{running.delete(row.id);}
 }
 return {
  list(){return read().map(r=>({id:r.id,scope:r.scope,day:r.payload.day,meal:r.payload.meal,phase:r.phase,confirm:r.confirm,count:r.payload.items.length}));},
  async run(scope,payload,confirm=true){const rows=read();let row=rows.find(r=>r.scope===scope)||rows.find(r=>r.confirm===confirm&&JSON.stringify(r.payload)===JSON.stringify(payload));if(row&&(JSON.stringify(row.payload)!==JSON.stringify(payload)||row.confirm!==confirm))throw Error('上一笔保存结果尚待核对。请先使用“核对原保存”，避免重复记餐。');if(!row){row={id:uuid(),scope,payload:JSON.parse(JSON.stringify(payload)),confirm,phase:'create'};put(row);}return execute(row);},
  resume(id){const row=read().find(r=>r.id===id);if(!row)throw Error('待核对保存已不存在');return execute(row);},
  acknowledge(scope){if(!storage)throw Error('无法更新本机保存凭据');storage.setItem(key,JSON.stringify(read().filter(r=>r.scope!==scope)));},
 };
}
