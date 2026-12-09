export const countValue=value=>Number.isFinite(Number(value))?Math.max(0,Math.floor(Number(value))):0;
const DAY=86400000;
function dayNumber(key) {
  if(!/^\d{4}-\d{2}-\d{2}$/.test(key))return null;
  const stamp=Date.parse(key+'T00:00:00Z');
  return Number.isFinite(stamp)&&new Date(stamp).toISOString().slice(0,10)===key?stamp/DAY:null;
}
export function localDateKey(date=new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}
/** Calendar days, carrying cumulative totals through days without new records. */
export function growthSeries(raw,days=7,today=localDateKey()) {
  const end=dayNumber(today);
  if(end===null)return [];
  days=[7,30,90].includes(Number(days))?Number(days):7;
  const entries=(Array.isArray(raw)?raw:[]).map(row=>({day:dayNumber(String(row.date)),count:countValue(row.count)})).filter(row=>row.day!==null&&row.day<=end).sort((a,b)=>a.day-b.day);
  if(!entries.length)return [];
  const values=new Map(entries.map(row=>[row.day,row.count]));
  const start=end-days+1;
  let total=0;
  for(const row of entries)if(row.day<start)total=row.count;
  return Array.from({length:days},(_,i)=>{
    const day=start+i;
    if(values.has(day))total=values.get(day);
    return {date:new Date(day*DAY).toISOString().slice(0,10),count:total};
  });
}
/** Integer tick labels: small counts never produce repeated zero labels. */
export function chartAxis(maximum) {
  maximum=countValue(maximum);
  const rough=Math.max(1,maximum/5),power=10**Math.floor(Math.log10(rough));
  const step=[1,2,3,5,10].find(n=>n*power>=rough)*power;
  const max=Math.max(1,Math.ceil(maximum/step))*step;
  return {max,step,ticks:Array.from({length:Math.round(max/step)+1},(_,i)=>i*step)};
}
export function categoryDistribution(raw={}) {
  const entries=Object.entries(raw||{}).map(([id,value])=>({id,count:countValue(value)})).filter(row=>row.count>0).sort((a,b)=>Number(a.id==='other')-Number(b.id==='other')||b.count-a.count||a.id.localeCompare(b.id));
  const total=entries.reduce((sum,row)=>sum+row.count,0);
  return {total,entries:entries.map(row=>({...row,share:row.count/total,percent:(row.count/total*100).toFixed(1)}))};
}
export function accessRanking(raw=[]) {
  const rows=(Array.isArray(raw)?raw:[]).map(row=>({...row,title:String(row.title||'未命名记忆'),count:countValue(row.count)})).filter(row=>row.count>0).sort((a,b)=>b.count-a.count).slice(0,8);
  const max=rows[0]?.count||1;
  return rows.map((row,i)=>({...row,rank:i+1,percent:row.count/max*100}));
}
