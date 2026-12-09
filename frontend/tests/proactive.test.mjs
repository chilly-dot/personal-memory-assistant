import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const url=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');
const ui=url(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const {suggestionCards,evidenceHTML}=await import(url((await readFile(new URL('../components/proactive.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui))));
const card={id:'safe',kind:'suggestion',title:'<img src=x onerror=alert(1)>',text:'<script>bad()</script>',evidence:[{id:'memory:x'}],mode:'model',draft:{title:'行动',notes:'核对'}};
test('suggestion text and headings escape source HTML',()=>{
 const html=suggestionCards({items:[card]});assert(!html.includes('<script>'));assert(!html.includes('<img'));assert(html.includes('&lt;script&gt;'));assert(html.includes('考虑加入待办'));assert(html.includes('查看依据'));
});
test('encouragement has no action that creates a todo',()=>{
 const html=suggestionCards({items:[{...card,kind:'encouragement'}]});assert(!html.includes('data-suggestion-draft'));assert(html.includes('给你一点支持'));
});
test('source view shows stale state and escapes all quotes',()=>{
 const html=evidenceHTML({title:'证据',sources:[{kind:'message',title:'原话',recorded_at:1796349600000,quote:'<svg onload=bad()>',current:false}]});assert(!html.includes('<svg'));assert(html.includes('原记录已变化或删除'));assert(html.includes('&lt;svg'));
});
test('empty evidence produces no suggestion cards',()=>assert.equal(suggestionCards({items:[]}),''));
