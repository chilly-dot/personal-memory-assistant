import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const url=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
const ui=url(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const {parseTimePoints,importanceLabels}=await import(url((await readFile(new URL('../components/todo-alarms.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui))));
test('key-time editing preserves unchanged provenance and marks actual edits manual',()=>{
 const old={label:'报名截止',at:'2026-12-10T18:00',origin:'rules',evidence:'原通知'};
 assert.deepEqual(parseTimePoints('报名截止 | 2026-12-10T18:00',[old]),[old]);
 assert.equal(parseTimePoints('考试 | 2026-12-11')[0].origin,'provided');
 assert.deepEqual(parseTimePoints(' \n '),[]);
 assert.throws(()=>parseTimePoints('明天下午提醒'),/名称/);
});
test('highest importance is distinguishable from urgency and ordinary priority',()=>{
 assert.equal(importanceLabels.critical,'最高重要级');assert.notEqual(importanceLabels.critical,importanceLabels.high);
});
