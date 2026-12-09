import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
const dataUrl=text=>'data:text/javascript;base64,'+Buffer.from(text).toString('base64');
const ui=dataUrl(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const source=(await readFile(new URL('../components/file-results.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui));
const {fileResults}=await import(dataUrl(source));

test('shows a named original download even if model reply is only a local path',()=>{
  const html=fileResults({reply:'D:/资料/雷达.pdf',file_results:{one:{filename:'雷达 #1.pdf',size:75.6*1048576,download:'/api/attachments/abc12345'}}});
  assert.match(html,/找到的文件 · 点击下载/);
  assert.match(html,/href="\/api\/attachments\/abc12345" download/);
  assert.match(html,/雷达 #1.pdf · 75.6 MB/);
  assert.doesNotMatch(html,/<details|D:\//);
});
test('escapes file names and rejects unsafe download links',()=>{
  const html=fileResults({file_results:{one:{filename:'<img onerror="alert(1)">.txt',size:1024,download:'/api/attachments/abc12345'},two:{filename:'bad',download:'javascript:alert(1)'},three:{filename:'path-only',download:'file:///secret'}}});
  assert.match(html,/&lt;img onerror=&quot;/);
  assert.doesNotMatch(html,/<img|href="javascript:|href="file:/);
  assert.equal((html.match(/<a /g)||[]).length,1);
  assert.equal(fileResults({}), '');
});
