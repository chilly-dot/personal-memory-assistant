const KEY='pending-agent-start-v1';
export function createAgentStartIntent(storage,newId=()=>crypto.randomUUID()){
  const read=()=>{const raw=storage?.getItem(KEY);if(!raw)return null;const value=JSON.parse(raw);if(!value.id||!value.payload)throw Error('待核对启动记录无法读取，请保留浏览器数据');return value;};
  return {read,prepare(payload){const old=read();if(old){if(JSON.stringify(old.payload)!==JSON.stringify(payload))throw Error('上次任务启动结果待核对，请先点击“核对上次启动”，新输入已保留');return old;}if(!storage)throw Error('本机恢复存储不可用，未发送任务');const value={id:newId(),payload};storage.setItem(KEY,JSON.stringify(value));return value;},confirm(saveBookmark){if(saveBookmark()!==true)return false;storage.removeItem(KEY);return true;},clear(){storage?.removeItem(KEY);}};
}
