import test from 'node:test';
import assert from 'node:assert/strict';
import {mount} from '../components/ledger.js';

test('账本疑似重复筛选仅显示待核对条目，保留月度总额，核对后恢复全部', async t=>{
  const fields=new Map();
  const root={
    addEventListener(name,fn){this[name]=fn;},
    querySelector(key){
      if(!fields.has(key))fields.set(key,{value:''});
      return fields.get(key);
    }
  };
  const field=key=>root.querySelector(key);
  const refresh=mount({querySelector:()=>root});
  const data={entries:['米村拌饭','米村 拌饭','其他商家'].map((merchant,i)=>({
    merchant,id:String(i),day:'2026-12-21',amount:'26.00',category:'餐饮',status:'posted',kind:'expense',origin:'对话'
  })),possible_duplicates:['0','1'],totals:{income:0,expense:7800,drafts:0},budget:{amount:'0'},groups:{},trend:{}};
  t.mock.method(globalThis,'fetch',async (url,opts)=>{
    assert.equal(opts.method,undefined);
    return {ok:true,json:async()=>data};
  });
  await refresh('2026-12');
  assert.match(field('nav').innerHTML,/疑似重复 2/);
  const button={dataset:{act:'filter',id:'duplicates'},hasAttribute:()=>false};
  await root.click({target:{closest:()=>button}});
  assert.doesNotMatch(field('.pw-items').innerHTML,/其他商家/);
  assert.equal(field('.pw-items').innerHTML.match(/<article/g).length,2);
  assert.match(field('.pw-totals').innerHTML,/78\.00/);
  data.possible_duplicates=[];
  await refresh('2026-12');
  assert.doesNotMatch(field('nav').innerHTML,/疑似重复/);
  assert.match(field('.pw-items').innerHTML,/其他商家/);
});
