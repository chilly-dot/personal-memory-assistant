const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const code = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../src/worker/aiWorker.ts'), 'utf8'), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None },
}).outputText;

async function run(fetch) {
  const messages = [];
  const self = { postMessage: value => messages.push(value) };
  vm.runInNewContext(code, { self, fetch, TextDecoder });
  await self.onmessage({ data: { taskId: 7, messages: [], model: 'mock', API_URL: '/mock' } });
  return messages;
}

function fragmentedResponse(text) {
  const bytes = new TextEncoder().encode(text);
  return new Response(new ReadableStream({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 5) controller.enqueue(bytes.slice(i, i + 5));
      controller.close();
    },
  }));
}

(async () => {
  const text = '你好，我会帮助梳理项目经历。';
  const frame = 'data: ' + JSON.stringify({ choices: [{ delta: { content: text } }] }) + '\n\n';
  const fragmented = await run(async () => fragmentedResponse(frame + 'data: [DONE]\n\n'));
  assert.equal(fragmented.at(-1).result, text);
  assert.equal(fragmented.at(-1).isComplete, true);
  assert.equal(fragmented.filter(x => x.isComplete).length, 1);
  assert(!fragmented.some(x => x.result.includes('解析流数据')));

  const eof = await run(async () => fragmentedResponse(frame));
  assert.equal(eof.at(-1).result, text);
  assert.equal(eof.at(-1).isComplete, true);

  const failed = await run(async () => { throw new Error('network disconnected'); });
  assert.equal(failed.at(-1).isComplete, true);
  assert.match(failed.at(-1).result, /请求失败/);

  const rejected = await run(async () => new Response('', { status: 401 }));
  assert.equal(rejected.at(-1).isComplete, true);
  assert.match(rejected.at(-1).result, /认证失败/);
  console.log('AI worker: 4 stream completion and failure checks passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
