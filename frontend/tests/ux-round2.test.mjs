import test from 'node:test';import assert from 'node:assert/strict';
import {createDraftStore,suggestedMeal,formValues,restoreValues} from '../components/local-drafts.js';
const storage=()=>{const map=new Map();return {getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v)};};
test('reload restores unsent text and never crosses account stores',()=>{
 const a=storage(),b=storage();createDraftStore(a).set('quick:2026-12-05','鸡蛋一份');assert.equal(createDraftStore(a).get('quick:2026-12-05'),'鸡蛋一份');assert.equal(createDraftStore(b).get('quick:2026-12-05'),null);
});
test('expired drafts and corrupt storage are harmless; quota failure is detectable',()=>{
 const s=storage();createDraftStore(s,()=>0).set('x','text');assert.equal(createDraftStore(s,()=>8*86400000).get('x'),null);
 assert.equal(createDraftStore({getItem:()=>'{bad'}).get('x'),null);assert.equal(createDraftStore({getItem:()=>null,setItem:()=>{throw Error('quota');}}).set('x','text'),false);
});
test('dialog recovery retains empty values and checks but never secrets or locked values',()=>{
 const form={elements:[{name:'name',type:'text',value:''},{name:'pinned',type:'checkbox',checked:false},{name:'secret',type:'password',value:'secret'}]};
 const values=formValues(form);assert.equal(values.length,2);form.elements[0].value='changed';restoreValues(form,values);assert.equal(form.elements[0].value,'');assert.equal(form.elements[1].checked,false);
 form.elements[0].readOnly=true;restoreValues(form,[{name:'name',type:'text',value:'overwrite'}]);assert.equal(form.elements[0].value,'');
});
test('suggested meal covers four daily periods without any model request',()=>{
 for(const [hour,meal] of [[8,'breakfast'],[12,'lunch'],[18,'dinner'],[23,'snack']])assert.equal(suggestedMeal(new Date(2026,11,5,hour)),meal);
});
