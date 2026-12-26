import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

test('archive budget warning preserves drafts, escapes text and stops uploading remaining files', async () => {
  const status = {hidden: true, innerHTML: ''};
  const commitButton = {disabled: false, textContent: ''};
  const oldDocument = globalThis.document;
  const oldWindow = globalThis.window;
  const oldUpload = globalThis.syntheticArchiveUpload;
  const oldFetch = globalThis.fetch;
  let calls = 0;
  globalThis.document = {getElementById: id => id === 'import-status' ? status : id === 'draft-commit' ? commitButton : null};
  globalThis.window = {addEventListener() {}};
  globalThis.syntheticArchiveUpload = async () => {
    calls++;
    return {drafts: [{title: '已保存原件', attachments: [{file_id: 'synthetic-file'}]}], warnings: ['预算停止<script>unsafe</script>']};
  };
  try {
    const ui = 'data:text/javascript;base64,' + Buffer.from(await readFile(new URL('../components/ui.js', import.meta.url), 'utf8')).toString('base64');
    let source = await readFile(new URL('../components/importer.js', import.meta.url), 'utf8');
    source = source.replace("'./ui.js'", JSON.stringify(ui))
      .replace("'./file-naming.js'",JSON.stringify(new URL('../components/file-naming.js',import.meta.url).href))
      .replace(/import \{ uploadFormData, uploadProgressHTML \} from .*?;/, 'const uploadFormData = globalThis.syntheticArchiveUpload; const uploadProgressHTML = () => "";');
    source += '\nexport {parseFileArchive, commit}; export const archiveDrafts = () => drafts;';
    const module = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
    await module.parseFileArchive([new Blob(['one']), new Blob(['two'])]);
    assert.equal(calls, 1);
    assert.equal(module.archiveDrafts().length, 1);
    assert.match(status.innerHTML, /已暂停/);
    assert.match(status.innerHTML, /&lt;script&gt;/);
    assert.doesNotMatch(status.innerHTML, /<script>/);
    let saved;
    globalThis.fetch = async (url, options) => {
      assert.equal(url, '/api/import/commit');
      saved = JSON.parse(options.body);
      return {ok: true, json: async () => ({saved: 1})};
    };
    await module.commit();
    assert.deepEqual(saved.items[0].attachments, [{file_id: 'synthetic-file'}]);
    assert.equal(module.archiveDrafts().length, 0);
  } finally {
    globalThis.document = oldDocument;
    globalThis.window = oldWindow;
    globalThis.syntheticArchiveUpload = oldUpload;
    globalThis.fetch = oldFetch;
  }
});
