import test from 'node:test';import assert from 'node:assert/strict';import {readFile} from 'node:fs/promises';
const url=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
const ui=url(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const source=(await readFile(new URL('../components/agent-feedback.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui));
const {feedbackButton}=await import(url(source));
test('feedback is available on ended and paused tasks; IDs are escaped',()=>{
 assert.equal(feedbackButton({status:'running'}),'');assert.match(feedbackButton({status:'completed',id:'<task>'}),/&lt;task&gt;/);
});
const delivery=(await readFile(new URL('../components/delivery-acceptance.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui));
const {executionHint}=await import(url(delivery));
test('execution hints distinguish partial, input and interrupted states',()=>{
 assert.match(executionHint({status:'completed',acceptance:{outcome:'partial'}}),/仅完成部分/);
 assert.match(executionHint({status:'waiting_input'}),/补充信息/);assert.match(executionHint({status:'paused'}),/核对已有结果/);
});
