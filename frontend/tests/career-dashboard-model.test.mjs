import test from 'node:test';
import assert from 'node:assert/strict';
import {careerCounts} from '../components/career-dashboard-model.js';
test('empty career workspace has no invented application outcomes',()=>assert.deepEqual(careerCounts(),[0,0,0,0]));
test('shared preparation records are counted once and plans count analyzed roles',()=>{
 assert.deepEqual(careerCounts([{plan_id:'p1',interview_ids:['a','b'],job_ids:['x']},{plan_id:'',interview_ids:['b','c'],job_ids:['x','y']}]),[2,3,1,2]);
});
test('missing associations and malformed IDs do not inflate metrics',()=>assert.deepEqual(careerCounts([{interview_ids:['',null,2,'valid'],job_ids:null},{}]),[2,1,0,0]));
