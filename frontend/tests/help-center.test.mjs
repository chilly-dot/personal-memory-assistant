import test from 'node:test';import assert from 'node:assert/strict';import {readFile} from 'node:fs/promises';
const url=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');const ui=url(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const {configSummary,fillExample,examples}=await import(url((await readFile(new URL('../components/help-center.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui))));
test('configuration summary never claims network connectivity or reveals secrets',()=>{
 assert.match(configSummary({}),/尚未配齐/);const value=configSummary({llm:{base_url:'https://example.invalid',model:'demo',api_key:'secret-marker'}});
 assert.match(value,/不代表接口已连通/);assert.doesNotMatch(value,/secret-marker/);
});
test('examples do not overwrite drafts or submit tasks',()=>{
 let events=0,focus=0;const input={value:'existing',dispatchEvent(){events++},focus(){focus++}};
 assert.equal(fillExample(input,examples[0].text),false);assert.equal(input.value,'existing');assert.equal(events,0);
 input.value='';assert.equal(fillExample(input,examples[0].text),true);assert.equal(events,1);assert.equal(focus,1);
});
