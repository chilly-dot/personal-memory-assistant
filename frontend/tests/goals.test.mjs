import test from 'node:test';import assert from 'node:assert/strict';
import {createGoalIntent,progressLabel} from '../components/goal-model.js';
import {routeViews,viewFromHash} from '../components/navigation-state.js';
test('goals route is restorable and missing todos are explicit',()=>{assert.ok(routeViews.has('goals'));assert.equal(viewFromHash('#goals'),'goals');assert.match(progressLabel({completed_todos:1,existing_todos:2,missing_todos:1}),/1 项关联已缺失/);});
test('lost goal response retries the original identifier and blocks changed writes',async()=>{
 const store=new Map(),storage={getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
 const intent=createGoalIntent(storage,()=> 'a'.repeat(32));let first=true,ids=[];
 const api=async(p,m,b)=>{ids.push(b.request_id);if(first){first=false;throw Error('response lost');}return {id:b.request_id};};
 await assert.rejects(()=>intent.run(api,'/api/goals',{goal:{title:'原目标'}}),/lost/);
 assert.throws(()=>intent.run(api,'/api/goals',{goal:{title:'另一目标'}}),/待核对/);
 const recovered=createGoalIntent(storage);assert.equal((await recovered.resume(api)).id,'a'.repeat(32));assert.deepEqual(ids,['a'.repeat(32),'a'.repeat(32)]);assert.equal(recovered.pending(),null);
});
test('quota failure sends no goal request and malformed receipts fail closed',()=>{
 let calls=0;assert.throws(()=>createGoalIntent({getItem:()=>null,setItem:()=>{throw Error('quota');}}).run(()=>calls++,'/api/goals',{goal:{title:'a'}}),/quota/);assert.equal(calls,0);
 assert.throws(()=>createGoalIntent({getItem:()=>'{broken'}).pending(),/损坏/);
});
