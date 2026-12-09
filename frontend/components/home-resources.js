export function createHomeResources(paths,fetcher,now=()=>Date.now()){
 const records=new Map();
 return {
  read(name){return records.get(name);},
  invalidate(name){const r=records.get(name);if(r)r.at=-Infinity;},
  async load(names,{force=false,onSettled}={}){
   return Promise.all(names.map(async name=>{
    const previous=records.get(name);if(!force&&previous?.data!==undefined&&now()-previous.at<30000){onSettled?.(name);return;}
    const token=Symbol(name),record={...previous,token,loading:true};records.set(name,record);
    try{const data=await fetcher(paths[name]);if(records.get(name)?.token===token)records.set(name,{data,at:now(),loading:false});}
    catch(error){if(records.get(name)?.token===token)records.set(name,{data:previous?.data,at:-Infinity,error:error.message||'读取失败',loading:false});}
    finally{onSettled?.(name);}
   }));
  },
 };
}
