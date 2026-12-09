import test from 'node:test';
import assert from 'node:assert/strict';
import {createDietResources} from '../components/diet-data.js';
const c={day:'2026-12-05',search:'不存在',archived:false,days:30};
test('search has no effect on the separate meal candidates',async()=>{
  const calls=[];const store=createDietResources(async p=>{calls.push(p);return p.includes('q=')?{items:[]}:{items:[{id:'fixed'}]};});
  await store.load(['candidates','library'],c);
  assert.equal(store.read('library',c).items.length,0);assert.equal(store.read('candidates',c).items[0].id,'fixed');
  assert.equal(calls.length,2);
});
test('one failed region preserves the four independent successful regions',async()=>{
  const store=createDietResources(async p=>{if(p.startsWith('/trends'))throw Error('timeout');return {ok:true};});
  await store.load(['day','profile','candidates','library','trend'],c);
  for(const name of ['day','profile','candidates','library'])assert.equal(store.read(name,c).ok,true);
  assert.equal(store.error('trend',c),'timeout');assert.equal(store.read('trend',c),undefined);
});
test('retry retains matching previous data but never shows another date',async()=>{
  let fail=false;const store=createDietResources(async()=>{if(fail)throw Error('offline');return {day:c.day};});
  await store.load(['day'],c);fail=true;await store.load(['day'],c);
  assert.equal(store.read('day',c).day,c.day);assert.equal(store.read('day',{...c,day:'2026-12-06'}),undefined);
});
test('latest response wins and search refresh uses one request',async()=>{
  const pending=[];const store=createDietResources(p=>new Promise(resolve=>pending.push({p,resolve})));
  const a=store.load(['library'],c),b=store.load(['library'],c);pending[1].resolve('new');await b;pending[0].resolve('old');await a;
  assert.equal(store.read('library',c),'new');assert.equal(pending.length,2);
});
test('many searches cannot evict the meal picker or profile cache',async()=>{
 const store=createDietResources(async p=>({items:[p]}));await store.load(['candidates','profile'],c);
 for(let i=0;i<100;i++)await store.load(['library'],{...c,search:String(i)});
 assert.ok(store.read('candidates',c));assert.ok(store.read('profile',c));
});
test('a slow trend request does not delay the ready journal region',async()=>{
 let release;const store=createDietResources(path=>path.startsWith('/trends')?new Promise(resolve=>release=resolve):Promise.resolve({ready:true}));const visible=[];
 const pending=store.load(['day','trend'],c,name=>visible.push(name));await new Promise(resolve=>setImmediate(resolve));assert.deepEqual(visible,['day']);assert.equal(store.read('day',c).ready,true);release({ready:true});await pending;assert.deepEqual(visible,['day','trend']);
});
test('initial unfiltered candidates and library share one read without sharing mutable cache identity',async()=>{
 let calls=0;const store=createDietResources(async()=>{calls++;return {items:['fixed']};});const initial={...c,search:''};await store.load(['candidates','library'],initial);assert.equal(calls,1);assert.deepEqual(store.read('candidates',initial).items,['fixed']);
 for(let i=0;i<100;i++)await store.load(['library'],{...c,search:String(i)});assert.ok(store.read('candidates',initial));
});
