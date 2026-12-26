import test from 'node:test';import assert from 'node:assert/strict';import {readFile} from 'node:fs/promises';
const url=s=>'data:text/javascript;base64,'+Buffer.from(s).toString('base64');const ui=url(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const {sessionRows,securityAlert}=await import(url((await readFile(new URL('../components/account-sessions.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui))));
test('security alerts only appear for unseen events and labels are escaped',()=>{
  assert.equal(securityAlert([{id:4,event:'密码验证失败'}],3),true);
  assert.equal(securityAlert([{id:4,event:'双因素验证失败'}],4),false);
  assert.equal(securityAlert([{id:5,event:'使用恢复码登录'}],4),true);
  assert.doesNotMatch(sessionRows([{id:'a',device:'<device>'}]), /<device>/);
});
test('sessions distinguish current browser and escape public IDs',()=>{
 const html=sessionRows([{id:'<id>',current:true,created_at:100,expires_at:200},{id:'other',current:false,created_at:100,expires_at:200}]);
 assert.match(html,/当前浏览器/);assert.match(html,/其他浏览器会话/);assert.match(html,/&lt;id&gt;/);assert.doesNotMatch(html,/<id>/);
});
