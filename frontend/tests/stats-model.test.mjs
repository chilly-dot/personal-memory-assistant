import test from 'node:test';
import assert from 'node:assert/strict';
import {growthSeries,chartAxis,categoryDistribution,accessRanking,countValue} from '../components/stats-model.js';

test('growth range carries totals from before the window without resetting to zero',()=>{
  const rows=growthSeries([{date:'2026-11-01',count:30},{date:'2026-12-02',count:60},{date:'2026-12-06',count:128}],7,'2026-12-06');
  assert.equal(rows[0].date,'2026-11-30');
  assert.deepEqual(rows.map(r=>r.count),[30,30,60,60,60,60,128]);
});
test('7, 30 and 90 day calendar ranges handle month boundaries and leap years',()=>{
  for(const days of [7,30,90]) {
    const rows=growthSeries([{date:'2024-02-29',count:1}],days,'2024-03-01');
    assert.equal(rows.length,days);assert.equal(rows.at(-2).date,'2024-02-29');
    assert.equal(rows.at(-1).count,1);
  }
});
test('no records or only future or invalid dates stays empty instead of fabricating growth',()=>{
  assert.deepEqual(growthSeries([],7,'2026-12-06'),[]);
  assert.deepEqual(growthSeries([{date:'2026-02-30',count:9},{date:'2027-01-01',count:99}],7,'2026-12-06'),[]);
});
test('sparse growth is sorted and calendar gaps keep the preceding total',()=>{
  const rows=growthSeries([{date:'2026-12-06',count:3},{date:'2026-12-03',count:1}],7,'2026-12-06');
  assert.deepEqual(rows.map(r=>r.count),[0,0,0,1,1,1,3]);
});
test('chart axis labels are unique integers for small and large totals',()=>{
  for(const total of [0,1,2,3,5,128,9234]) {
    const axis=chartAxis(total);assert.ok(axis.max>=total);assert.equal(axis.ticks[0],0);
    assert.equal(new Set(axis.ticks).size,axis.ticks.length);assert.ok(axis.ticks.every(Number.isInteger));
  }
  assert.equal(chartAxis(128).max,150);
});
test('category percentages use actual totals, excluding zero and invalid values',()=>{
  const result=categoryDistribution({info:34,honor:28,project:24,work:20,other:22,zero:0,bad:-1});
  assert.equal(result.total,128);assert.equal(result.entries.length,5);
  assert.equal(result.entries[0].percent,'26.6');
  assert.equal(result.entries.at(-1).id,'other');
  assert.ok(Math.abs(result.entries.reduce((s,r)=>s+r.share,0)-1)<1e-12);
  assert.deepEqual(categoryDistribution({zero:0}).entries,[]);
});
test('hot rankings exclude zero access, cap at 8 and preserve proportional bar widths',()=>{
  assert.deepEqual(accessRanking([{title:'never read',count:0}]),[]);
  const rows=accessRanking(Array.from({length:12},(_,i)=>({title:'item '+i,count:i+1})));
  assert.equal(rows.length,8);assert.equal(rows[0].count,12);assert.equal(rows[0].percent,100);
  assert.equal(rows[1].rank,2);assert.equal(rows.at(-1).percent,5/12*100);
  assert.equal(countValue(Number.NaN),0);assert.equal(countValue(-4),0);
});
