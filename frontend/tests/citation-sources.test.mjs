import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
let source=await readFile(new URL('../components/citation-sources.js',import.meta.url),'utf8');
source=source.replace("import {esc} from './ui.js';",`const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));`);
const {citationSources,citationDetail}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
test('source cards escape every untrusted field and omit absent citations',()=>{
 assert.equal(citationSources({}), '');
 const html=citationSources({id:'<task>',citations:[{id:'<id>',filename:'<script>',quote:'<img onerror=x>',claim:'<claim>',locator:{label:'<label>'}}]});
 assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;img onerror=x&gt;'));assert.ok(html.includes('&lt;claim&gt;'));
});
test('only current local PDF preview links are clickable; stale snapshots are explicit',()=>{
 const value={status:'current',filename:'原件',quote:'480',before:'<前文>',after:'后文',locator:{label:'PDF第3页'},preview_url:'/api/file-resources/'+'a'.repeat(32)+'/preview?version=1&sha256='+'b'.repeat(64)+'#page=3'};
 assert.ok(citationDetail(value).includes('target="_blank"'));assert.ok(citationDetail(value).includes('<mark>480</mark>'));
 assert.ok(!citationDetail({...value,status:'stale'}).includes('href='));
 assert.ok(citationDetail({...value,status:'recorded_snapshot'}).includes('未核验当前内容'));
 for(const url of ['javascript:alert(1)','//evil/','/api/file-resources/invalid/preview?version=1#page=3'])assert.ok(!citationDetail({...value,preview_url:url}).includes('href='));
});
