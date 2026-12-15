import test from 'node:test';import assert from 'node:assert/strict';
import {createEditorDrafts,changedFields} from '../components/editor-drafts.js';
const memory=()=>{const m=new Map();return {keys:()=>[...m.keys()],getItem:k=>m.get(k),setItem:(k,v)=>m.set(k,v),removeItem:k=>m.delete(k)};};
test('separate editor instances retain distinct drafts and reopen storage',()=>{
  const storage=memory(),a=createEditorDrafts(storage,()=>1),b=createEditorDrafts(storage,()=>2);
  a.put('a',{kind:'todo',fields:{notes:'first'}});b.put('b',{kind:'todo',fields:{notes:'second'}});
  assert.equal(createEditorDrafts(storage).list('todo').length,2);assert.equal(a.get('a').value.fields.notes,'first');
  b.remove('b');assert.equal(a.get('a').value.fields.notes,'first');
});
test('drafts do not expire or silently evict unresolved text at capacity',()=>{
  const storage=memory(),a=createEditorDrafts(storage,()=>1);
  for(let i=0;i<30;i++)a.put(String(i),{kind:'memory',label:'draft '+i});
  assert.throws(()=>a.put('31',{kind:'memory'}),/30/);assert.equal(createEditorDrafts(storage,()=>10**15).list('memory').length,30);
  a.put('0',{kind:'memory',label:'updated'});assert.equal(a.get('0').value.label,'updated');
});
test('storage failures preserve old data and corruption remains visible',()=>{
  const storage=memory(),a=createEditorDrafts(storage);a.put('good',{kind:'todo',fields:{title:'retained'}});
  storage.setItem('personal-editor-draft-v1:bad','{bad');assert.equal(a.list('todo').find(r=>r.id==='bad').error.includes('损坏'),true);
  assert.throws(()=>a.get('bad'),/损坏/);assert.equal(a.get('good').value.fields.title,'retained');
  assert.throws(()=>createEditorDrafts({keys:()=>[],setItem:()=>{throw Error('quota');}}).put('q',{kind:'todo'}),/quota/);
});
test('editor field delta keeps untouched server fields out of a rebased patch',()=>{
  const base={title:'old',notes:'old notes',attachments:[{file_id:'f'}]};
  assert.deepEqual(changedFields(base,{...base,title:'my title'}),{title:'my title'});
  const server={...base,notes:'other window notes'};assert.equal({...server,...changedFields(base,{...base,title:'my title'})}.notes,'other window notes');
});
test('different account stores cannot enumerate each other',()=>{
  const a=createEditorDrafts(memory()),b=createEditorDrafts(memory());a.put('a',{kind:'memory',label:'Alice'});assert.equal(b.list().length,0);
});
