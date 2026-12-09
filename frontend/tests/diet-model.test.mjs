import test from 'node:test';
import assert from 'node:assert/strict';
import {localDay,shiftDay,number,ratio,chartPoints,draftPayload,portionPreview} from '../components/diet-model.js';
test('local calendar and month transitions',()=>{
  assert.equal(localDay(new Date(2026,11,5,0,5)),'2026-12-05');
  assert.equal(shiftDay('2026-12-31',1),'2027-01-01');
  assert.equal(shiftDay('2024-03-01',-1),'2024-02-29');
});
test('unknown nutrients stay unknown and progress stays finite',()=>{
  assert.equal(number(null),'—');assert.equal(number(0),'0');assert.equal(ratio(200,100),1);
  assert.equal(ratio(null,100),0);assert.equal(ratio(100,null),0);assert.equal(ratio(Infinity,100),0);
});
test('chart never adds artificial zero measurements',()=>{
  const chart=chartPoints([{day:'a',weight_kg:80},{day:'b',weight_kg:null},{day:'c',weight_kg:78}],'weight_kg');
  assert.equal(chart.points.length,2);assert.deepEqual(chart.points.map(p=>p.v),[80,78]);
  assert.equal(chartPoints([{weight_kg:null}],'weight_kg').path,'');
});
test('draft preserves user food identity, quantities and unknown macros',()=>{
  const value=draftPayload({day:'2026-12-05',meal:'lunch',items:[{food:{id:'food1',name:'餐品',kcal:432,protein_g:null,carb_g:null,fat_g:null},amount:.5,unit:'serving'}]});
  assert.equal(value.items[0].food_id,'food1');assert.equal(value.items[0].amount,.5);assert.equal(value.items[0].protein_g,null);
});
test('portion preview respects fixed serving basis and unknown gram conversion',()=>{
  const f={basis:'serving',kcal:432,serving_grams:null};
  assert.equal(portionPreview(f,.5,'serving'),216);
  assert.equal(portionPreview(f,100,'g'),null);
  assert.equal(portionPreview({...f,serving_grams:125},62.5,'g'),216);
  assert.equal(portionPreview({basis:'100g',kcal:116},150,'g'),174);
});
