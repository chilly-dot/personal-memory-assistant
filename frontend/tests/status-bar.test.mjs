import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const data = source => 'data:text/javascript;base64,' + Buffer.from(source).toString('base64');
const ui = data(await readFile(new URL('../components/ui.js', import.meta.url), 'utf8'));
const source = (await readFile(new URL('../components/status-bar.js', import.meta.url), 'utf8')).replace("'./ui.js'", JSON.stringify(ui));
const {renderPills} = await import(data(source));

test('configured credentials never imply an online model and all labels are escaped', () => {
  const cfg = {api_key: 'synthetic-private', base_url: 'https://example.invalid', model: '<script>unsafe</script>'};
  const html = renderPills({llm: cfg, embedding: cfg}, 'reconnecting');
  assert.match(html, /已配置/);
  assert.doesNotMatch(html, /在线|SSE LIVE|synthetic-private|<script>/);
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /实时更新重连中/);
});

test('partial configuration remains unavailable and SSE reflects connection state', () => {
  const html = renderPills({llm: {api_key: 'present'}, embedding: {api_key: 'present'}}, 'closed');
  assert.match(html, /AI 待配置/);
  assert.match(html, /关键词检索/);
  assert.match(html, /实时更新未连接/);
  assert.match(renderPills({}, 'connected'), /实时更新已连接/);
});
