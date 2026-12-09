import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const source = await readFile(new URL('../components/retrieval-controls.js', import.meta.url), 'utf8');
const {initRetrievalControls, retrievalSummary} = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));

test('readiness explains keyword fallback without claiming connectivity', () => {
  assert.match(retrievalSummary({configured: false}), /关键词/);
  assert.match(retrievalSummary({configured: true, indexed: 3, total: 5, pending: 2}), /3\/5/);
  assert.match(retrievalSummary({configured: true}), /不代表接口已联通/);
  assert.doesNotMatch(retrievalSummary({configured: true, indexed: '<script>'}), /<script>/);
});

test('local readiness distinguishes missing model, no API fee and experimental candidates', () => {
  assert.match(retrievalSummary({provider: 'local-e5', local: {ready: false}}), /关键词/);
  const ready = retrievalSummary({provider: 'local-e5', local: {ready: true}, indexed: 2, total: 3, pending: 1});
  for (const text of ['实验', '2/3', '不调用付费API', '核对原文']) assert.ok(ready.includes(text));
});

test('reindex requires saved settings and confirmation; one click sends only one bounded batch', async () => {
  const old = {document: globalThis.document, window: globalThis.window, fetch: globalThis.fetch};
  const button = {disabled: true}; const output = {textContent: ''};
  let dirty = true, confirmed = false, writes = 0;
  globalThis.document = {getElementById: id => id === 'reindex-memory' ? button : id === 'retrieval-status' ? output : {}};
  globalThis.window = {pmHasUnsaved: () => dirty, confirm: () => confirmed};
  globalThis.fetch = async (url, options) => {
    if (options?.method === 'POST') {
      writes++;
      assert.deepEqual(JSON.parse(options.body), {limit: 10});
      return {ok: true, json: async () => ({completed: 1, skipped: 0, stopped: 'embedding_unavailable_or_budget', status: {configured: true, indexed: 1, total: 3, pending: 2}})};
    }
    return {ok: true, json: async () => ({configured: true, indexed: 0, total: 3, pending: 3})};
  };
  try {
    const refresh = initRetrievalControls();
    await refresh();
    await button.onclick(); assert.equal(writes, 0); assert.match(output.textContent, /先保存/);
    dirty = false;
    await button.onclick(); assert.equal(writes, 0);
    confirmed = true;
    await button.onclick();
    assert.equal(writes, 1);
    assert.match(output.textContent, /本批停止/);
    assert.match(output.textContent, /待补建 2/);
    assert.equal(button.disabled, false);
  } finally { Object.assign(globalThis, old); }
});
