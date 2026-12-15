import test from 'node:test';import assert from 'node:assert/strict';
import {reduceStream,outputStatus} from '../components/stream-state.js';
import {createAgentStartIntent} from '../components/agent-start-intent.js';
test('reconnect handles duplicate patches, gaps, old snapshots, and a restored epoch',()=>{
 let state=reduceStream(null,{protocol:2,type:'snapshot',epoch:'a',seq:1,answer:'你好',reasoning:'依据'});
 const delta={protocol:2,type:'patch',epoch:'a',seq:2,answer_delta:'😀'};
 state=reduceStream(state,delta);assert.equal(state.answer,'你好😀');assert.equal(reduceStream(state,delta),state);
 assert.throws(()=>reduceStream(state,{...delta,seq:4}),/缺口/);
 assert.equal(reduceStream(state,{protocol:2,type:'snapshot',epoch:'a',seq:1,answer:'旧结果'}),state);
 state=reduceStream(state,{protocol:2,type:'snapshot',epoch:'restored',seq:1,answer:'当前快照'});assert.equal(state.answer,'当前快照');
});
test('100 resumed streams append each numbered packet only once',()=>{
 for(let i=0;i<100;i++){
  let state=reduceStream(null,{protocol:2,type:'snapshot',epoch:String(i),seq:1,answer:''});
  for(let seq=2;seq<=20;seq++){const p={protocol:2,type:'patch',epoch:String(i),seq,answer_delta:'一'};state=reduceStream(state,p);state=reduceStream(state,p);}
  assert.equal(state.answer,'一'.repeat(19));
 }
});
test('start intent persists identity across refresh and rejects changed content or quota failure',()=>{
 const map=new Map(),storage={getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)};
 let count=0;const a=createAgentStartIntent(storage,()=>String(++count));const first=a.prepare({text:'原任务'});
 assert.equal(createAgentStartIntent(storage).prepare({text:'原任务'}).id,first.id);assert.equal(count,1);
 assert.throws(()=>a.prepare({text:'新任务'}),/待核对/);assert.equal(a.read().payload.text,'原任务');
 assert.equal(a.confirm(()=>false),false);assert.equal(a.read().id,first.id);
 assert.equal(a.confirm(()=>true),true);assert.equal(a.read(),null);
 assert.throws(()=>createAgentStartIntent({...storage,getItem:()=>null,setItem:()=>{throw Error('quota');}}).prepare({text:'x'}),/quota/);
});
test('terminal output does not call approval, partial completion, or failure verified success',()=>{
 assert.match(outputStatus({final:true,status:'waiting_approval'}),/等待确认/);
 assert.match(outputStatus({final:true,status:'failed'}),/失败/);
 assert.doesNotMatch(outputStatus({final:true,status:'completed'}),/已完成并核对/);
 assert.equal(outputStatus({final:true,status:'completed',result_label:'部分要求尚未完成'}),'部分要求尚未完成');
});
