import test from 'node:test';
import assert from 'node:assert/strict';
import {splitName,withSuffix} from '../components/file-name-parts.js';

test('fixed suffix survives stem edits and pasted full names',()=>{
  assert.deepEqual(splitName('论文.v2.PDF'),{stem:'论文.v2',suffix:'.PDF'});
  assert.equal(withSuffix('新标题','旧标题.PDF'),'新标题.PDF');
  assert.equal(withSuffix('新版.pdf','旧.PDF'),'新版.PDF');
  assert.equal(withSuffix('新版.exe','旧.pdf'),'新版.exe.pdf');
  assert.equal(withSuffix('  ','a.png'),'');
  assert.equal(withSuffix('新文件','README'),'新文件');
});
