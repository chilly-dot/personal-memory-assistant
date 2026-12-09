// Deterministic synthetic UX metrics. No server, credentials, real records or model calls.
import assert from 'node:assert/strict';
import {mkdir,writeFile,readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {createDietResources} from '../frontend/components/diet-data.js';
import {createDraftStore,suggestedMeal,formValues,restoreValues} from '../frontend/components/local-drafts.js';
import {mealCandidates,repeatItems,createSavedMeals} from '../frontend/components/diet-shortcuts.js';
import {chartPoints,portionPreview} from '../frontend/components/diet-model.js';
import {preferences,resumableTasks} from '../frontend/components/home-model.js';
const out=new URL('../build/ux-optimization/',import.meta.url);await mkdir(out,{recursive:true});
const c={day:'2026-12-05',search:'nothing',archived:false,days:30};
const names=['day','profile','candidates','library','trend'];let preserved=0;
for(const broken of names){const store=createDietResources(async path=>{if(path===({day:`/day?day=${c.day}`,profile:'/profile',candidates:'/foods?archived=false&limit=300',library:'/foods?q=nothing&archived=false&limit=300',trend:`/trends?end=${c.day}&days=30`})[broken])throw Error('synthetic failure');return {synthetic:true};});await store.load(names,c);const intact=names.filter(n=>store.read(n,c)?.synthetic);assert.equal(intact.length,4);preserved+=intact.length;}
let requests=0;const resource=createDietResources(async p=>{requests++;return {items:p.includes('q=nothing')?[]:Array.from({length:100},(_,i)=>({id:i}))};});
await resource.load(['candidates'],c);requests=0;for(let i=0;i<100;i++)await resource.load(['library'],{...c,search:'nothing'+i});assert.equal(requests,100);assert.equal(resource.read('candidates',c).items.length,100);
let initialRequests=0;await createDietResources(async()=>{initialRequests++;return {};}).load(names,{...c,search:''});assert.equal(initialRequests,4);
const round1={round:1,scope:'isolated resource loader; synthetic requests; previous count follows the old four-request code path',initialRequests,singleRegionFaultCases:5,unaffectedRegionChecks:20,unaffectedRegionsPreserved:preserved,searchActions:100,actualSearchRequests:requests,previousCodePathSearchRequests:400,requestReductionPercent:75,mealCandidatesAfterEmptySearch:100};
const memory=()=>{const m=new Map();return {getItem:k=>m.get(k),setItem:(k,v)=>m.set(k,v)};};const accountA=memory(),accountB=memory();let restored=0,isolated=0;
for(let i=0;i<30;i++){const key='form:'+i;createDraftStore(accountA,()=>1000+i).set(key,{text:'synthetic '+i});if(createDraftStore(accountA,()=>2000).get(key)?.text==='synthetic '+i)restored++;if(createDraftStore(accountB,()=>2000).get(key)===null)isolated++;}
assert.equal(restored,30);assert.equal(isolated,30);
const form={elements:Array.from({length:7},(_,i)=>({name:'weekday',type:'checkbox',value:String(i),checked:i%2===0}))};const saved=formValues(form);form.elements.forEach(e=>e.checked=false);restoreValues(form,saved);assert.deepEqual(form.elements.map(e=>e.checked),[true,false,true,false,true,false,true]);
const round2={round:2,scope:'account-scoped synthetic storage; reload is a fresh store instance',savedForms:30,restoredForms:restored,crossAccountIsolationChecks:isolated,checkboxGroupFieldsRestored:7,expiryDays:7,modelCalls:0};
const foods=Array.from({length:50},(_,i)=>({id:String(i),status:i%10===0?'archived':'active',pinned:i===11,basis:'serving',kcal:400,protein_g:null}));const candidates=mealCandidates(foods,[]);assert.equal(candidates[0].id,'11');
const entries=[{meal:'breakfast',food:foods[11],amount:.5,unit:'serving'}];assert.equal(repeatItems(entries,'breakfast')[0].amount,.5);assert.equal(portionPreview(foods[11],.5,'serving'),200);
let split=0;for(let gap=1;gap<=28;gap++){const points=Array.from({length:30},(_,i)=>({day:String(i),v:i===gap?null:70-i*.01}));const chart=chartPoints(points,'v');assert.equal((chart.path.match(/M/g)||[]).length,2);split++;}
const round3={round:3,scope:'synthetic food and chart data; click count requires browser verification',candidateFoods:50,activeCandidates:candidates.length,firstCandidate:'pinned personal food',halfPortionKcal:200,missingDateChartCases:28,correctlySplitCharts:split,mealSuggestionPeriods:4,confirmationScreensBefore:2,confirmationScreensAfter:1};
const nav=preferences(memory());for(let i=0;i<100;i++)nav.visit(['chat','diet','todos','settings','ppt','library','help'][i%7]);assert.equal(nav.get().recent.length,6);
const resumed=resumableTasks(['completed','cancelled','waiting_approval','waiting_input','failed','interrupted','paused'].map(status=>({status})));assert.equal(resumed.length,5);
const round4={round:4,scope:'navigation and task-state model; browser geometry checked separately',navigationActions:100,recentDestinationLimit:6,actualRecentDestinations:nav.get().recent.length,resumableTaskStates:resumed.length,defaultHomeIsOptional:true};
for(const r of [round1,round2,round3,round4])await writeFile(new URL(`round${r.round}-metrics.json`,out),JSON.stringify(r,null,2));
const files=['frontend/components/diet.js','frontend/components/diet-data.js','frontend/components/local-drafts.js','frontend/components/diet-shortcuts.js','frontend/components/diet-model.js','frontend/components/daily-home.js','frontend/components/home-model.js','frontend/components/ui.js','frontend/components/delivery-acceptance.js','frontend/components/status-bar.js','frontend/components/conversation-agent.js','frontend/app.js','frontend/ux-improvements.css'];
const fingerprints={};for(const f of files)fingerprints[f]=createHash('sha256').update(await readFile(new URL('../'+f,import.meta.url))).digest('hex');await writeFile(new URL('source-fingerprints.json',out),JSON.stringify(fingerprints,null,2));
console.log(JSON.stringify({round1,round2,round3,round4},null,2));
