import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {workspaces,destinations,groups,defaults,bundles,activeNav,matchesTool,meetingText} from '../components/tool-map.js';
const all=Object.keys(JSON.parse(await readFile(new URL('../../backend/plugin_catalog.json',import.meta.url),'utf8'))).sort();

test('inline workspace sections cover all memory and task tools once and preserve their parent',()=>{
  for(const area of ['library','todos']){
    const parts=workspaces[area];
    assert.deepEqual(parts[0][1],[area]);
    const ids=parts.flatMap(([,items])=>items);
    assert.deepEqual(ids.sort(),groups.find(g=>g.id===area).sections.flatMap(([,items])=>items).sort());
    assert.ok(ids.every(id=>activeNav(id,{classic:false,pinned:[]})===area));
  }
});

test('every old official id has exactly one navigation destination',()=>{
  const ids=groups.flatMap(g=>g.sections.flatMap(row=>row[1])).filter(id=>!defaults[id]);
  assert.deepEqual(ids.sort(),all);
  assert.equal(new Set(ids).size,23);
  assert.equal(Object.keys(bundles).length,3);
  assert.equal(all.filter(id=>!Object.values(bundles).flat().includes(id)).length,19);
});
test('legacy pins cannot expose disabled tools; compact mode groups life components',()=>{
  const compact={classic:false,pinned:['life','ppt']};
  assert.equal(activeNav('diet',compact),'life');
  assert.equal(activeNav('ledger',compact),'life');
  assert.equal(activeNav('career',compact),'');
  assert.equal(activeNav('quicknotes',compact),'library');
  assert.equal(activeNav('focus',compact),'todos');
  for(const id of all)assert.equal(activeNav(id,{classic:true,pinned:[]}),id);
});
test('old names, partial text, package and new group names stay searchable',()=>{
  const meta={id:'diet',name:'饮食记录',description:'常吃食物'};
  for(const q of ['饮食记录','生活管理','食物 饮食','DIET.pmplugin'])assert.ok(matchesTool(meta,q));
  assert.equal(destinations.minutes.group,'chat');
  assert.equal(destinations.weekly.group,'stats');
});
test('only meeting-like drafts offer the minutes shortcut',()=>{
  assert.ok(meetingText('会议记录 项目验收时间定在本周五'));
  assert.ok(meetingText('决议：现在开始\n行动项：发通知'));
  assert.equal(meetingText('明天需要去开会吗？'),false);
  assert.equal(meetingText('会议纪要'+'x'.repeat(60000)),false);
});
