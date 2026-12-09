export function mealCandidates(candidates,entries=[]){
 const recent=[...entries].reverse().map(e=>e.food.id);return candidates.filter(f=>f.status==='active').sort((a,b)=>{
  const score=f=>(recent.includes(f.id)?100-recent.indexOf(f.id):0)+(f.pinned?20:0)+(f.reference?0:5);
  return score(b)-score(a);
 });
}
export function repeatItems(entries,meal){return entries.filter(e=>e.meal===meal).map(e=>({food_id:e.food.id||null,name:e.food.name,amount:e.amount,unit:e.unit,kcal:e.food.kcal,protein_g:e.food.protein_g,carb_g:e.food.carb_g,fat_g:e.food.fat_g}));}
export function createSavedMeals(storage){const key='diet-saved-meals-v1';return {
 get(){try{const rows=JSON.parse(storage?.getItem(key)||'[]');return Array.isArray(rows)?rows.slice(0,12):[];}catch{return [];}},
 set(rows){try{if(!storage)return false;storage.setItem(key,JSON.stringify(rows.slice(0,12)));return true;}catch{return false;}},
};}
