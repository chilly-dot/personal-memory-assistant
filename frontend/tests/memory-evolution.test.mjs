import test from 'node:test';
import assert from 'node:assert/strict';
import {impactHTML,correctionHTML,versionBadge} from '../components/memory-correction.js';
import {preferenceUseHTML} from '../components/preferences.js';

test('correction review escapes user data and starts with every impact unchecked',()=>{
 const html=impactHTML({correction:{effective_from:'2026-12-15',text:'<script>new</script>'},before:{text:'<img old>'},todos:[{relation:'possible',note:'名称相关',item:{id:'todo',revision:2,title:'<b>任务</b>',notes:'人工说明',repeat:'weekly',alarm_enabled:true}}],suggestions:[{id:'s',title:'<script>旧建议</script>'}]});
 assert.ok(!html.includes('<script>'));assert.ok(html.includes('&lt;script&gt;'));assert.match(html,/可能相关/);assert.ok(!/data-choose-todo[^>]*checked/.test(html));assert.ok(!/data-dismiss-suggestion[^>]*checked/.test(html));assert.match(html,/所选待办调整会立即保存/);assert.match(html,/人工说明/);
});
test('preference explanation describes inputs, not proof the model followed them',()=>{
 const html=preferenceUseHTML({applied_preferences:[{text:'<script>简洁</script>'}],saved_preference:'new'});
 assert.match(html,/本次提供给模型的偏好/);assert.match(html,/当前要求优先/);assert.ok(!html.includes('<script>'));assert.equal(preferenceUseHTML({}),'');
});
test('managed preferences route editing to settings and facts distinguish recording from effective dates',()=>{
 assert.match(correctionHTML({metadata:{preference:{enabled:false}}}),/偏好管理/);
 const html=correctionHTML({text:'每周四次',metadata:{valid_from:'2026-01-01'},updated_at:1});assert.match(html,/本次记录/);assert.match(html,/事实生效/);assert.match(html,/预览关联影响/);
});

test('future effective facts and disabled preferences are visibly distinguished',()=>{
 assert.match(versionBadge({metadata:{versioned:true,valid_from:'2999-01-01'}}),/待生效/);
 assert.match(versionBadge({metadata:{preference:{enabled:false}}}),/已停用/);
 assert.equal(versionBadge({metadata:{}}),'');
});
