import test from 'node:test';
import assert from 'node:assert/strict';
import {filterTodoItems,todoEmptyState} from '../components/todo-view-model.js';

test('priority and overdue filters intersect without changing input records',()=>{
  const items=[{id:'a',priority:'high',overdue:true},{id:'b',priority:'high',overdue:false},{id:'c',priority:'normal',overdue:true}];
  assert.deepEqual(filterTodoItems(items,{priority:'high',overdue:true}).map(i=>i.id),['a']);
  assert.deepEqual(filterTodoItems(items,{overdue:true}).map(i=>i.id),['a','c']);
  assert.equal(filterTodoItems(items).length,3);
  assert.deepEqual(items.map(i=>i.id),['a','b','c']);
});
test('a search miss is distinguished from an empty account and can be cleared',()=>{
  assert.equal(todoEmptyState({query:'报告'}).kind,'filtered');
  assert.equal(todoEmptyState({priority:'critical'}).kind,'filtered');
  assert.equal(todoEmptyState({overdue:true}).kind,'filtered');
  assert.equal(todoEmptyState({query:'  '}).kind,'empty');
});
test('completed history and an all-finished pending list have accurate empty messages',()=>{
  assert.equal(todoEmptyState({status:'completed'}).kind,'completed');
  assert.equal(todoEmptyState({completed:2}).kind,'clear');
  assert.equal(todoEmptyState({status:'all',completed:2}).kind,'empty');
  assert.equal(todoEmptyState({status:'completed',query:'missing'}).kind,'filtered');
});
