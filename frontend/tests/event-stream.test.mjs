import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';

const dataUrl = text => 'data:text/javascript;base64,' + Buffer.from(text).toString('base64');
const ui = dataUrl('export const esc=String,toast=()=>{},fmtFull=String,fmtRel=String,TYPE_META={},TIER_META={};');
const source = (await readFile(new URL('../components/event-stream.js', import.meta.url), 'utf8'))
  .replace("'./ui.js'", JSON.stringify(ui));
const { initEventStream } = await import(dataUrl(source));

test('back/forward navigation releases streams and restores exactly one connection', () => {
  const connections = [];
  globalThis.window = Object.assign(new EventTarget(), { pmAccount: { id: 'synthetic account' } });
  globalThis.document = { getElementById: id => id === 'event-list' ? {} : null };
  globalThis.EventSource = class extends EventTarget {
    constructor(url) { super(); this.url = url; this.closed = false; connections.push(this); }
    close() { this.closed = true; }
  };
  let dispose;
  try {
    dispose = initEventStream();
    assert.match(connections[0].url, /account_id=synthetic%20account/);
    for (let i = 0; i < 20; i++) {
      window.dispatchEvent(new Event('pagehide'));
      assert.equal(connections.filter(c => !c.closed).length, 0);
      window.dispatchEvent(new Event('pageshow'));
      window.dispatchEvent(new Event('pageshow'));
      assert.equal(connections.filter(c => !c.closed).length, 1);
    }
    dispose();
    window.dispatchEvent(new Event('pageshow'));
    assert.equal(connections.filter(c => !c.closed).length, 0);
  } finally {
    dispose?.();
    delete globalThis.EventSource; delete globalThis.window; delete globalThis.document;
  }
});

test('reinitialization disposes the previous subscription and lifecycle listeners', () => {
  const connections = [];
  globalThis.window = Object.assign(new EventTarget(), { pmAccount: { id: 'synthetic' } });
  globalThis.document = { getElementById: id => id === 'event-list' ? {} : null };
  globalThis.EventSource = class extends EventTarget {
    constructor() { super(); this.closed = false; connections.push(this); }
    close() { this.closed = true; }
  };
  let dispose;
  try {
    const firstDispose = initEventStream();
    dispose = initEventStream();
    assert.equal(connections.filter(c => !c.closed).length, 1);
    firstDispose();
    window.dispatchEvent(new Event('pagehide'));
    window.dispatchEvent(new Event('pageshow'));
    assert.equal(connections.filter(c => !c.closed).length, 1);
  } finally {
    dispose?.();
    delete globalThis.EventSource; delete globalThis.window; delete globalThis.document;
  }
});

test('connection state is published from actual open, error and close events', () => {
  let source;
  globalThis.window = Object.assign(new EventTarget(), {pmAccount: {id: 'synthetic'}});
  globalThis.document = {getElementById: id => id === 'event-list' ? {} : null};
  globalThis.EventSource = class extends EventTarget {
    constructor() { super(); source = this; }
    close() {}
  };
  let dispose;
  try {
    dispose = initEventStream();
    assert.equal(window.pmEventStreamState, 'connecting');
    document.getElementById = () => null;
    source.dispatchEvent(new Event('open'));
    assert.equal(window.pmEventStreamState, 'connected');
    source.onerror();
    assert.equal(window.pmEventStreamState, 'reconnecting');
    dispose();
    assert.equal(window.pmEventStreamState, 'closed');
  } finally { dispose?.(); delete globalThis.window; delete globalThis.document; delete globalThis.EventSource; }
});
