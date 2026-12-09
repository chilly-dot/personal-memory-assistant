export const meals = {breakfast:'早餐', lunch:'午餐', dinner:'晚餐', snack:'加餐'};
export function localDay(date = new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
}
export function shiftDay(day, offset) {
  const value = new Date(day + 'T12:00:00'); value.setDate(value.getDate() + offset); return localDay(value);
}
export function number(value, digits = 1) {
  return value === null || value === undefined || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString('zh-CN', {maximumFractionDigits:digits});
}
export function ratio(value, target) {
  return Number.isFinite(value) && Number.isFinite(target) && target > 0 ? Math.max(0,Math.min(1,value/target)) : 0;
}
export function sourceLabel(food) {
  return food.source === 'estimate' ? '估算' : food.source === 'label' ? '标签录入' : '自定义固定';
}
export function portionPreview(food, amount, unit) {
  if(!Number.isFinite(amount)||amount<=0)return null;
  let scale;
  if(food.basis==='100g'){
    if(unit==='serving'&&!food.serving_grams)return null;
    scale=amount*(unit==='g'?1:food.serving_grams)/100;
  } else {
    if(unit==='g'&&!food.serving_grams)return null;
    scale=unit==='serving'?amount:amount/food.serving_grams;
  }
  return food.kcal===null||food.kcal===undefined?null:Math.round((food.kcal*scale+Number.EPSILON)*10)/10;
}
export function draftPayload(row) {
  return {day:row.day, meal:row.meal, note:row.note || '', items:row.items.map(item => ({
    food_id:item.food.id || null, name:item.food.name, amount:item.amount, unit:item.unit,
    kcal:item.food.kcal, protein_g:item.food.protein_g, carb_g:item.food.carb_g, fat_g:item.food.fat_g, notes:item.notes || '',
  }))};
}
export function chartPoints(points, key, width=560, height=150) {
  const measured = points.map((p,i)=>({i,v:p[key],day:p.day})).filter(p=>p.v !== null && p.v !== undefined && Number.isFinite(p.v));
  if (!measured.length) return {points:[], path:'', low:null, high:null};
  const values=measured.map(p=>p.v); const min=Math.min(...values),max=Math.max(...values);
  const pad=Math.max(.4,(max-min)*.2), low=min-pad,high=max+pad;
  const coords=measured.map(p=>({...p,x:12+p.i/Math.max(1,points.length-1)*(width-24),y:12+(high-p.v)/(high-low)*(height-24)}));
  return {points:coords,path:coords.map((p,i)=>`${i&&p.i===coords[i-1].i+1?'L':'M'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '),low,high};
}
