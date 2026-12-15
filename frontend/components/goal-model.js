export const goalStatus={active:'进行中',paused:'已暂停',completed:'已确认完成',archived:'已归档'};
export const goalDomains={general:'日常目标',work:'工作项目',learning:'学习科研',fitness:'饮食健身',career:'求职准备'};
export const sourceKinds={memory:'记忆',todo:'待办',diet_day:'饮食与体重',career:'求职记录'};
export function progressLabel(p){return `${Number(p.completed_todos)} / ${Number(p.existing_todos)} 项现有待办已完成${p.missing_todos?' · '+Number(p.missing_todos)+' 项关联已缺失':''}`;}
export function createGoalIntent(storage,uuid=()=>crypto.randomUUID().replaceAll('-','')){
 const key='goal-write-intent-v1';let running=null;
 function pending(){const raw=storage?.getItem(key);if(!raw)return null;let row;try{row=JSON.parse(raw);}catch{throw Error('目标保存凭据损坏，请先核对原记录');}if(!row?.body||!/^[a-f0-9]{32}$/.test(row.body.request_id)||!/^\/api\/goals(?:\/[a-f0-9]{32}\/actions)?$/.test(row.path))throw Error('目标保存凭据无效，请保留本机数据并核对');return row;}
 function clear(){if(!storage)throw Error('本机保存凭据不可用');storage.removeItem(key);}
 async function send(api,row){if(running)return running;running=(async()=>{const result=await api(row.path,'POST',row.body);clear();return result;})();try{return await running;}finally{running=null;}}
 return {pending,clear,run(api,path,body){let row=pending();const payload=JSON.parse(JSON.stringify(body));if(row){const old={...row.body};delete old.request_id;if(row.path!==path||JSON.stringify(old)!==JSON.stringify(payload))throw Error('上一笔目标保存结果尚待核对，请先处理保存提示');}else{if(!storage)throw Error('本机凭据无法保存，尚未发送请求');row={path,body:{...payload,request_id:uuid()}};storage.setItem(key,JSON.stringify(row));}return send(api,row);},resume(api){const row=pending();if(!row)throw Error('没有待核对保存');return send(api,row);}};
}
