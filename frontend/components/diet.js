import {exportMeals} from './meal-transfer.js';
import {createWriteIntents} from './diet-write-intents.js';
import {createSavedMeals} from './diet-shortcuts.js';
import {createDraftStore,formValues,restoreValues} from './local-drafts.js';
import {createDietResources,resourceNames} from './diet-data.js';
import {esc, toast} from './ui.js';
import {dietHeading,dietJournal,dietLibrary,dietTrends,dietTrendEmpty} from './diet-view.js';
import {meals, localDay, shiftDay, number, ratio, sourceLabel, draftPayload, chartPoints, portionPreview} from './diet-model.js';

let root, dialog, selectedDay=localDay(), tab='journal', summary, profile, foods=[], foodTotal=0, foodHasMore=false, trend, days=30, seq=0, search='', showArchived=false, foodSource='all', onlyPinned=false;
const resources=createDietResources(api);
let drafts,savedMeals,writes;
const loadingRegions=new Map();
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
  root=document.getElementById('diet-root');drafts=createDraftStore(window.pmStorage);savedMeals=createSavedMeals(window.pmStorage);writes=createWriteIntents(api,window.pmStorage);
  dialog=document.createElement('dialog');dialog.className='diet-dialog';dialog.setAttribute('aria-label','饮食编辑');document.body.append(dialog);
  dialog.addEventListener('cancel',event=>{event.preventDefault();requestDialogClose();});
  dialog.addEventListener('click',event=>{if(event.target.closest('[data-close]'))requestDialogClose();});
  root.addEventListener('click',event=>{const button=event.target.closest('[data-action]');if(button)handle(button).catch(error=>toast(errorText(error),'err'));});
  root.addEventListener('change',event=>{
    if(event.target.id==='diet-date'){selectedDay=event.target.value||localDay();refreshDiet(undefined,['day','trend']);}
    if(event.target.id==='diet-range'){days=Number(event.target.value);refreshDiet(undefined,['trend']);}
    if(event.target.id==='diet-archived'){showArchived=event.target.checked;refreshDiet(undefined,['library']);}
    if(event.target.id==='diet-food-source'){foodSource=event.target.value;render();}
    if(event.target.id==='diet-only-pinned'){onlyPinned=event.target.checked;render();}
  });
  root.addEventListener('keydown',event=>{if(!event.target.matches('[data-chart-label]'))return;const points=[...event.target.closest('svg').querySelectorAll('[data-chart-label]')],i=points.indexOf(event.target);let next;if(event.key==='ArrowRight')next=Math.min(i+1,points.length-1);if(event.key==='ArrowLeft')next=Math.max(0,i-1);if(event.key==='Home')next=0;if(event.key==='End')next=points.length-1;if(next!==undefined){event.preventDefault();points.forEach(p=>p.setAttribute('tabindex','-1'));points[next].setAttribute('tabindex','0');points[next].focus();}});
  for(const type of ['click','focusin'])root.addEventListener(type,event=>{if(event.target.matches('[data-chart-label]'))event.target.closest('section').querySelector('.diet-chart-readout').textContent=event.target.dataset.chartLabel;});
  root.addEventListener('submit',event=>{if(event.target.id==='diet-search-form'){event.preventDefault();search=new FormData(event.target).get('q').trim();refreshDiet(undefined,['library']);}});
}
export async function refreshDiet(day,only){
  if(typeof day==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(day)){selectedDay=day;tab='journal';}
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
  const c=resourceContext(),context={summary,canRecord:window.pmAgentPlugins?.has('diet')===true,profile:profile||{profile:null},btn,foodName,amountText,tag,targetText};
  const unavailable=name=>loadingRegions.get(name)?`<section class="diet-card" role="status">正在读取${resourceNames[name]}…</section>`:`<section class="diet-card diet-resource-error" role="status"><strong>${resourceNames[name]}尚未读取成功</strong><p>其他区域仍可使用，请重试此区域。</p>${btn('重试'+resourceNames[name],'retry-resource','',`data-resource="${name}"`)}</section>`;
  const errors=Object.keys(resourceNames).filter(name=>resources.error(name,c));
  const notices=errors.map(name=>`<div class="diet-resource-notice" role="status"><span>${resourceNames[name]}更新失败${resources.read(name,c)?'，保留上次数据':''}：${esc(resources.error(name,c))}</span>${btn('重试','retry-resource','',`data-resource="${name}"`)}</div>`).join('');
  const content=tab==='journal'?(summary?dietJournal(context):unavailable('day')):tab==='foods'?(resources.read('library',c)?library():unavailable('library')):(trend?trends():unavailable('trend'));
  root.innerHTML=`<div class="diet-workspace" data-diet-tab="${tab}">${dietHeading({tab,day:selectedDay,future:selectedDay>localDay(),btn})}${notices}${pendingWrites()}${content}</div>`;
  if(focusId){const current=document.getElementById(focusId);current?.focus({preventScroll:true});if(current&&typeof start==='number'&&current.setSelectionRange)current.setSelectionRange(start,end);}
}

function pendingWrites(){try{const rows=writes.list();return rows.length?`<section class="diet-card diet-write-recovery" aria-label="待核对保存"><h2>有${rows.length}笔保存待核对</h2><p>连接中断后可能已保存，请核对原保存。原日期、餐次和用量保持不变，不会自动重试。</p>${rows.map(r=>`<div class="diet-actions"><span>${esc(r.day)} · ${esc(meals[r.meal])} · ${r.count}项${r.phase==='done'?' · 已收到成功结果':''}</span>${btn('核对原保存','resume-write','',`data-write-id="${esc(r.id)}"`)}${btn('查看当天记录','review-write','',`data-write-id="${esc(r.id)}"`)}${btn('移除本机提示','dismiss-write','',`data-write-id="${esc(r.id)}"`)}</div>`).join('')}</section>`:'';}catch{return '<p class="diet-notice" role="alert">本机待核对保存记录无法读取，请保留浏览器数据。已确认的服务端记录仍可查看。</p>';}}


function library(){
  const matches=f=>(foodSource==='all'||f.source===foodSource)&&(!onlyPinned||f.pinned);
  const personal=foods.filter(f=>!f.reference&&matches(f)),reference=foods.filter(f=>f.reference&&matches(f));
  const overflow=foodHasMore?`<p class="diet-notice">共匹配 ${foodTotal} 项，当前显示前 ${foods.length} 项。请用名称、品牌或别名缩小搜索范围。</p>`:'';
  const cards=rows=>rows.map(f=>`<article class="diet-card diet-food"><div class="diet-food-top"><div><h3>${esc(foodName(f))}</h3>${tag(f)}${f.status==='archived'?'<span class="diet-tag">已归档</span>':''}</div><strong class="diet-food-kcal">${number(f.kcal,0)}<small>千卡 / ${f.basis==='100g'?'100克':esc(f.serving_label)}</small></strong></div><p class="diet-muted">蛋白质 ${number(f.protein_g)} · 碳水 ${number(f.carb_g)} · 脂肪 ${number(f.fat_g)} g</p>${f.source_note?`<p class="diet-muted">${esc(f.source_note)}</p>`:''}<div class="diet-food-bottom"><span class="diet-muted">${f.pinned?'★ 常用 · ':''}${f.serving_grams?`每份 ${number(f.serving_grams)} 克`:'未设每份克重'}</span><div class="diet-actions">${!f.reference?btn(f.status==='archived'?'恢复':'编辑',f.status==='archived'?'restore-food':'food','',`data-id="${f.id}"`):''}${!f.reference&&f.status==='active'?btn('归档','archive-food','',`data-id="${f.id}"`):''}</div></div></article>`).join('');
  return dietLibrary({cards:{personal:cards(personal),reference:cards(reference)},personalCount:personal.length,referenceCount:reference.length,search,showArchived,overflow,foodSource,onlyPinned,btn})+(savedMeals.get().length?btn('导出旧版组合餐备份','export-combos'):'');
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
function exportCombos(){
 const source=exportMeals(savedMeals.get());
 open('导出组合餐',`<p>仅导出组合模板，不包含饮食日志或模型密钥。可以下载JSON文件，也可以复制下方内容，在另一台设备的“粘贴备份内容”中导入。</p><label>导出的组合餐备份<textarea name="export_text" rows="8" readonly spellcheck="false">${esc(source)}</textarea></label><div class="diet-actions">${btn('下载JSON文件','','','data-download-meals')}${btn('复制备份内容','','','data-copy-meals')}</div><p data-export-status role="status"></p>`,async()=>{dialog.close();},'完成');
 const form=dialog.querySelector('form');form.dataset.noDraft='1';
 form.querySelector('[data-download-meals]').onclick=()=>{const blob=new Blob([source],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='meal-groups-'+localDay()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);form.querySelector('[data-export-status]').textContent='已请求浏览器下载；若未出现文件，可复制备份内容。';};
 form.querySelector('[data-copy-meals]').onclick=async()=>{try{await navigator.clipboard.writeText(source);form.querySelector('[data-export-status]').textContent='备份内容已复制。';}catch{form.elements.export_text.focus();form.elements.export_text.select();form.querySelector('[data-export-status]').textContent='已选中备份内容，请按 Ctrl+C 复制。';}};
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
    const result=await api(`/drafts/${row.id}/confirm`,'POST',{expected_revision:row.revision});
    selectedDay=row.day;dialog.close();await refreshDiet();
    toast(result.skipped?.length?`新增 ${result.entries.length} 项，跳过 ${result.skipped.length} 项重复饮食`:'已确认，计入当天饮食');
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
function correctEnergy(anchor,legacy){
  const rows=summary.entries.filter(r=>r.meal===anchor.meal);
  const labels=new Set((summary.review||[]).filter(r=>r.repair).map(r=>r.id));
  const grouped=legacy||anchor.energy?.scope==='meal';
  const checked=r=>r.id===anchor.id||(legacy&&anchor.draft_id&&anchor.draft_id===r.draft_id);
  const content=`<p class="diet-muted">${esc(anchor.day)} · ${esc(meals[anchor.meal])} · 只调整这次饮食，账单和常吃食物不变。</p>
    ${legacy?'<p class="diet-notice">这条记录的名称像热量修饰词。已勾选同次记录，请核对哪些菜包含在合计内。修饰词不会作为菜名保留。</p>':''}
    <fieldset class="diet-correction-items"><legend>计入本次修正的记录</legend>
      ${rows.map((r,i)=>`<label><input type="checkbox" data-part="${i}" name="part${i}" ${checked(r)?'checked':''} ${r===anchor?'disabled':''}>
        <span>${esc(foodName(r.food))} · ${esc(amountText(r))}${labels.has(r.id)?'（疑似合计）':''}</span>
        <b>${number(r.totals.kcal,1)} 千卡</b></label>`).join('')}
    </fieldset>
    ${numeric('修正后的热量（千卡）','kcal',anchor.totals.kcal,true,'min="0.1" max="10000"')}
    <div class="diet-notice" data-energy-preview aria-live="polite"></div>
    <small>勾选多项时按合计保存一条，保留菜品明细。未选择的记录不变。修正后可撤销。</small>`;
  const selection=form=>[...form.querySelectorAll('[data-part]:checked')].map(b=>rows[Number(b.dataset.part)]);
  open('修正热量',content,async form=>{
    const selected=selection(form);
    const scope=grouped||selected.length>1?'meal':'item';
    const entries=selected.map(({id,revision})=>({id,revision}));
    await api('/corrections','POST',{day:anchor.day,meal:anchor.meal,entries,scope,kcal:Number(form.elements.kcal.value)});
    dialog.close();await refreshDiet();toast('已修正饮食热量，账单不变');
  },'确认修正');
  const form=dialog.querySelector('form');
  const preview=()=>{
    const selected=selection(form),before=selected.reduce((n,e)=>n+e.totals.kcal,0);
    const value=Number(form.elements.kcal.value);
    const label=grouped||selected.length>1?'所选合计':'单项热量';
    form.querySelector('[data-energy-preview]').textContent=form.elements.kcal.validity.valid?
      `${label}　${number(before,1)} → ${number(value,1)} 千卡。当天合计将变为 ${number(summary.totals.kcal-before+value,1)} 千卡。`:'请填写有效的热量。';
  };
  form.addEventListener('input',preview);form.addEventListener('change',preview);preview();
}

async function handle(button){
  const action=button.dataset.action,id=button.dataset.id;
  if(action==='review-write'){const info=writes.list().find(r=>r.id===button.dataset.writeId);if(info){selectedDay=info.day;tab='journal';await refreshDiet(undefined,['day','trend']);toast('请核对已确认记录和待确认草稿；此操作不会重试保存','ok');}return;}
  if(action==='dismiss-write'){const info=writes.list().find(r=>r.id===button.dataset.writeId);if(!info)return;open('移除本机待核对提示',`<p>${esc(info.day)} · ${esc(meals[info.meal])}。此操作不会撤销已保存记录或丢弃服务端草稿。</p><label class="diet-check"><input type="checkbox" name="reviewed" required>我已检查当天的已确认记录与待确认草稿，只移除本机提示</label>`,async()=>{writes.acknowledge(info.scope);dialog.close();render();},'确认移除提示');return;}
  if(action==='resume-write'){button.disabled=true;try{const info=writes.list().find(r=>r.id===button.dataset.writeId);if(!info)return;const result=await writes.resume(info.id);writes.acknowledge(info.scope);selectedDay=info.day;tab='journal';await refreshDiet(undefined,['day','trend']);if(info.confirm)toast('原保存已核对，可在当天餐次查看结果','ok');else editDraft(result.row);}finally{button.disabled=false;}return;}
  if(action==='export-combos')return exportCombos();
  if(action==='refresh')return refreshDiet();
  if(action==='retry-resource')return refreshDiet(undefined,[button.dataset.resource]);
  if(action==='tab'){tab=button.dataset.tab;render();document.getElementById('view-diet').scrollTop=0;return;}
  if(['previous','next','today'].includes(action)){selectedDay=action==='today'?localDay():shiftDay(selectedDay,action==='previous'?-1:1);return refreshDiet(undefined,['day','trend']);}
  if(action==='food')return editFood(foods.find(f=>f.id===id));
  if(action==='profile'){if(!profile){toast('目标资料尚未加载，请先重试','err');return;}return editProfile();}
  if(action==='weight'){if(!summary){toast('当天记录尚未加载，请先重试','err');return;}return weight();}
  if(action==='correct-energy')return correctEnergy(summary.entries.find(r=>r.id===id),summary.review?.some(r=>r.id===id&&r.repair));
  if(action==='undo-energy'){
    const row=summary.entries.find(r=>r.id===id);
    return open('撤销热量修正',`<p>将恢复修正前的 ${row.replaces.length} 项记录。账单不变，后来添加的菜品会保留。</p>`,async()=>{
      await api('/corrections/'+id+'/undo','POST',{expected_revision:row.revision});
      dialog.close();await refreshDiet();toast('已恢复修正前的饮食记录');
    },'确认撤销');
  }
  if(action==='review-history'){
    button.disabled=true;
    try{
      const {items}=await api('/review');
      if(!items.length){toast('历史记录中暂无待核对项');return;}
      dialog.classList.remove('wide');
      dialog.innerHTML=`<div class="diet-review-list"><div class="diet-card-heading"><h2>核对历史记录</h2>${btn('×','','icon','data-close aria-label="关闭"')}</div>
        <p>发现 ${items.length} 项记录需要核对。点击日期查看明细，再决定是否修正。</p>
        ${items.map((item,i)=>`<button type="button" data-review="${i}"><strong>${esc(item.day)} · ${esc(meals[item.meal])} · ${esc(item.name)} · ${number(item.kcal)} 千卡</strong><span>${esc(item.reason)} →</span></button>`).join('')}</div>`;
      for(const b of dialog.querySelectorAll('[data-review]'))b.onclick=async()=>{
        const item=items[Number(b.dataset.review)];
        dialog.close();
        try{
          await refreshDiet(item.day);
          const row=[...root.querySelectorAll(item.repair?'[data-action="correct-energy"]':'[data-action="delete"]')].find(x=>x.dataset.id===item.id);
          row?.closest('.diet-entry')?.scrollIntoView({block:'center'});
          row?.focus({preventScroll:true});
        }catch(error){toast(errorText(error),'err');}
      };
      dialog.showModal();
    }finally{button.disabled=false;}
    return;
  }
  if(action==='delete'&&summary.review?.some(r=>r.id===id)){
    const row=summary.entries.find(r=>r.id===id);
    open('确认移除这项记录？',`<p>${esc(row.day)} · ${esc(meals[row.meal])} · ${esc(foodName(row.food))}</p>
      <p>移除后当日热量减少 ${number(row.totals.kcal)} 千卡。其他菜品和收支不变，可在已移除记录中恢复。</p>`,async()=>{
        await api('/entries/'+id+'/delete','POST',{expected_revision:row.revision});
        dialog.close();await refreshDiet();toast('已移除并更新当日热量');
      },'确认移除');
    return;
  }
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
