import test from 'node:test';import assert from 'node:assert/strict';
import {validateSteps,createRoutineIntent} from '../components/routine-model.js';
import {viewFromHash} from '../components/navigation-state.js';
test('routine steps are typed and AI is optional and last',()=>{assert.equal(viewFromHash('#routines'),'routines');assert.deepEqual(validateSteps([{kind:'agenda',instructions:'stale text'}]),[{kind:'agenda',instructions:''}]);assert.throws(()=>validateSteps([{kind:'assistant',instructions:'x'},{kind:'agenda',instructions:''}]),/最后/);assert.throws(()=>validateSteps([{kind:'run_python',instructions:'x'}]),/不支持/);assert.throws(()=>validateSteps([{kind:'assistant',instructions:' '}]),/要求/);});
test('lost routine save retries the same request and never silently submits changed input',async()=>{
 const rows=new Map(),storage={getItem:k=>rows.get(k),setItem:(k,v)=>rows.set(k,v),removeItem:k=>rows.delete(k)};let lost=true;const ids=[];
 const api=async(p,m,b)=>{ids.push(b.request_id);if(lost){lost=false;throw Error('lost response');}return {id:b.request_id};};
 const intent=createRoutineIntent(storage,()=> 'b'.repeat(32));await assert.rejects(()=>intent.run(api,'/api/routines/templates',{template:{name:'原流程'}}));assert.throws(()=>intent.run(api,'/api/routines/templates',{template:{name:'新流程'}}),/待核对/);
 await createRoutineIntent(storage).resume(api);assert.deepEqual(ids,['b'.repeat(32),'b'.repeat(32)]);assert.equal(intent.pending(),null);
});
test('routine storage quota and malformed receipts fail before execution',()=>{
 let calls=0;assert.throws(()=>createRoutineIntent({getItem:()=>null,setItem:()=>{throw Error('quota');}}).run(()=>calls++,'/api/routines/templates',{template:{name:'x'}}),/quota/);assert.equal(calls,0);assert.throws(()=>createRoutineIntent({getItem:()=>'{broken'}).pending(),/损坏/);
});
