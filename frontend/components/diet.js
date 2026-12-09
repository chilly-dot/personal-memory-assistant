import {exportMeals,parseMeals,mergeMeals,restoreMeal} from './meal-transfer.js';
import {createWriteIntents} from './diet-write-intents.js';
import {mealCandidates,repeatItems,createSavedMeals} from './diet-shortcuts.js';
import {createDraftStore,formValues,restoreValues,suggestedMeal} from './local-drafts.js';
import {createDietResources,resourceNames} from './diet-data.js';
import {esc, toast} from './ui.js';
import {dietHeading,dietJournal,dietLibrary,dietTrends,dietTrendEmpty} from './diet-view.js';
import {meals, localDay, shiftDay, number, ratio, sourceLabel, draftPayload, chartPoints, portionPreview} from './diet-model.js';

let root, dialog, selectedDay=localDay(), tab='journal', summary, profile, foods=[], foodTotal=0, foodHasMore=false, trend, days=30, seq=0, search='', showArchived=false, quickText='', foodSource='all', onlyPinned=false;
const resources=createDietResources(api);
let drafts,savedMeals,writes;
const loadingRegions=new Map();
const quickKey=()=>`quick:${selectedDay}`;
function saveQuick(){if(!drafts.set(quickKey(),quickText))toast('草稿暂存失败，请先复制当前输入再离开','err');}
function loadQuick(){const saved=drafts?.get(quickKey());quickText=typeof saved==='string'?saved:'';}
const resourceContext=()=>({day:selectedDay,search,archived:showArchived,days});
const nutrients={kcal:'热量（千卡）',protein_g:'蛋白质（克）',carb_g:'碳水（克）',fat_g:'脂肪（克）'};
const btn=(label,action,cls='',attrs='')=>`<button type="button" class="diet-btn ${cls}" data-action="${action}" ${attrs}>${label}</button>`;
const options=(values,value)=>Object.entries(values).map(([key,label])=>`<option value="${key}" ${key===value?'selected':''}>${esc(label)}</option>`).join('');
const input=(label,name,value='',attrs='')=>`<label>${label}<input name="${name}" value="${esc(value??'')}" ${attrs}></label>`;
const numeric=(label,name,value='',required=false,attrs='')=>input(label,name,value,`type="number" ${attrs.includes('step=')?'':'step="0.1"'} ${attrs.includes('min=')?'':'min="0"'} ${required?'required':''} ${attrs}`);
const errorText=error=>typeof error==='string'?error:error.message||'操作未完成，请重试';
async function api(path,method='GET',body) {
  const response=await fetch('/api/diet'+path,{method,headers:body?{'Content-Type':'application/json'}:{},...(body?{body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(method==='GET'?15000:(path==='/drafts/parse'||path==='/advice')?120000:20000)});
  const value=await response.json().catch(()=>({}));
  if(!response.ok){const failure=new Error(typeof value.detail==='string'?value.detail:response.status===422?'请核对必填项、数值范围与营养比例':`请求未完成（${response.status}）`);failure.status=response.status;throw failure;}
  return value;
}
function empty(title,copy,action='') {return `<div class="diet-empty"><strong>${title}</strong><p>${copy}</p>${action}</div>`;}
function tag(food) {return `<span class="diet-tag ${food.source==='estimate'?'estimate':''}">${sourceLabel(food)}</span>`;}
function foodName(food){return (food.brand?food.brand+' · ':'')+food.name;}
function amountText(item){return `${number(item.amount)} ${item.unit==='g'?'克':item.food.serving_label||'份'}`;}
function targetText(){return summary?.plan.target?`${number(summary.plan.target.kcal,0)} 千卡`:'尚未设置目标';}

export function initDiet() {
  root=document.getElementById('diet-root');drafts=createDraftStore(window.pmStorage);savedMeals=createSavedMeals(window.pmStorage);writes=createWriteIntents(api,window.pmStorage);loadQuick();
  dialog=document.createElement('dialog');dialog.className='diet-dialog';dialog.setAttribute('aria-label','饮食编辑');document.body.append(dialog);
  dialog.addEventListener('cancel',event=>{event.preventDefault();requestDialogClose();});
  dialog.addEventListener('click',event=>{if(event.target.closest('[data-close]'))requestDialogClose();});
  root.addEventListener('click',event=>{const button=event.target.closest('[data-action]');if(button)handle(button).catch(error=>toast(errorText(error),'err'));});
  root.addEventListener('change',event=>{
    if(event.target.id==='diet-date'){selectedDay=event.target.value||localDay();loadQuick();refreshDiet(undefined,['day','trend']);}
    if(event.target.id==='diet-range'){days=Number(event.target.value);refreshDiet(undefined,['trend']);}
    if(event.target.id==='diet-archived'){showArchived=event.target.checked;refreshDiet(undefined,['library']);}
    if(event.target.id==='diet-food-source'){foodSource=event.target.value;render();}
    if(event.target.id==='diet-only-pinned'){onlyPinned=event.target.checked;render();}
  });
  root.addEventListener('keydown',event=>{if(!event.target.matches('[data-chart-label]'))return;const points=[...event.target.closest('svg').querySelectorAll('[data-chart-label]')],i=points.indexOf(event.target);let next;if(event.key==='ArrowRight')next=Math.min(i+1,points.length-1);if(event.key==='ArrowLeft')next=Math.max(0,i-1);if(event.key==='Home')next=0;if(event.key==='End')next=points.length-1;if(next!==undefined){event.preventDefault();points.forEach(p=>p.setAttribute('tabindex','-1'));points[next].setAttribute('tabindex','0');points[next].focus();}});
  for(const type of ['click','focusin'])root.addEventListener(type,event=>{if(event.target.matches('[data-chart-label]'))event.target.closest('section').querySelector('.diet-chart-readout').textContent=event.target.dataset.chartLabel;});
  root.addEventListener('input',event=>{if(event.target.id==='diet-quick-input'){quickText=event.target.value;saveQuick();}});
  root.addEventListener('submit',event=>{if(event.target.id==='diet-quick-form'){event.preventDefault();natural(suggestedMeal(),quickText);}});
  root.addEventListener('submit',event=>{if(event.target.id==='diet-search-form'){event.preventDefault();search=new FormData(event.target).get('q').trim();refreshDiet(undefined,['library']);}});
}
export async function refreshDiet(day,only){
  if(typeof day==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(day)){selectedDay=day;tab='journal';loadQuick();}
  ++seq;const c=resourceContext(),names=only||Object.keys(resourceNames);root.setAttribute('aria-busy','true');
  names.forEach(name=>loadingRegions.set(name,(loadingRegions.get(name)||0)+1));syncResources();render();
  await resources.load(names,c,name=>{loadingRegions.set(name,Math.max(0,(loadingRegions.get(name)||1)-1));syncResources();render();});
  if(![...loadingRegions.values()].some(Boolean))root.removeAttribute('aria-busy');
}
function syncResources(){
  const c=resourceContext();summary=resources.read('day',c);profile=resources.read('profile',c);
  const libraryData=resources.read('library',c);foods=libraryData?.items||[];foodTotal=libraryData?.total||0;foodHasMore=libraryData?.has_more||false;trend=resources.read('trend',c);
}

function render(){
  const focus=document.activeElement,focusId=root.contains(focus)?focus.id:null,start=focusId?focus.selectionStart:null,end=focusId?focus.selectionEnd:null;
  const c=resourceContext(),context={summary,profile:profile||{profile:null},quickText,btn,foodName,amountText,tag,targetText};
  const unavailable=name=>loadingRegions.get(name)?`<section class="diet-card" role="status">正在读取${resourceNames[name]}…</section>`:`<section class="diet-card diet-resource-error" role="status"><strong>${resourceNames[name]}尚未读取成功</strong><p>其他区域仍可使用，请重试此区域。</p>${btn('重试'+resourceNames[name],'retry-resource','',`data-resource="${name}"`)}</section>`;
  const errors=Object.keys(resourceNames).filter(name=>resources.error(name,c));
  const notices=errors.map(name=>`<div class="diet-resource-notice" role="status"><span>${resourceNames[name]}更新失败${resources.read(name,c)?'，保留上次数据':''}：${esc(resources.error(name,c))}</span>${btn('重试','retry-resource','',`data-resource="${name}"`)}</div>`).join('');
  const content=tab==='journal'?(summary?dietJournal(context):unavailable('day')):tab==='foods'?(resources.read('library',c)?library():unavailable('library')):(trend?trends():unavailable('trend'));
  root.innerHTML=`<div class="diet-workspace" data-diet-tab="${tab}">${dietHeading({tab,day:selectedDay,future:selectedDay>localDay(),quickText,btn})}${notices}${pendingWrites()}${content}${tab==='journal'&&summary?quickActions():''}</div>`;
  if(focusId){const current=document.getElementById(focusId);current?.focus({preventScroll:true});if(current&&typeof start==='number'&&current.setSelectionRange)current.setSelectionRange(start,end);}
}

function pendingWrites(){try{const rows=writes.list();return rows.length?`<section class="diet-card diet-write-recovery" aria-label="待核对保存"><h2>有${rows.length}笔保存待核对</h2><p>连接中断后可能已保存，请核对原保存。原日期、餐次和用量保持不变，不会自动重试。</p>${rows.map(r=>`<div class="diet-actions"><span>${esc(r.day)} · ${esc(meals[r.meal])} · ${r.count}项${r.phase==='done'?' · 已收到成功结果':''}</span>${btn('核对原保存','resume-write','',`data-write-id="${esc(r.id)}"`)}${btn('查看当天记录','review-write','',`data-write-id="${esc(r.id)}"`)}${btn('移除本机提示','dismiss-write','',`data-write-id="${esc(r.id)}"`)}</div>`).join('')}</section>`:'';}catch{return '<p class="diet-notice" role="alert">本机待核对保存记录无法读取，请保留浏览器数据。已确认的服务端记录仍可查看。</p>';}}
async function trackedDraft(form,payload,confirm=false){const scope=form.dataset.draftKey;form.dataset.writeScope=scope;const result=await writes.run(scope,payload,confirm);form.dataset.writeScope=result.scope;return result.row;}

function quickActions(){return `<section class="diet-card diet-shortcuts"><h2>快捷记录</h2><p>复制后先核对草稿，不会直接入账。</p><div class="diet-actions">${Object.entries(meals).map(([key,label])=>btn('复制昨天'+label,'repeat-meal','',`data-meal="${key}"`)).join('')}</div><div class="diet-actions">${Object.entries(meals).filter(([key])=>summary.entries.some(e=>e.meal===key)).map(([key,label])=>btn('保存'+label+'组合','save-combo','',`data-meal="${key}"`)).join('')}${btn('导出组合餐','export-combos')}${btn('导入组合餐','import-combos')}${(savedMeals.get()).map((c,i)=>btn('使用 '+esc(c.name),'use-combo','',`data-index="${i}"`)+btn('移除组合','remove-combo','',`data-index="${i}" aria-label="移除组合 ${esc(c.name)}"`)).join('')}</div></section>`;}

function library(){
  const matches=f=>(foodSource==='all'||f.source===foodSource)&&(!onlyPinned||f.pinned);
  const personal=foods.filter(f=>!f.reference&&matches(f)),reference=foods.filter(f=>f.reference&&matches(f));
  const overflow=foodHasMore?`<p class="diet-notice">共匹配 ${foodTotal} 项，当前显示前 ${foods.length} 项。请用名称、品牌或别名缩小搜索范围。</p>`:'';
  const cards=rows=>rows.map(f=>`<article class="diet-card diet-food"><div class="diet-food-top"><div><h3>${esc(foodName(f))}</h3>${tag(f)}${f.status==='archived'?'<span class="diet-tag">已归档</span>':''}</div><strong class="diet-food-kcal">${number(f.kcal,0)}<small>千卡 / ${f.basis==='100g'?'100克':esc(f.serving_label)}</small></strong></div><p class="diet-muted">蛋白质 ${number(f.protein_g)} · 碳水 ${number(f.carb_g)} · 脂肪 ${number(f.fat_g)} g</p>${f.source_note?`<p class="diet-muted">${esc(f.source_note)}</p>`:''}<div class="diet-food-bottom"><span class="diet-muted">${f.pinned?'★ 常用 · ':''}${f.serving_grams?`每份 ${number(f.serving_grams)} 克`:'未设每份克重'}</span><div class="diet-actions">${f.status==='active'?btn('记一份','food-log','',`data-id="${f.id}"`):''}${!f.reference?btn(f.status==='archived'?'恢复':'编辑',f.status==='archived'?'restore-food':'food','',`data-id="${f.id}"`):''}${!f.reference&&f.status==='active'?btn('归档','archive-food','',`data-id="${f.id}"`):''}</div></div></article>`).join('');
  return dietLibrary({cards:{personal:cards(personal),reference:cards(reference)},personalCount:personal.length,referenceCount:reference.length,search,showArchived,overflow,foodSource,onlyPinned,btn});
}
function svgChart(key,label){
  const chart=chartPoints(trend.points,key);
  if(!chart.points.length)return dietTrendEmpty(key,label);
  return `<svg class="diet-chart" viewBox="0 0 560 180" role="img" aria-label="${label}趋势，明细见下表"><path class="diet-chart-grid" d="M12 40H548M12 100H548"></path><path class="diet-chart-path" d="${chart.path}"></path>${chart.points.map(p=>`<circle cx="${p.x}" cy="${p.y}" r="4" tabindex="${p===chart.points[0]?0:-1}" data-chart-label="${esc(p.day)}：${number(p.v)}" aria-label="${esc(p.day)}：${number(p.v)}"><title>${p.day}：${number(p.v)}</title></circle>`).join('')}<text x="15" y="22">${number(chart.high)}</text><text x="15" y="145">${number(chart.low)}</text><text x="12" y="172">${esc(trend.points[0]?.day||'')}</text><text x="548" y="172" text-anchor="end">${esc(trend.points.at(-1)?.day||'')}</text></svg><p class="diet-chart-readout" aria-live="polite">${chart.points.length}个有效记录点 · 缺测处断线 · 点击数据点或聚焦后用方向键查看数值</p>`;
}
function trends(){
  const details=`<div class="diet-table-wrap"><table class="diet-table"><thead><tr><th>日期</th><th>已记录热量</th><th>体重 kg</th><th>7日均值 kg</th><th>实测样本</th></tr></thead><tbody>${[...trend.points].reverse().map(p=>`<tr><td>${p.day}</td><td>${number(p.kcal,0)}</td><td>${number(p.weight_kg)}</td><td>${number(p.weight_average_7d)}</td><td>${p.weight_samples_7d}</td></tr>`).join('')}</tbody></table></div>`;
  return dietTrends({trend,days,day:selectedDay,charts:{weight:svgChart('weight_kg','体重'),average:svgChart('weight_average_7d','7日均线'),energy:svgChart('kcal','热量')},details});
}

function requestDialogClose(){
  const form=dialog.querySelector('form');if(form?.dataset.busy){toast('正在保存，请等待完成','warn');return;}
  if(form?.dataset.changed!=='1'){dialog.close();return;}
  if(form.querySelector('.diet-close-choice'))return;
  if(form.dataset.noDraft==='1'){const choice=document.createElement('div');choice.className='diet-close-choice';choice.innerHTML='<p>关闭将放弃本次导入预览，原组合和备份文件保持不变。</p><button type="button" class="diet-btn" data-stay>继续预览</button><button type="button" class="diet-btn" data-close-preview>关闭预览</button>';choice.querySelector('[data-stay]').onclick=()=>choice.remove();choice.querySelector('[data-close-preview]').onclick=()=>dialog.close();form.append(choice);return;}
  const box=document.createElement('div');box.className='diet-close-choice';box.setAttribute('role','status');box.innerHTML='<p>还有未提交的修改，可暂存后离开。草稿仅保存在当前浏览器本账号，7天内可恢复。</p><button type="button" class="diet-btn" data-stay>继续编辑</button><button type="button" class="diet-btn" data-save-close>暂存并关闭</button><button type="button" class="diet-btn" data-discard-close>放弃修改</button>';
  box.querySelector('[data-stay]').onclick=()=>box.remove();
  box.querySelector('[data-save-close]').onclick=()=>{if(drafts.set(form.dataset.draftKey,formValues(form)))dialog.close();else toast('暂存失败，当前输入仍保留，请复制后再关闭','err');};
  box.querySelector('[data-discard-close]').onclick=()=>{drafts.remove(form.dataset.draftKey);dialog.close();};form.append(box);box.querySelector('button').focus();
}
function open(title,body,submit,label='保存',wide=false){
  dialog.classList.toggle('wide',wide);dialog.innerHTML=`<form><div class="diet-card-heading"><h2>${title}</h2>${btn('×','','icon','data-close aria-label="关闭"')}</div>${body}<p class="diet-form-error" role="alert" hidden></p><div class="diet-form-actions">${btn('取消','','','data-close')}<button type="submit" class="diet-btn primary">${label}</button></div></form><p class="diet-submit-status" role="status" hidden>正在保存，请勿重复提交…</p>`;
  dialog.querySelector('form').addEventListener('submit',async event=>{event.preventDefault();const form=event.target,button=event.submitter||form.querySelector('button[type=submit]'),error=form.querySelector('.diet-form-error');if(form.dataset.busy)return;form.dataset.busy='1';form.inert=true;button.disabled=true;error.hidden=true;const progress=dialog.querySelector('.diet-submit-status');progress.hidden=false;const finishTask=window.pmBeginTask?.('保存饮食内容');
    try{await submit(form);if(form.dataset.writeScope){writes.acknowledge(form.dataset.writeScope);render();}drafts.remove(form.dataset.draftKey);window.pmMarkClean?.(form);}catch(failure){error.textContent=errorText(failure);error.hidden=false;render();}finally{finishTask?.();progress.hidden=true;form.inert=false;delete form.dataset.busy;button.disabled=false;}
  });
  const form=dialog.querySelector('form');
  // Include original field defaults in the key so older revisions never overwrite a newer record.
  let hash=2166136261;for(const ch of body)hash=Math.imul(hash^ch.charCodeAt(0),16777619);
  const key=`dialog:${selectedDay}:${title}:${hash>>>0}`;form.dataset.draftKey=key;
  form.addEventListener('input',()=>{form.dataset.changed='1';if(form.dataset.noDraft==='1')return;if(!drafts.set(key,formValues(form))){const error=form.querySelector('.diet-form-error');error.textContent='草稿暂存失败，请保留当前窗口';error.hidden=false;}});
  form.addEventListener('change',()=>{form.dataset.changed='1';if(form.dataset.noDraft==='1')return;if(!drafts.set(key,formValues(form))){const error=form.querySelector('.diet-form-error');error.textContent='草稿暂存失败，请保留当前窗口';error.hidden=false;}});
  const saved=drafts.get(key);if(saved){const notice=document.createElement('div');notice.className='diet-draft-recovery';notice.innerHTML='<span>找到此表单的未提交草稿。</span><button type="button" class="diet-btn" data-recover>恢复草稿</button><button type="button" class="diet-btn" data-forget>丢弃草稿</button>';notice.querySelector('[data-recover]').onclick=()=>{restoreValues(form,saved);form.dataset.changed='1';form.dispatchEvent(new Event('input',{bubbles:true}));notice.remove();};notice.querySelector('[data-forget]').onclick=()=>{drafts.remove(key);notice.remove();};form.prepend(notice);}
  if(!dialog.open)dialog.showModal();
}
function num(data,key){const value=data.get(key);return value===''||value===null?null:Number(value);}
function selection(meal='lunch',day=selectedDay){return `<div class="diet-form-grid">${input('日期','day',day,'type="date" required')}<label>餐次<select name="meal">${options(meals,meal)}</select></label></div>`;}
function natural(meal,text=''){open('用文字记一餐',`${selection(meal)}<label>实际吃过的食物<textarea name="text" required maxlength="2000" rows="4" placeholder="例如：米村拌饭照烧鸡腿肉一份，米饭150克"></textarea></label><p class="diet-notice">常吃食物引用固定值；AI估算会单独标识，缺少用量时请补填。解析后还需确认，不会直接入账。</p>`,async form=>{const f=new FormData(form);const row=await api('/drafts/parse','POST',{day:f.get('day'),meal:f.get('meal'),text:f.get('text'),client_token:form.dataset.token||(form.dataset.token=crypto.randomUUID())});if(selectedDay===f.get('day')&&quickText===text){quickText='';drafts.remove(quickKey());}await refreshDiet();editDraft(row);},'生成待确认草稿');dialog.querySelector('[name=text]').value=text;}
function add(meal='lunch',identity){
  const candidates=resources.read('candidates',resourceContext());
  if(!candidates){toast('记餐食物尚未读取成功，请重试记餐食物区域','err');return;}
  const list=mealCandidates(candidates.items,summary?.entries||[]);let food=list.find(f=>f.id===identity)||list[0];
  if(!food){editFood();return;}
  open('选择食物记一餐',`${selection(meal)}<label>常吃食物或通用估算<select name="food_id">${list.map(f=>`<option value="${esc(f.id)}" ${f.id===food.id?'selected':''}>${esc(foodName(f))} · ${number(f.kcal)}千卡/${f.basis==='100g'?'100克':esc(f.serving_label)} · ${sourceLabel(f)}</option>`).join('')}</select></label><div class="diet-quick-picks">${list.filter(f=>f.pinned||!f.reference).slice(0,6).map(f=>btn(esc(foodName(f)),'','',`data-pick="${esc(f.id)}"`)).join('')}</div><div class="diet-form-grid">${numeric('用量','amount',food.basis==='100g'?100:1,true,'min="0.1" max="20000"')}<label>计量单位<select name="unit">${options({g:'克',serving:'份'},food.basis==='100g'?'g':'serving')}</select></label></div><div class="diet-portion-buttons">${[.5,1,1.5,2].map(n=>btn(n+'份','','',`data-portion="${n}"`)).join('')}</div><p id="diet-add-preview" class="diet-notice" aria-live="polite"></p><p class="diet-muted">按份计量的食物需要每份克重，才能换算为克；确认前可再核对。</p>${btn('改用文字描述','', '', 'id="diet-use-text"')}`,async form=>{const f=new FormData(form);const row=await trackedDraft(form,{day:f.get('day'),meal:f.get('meal'),items:[{food_id:f.get('food_id'),amount:num(f,'amount'),unit:f.get('unit')}]},true);dialog.close();await refreshDiet();toast('已记入当天，可在餐次中编辑或移除','ok');},'确认并记入当天');
  dialog.querySelector('[name=food_id]').addEventListener('change',event=>{food=list.find(f=>f.id===event.target.value);dialog.querySelector('[name=unit]').value=food.basis==='100g'?'g':'serving';dialog.querySelector('[name=amount]').value=food.basis==='100g'?100:1;});
  const form=dialog.querySelector('form');
  const preview=()=>{const f=list.find(x=>x.id===form.elements.food_id.value),value=portionPreview(f,Number(form.elements.amount.value),form.elements.unit.value);form.querySelector('#diet-add-preview').textContent=`本次 ${number(value)} 千卡 · ${sourceLabel(f)} · ${foodName(f)}，${form.elements.amount.value}${form.elements.unit.value==='g'?'克':'份'}。${value===null?'请补充每份克重或调整单位后再确认。':'确认后计入所选日期和餐次。'}`;form.querySelector('button[type=submit]').disabled=value===null;form.querySelectorAll('[data-portion]').forEach(b=>b.hidden=form.elements.unit.value!=='serving');};
  form.addEventListener('input',preview);form.addEventListener('change',preview);
  form.querySelectorAll('[data-pick]').forEach(b=>b.onclick=()=>{form.elements.food_id.value=b.dataset.pick;form.elements.food_id.dispatchEvent(new Event('change',{bubbles:true}));});
  form.querySelectorAll('[data-portion]').forEach(b=>b.onclick=()=>{form.elements.amount.value=b.dataset.portion;form.elements.amount.dispatchEvent(new Event('input',{bubbles:true}));});preview();
  dialog.querySelector('#diet-use-text').addEventListener('click',()=>natural(meal));
  const manual=document.createElement('button');manual.type='button';manual.className='diet-btn';manual.textContent='手动填写临时食物';
  manual.addEventListener('click',()=>manualMeal(meal));dialog.querySelector('#diet-use-text').after(manual);
}
async function repeatMeal(meal){
 const previous=await api('/day?day='+shiftDay(selectedDay,-1));const items=repeatItems(previous.entries,meal);
 if(items.length>20){toast('昨天这一餐超过20项，请分组记录；原记录保留不变','err');return;}
 if(!items.length){toast('昨天这一餐没有记录，可选择常吃食物重新记录','warn');return;}
 const scope='repeat:'+selectedDay+':'+meal;const result=await writes.run(scope,{day:selectedDay,meal,items},false);writes.acknowledge(result.scope);await refreshDiet();editDraft(result.row);
}
function saveCombo(meal){
 const items=repeatItems(summary.entries,meal);if(!items.length)return;if(items.length>20){toast('组合餐一次最多20项，请拆分保存','err');return;}
 open('保存组合餐',`${input('组合名称','combo_name',meals[meal]+'组合','required maxlength="40"')}<p>组合保存在当前浏览器的本账号中，最多12组；不包含在服务端备份里。再次使用时需核对当前食物版本和用量。</p>`,async form=>{
  const existing=savedMeals.get();if(existing.length>=12)throw Error('已有12组组合，请先移除不需要的组合再保存');const value=[{name:form.elements.combo_name.value,items,meal},...existing];
  if(!savedMeals.set(value))throw Error('组合保存失败，请保留当前窗口');dialog.close();toast('组合已保存','ok');
 });
}
async function useCombo(index){
 const combo=(savedMeals.get())[index];if(!combo)return;
 const scope='combo:'+selectedDay+':'+index;const result=await writes.run(scope,{day:selectedDay,meal:combo.meal,items:combo.items},false);writes.acknowledge(result.scope);await refreshDiet();editDraft(result.row);
}

function exportCombos(){
 const source=exportMeals(savedMeals.get());
 open('导出组合餐',`<p>仅导出组合模板，不包含饮食日志或模型密钥。可以下载JSON文件，也可以复制下方内容，在另一台设备的“粘贴备份内容”中导入。</p><label>导出的组合餐备份<textarea name="export_text" rows="8" readonly spellcheck="false">${esc(source)}</textarea></label><div class="diet-actions">${btn('下载JSON文件','','','data-download-meals')}${btn('复制备份内容','','','data-copy-meals')}</div><p data-export-status role="status"></p>`,async()=>{dialog.close();},'完成');
 const form=dialog.querySelector('form');form.dataset.noDraft='1';
 form.querySelector('[data-download-meals]').onclick=()=>{const blob=new Blob([source],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='meal-groups-'+localDay()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);form.querySelector('[data-export-status]').textContent='已请求浏览器下载；若未出现文件，可复制备份内容。';};
 form.querySelector('[data-copy-meals]').onclick=async()=>{try{await navigator.clipboard.writeText(source);form.querySelector('[data-export-status]').textContent='备份内容已复制。';}catch{form.elements.export_text.focus();form.elements.export_text.select();form.querySelector('[data-export-status]').textContent='已选中备份内容，请按 Ctrl+C 复制。';}};
}

function importCombos(){
 open('导入组合餐',`<label>选择组合餐备份<input type="file" name="backup" accept=".json,application/json"></label><details class="diet-import-text"><summary>粘贴备份内容</summary><label>组合餐备份内容<textarea name="backup_text" rows="5" maxlength="200000" spellcheck="false" placeholder="粘贴导出的JSON备份内容"></textarea></label><button type="button" class="diet-btn" data-preview-text>预览粘贴内容</button></details><p>只合并组合模板，不会创建食物或饮食记录。食物引用须在当前账号中确认，最多12组。请先预览文件或粘贴内容。</p><div id="diet-combo-import-preview"></div>`,async form=>{
  if(!form.importGroups)throw Error('请先预览备份内容');const selected=[];
  for(const [i,group] of form.importGroups.entries()){if(!form.elements['include-'+i]?.checked)continue;const copy=JSON.parse(JSON.stringify(group));for(const [j,item] of copy.items.entries()){if(item.food_id){const chosen=form.elements[`binding-${i}-${j}`]?.value;if(!chosen)throw Error('请为选中组合中的食物选择当前账号的条目');item.food_id=chosen;}}selected.push(copy);}
  if(!selected.length)throw Error('请至少选择一个组合');const result=mergeMeals(savedMeals.get(),selected);if(!savedMeals.set(result.rows))throw Error('保存失败，原组合保持不变');dialog.close();render();toast(`已导入${result.added}组，跳过${result.duplicates}组重复组合`,'ok');
 },'确认合并');
 const form=dialog.querySelector('form');form.dataset.noDraft='1';let importTicket=0;const box=form.querySelector('#diet-combo-import-preview'),error=form.querySelector('.diet-form-error');
 const clear=()=>{form.importGroups=null;box.textContent='';error.hidden=true;};
 const preview=source=>{
  const groups=parseMeals(source);form.importGroups=groups;const active=resources.read('candidates',resourceContext())?.items||[];
  box.innerHTML=groups.map((g,i)=>`<fieldset class="diet-draft-row"><legend><label class="diet-check"><input type="checkbox" name="include-${i}" checked>${esc(g.name)} · ${esc(meals[g.meal])}</label></legend>${g.items.map((item,j)=>`<p>${esc(item.name)} · ${number(item.amount)}${item.unit==='g'?'克':'份'}</p>${item.food_id?`<label>在当前账号使用的食物<select name="binding-${i}-${j}" required><option value="">请选择食物条目</option>${active.filter(f=>f.status==='active').map(f=>`<option value="${esc(f.id)}" ${f.id===item.food_id?'selected':''}>${esc(foodName(f))} · 当前${number(f.kcal)}千卡/${f.basis==='100g'?'100克':'份'}</option>`).join('')}</select></label>`:'<p>临时食物沿用备份数据，记餐时仍需核对。</p>'}`).join('')}</fieldset>`).join('')||'<p>文件中没有组合餐。</p>';
  box.querySelectorAll('[name^=include-]').forEach(check=>check.addEventListener('change',()=>check.closest('fieldset').querySelectorAll('select').forEach(select=>select.disabled=!check.checked)));
 };
 form.elements.backup.addEventListener('change',async event=>{const ticket=++importTicket,file=event.target.files[0];clear();try{if(!file)return;if(file.size>200000)throw Error('组合餐文件不能超过200KB');const source=await file.text();if(!form.isConnected||ticket!==importTicket)return;preview(source);}catch(e){if(ticket!==importTicket)return;clear();error.textContent=errorText(e);error.hidden=false;}});
 form.querySelector('[data-preview-text]').onclick=()=>{++importTicket;clear();try{preview(form.elements.backup_text.value);}catch(e){error.textContent=errorText(e);error.hidden=false;}};
 form.elements.backup_text.addEventListener('input',()=>{++importTicket;clear();});
}

function manualMeal(meal){
  open('手动填写本次食物',`${selection(meal)}${input('食物名称','name','','required maxlength="100"')}<div class="diet-form-grid">${numeric('实际用量','amount',100,true,'min="0.1" max="20000"')}<label>计量单位<select name="unit">${options({g:'克（营养按100克填写）',serving:'份（营养按每份填写）'},'g')}</select></label>${Object.entries(nutrients).map(([key,label])=>numeric(label,key,'',key==='kcal','max="10000"')).join('')}</div><p class="diet-notice">按上方单位对应的基准填营养。未填的营养未知，缺少热量不能确认入账；常吃食物的精确同名条目会优先引用固定值。</p>`,async form=>{
    const f=new FormData(form),item={name:f.get('name'),amount:num(f,'amount'),unit:f.get('unit'),...Object.fromEntries(Object.keys(nutrients).map(k=>[k,num(f,k)]))};
    const row=await trackedDraft(form,{day:f.get('day'),meal:f.get('meal'),items:[item]});await refreshDiet();editDraft(row);
  },'下一步：核对草稿');
}
function editDraft(row){
  let original=JSON.stringify(draftPayload(row));
  const itemFields=row.items.map((item,i)=>{const f=item.food,locked=!!f.id;return `<fieldset class="diet-draft-row" data-index="${i}"><legend>${i+1}. ${esc(foodName(f))} ${tag(f)}</legend><div class="diet-draft-fields">${input('食物名称',`name-${i}`,f.name,`${locked?'readonly':''} required maxlength="100"`)}${numeric('用量',`amount-${i}`,item.amount,true,'min="0.1" max="20000"')}<label>单位<select name="unit-${i}">${options({g:'克',serving:'份'},item.unit)}</select></label>${Object.entries(nutrients).map(([key,label])=>numeric(label,`${key}-${i}`,f[key],key==='kcal',locked?'readonly':'max="10000"')).join('')}</div><p class="diet-draft-source">以上营养按 ${f.basis==='100g'?'100克':'每'+esc(f.serving_label||'份')} 填写。${locked?'引用已保存的食物数值，如需改变请在常吃食物中编辑。':'本次填写，不会覆盖食物库。'} ${esc(item.notes||'')}</p>${btn('移除此项','', '', `data-remove="${i}"`)}</fieldset>`;}).join('');
  open('核对这餐，再确认入账',`${selection(row.meal,row.day)}${row.raw_text?`<p class="diet-notice">原文：${esc(row.raw_text)}</p>`:''}<div id="diet-draft-items">${itemFields}</div><label>本餐备注<textarea name="note" maxlength="500" rows="2">${esc(row.note)}</textarea></label><p class="diet-notice">空白营养表示未知，不计为零。缺少用量或热量时不能确认。</p>`,async form=>{
    const f=new FormData(form);const items=[...form.querySelectorAll('.diet-draft-row')].map(field=>{const i=field.dataset.index,item=row.items[i];return {food_id:item.food.id||null,name:f.get(`name-${i}`),amount:num(f,`amount-${i}`),unit:f.get(`unit-${i}`),...Object.fromEntries(Object.keys(nutrients).map(key=>[key,num(f,`${key}-${i}`)])),notes:item.notes||''};});
    if(!items.length)throw new Error('至少保留一项食物，也可关闭后丢弃整个草稿');
    const payload={day:f.get('day'),meal:f.get('meal'),note:f.get('note'),items};
    if(JSON.stringify(payload)!==original){
      row=await api('/drafts/'+row.id,'PUT',{...payload,expected_revision:row.revision});original=JSON.stringify(draftPayload(row));
      if(original!==JSON.stringify(payload)){await refreshDiet();editDraft(row);toast('已按食物库核对数值，请检查更新后的草稿再确认');return;}
    }
    await api(`/drafts/${row.id}/confirm`,'POST',{expected_revision:row.revision});selectedDay=row.day;dialog.close();await refreshDiet();toast('已确认，计入当天饮食');
  },'确认入账',true);
  const totalLine=document.createElement('p');totalLine.className='diet-notice';totalLine.setAttribute('aria-live','polite');
  dialog.querySelector('.diet-form-actions').before(totalLine);
  function preview(){
    const values=[];
    dialog.querySelectorAll('.diet-draft-row').forEach(field=>{
      const i=field.dataset.index,f=row.items[i].food;
      const amount=Number(field.querySelector(`[name="amount-${i}"]`).value),unit=field.querySelector('select').value;
      const kcalValue=field.querySelector(`[name="kcal-${i}"]`).value;
      const food={...f,kcal:kcalValue===''?null:Number(kcalValue),...(!f.id?{basis:unit==='g'?'100g':'serving'}:{})};
      if(!f.id)field.querySelector('.diet-draft-source').textContent=`以上营养按 ${unit==='g'?'100克':'每份'} 填写。本次填写，不会覆盖食物库。 ${row.items[i].notes||''}`;
      const value=portionPreview(food,amount,unit);values.push(value);
      let line=field.querySelector('.diet-portion-preview');
      if(!line){line=document.createElement('p');line.className='diet-portion-preview';field.append(line);}
      line.textContent=`本次热量：${number(value)} 千卡${value===null?'（需补充用量、热量或每份克重）':''}`;
    });
    totalLine.textContent=`本餐热量：${number(values.some(v=>v===null)||!values.length?null:Math.round(values.reduce((a,b)=>a+b,0)*10)/10)} 千卡 · 确认后才会计入当天。`;
  }
  dialog.querySelector('form').addEventListener('input',preview);
  dialog.querySelector('form').addEventListener('change',preview);
  dialog.querySelectorAll('[data-remove]').forEach(button=>button.addEventListener('click',()=>{button.closest('fieldset').remove();preview();}));
  preview();
}
function editFood(food){
  const f=food||{basis:'serving',serving_label:'份',source:'user',pinned:true,aliases:[]};
  open(food?'编辑常吃食物':'新建常吃食物',`<div class="diet-form-grid">${input('食物名称','name',f.name,'required maxlength="100" placeholder="照烧鸡腿肉"')}${input('品牌 / 店铺（选填）','brand',f.brand,'maxlength="80" placeholder="米村拌饭"')}<label>热量计量基准<select name="basis">${options({'serving':'每份固定','100g':'每100克'},f.basis)}</select></label>${input('一份的名称','serving_label',f.serving_label,'required maxlength="15"')}${numeric('每份克重（选填）','serving_grams',f.serving_grams,false,'min="0.1" max="20000"')}${Object.entries(nutrients).map(([key,label])=>numeric(label,key,f[key],key==='kcal','max="10000"')).join('')}<label>数据来源<select name="source">${options({user:'自己固定的数据',label:'营养标签录入',estimate:'个人估算'},f.source)}</select></label></div>${input('识别别名（用顿号或逗号分隔）','aliases',f.aliases.join('、'),'maxlength="1000"')}<label>来源与备注<textarea name="source_note" maxlength="500" rows="2">${esc(f.source_note||'')}</textarea></label><label class="diet-check"><input type="checkbox" name="pinned" ${f.pinned?'checked':''}>固定到常吃食物前列</label><p class="diet-notice">填写的是上方选定基准的数值。热量不会由AI覆盖；不清楚三大营养素时可留空。保存后，历史记录仍使用当时的版本。</p>`,async form=>{const d=new FormData(form),body={name:d.get('name'),brand:d.get('brand'),aliases:d.get('aliases').split(/[,，、]/).map(s=>s.trim()).filter(Boolean),basis:d.get('basis'),serving_label:d.get('serving_label'),serving_grams:num(d,'serving_grams'),...Object.fromEntries(Object.keys(nutrients).map(k=>[k,num(d,k)])),source:d.get('source'),source_note:d.get('source_note'),pinned:d.has('pinned')};if(food)body.expected_revision=food.revision;await api('/foods'+(food?'/'+food.id:''),food?'PUT':'POST',body);dialog.close();await refreshDiet();toast('常吃食物已保存');});
}
function editEntry(row){open('编辑本次饮食',`<p><strong>${esc(foodName(row.food))}</strong> ${tag(row.food)}</p><p class="diet-muted">按记录时的食物版本 ${row.food.revision} 换算。此处只修改本次用量与餐次。</p><div class="diet-form-grid">${numeric('用量','amount',row.amount,true,'min="0.1" max="20000"')}<label>单位<select name="unit">${options({g:'克',serving:'份'},row.unit)}</select></label><label>餐次<select name="meal">${options(meals,row.meal)}</select></label></div><label>备注<textarea name="note" maxlength="500">${esc(row.note||'')}</textarea></label>`,async form=>{const f=new FormData(form);await api('/entries/'+row.id,'PATCH',{amount:num(f,'amount'),unit:f.get('unit'),meal:f.get('meal'),note:f.get('note'),expected_revision:row.revision});dialog.close();await refreshDiet();toast('本次记录已更新');});}
function weight(){
  let current=summary.weight,editingDay=selectedDay,request=0;
  open('记录实测体重',`${input('日期','day',selectedDay,`type="date" max="${localDay()}" required`)}${numeric('体重（kg）','weight_kg',current?.weight_kg,true,'min="25" max="300"')}<label>备注<textarea name="note" rows="2" maxlength="300">${esc(current?.note||'')}</textarea></label><p class="diet-notice">同一天保留一条实测记录。记录体重不会自动改写热量目标，更新目标请到设置目标中核对。</p>`,async form=>{
    const f=new FormData(form),day=f.get('day');if(day!==editingDay)throw new Error('日期数据尚未加载完成，请稍后重试');
    await api('/weight','PUT',{day,weight_kg:num(f,'weight_kg'),note:f.get('note'),expected_revision:current?.revision||0});selectedDay=day;dialog.close();await refreshDiet();toast('体重已保存');
  });
  const form=dialog.querySelector('form');
  form.elements.day.addEventListener('change',async()=>{
    const ticket=++request,day=form.elements.day.value,save=form.querySelector('[type=submit]');save.disabled=true;
    try{const data=await api('/day?day='+day);if(ticket!==request||!form.isConnected)return;
      current=data.weight;editingDay=day;form.elements.weight_kg.value=current?.weight_kg??'';form.elements.note.value=current?.note||'';
    }catch(error){const line=form.querySelector('.diet-form-error');line.textContent=errorText(error);line.hidden=false;}
    finally{if(ticket===request)save.disabled=false;}
  });
}
function editProfile(){
  const p=profile.profile||{sex:'male',rest_factor:1.375,training_factor:1.55,deficit_percent:15,protein_percent:25,fat_percent:30,training_weekdays:[0,2,4]};
  open('设置个人饮食目标',`<p class="diet-notice">用 Mifflin–St Jeor 静息能量公式估算。活动系数与热量缺口是可调整的假设；适用于19至78岁的一般健康成人健身记录。</p><div class="diet-form-grid">${numeric('年龄','age',p.age,true,'min="19" max="78" step="1"')}<label>公式性别参数<select name="sex">${options({male:'男性',female:'女性'},p.sex)}</select></label>${numeric('身高（cm）','height_cm',p.height_cm,true,'min="120" max="230"')}${numeric('用于估算的体重（kg）','weight_kg',p.weight_kg??summary?.weight?.weight_kg,true,'min="35" max="250"')}${numeric('休息日活动系数','rest_factor',p.rest_factor,true,'min="1.2" max="2.2" step="0.001"')}${numeric('训练日活动系数','training_factor',p.training_factor,true,'min="1.2" max="2.2" step="0.001"')}${numeric('热量缺口（%）','deficit_percent',p.deficit_percent,true,'max="20"')}${numeric('蛋白质能量占比（%）','protein_percent',p.protein_percent,true,'min="10" max="35"')}${numeric('脂肪能量占比（%）','fat_percent',p.fat_percent,true,'min="20" max="35"')}</div><p class="diet-muted">碳水为剩余能量，占比需45%至65%。活动系数示例：轻度活动1.375，中度活动1.55；可按实际活动调整。估算设有保守下限，不代表个人适宜摄入量。</p><fieldset class="diet-weekdays"><legend>每周默认训练日</legend>${['周一','周二','周三','周四','周五','周六','周日'].map((label,i)=>`<label class="diet-check"><input type="checkbox" name="weekday" value="${i}" ${p.training_weekdays.includes(i)?'checked':''}>${label}</label>`).join('')}</fieldset><label class="diet-check"><input type="checkbox" name="general_adult_confirmed" ${p.general_adult_confirmed?'checked':''}>我用于一般健康成人健身记录，不处于孕期、哺乳期或需特殊医学营养管理的情形</label><p class="diet-muted">不勾选或BMI超出自动估算范围时仍可记餐和记录体重。历史目标保留原值，当天可主动应用新目标。</p><details><summary>计算依据</summary><p><a href="https://pubmed.ncbi.nlm.nih.gov/2305711/" target="_blank" rel="noopener noreferrer">静息能量公式原始研究</a> · <a href="https://www.nal.usda.gov/human-nutrition-and-food-safety/dri-calculator" target="_blank" rel="noopener noreferrer">USDA 膳食参考摄入</a></p></details>`,async form=>{const f=new FormData(form),body={sex:f.get('sex'),...Object.fromEntries(['age','height_cm','weight_kg','rest_factor','training_factor','deficit_percent','protein_percent','fat_percent'].map(k=>[k,num(f,k)])),training_weekdays:f.getAll('weekday').map(Number),general_adult_confirmed:f.has('general_adult_confirmed'),expected_revision:profile.profile?.revision||null};const saved=await api('/profile','PUT',body);dialog.close();await refreshDiet();toast(saved.targets.available?'目标已估算；当天可切换日型应用新目标':saved.targets.reason);});
}
async function handle(button){
  const action=button.dataset.action,id=button.dataset.id;
  if(action==='review-write'){const info=writes.list().find(r=>r.id===button.dataset.writeId);if(info){selectedDay=info.day;tab='journal';loadQuick();await refreshDiet(undefined,['day','trend']);toast('请核对已确认记录和待确认草稿；此操作不会重试保存','ok');}return;}
  if(action==='dismiss-write'){const info=writes.list().find(r=>r.id===button.dataset.writeId);if(!info)return;open('移除本机待核对提示',`<p>${esc(info.day)} · ${esc(meals[info.meal])}。此操作不会撤销已保存记录或丢弃服务端草稿。</p><label class="diet-check"><input type="checkbox" name="reviewed" required>我已检查当天的已确认记录与待确认草稿，只移除本机提示</label>`,async()=>{writes.acknowledge(info.scope);dialog.close();render();},'确认移除提示');return;}
  if(action==='resume-write'){button.disabled=true;try{const info=writes.list().find(r=>r.id===button.dataset.writeId);if(!info)return;const result=await writes.resume(info.id);writes.acknowledge(info.scope);selectedDay=info.day;tab='journal';loadQuick();await refreshDiet(undefined,['day','trend']);if(info.confirm)toast('原保存已核对，可在当天餐次查看结果','ok');else editDraft(result.row);}finally{button.disabled=false;}return;}
  if(action==='export-combos')return exportCombos();
  if(action==='import-combos')return importCombos();
  if(action==='refresh')return refreshDiet();
  if(action==='retry-resource')return refreshDiet(undefined,[button.dataset.resource]);
  if(action==='repeat-meal'){button.disabled=true;try{return await repeatMeal(button.dataset.meal);}finally{button.disabled=false;}}
  if(action==='save-combo')return saveCombo(button.dataset.meal);
  if(action==='remove-combo'){const rows=savedMeals.get(),index=Number(button.dataset.index),removed=rows.splice(index,1)[0];if(!savedMeals.set(rows))throw Error('组合更新失败');render();toast('组合已移除','ok',{duration:10000,label:'撤销',action:()=>{try{if(!savedMeals.set(restoreMeal(savedMeals.get(),removed,index)))throw Error('恢复失败');render();}catch(e){toast(errorText(e),'err');}}});return;}
  if(action==='use-combo'){button.disabled=true;try{return await useCombo(Number(button.dataset.index));}finally{button.disabled=false;}}
  if(action==='tab'){tab=button.dataset.tab;render();document.getElementById('view-diet').scrollTop=0;return;}
  if(['previous','next','today'].includes(action)){selectedDay=action==='today'?localDay():shiftDay(selectedDay,action==='previous'?-1:1);loadQuick();return refreshDiet(undefined,['day','trend']);}
  if(action==='add')return add(button.dataset.meal||suggestedMeal());
  if(action==='natural')return natural(suggestedMeal());
  if(action==='food')return editFood(foods.find(f=>f.id===id));
  if(action==='food-log')return add(suggestedMeal(),id);
  if(action==='profile'){if(!profile){toast('目标资料尚未加载，请先重试','err');return;}return editProfile();}
  if(action==='weight'){if(!summary){toast('当天记录尚未加载，请先重试','err');return;}return weight();}
  if(action==='entry')return editEntry(summary.entries.find(e=>e.id===id));
  if(action==='draft')return editDraft(summary.drafts.find(d=>d.id===id));
  button.disabled=true;
  try{
    if(action==='kind')await api('/days/'+selectedDay,'PUT',{kind:button.dataset.kind,expected_revision:summary.plan.revision});
    if(action==='discard'){const d=summary.drafts.find(d=>d.id===id);await api('/drafts/'+id+'/discard','POST',{expected_revision:d.revision});}
    if(action==='restore-entry'){const e=summary.deleted_entries.find(e=>e.id===id);await api('/entries/'+id+'/restore','POST',{expected_revision:e.revision});}
    if(action==='archive-food'||action==='restore-food'){const f=foods.find(f=>f.id===id);await api('/foods/'+id+(action==='archive-food'?'/archive':'/restore'),'POST',{expected_revision:f.revision});}
    if(action==='delete'){const row=summary.entries.find(e=>e.id===id);const removed=await api('/entries/'+id+'/delete','POST',{expected_revision:row.revision});await refreshDiet();const notice=document.createElement('div');notice.className='diet-card diet-notice';notice.textContent='已移除 '+foodName(row.food)+'。 ';const undo=document.createElement('button');undo.className='diet-btn';undo.textContent='撤销移除';undo.addEventListener('click',async()=>{undo.disabled=true;try{await api('/entries/'+id+'/restore','POST',{expected_revision:removed.revision});await refreshDiet();}catch(e){undo.disabled=false;toast(errorText(e),'err');}});notice.append(undo);root.querySelector('.diet-workspace').prepend(notice);return;}
    if(action==='advice'){const day=selectedDay;const box=document.getElementById('diet-advice');box.textContent='正在生成饮食复盘…';try{const result=await api('/advice','POST',{day});if(day!==selectedDay)return;box.innerHTML=`<div class="diet-ai-result"><p>${esc(result.summary)}</p><ul>${result.suggestions.map(s=>`<li>${esc(s)}</li>`).join('')}</ul><small>${result.used_ai?'AI生成 · ':''}${esc(result.note||'仅供一般记录参考')}</small></div>`;}catch(e){box.textContent=errorText(e);}return;}
    await refreshDiet();
  }finally{button.disabled=false;}
}
