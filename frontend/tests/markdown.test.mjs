import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';

// Import the browser ES module without adding a runtime dependency or changing package type.
const dataUrl = text => 'data:text/javascript;base64,' + Buffer.from(text).toString('base64');
const ui = dataUrl(await readFile(new URL('../components/ui.js', import.meta.url), 'utf8'));
const source = (await readFile(new URL('../components/markdown.js', import.meta.url), 'utf8')).replace("'./ui.js'", JSON.stringify(ui));
const { mdToHtml } = await import(dataUrl(source));

test('renders the four-book example with real header and body cells', () => {
  const html = mdToHtml('| # | 书名 | 格式 | 大小 | 文件ID |\n|---|---|---|---|---|\n' +
    ['合成孔径雷达图像处理', '雷达目标特性', '神经网络与深度学习', '雷达成像技术'].map((n, i) => `| ${i + 1} | ${n} | PDF | 6 MB | efac14db921e435${i} |`).join('\n'));
  assert.equal((html.match(/<th /g) || []).length, 5);
  assert.equal((html.match(/<td /g) || []).length, 20);
  assert.match(html, /class="md-table-scroll"/);
});

test('supports alignment, missing cells, escaped pipes and pipes inside code', () => {
  const html = mdToHtml('名称 | 信息 | 数量\n:--- | :---: | ---:\na\\|b | `x|y` | 2\n末行 | **加粗** |');
  assert.match(html, /text-align:center/);
  assert.match(html, /text-align:right/);
  assert.match(html, />a\|b<\/td>/);
  assert.match(html, /<code class="md-code">x\|y<\/code>/);
  assert.match(html, /<strong>加粗<\/strong>/);
});

test('does not turn prose or fenced code into tables', () => {
  assert.doesNotMatch(mdToHtml('a | b\n-- | --\nc | d'), /<table/);
  assert.doesNotMatch(mdToHtml('```md\na | b\n--- | ---\nc | d\n```'), /<table/);
  assert.match(mdToHtml('# 标题\n\n- 项目\n\n正文'), /<h3.*<\/h3>[\s\S]*<ul[\s\S]*<p>正文/);
});

test('untrusted HTML, unsafe links and forged placeholders remain inert', () => {
  const html = mdToHtml('| 标题 | 内容 |\n|---|---|\n| <img src=x onerror=alert(1)> | [攻击](javascript:alert(1)) |');
  assert.doesNotMatch(html, /<img|href="javascript/);
  assert.match(html, /&lt;img/);
  assert.doesNotMatch(mdToHtml('\u0000B999\u0000'), /undefined/);
});
