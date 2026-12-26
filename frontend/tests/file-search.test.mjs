import test from 'node:test';
import assert from 'node:assert/strict';
import {mdToHtml} from '../components/markdown.js';
import {fileMatchDetails} from '../components/file-naming.js';
import {resourceRows} from '../components/file-library.js';
import {fileResults} from '../components/file-results.js';
const id='a'.repeat(32);
test('answer-body originals are clickable, only allowlisted thumbnails render',()=>{
  const html=mdToHtml(`[原件](/api/file-resources/${id}/download?version=2)\n![照片](/api/file-resources/${id}/thumbnail?version=2)`);
  assert.match(html,/class="md-a file-original-link"/);assert.match(html,/ download>/);
  assert.match(html,/<img class="file-reply-thumbnail"/);
  for(const url of ['javascript:alert(1)','/api/settings','https://evil.test/track.png','//evil.test/a']){
    assert.doesNotMatch(mdToHtml(`![bad](${url})`),/<img/);
  }
});
test('result cards escape names, descriptions and match explanations',()=>{
  const bad='<img src=x onerror="bad()">';
  const file={id,resource_id:id,filename:bad,description:bad,match_reasons:[bad],kind:'attachment',status:'available',version:1,size:4,download:`/api/file-resources/${id}/download?version=1`};
  for(const html of [fileMatchDetails(file),resourceRows([file]),fileResults({file_results:{one:file}})]){
    assert.doesNotMatch(html,/<img src=x/);assert.match(html,/&lt;img/);
  }
});
test('unavailable originals have no download affordance',()=>{
  assert.doesNotMatch(resourceRows([{id,filename:'missing.txt',status:'missing',size:0,version:1,download:'/api/attachments/12345678'}]),/ download>/);
  assert.match(resourceRows([]),/没有严格匹配/);
});
