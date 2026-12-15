// One unresolved manual create per account. Never replay on startup.
export function createTodoIntent(api, storage, uuid=()=>crypto.randomUUID().replaceAll('-','')) {
  const key='todo-create-intent-v1'; let running=null;
  function read() {
    const raw=storage?.getItem(key); if(!raw)return null;
    let value;try{value=JSON.parse(raw);}catch{throw Error('待办保存凭据损坏，请保留浏览器数据并检查原记录');}
    if(!value||!/^[a-f0-9]{32}$/.test(value.request_id)||!value.payload||typeof value.payload.title!=='string')throw Error('待办保存凭据格式不正确，请先核对原记录');
    return value;
  }
  function clear(){if(!storage)throw Error('无法更新本机保存凭据');storage.removeItem(key);}
  async function send(row){
    if(running)return running;
    running=(async()=>{
      let result;
      try{result=await api('/api/todos',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({...row.payload,request_id:row.request_id})});}
      catch(error){if([400,422].includes(error.status))clear();throw error;}
      clear();return result;
    })();
    try{return await running;}finally{running=null;}
  }
  return {pending:read,acknowledge:clear,
    run(payload){
      let row=read();
      if(row&&JSON.stringify(row.payload)!==JSON.stringify(payload))throw Error('上一笔待办保存结果尚待核对，请先点击“核对原保存”');
      if(!row){
        if(!storage)throw Error('无法保留保存凭据，尚未发送请求');
        row={request_id:uuid(),payload:JSON.parse(JSON.stringify(payload))};
        storage.setItem(key,JSON.stringify(row));
      }
      return send(row);
    },
    resume(){const row=read();if(!row)throw Error('没有待核对保存');return send(row);}
  };
}
