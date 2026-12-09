import test from 'node:test';import assert from 'node:assert/strict';
import {mealCandidates,repeatItems,createSavedMeals} from '../components/diet-shortcuts.js';
import {chartPoints} from '../components/diet-model.js';
test('recent and pinned foods lead, archived foods never appear, input order is not mutated',()=>{
 const foods=[{id:'generic',reference:true,status:'active'},{id:'fixed',pinned:true,status:'active'},{id:'old',status:'archived'}];
 assert.deepEqual(mealCandidates(foods,[{food:{id:'fixed'}}]).map(f=>f.id),['fixed','generic']);assert.equal(foods[0].id,'generic');
});
test('repeat retains quantities and missing macros, and selects only the requested meal',()=>{
 const entries=[{meal:'breakfast',food:{id:'x',name:'鸡蛋',kcal:70,protein_g:null},amount:.5,unit:'serving'},{meal:'lunch',food:{name:'米饭'},amount:100,unit:'g'}];
 const items=repeatItems(entries,'breakfast');assert.equal(items.length,1);assert.equal(items[0].amount,.5);assert.equal(items[0].protein_g,null);assert.equal(items[0].food_id,'x');
});
test('saved meals persist separately from expiring drafts and keep at most 12 groups',()=>{
 const map=new Map(),s={getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v)};const a=createSavedMeals(s);a.set(Array.from({length:20},(_,i)=>({name:String(i),items:[]})));assert.equal(createSavedMeals(s).get().length,12);
 assert.equal(createSavedMeals({getItem:()=>'{bad'}).get().length,0);
});
test('missing chart dates break the line rather than fabricating continuous measurements',()=>{
 const chart=chartPoints([{day:'2026-12-01',v:70},{day:'2026-12-02',v:null},{day:'2026-12-03',v:69},{day:'2026-12-04',v:68}],'v');
 assert.equal((chart.path.match(/M/g)||[]).length,2);assert.equal((chart.path.match(/L/g)||[]).length,1);assert.equal(chart.points.length,3);
});
