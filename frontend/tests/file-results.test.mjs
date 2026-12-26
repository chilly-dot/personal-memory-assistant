import assert from 'node:assert/strict';
import { test } from 'node:test';
import {fileResults} from '../components/file-results.js';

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
