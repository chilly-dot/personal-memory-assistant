import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
const dataUrl=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
const ui=dataUrl(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
async function module(name){return import(dataUrl((await readFile(new URL('../components/'+name,import.meta.url),'utf8')).replace(/'\.\/ui.js'/g,JSON.stringify(ui))));}
const {deliveryAcceptance,completionLabel,taskChecklist}=await module('delivery-acceptance.js');
const {resourceRows}=await module('file-library.js');
const {fileResults}=await module('file-results.js');

test('failed business delivery is never labelled completed and all messages are escaped',()=>{
  const task={status:'completed',acceptance:{status:'needs_attention',passed:0,failed:1,checks:[{passed:false,label:'<script>','message':'文件已经删除'}]}};
  assert.equal(completionLabel(task),'已结束 · 交付需核对');
  const html=deliveryAcceptance(task);
  assert.match(html,/文件已经删除/);assert.doesNotMatch(html,/<script>/);
  assert.match(html,/&lt;script&gt;/);
  assert.equal(completionLabel({status:'completed',acceptance:{status:'passed'}}),'交付检查通过');
  assert.equal(completionLabel({status:'completed',acceptance:{status:'not_applicable'}}),'已回复');
});

test('checklist uses actual counts, preserves cancellations and escapes user quotes',()=>{
  assert.equal(taskChecklist({}), '');
  const html=taskChecklist({acceptance:{plan:{completed:1,cancelled:1,items:[{status:'completed',user_quote:'创建Word'},
   {status:'pending',user_quote:'<img src=x>',count:2,matched_ids:['one']},{status:'cancelled',user_quote:'取消报名'}]}}});
  assert.match(html,/1 项已核对 \/ 2 项有效要求/);assert.match(html,/1\/2 项结果/);assert.match(html,/用户已取消/);
  assert.doesNotMatch(html,/<img/);assert.match(html,/&lt;img src=x&gt;/);
});

test('catalogue shows version and hides downloads for missing or changed originals',()=>{
  const html=resourceRows([{id:'one',filename:'原件.pdf',kind:'attachment',status:'available',size:1024,version:2,download:'/api/file-resources/one/download?version=2'},
    {id:'two',filename:'缺失.txt',kind:'local',status:'missing',size:1,version:1,download:'/api/invalid'},
    {id:'three',filename:'<img src=x>.txt',kind:'local',status:'changed',size:1,version:2}]);
  assert.equal((html.match(/<a /g)||[]).length,1);
  assert.match(html,/版本 2/);assert.match(html,/原文件已删除或移动/);
  assert.doesNotMatch(html,/<img|href="\/api\/invalid/);
});

test('one canonical file card is shown across legacy links and stale files cannot download',()=>{
  const files={first:{filename:'原件.pdf',download:'/api/old-one',resource_id:'same',resource_download:'/api/new',version:1},
    second:{filename:'原件.pdf',download:'/api/old-two',resource_id:'same',resource_download:'/api/new',version:1}};
  assert.equal((fileResults({file_results:files}).match(/<a /g)||[]).length,1);
  assert.match(fileResults({file_results:files}),/href="\/api\/new"/);
  const invalid=fileResults({file_results:files,acceptance:{checks:[{kind:'file',id:'same',passed:false}]}});
  assert.doesNotMatch(invalid,/<a /);assert.match(invalid,/需重新核对/);
  const versions=fileResults({file_results:{latest:{...files.first,version:2,resource_download:'/api/new-version'},old:{...files.second,version:1}}});
  assert.match(versions,/href="\/api\/new-version"/);
});
