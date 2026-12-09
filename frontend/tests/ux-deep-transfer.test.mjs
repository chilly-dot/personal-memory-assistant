import test from 'node:test';import assert from 'node:assert/strict';
import {parseMeals,exportMeals,mergeMeals,restoreMeal} from '../components/meal-transfer.js';
const group={name:'半份早餐',meal:'breakfast',items:[{name:'照烧鸡腿肉',food_id:'fixed',amount:.5,unit:'serving',kcal:432,protein_g:null,carb_g:null,fat_g:null}]};
test('portable round trip preserves fixed quantities, identity and unknown nutrients',()=>{assert.deepEqual(parseMeals(exportMeals([group])),[group]);});
test('malformed, oversized, wrong-version and non-finite imports are rejected before changing data',()=>{
 for(const source of ['{bad',JSON.stringify({version:3}), ' '.repeat(200001),JSON.stringify({schema:'personal-memory-meal-groups',version:1,groups:[{...group,items:[{...group.items[0],amount:-1}]}]})])assert.throws(()=>parseMeals(source));
 assert.throws(()=>exportMeals([{...group,items:[{...group.items[0],kcal:Infinity}]}]));
});
test('merge is deduplicated and all-or-nothing at capacity',()=>{
 assert.equal(mergeMeals([group],[group]).duplicates,1);const full=Array.from({length:12},(_,i)=>({...group,name:'餐'+i}));assert.throws(()=>mergeMeals(full,[group]),/超过12/);assert.equal(full.length,12);
});
test('undo preserves combinations added since removal and cannot silently evict them',()=>{
 const newer={...group,name:'新组合'};assert.deepEqual(restoreMeal([newer],group,0),[group,newer]);const full=Array.from({length:12},(_,i)=>({...group,name:'新'+i}));assert.throws(()=>restoreMeal(full,group,0),/无法撤销/);assert.equal(full.length,12);
});
test('import strips executable and unexpected fields while retaining names as plain text',()=>{
 const rows=parseMeals(exportMeals([{...group,name:'<script>text</script>',secret:'never export'}]));assert.equal(rows[0].name,'<script>text</script>');assert.equal(rows[0].secret,undefined);assert.doesNotMatch(exportMeals(rows),/secret/);
});
