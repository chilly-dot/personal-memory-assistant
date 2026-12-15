import test from 'node:test';
import assert from 'node:assert/strict';
import {createTodoIntent} from '../components/todo-create-intent.js';
const token='a'.repeat(32), payload={title:'合成待办',notes:'原内容',attachments:[]};
const memory=()=>{const m=new Map();return {getItem:k=>m.get(k),setItem:(k,v)=>m.set(k,v),removeItem:k=>m.delete(k)};};
test('lost response then reload explicitly recovers one original create',async()=>{
  const store=memory(), rows=new Map();let first=true,calls=0;
  const api=async(_path,options)=>{calls++;const body=JSON.parse(options.body);if(!rows.has(body.request_id))rows.set(body.request_id,{id:body.request_id});if(first){first=false;throw Error('lost response');}return rows.get(body.request_id);};
  await assert.rejects(createTodoIntent(api,store,()=>token).run(payload));
  const reload=createTodoIntent(api,store,()=> 'b'.repeat(32));assert.equal(calls,1);assert.equal(reload.pending().payload.title,payload.title);
  await reload.resume();assert.equal(rows.size,1);assert.equal(reload.pending(),null);
});
test('changed payload cannot overwrite an unresolved request',async()=>{
  let calls=0;const a=createTodoIntent(async()=>{calls++;throw Error('offline');},memory(),()=>token);
  await assert.rejects(a.run(payload));assert.throws(()=>a.run({...payload,title:'另一件事'}),/原保存/);assert.equal(calls,1);
});
test('storage failure prevents any network mutation',()=>{
  let calls=0;const a=createTodoIntent(()=>{calls++;},{getItem:()=>null,setItem:()=>{throw Error('quota');}},()=>token);
  assert.throws(()=>a.run(payload),/quota/);assert.equal(calls,0);
});
test('concurrent identical retries share a request and definitive validation permits correction',async()=>{
  let calls=0;const storage=memory();const a=createTodoIntent(async()=>{calls++;await new Promise(r=>setTimeout(r,5));return {id:'one'};},storage,()=>token);
  await Promise.all([a.run(payload),a.run(payload)]);assert.equal(calls,1);
  const b=createTodoIntent(async()=>{throw Object.assign(Error('invalid'),{status:422});},storage,()=>token);
  await assert.rejects(b.run(payload));assert.equal(b.pending(),null);
});
test('corrupt receipt blocks sending and failed acknowledgement retains original request',async()=>{
  const storage=memory();storage.setItem('todo-create-intent-v1','{bad');let calls=0;
  assert.throws(()=>createTodoIntent(()=>calls++,storage).run(payload),/损坏/);assert.equal(calls,0);
  const good=memory();good.removeItem=()=>{throw Error('readonly');};const a=createTodoIntent(async()=>({id:'one'}),good,()=>token);
  await assert.rejects(a.run(payload));assert.equal(a.pending().request_id,token);
});
