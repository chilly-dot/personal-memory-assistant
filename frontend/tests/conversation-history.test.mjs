import test from 'node:test';import assert from 'node:assert/strict';
import {historyResults,historyOriginal} from '../components/conversation-history.js';
import {citationDetail} from '../components/citation-sources.js';
test('history candidates escape original text and never present digests as verified facts',()=>{
 const html=historyResults({items:[{source_label:'用户历史原话',recorded_at:'2026-12-15',origin:'legacy_input',text:'<script>window.attack=true</script>',digest:'<img onerror=bad>',message_id:'history:123'}],next_offset:null,vector_used:false,migration:{pending_tasks:0}});
 assert.ok(!html.includes('<script>'));assert.ok(!html.includes('<img '));assert.match(html,/仅用于定位/);assert.match(html,/关键词/);assert.match(html,/不能直接代表当前状态/);
});
test('no-result copy preserves uncertainty and backfill coverage',()=>{
 const html=historyResults({items:[],next_offset:null,migration:{pending_tasks:53}});assert.match(html,/53/);assert.match(html,/不代表过去一定没有说过/);assert.ok(!html.includes('data-history-more'));
});
test('original reader keeps role, neighbors, offsets and next-page control',()=>{
 const html=historyOriginal({source_label:'助手历史回复',recorded_at:'2026-12-15',text:'这不是用户事实<script>x</script>',role:'assistant',offset:4000,total_chars:9000,next_offset:8000,message_id:'history:123',task_id:'abc',neighbors:[{role:'user',message_id:'history:456',preview:'<svg onload=x>',recorded_at:'2026-12-15'}]});
 assert.match(html,/不能当作用户真实事实/);assert.match(html,/data-history-next="8000"/);assert.ok(!html.includes('<script>'));assert.ok(!html.includes('<svg '));assert.match(html,/打开所属执行记录/);
});
test('history citations show current original status without invented file verification',()=>{
 const html=citationDetail({status:'history_current',filename:'用户历史原话',locator:{label:'对话'},quote:'膝盖疼就散步',before:'',after:'',note:'旧说法'});assert.match(html,/原对话当前可查/);assert.ok(!html.includes('打开 PDF'));
});
