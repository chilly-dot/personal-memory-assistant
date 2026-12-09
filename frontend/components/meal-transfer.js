const meals=new Set(['breakfast','lunch','dinner','snack']);
const text=(value,max,label)=>{if(typeof value!=='string'||!value.trim()||value.length>max)throw Error(label+'不正确');return value.trim();};
const nutrient=value=>{if(value===null||value===undefined)return null;if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>10000)throw Error('营养数据超出范围');return value;};
export function normalizeMeals(rows){
 if(!Array.isArray(rows)||rows.length>12)throw Error('组合餐应为最多12组的列表');
 return rows.map(row=>{
  if(!row||!meals.has(row.meal)||!Array.isArray(row.items)||!row.items.length||row.items.length>20)throw Error('餐次或食物数量不正确');
  return {name:text(row.name,40,'组合名称'),meal:row.meal,items:row.items.map(item=>{
   if(!item||!['g','serving'].includes(item.unit)||typeof item.amount!=='number'||!Number.isFinite(item.amount)||item.amount<=0||item.amount>20000)throw Error('食物用量或单位不正确');
   if(item.food_id!==null&&item.food_id!==undefined&&(typeof item.food_id!=='string'||item.food_id.length>80))throw Error('食物引用不正确');
   return {food_id:item.food_id||null,name:text(item.name,100,'食物名称'),amount:item.amount,unit:item.unit,...Object.fromEntries(['kcal','protein_g','carb_g','fat_g'].map(k=>[k,nutrient(item[k])]))};
  })};
 });
}
export function exportMeals(rows){return JSON.stringify({schema:'personal-memory-meal-groups',version:1,groups:normalizeMeals(rows)},null,2);}
export function parseMeals(source){
 if(typeof source!=='string'||new TextEncoder().encode(source).length>200000)throw Error('文件不能超过200KB');let value;try{value=JSON.parse(source);}catch{throw Error('文件不是有效的JSON组合餐备份');}
 if(value?.schema!=='personal-memory-meal-groups'||value.version!==1)throw Error('不支持的组合餐备份格式或版本');return normalizeMeals(value.groups);
}
export function mergeMeals(existing,incoming){
 const rows=normalizeMeals(existing),known=new Set(rows.map(r=>JSON.stringify(r)));let duplicates=0;
 for(const row of normalizeMeals(incoming)){const key=JSON.stringify(row);if(known.has(key)){duplicates++;continue;}rows.push(row);known.add(key);}
 if(rows.length>12)throw Error('合并后超过12组，请减少导入选择或先移除不需要的组合');return {rows,duplicates,added:rows.length-existing.length};
}
export function restoreMeal(existing,removed,index){const normalized=normalizeMeals([removed])[0],rows=normalizeMeals(existing);if(rows.some(r=>JSON.stringify(r)===JSON.stringify(normalized)))return rows;if(rows.length>=12)throw Error('当前已满12组，无法撤销；新组合保持不变');rows.splice(Math.min(index,rows.length),0,normalized);return rows;}
