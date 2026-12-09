import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const code=await readFile(new URL('../components/assistant-animation.js',import.meta.url),'utf8');
const {taskIsProducing,setAssistantActivity,outputPlaceholder}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
test('only actual running output animates, all waiting and terminal states are static',()=>{
 assert.equal(taskIsProducing({status:'running'}),true);
 for(const status of ['created','completed','failed','cancelled','paused','interrupted','waiting_input','waiting_approval'])assert.equal(taskIsProducing({status}),false,status);
 assert.equal(taskIsProducing(null),false);
});
test('activity changes are scoped to the current output, never to historical messages',()=>{
 const live={dataset:{}},history={dataset:{}};
 setAssistantActivity(live,true);assert.equal(live.dataset.assistantOutput,'active');assert.deepEqual(history.dataset,{});
 setAssistantActivity(live,false);assert.equal(live.dataset.assistantOutput,'idle');
 setAssistantActivity(null,false);
});
test('empty replies retain a truthful static status instead of continuing to claim generation',()=>{
 for(const status of ['failed','waiting_input','waiting_approval','paused','interrupted','cancelled','completed']) {
  assert(outputPlaceholder({status}).length>0);assert(!outputPlaceholder({status}).includes('正在处理'));
 }
});
