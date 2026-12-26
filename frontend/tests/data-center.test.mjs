import test from 'node:test';
import assert from 'node:assert/strict';
import {centerOrigin,reportSummary} from '../components/data-center.js';

test('only a bare HTTPS origin may open the shared workspace',()=>{
  assert.equal(centerOrigin('https://Example.org/'),'https://example.org');
  assert.equal(centerOrigin('https://example.org:9443'),'https://example.org:9443');
  for(const address of ['http://example.org','https://a:b@example.org','https://example.org/?k=1','https://example.org/#session','https://example.org/other','javascript:alert(1)','file:///tmp','example.org'])assert.throws(()=>centerOrigin(address));
});
test('conflicts are already included in pending operations across devices',()=>{
  assert.deepEqual(reportSummary([]),{pending:0,conflicts:0});
  assert.deepEqual(reportSummary([{scope:'workspace',pending:3,conflicts:2},{scope:'todos',pending:2,conflicts:1}]),{pending:5,conflicts:3});
});
