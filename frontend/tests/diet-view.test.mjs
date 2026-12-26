import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const data=source=>'data:text/javascript;base64,'+Buffer.from(source).toString('base64');
const ui=data(await readFile(new URL('../components/ui.js',import.meta.url),'utf8'));
const model=data(await readFile(new URL('../components/diet-model.js',import.meta.url),'utf8'));
const source=(await readFile(new URL('../components/diet-view.js',import.meta.url),'utf8')).replace("'./ui.js'",JSON.stringify(ui)).replace("'./diet-model.js'",JSON.stringify(model));
const {dietHeading,dietJournal,dietLibrary,dietTrends}=await import(data(source));
const btn=(label,action,cls='',attrs='')=>`<button data-action="${action}" ${attrs}>${label}</button>`;
function context(){
  const t={items:0,kcal:0,protein_g:0,carb_g:0,fat_g:0,protein_g_missing:0,carb_g_missing:0,fat_g_missing:0};
  return {summary:{day:'2026-12-05',future:false,entries:[],drafts:[],deleted_entries:[],totals:t,meals:{breakfast:t,lunch:t,dinner:t,snack:t},plan:{kind:'rest',target:null,revision:0},weight:null},profile:{profile:null},quickText:'',btn,foodName:f=>f.name,amountText:e=>e.amount+' 克',tag:()=>'',targetText:()=> '尚未设置目标'};
}
test('reference journal keeps every meal and secondary tools available without fake records',()=>{
  const html=dietJournal(context());
  assert.match(dietJournal({...context(),canRecord:false}),/允许对话中的 AI/);
  assert.match(html,/data-action="review-history"/);
  const suspicious=context();suspicious.summary.review=[{id:'old',reason:'店名',kcal:600}];
  assert.match(dietJournal(suspicious),/发现 1 项可能重复/);
  for(const meal of ['breakfast','lunch','dinner','snack'])assert.ok(html.includes(`data-meal="${meal}"`));
  for(const text of ['每日复盘','当天体重','生成饮食建议','尚未设置目标','0 项已记录'])assert.ok(html.includes(text));
  assert.doesNotMatch(html,/NaN|undefined|Infinity|entry_|diet-quick-form|data-action="add"/);
  assert.doesNotMatch(dietHeading({tab:'journal',day:'2026-12-05',future:false,btn}),/记一餐/);
});
test('food names and comments are escaped, obsolete quick drafts are not rendered',()=>{
  const c=context();c.quickText='" autofocus onfocus="alert(1)';
  c.summary.entries=[{id:'entry-test',meal:'lunch',amount:100,food:{name:'<img src=x onerror=alert(1)>',revision:1},note:'<script>alert(1)</script>',totals:{kcal:100}}];
  const html=dietJournal(c);
  assert.ok(html.includes('&lt;img'));assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('autofocus'));assert.match(html,/data-action="entry"/);
  assert.doesNotMatch(html,/<script|<img src=x|value="" autofocus/);
});
test('missing macros stay unknown and fixed values remain visible in the reference design',()=>{
  const c=context();c.summary.totals={...c.summary.totals,items:1,kcal:432,protein_g:null,protein_g_missing:1};
  const html=dietJournal(c);assert.ok(html.includes('432'));assert.ok(html.includes('—（已知小计）'));assert.ok(html.includes('1项未填，完整总量未知'));
  const heading=dietHeading({tab:'foods',day:'2026-12-05',future:false,btn});
  assert.match(heading,/aria-selected="true"[^>]*data-action="tab" data-tab="foods"/);
});
test('food library distinguishes filtered empty results and escapes the search value',()=>{
  const html=dietLibrary({cards:{personal:'',reference:''},personalCount:0,referenceCount:0,search:'"><script>bad</script>',showArchived:true,overflow:'',foodSource:'label',onlyPinned:true,btn});
  assert.match(html,/没有匹配的常吃食物/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);
  assert.match(html,/id="diet-archived" checked/);assert.match(html,/value="label" selected/);
});
test('trends preserve real charts, CSV range and latest measured weight including zero',()=>{
  const html=dietTrends({trend:{note:'范围说明',recorded_days:1,average_recorded_kcal:0,points:[{weight_kg:62.5},{weight_kg:null},{weight_kg:undefined}]},days:90,day:'2026-12-05',charts:{weight:'<svg data-real-chart></svg>',average:'average',energy:'energy'},details:'daily-details'});
  assert.match(html,/62.5/);assert.match(html,/data-real-chart/);assert.match(html,/days=90/);assert.match(html,/value="90" selected/);assert.match(html,/daily-details/);assert.doesNotMatch(html,/NaN|undefined/);
});

test('daily review distinguishes a legacy calorie label from corrected meals',()=>{
  const c=context(),row={id:'entry-a',meal:'dinner',amount:1,food:{name:'大概'},totals:{kcal:400}};
  c.summary.entries=[row];
  c.summary.review=[{id:row.id,reason:'请核对整餐热量',repair:true,kcal:400}];
  let view=dietJournal(c);
  assert.match(view,/data-action="correct-energy"/);
  assert.match(view,/核对整餐/);
  assert.doesNotMatch(view,/data-action="entry"/);
  c.summary.review=[];
  c.summary.entries=[{...row,food:{name:'整餐'},energy:{scope:'meal',source:'corrected'},replaces:[{id:'entry-old'}],notes:'南瓜、青菜、花菜'}];
  view=dietJournal(c);
  assert.match(view,/手动修正/);
  assert.match(view,/南瓜、青菜、花菜/);
  assert.match(view,/data-action="undo-energy"/);
  assert.doesNotMatch(view,/data-action="entry"|NaN|undefined/);
});
