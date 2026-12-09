// Independent, context-keyed resources. Failed requests retain only matching cached data.
export const resourceNames={day:'当天记录',profile:'目标资料',candidates:'记餐食物',library:'食物搜索',trend:'趋势'};
export function resourceRequests(c){return {
  day:`/day?day=${c.day}`,profile:'/profile',candidates:'/foods?archived=false&limit=300',
  library:!c.search&&!c.archived?'/foods?archived=false&limit=300':`/foods?q=${encodeURIComponent(c.search)}&archived=${c.archived}&limit=300`,
  trend:`/trends?end=${c.day}&days=${c.days}`,
};}
export function createDietResources(api){
  const records=new Map();let clock=0;
  function trim(name){const settled=[...records.entries()].filter(([,r])=>r.name===name&&!r.pending).sort((a,b)=>a[1].at-b[1].at);while(settled.length>20)records.delete(settled.shift()[0]);}
  return {
    read(name,c){return records.get(name+':'+resourceRequests(c)[name])?.data;},
    error(name,c){return records.get(name+':'+resourceRequests(c)[name])?.error;},
    stats(){return {entries:records.size,pending:[...records.values()].reduce((n,r)=>n+r.pending,0)};},
    async load(names,c,onSettled){
      const paths=resourceRequests(c),batch=new Map();
      return Promise.all(names.map(async name=>{
        const path=paths[name],key=name+':'+path,ticket=Symbol(name),record=records.get(key)||{name,pending:0};record.pending++;record.ticket=ticket;record.at=++clock;records.set(key,record);
        try{if(!batch.has(path))batch.set(path,Promise.resolve(api(path)));const data=await batch.get(path);if(record.ticket===ticket){record.data=data;delete record.error;}return {name,ok:true};}
        catch(error){if(record.ticket===ticket)record.error=error.message||'连接失败';return {name,ok:false};}
        finally{record.pending--;trim(name);onSettled?.(name);}
      }));
    },
  };
}
