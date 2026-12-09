import test from 'node:test';import assert from 'node:assert/strict';
import {createWriteIntents} from '../components/diet-write-intents.js';
const memory=()=>{const m=new Map();return {getItem:k=>m.get(k),setItem:(k,v)=>m.set(k,v)};};
const payload={day:'2026-12-06',meal:'breakfast',items:[{food_id:'fixed',amount:.5,unit:'serving'}]};
function server(dropAt){const drafts=new Map(),entries=new Set();let drops=0,calls=0;return {drafts,entries,get calls(){return calls;},api:async(path,method,body)=>{calls++;if(path==='/drafts'){if(!drafts.has(body.client_token))drafts.set(body.client_token,{id:body.client_token,revision:1});if(dropAt==='create'&&!drops++){throw Error('lost response');}return drafts.get(body.client_token);}entries.add(path);if(dropAt==='confirm'&&!drops++){throw Error('lost response');}return {already_confirmed:entries.size===1};}};}
for(const phase of ['create','confirm'])test(`reload after lost ${phase} response resumes one original transaction`,async()=>{
 const storage=memory(),s=server(phase);const a=createWriteIntents(s.api,storage,()=> 'original-token');await assert.rejects(a.run('form',payload));
 const b=createWriteIntents(s.api,storage,()=> 'different-token');await b.resume(b.list()[0].id);assert.equal(s.drafts.size,1);assert.equal(s.entries.size,1);assert.equal(b.list()[0].phase,'done');b.acknowledge('form');assert.equal(b.list().length,0);
});
test('changed payload cannot repurpose a pending token and no write occurs if receipt cannot persist',async()=>{
 const s=server('create'),a=createWriteIntents(s.api,memory(),()=> 'token');await assert.rejects(a.run('form',payload));const calls=s.calls;await assert.rejects(a.run('form',{...payload,meal:'dinner'}),/上一笔/);assert.equal(s.calls,calls);
 const b=createWriteIntents(s.api,{getItem:()=>null,setItem:()=>{throw Error('quota');}});await assert.rejects(b.run('x',payload));assert.equal(s.calls,calls);
});
test('concurrent retries coalesce and a completed response can be acknowledged after reload',async()=>{
 const s=server(),storage=memory(),a=createWriteIntents(s.api,storage,()=> 'token');await Promise.all([a.run('form',payload),a.run('form',payload)]);assert.equal(s.calls,2);const b=createWriteIntents(s.api,storage);await b.resume('token');assert.equal(s.calls,2);assert.equal(s.entries.size,1);
});
test('draft-only shortcuts never confirm without a separate review',async()=>{
 const s=server(),a=createWriteIntents(s.api,memory(),()=> 'token');await a.run('repeat',payload,false);assert.equal(s.drafts.size,1);assert.equal(s.entries.size,0);
});
test('a definite create validation rejection permits correction but network uncertainty does not',async()=>{
 let reject=true;const api=async(path)=>{if(reject){const error=Error('invalid');error.status=422;throw error;}return path==='/drafts'?{id:'d',revision:1}:{};};let n=0;const a=createWriteIntents(api,memory(),()=> 'token-'+ ++n);await assert.rejects(a.run('form',payload));assert.equal(a.list().length,0);reject=false;await a.run('form',{...payload,meal:'dinner'});assert.equal(a.list()[0].phase,'done');
});
test('the same unresolved payload from another shortcut resumes the original scope',async()=>{
 const s=server('create'),a=createWriteIntents(s.api,memory(),()=> 'token');await assert.rejects(a.run('repeat-original',payload,false));const result=await a.run('combo-new',payload,false);assert.equal(result.scope,'repeat-original');a.acknowledge(result.scope);assert.equal(a.list().length,0);assert.equal(s.drafts.size,1);assert.equal(s.entries.size,0);
});
