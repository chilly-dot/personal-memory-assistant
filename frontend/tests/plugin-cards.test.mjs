import test from 'node:test';
import assert from 'node:assert/strict';
import {webLink} from '../components/readinglist.js';
import {heading,tagList} from '../components/plugin-cards.js';

test('reading links accept web URLs and exclude credentials and local files',()=>{
  assert.equal(webLink('https://example.org/a?b=c').host,'example.org');
  for(const value of ['javascript:alert(1)','file:///tmp/a','https://user@example.org','/a','https://a b'])assert.equal(webLink(value),null);
});
test('untitled notes use a short first line',()=>{
  assert.equal(heading({title:'',text:'一行想法\n后文'}),'一行想法');
  assert.equal(heading({title:'自定标题',text:'正文'}),'自定标题');
});
test('tags support Chinese and English separators and stable deduplication',()=>{
  assert.deepEqual(tagList(' 学习，工作,学习, ,灵感'),['学习','工作','灵感']);
});
