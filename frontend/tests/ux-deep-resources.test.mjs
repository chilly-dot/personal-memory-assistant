import test from 'node:test';import assert from 'node:assert/strict';
import {createDietResources} from '../components/diet-data.js';import {createHomeResources} from '../components/home-resources.js';import {viewFromHash,routeChange} from '../components/navigation-state.js';
const c={day:'2026-12-06',search:'',archived:false,days:30};
test('5000 unique failed searches retain at most 20 settled entries and preserve other regions',async()=>{
 const s=createDietResources(async p=>{if(p.includes('q='))throw Error('offline');return {ok:true};});await s.load(['day','candidates'],c);
 for(let i=0;i<5000;i++)await s.load(['library'],{...c,search:String(i)});assert.equal(s.stats().entries,22);assert.equal(s.stats().pending,0);assert.ok(s.read('day',c));assert.ok(s.read('candidates',c));
});
test('home visits reuse fresh data; single-region retry makes one request and retains siblings',async()=>{
 let calls=0,fail=false,clock=0;const s=createHomeResources({todos:'todos',tasks:'tasks',files:'files'},async p=>{calls++;if(fail&&p==='tasks')throw Error('offline');return {name:p};},()=>clock);
 for(let i=0;i<10;i++)await s.load(['todos','tasks','files']);assert.equal(calls,3);fail=true;await s.load(['tasks'],{force:true});assert.equal(calls,4);assert.ok(s.read('tasks').error);assert.equal(s.read('todos').data.name,'todos');
 fail=false;await s.load(['tasks'],{force:true});assert.equal(calls,5);assert.equal(s.read('tasks').error,undefined);clock=31000;await s.load(['todos']);assert.equal(calls,6);
});
test('navigation only accepts known destinations and never duplicates the same push entry',()=>{
 assert.equal(viewFromHash('#diet'),'diet');for(const h of ['#unknown','#javascript:alert(1)','#diet?name=secret','#%64iet'])assert.equal(viewFromHash(h),null);
 assert.equal(routeChange('diet','diet','push'),false);assert.equal(routeChange('diet','home','push'),true);assert.equal(routeChange('diet','home','none'),false);
});
test('home invalidation refreshes changed data without waiting for cache expiry',async()=>{
 let calls=0;const s=createHomeResources({todos:'t'},async()=>++calls,()=>0);await s.load(['todos']);s.invalidate('todos');await s.load(['todos']);assert.equal(calls,2);assert.equal(s.read('todos').data,2);
});
