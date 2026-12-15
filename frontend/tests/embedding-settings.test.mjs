import test from 'node:test';import assert from 'node:assert/strict';
import {localPreparationSummary} from '../components/embedding-settings.js';
import {activityLabel} from '../components/task-activity.js';
test('model files prepared is distinct from successful inference and saved selection',()=>{
  assert.match(localPreparationSummary({ready:true}),/测试本地模型/);
  assert.doesNotMatch(localPreparationSummary({ready:true}),/推理通过/);
  assert.match(localPreparationSummary({ready:false}),/关键词/);
  assert.match(localPreparationSummary(null),/尚未取得/);
});
test('task labels keep waiting and failed states distinguishable from completion',()=>{
  assert.equal(activityLabel({status:'waiting_approval'}),'待确认');
  assert.equal(activityLabel({status:'waiting_input'}),'待补充');
  assert.equal(activityLabel({status:'failed'}),'执行失败');
  assert.equal(activityLabel({status:'completed'}),'已结束');
});
