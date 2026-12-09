import test from 'node:test';import assert from 'node:assert/strict';import {readFile} from 'node:fs/promises';
import {preferences,resumableTasks} from '../components/home-model.js';
const data=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
const ui=data(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const {toastLifetime}=await import(ui);
const {taskOutcome}=await import(data((await readFile(new URL('../components/delivery-acceptance.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui))));
test('navigation preferences survive reload and recent destinations deduplicate',()=>{
 const map=new Map(),s={getItem:k=>map.get(k),setItem:(k,v)=>map.set(k,v)};let p=preferences(s);p.visit('diet');p.visit('todos');p.visit('diet');p.save({home:'home'});p=preferences(s);assert.equal(p.get().home,'home');assert.deepEqual(p.get().recent,['diet','todos']);
});
test('resumable tasks include interruptions but exclude completed and cancelled work',()=>{
 assert.deepEqual(resumableTasks([{id:1,status:'interrupted'},{id:2,status:'completed'},{id:3,status:'cancelled'}]).map(t=>t.id),[1]);
});
test('errors persist until dismissed; warnings allow more reading time',()=>{assert.equal(toastLifetime('err'),0);assert.ok(toastLifetime('warn')>toastLifetime('ok'));});
test('result summary counts only successful unique saved items and never implies unfinished work succeeded',()=>{
 const html=taskOutcome({status:'interrupted',observations:[{tool:'create_todo',result:{todo_id:'one'}},{tool:'create_todos',result:{todo_ids:['one','two']}},{tool:'remember_fact',result:{memory_id:'bad',error:'failed'}}]});
 assert.match(html,/2 项待办/);assert.doesNotMatch(html,/记忆。/);assert.match(html,/已有结果已保留/);assert.doesNotMatch(html,/结果已就绪/);
 assert.match(taskOutcome({status:'completed',acceptance:{outcome:'partial'},observations:[]}),/仍有结果需要核对/);
 assert.match(taskOutcome({status:'completed',observations:[]}),/仍有结果需要核对/);
});
