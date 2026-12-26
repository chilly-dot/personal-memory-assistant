import {esc} from './ui.js';
import {meals,number,ratio} from './diet-model.js';

const paths={
  plus:'M12 4v16M4 12h16',left:'m14 6-6 6 6 6',right:'m9 6 6 6-6 6',
  goal:'M5 3 2 6m17-3 3 3M12 7v5l3 2M7 20l-2 2m12-2 2 2M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
  scale:'M4 9h16v12H4zM8 6V3h8v3M12 11v4m0-4 3 1',
  search:'m16 16 5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
  filter:'M3 4h18l-7 8v8l-4-2v-6Z',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6',
  fork:'M5 3v7m3-7v7m-6-7v7q0 3 3 3v8M18 3c-4 4-4 9 0 9h2M20 3v18',
  pencil:'m4 16 12-12 4 4L8 20l-5 1zM14 6l4 4',
  calendar:'M4 6h16v15H4zM7 3v6m10-6v6M4 11h16M8 15h1m5 0h1m-7 3h1m5 0h1',
  info:'M12 11v6m0-10v.1M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z',
  bed:'M3 9v12m18-12v12M3 17h18M3 10h5v5H3m5-4h10q3 0 3 4H8',
  training:'M3 8v8m3-11v14m12-14v14m3-11v8M6 12h12',
  sparkle:'m12 2 2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5Z',
};
export const dietIcon=(name,cls='')=>`<svg class="diet-ui-icon ${cls}" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="${paths[name]||paths.plus}"/></svg>`;
const art=(name,cls='')=>`<img class="diet-art ${cls}" src="/static/assets/diet-reference/${name}.png" alt="" aria-hidden="true" draggable="false">`;
const animatedChef=()=>'<span class="diet-chef" aria-hidden="true"><span class="diet-chef-sprite"></span></span>';
const secondaryArt=(name,cls='')=>`<img class="diet-secondary-art ${cls}" src="/static/assets/diet-secondary/${name}.png" alt="" aria-hidden="true" draggable="false">`;

export function dietLibrary({cards,personalCount,referenceCount,search,showArchived,overflow,foodSource,onlyPinned,btn}){
  return `<section class="diet-card diet-library"><header class="diet-library-banner">${secondaryArt('flower','diet-library-flower')}<div><h2>你的常吃食物</h2><p>热量由你固定保存；之后修改不影响已记录的餐次。</p></div>${secondaryArt('foods-banner','diet-library-scene')}${btn(dietIcon('plus')+'<span>新建食物</span>','food','primary')}</header><div class="diet-library-body"><form id="diet-search-form" class="diet-search"><label class="diet-search-field" for="diet-food-search">${dietIcon('search')}<span class="sr-only">搜索食物</span><input id="diet-food-search" name="q" value="${esc(search)}" placeholder="搜索名称、品牌或别名" maxlength="100"></label><button class="diet-btn" type="submit">搜索</button><details class="diet-food-filters"><summary class="diet-btn">${dietIcon('filter')}筛选</summary><div class="diet-filter-popover"><label for="diet-food-source">数据来源</label><select id="diet-food-source"><option value="all" ${foodSource==='all'?'selected':''}>全部来源</option><option value="user" ${foodSource==='user'?'selected':''}>手动固定</option><option value="label" ${foodSource==='label'?'selected':''}>包装标签</option><option value="estimate" ${foodSource==='estimate'?'selected':''}>估算数据</option></select><label class="diet-check"><input id="diet-only-pinned" type="checkbox" ${onlyPinned?'checked':''}>仅看常用</label></div></details><label class="diet-check diet-archive-check"><input type="checkbox" id="diet-archived" ${showArchived?'checked':''}>含归档</label></form>${overflow}${personalCount?`<div class="diet-food-grid">${cards.personal}</div>`:`<div class="diet-library-empty">${secondaryArt('foods-empty')}<div class="diet-library-empty-copy"><h3>${search||foodSource!=='all'||onlyPinned?'没有匹配的常吃食物':'把经常吃的食物保存下来'}</h3><p>${search||foodSource!=='all'||onlyPinned?'试试其他名称、品牌或别名，或调整筛选条件。':'例如：米村拌饭的照烧鸡腿肉、按标签或自己的数据填写每份热量。'}</p>${btn(dietIcon('plus')+'<span>新建常吃食物</span>','food','primary')}</div></div>`}</div></section><details class="diet-card diet-detail diet-reference-foods"><summary>通用食物估算 · ${referenceCount} 项</summary><p class="diet-notice">以下为通用估算，烹饪方式和品牌会影响营养，不能作为商家官方数据。可另建自己的食物。</p><div class="diet-food-grid">${cards.reference}</div></details>${secondaryArt('foods-robot','diet-page-robot')}`;
}

export function dietTrendEmpty(key,label){
  const asset={weight_kg:'weight-empty',weight_average_7d:'average-empty',kcal:'energy-empty'}[key];
  return `<div class="diet-trend-empty">${secondaryArt(asset)}<div><strong>暂时没有${esc(label)}</strong><p>从实际记录开始，缺失日期不会补零。</p></div></div>`;
}

export function dietTrends({trend,days,day,charts,details}){
  const latest=[...trend.points].reverse().find(p=>p.weight_kg!==null&&p.weight_kg!==undefined);
  const stat=(icon,label,value,unit)=>`<div class="diet-trend-stat"><span class="diet-stat-icon">${icon}</span><div><span>${label}</span><strong>${value}<small>${unit}</small></strong></div><i aria-hidden="true"></i></div>`;
  return `<section class="diet-card diet-trends-panel"><div class="diet-trends-heading"><div><h2>${art('nav-stats')}<span>从记录里看见变化</span></h2><p>${esc(trend.note)}</p></div><div class="diet-actions"><label for="diet-range">范围</label><select id="diet-range">${[7,30,90].map(v=>`<option value="${v}" ${v===days?'selected':''}>${v}天</option>`).join('')}</select><a class="diet-btn diet-export" href="/api/diet/export.csv?end=${day}&days=${days}" download>${dietIcon('download')}导出饮食 CSV</a></div></div><div class="diet-trend-stats">${stat(dietIcon('calendar'),'有饮食记录',number(trend.recorded_days,0),'天')}${stat(art('nav-aihot'),'记录日热量均值',number(trend.average_recorded_kcal,0),'千卡')}${stat(dietIcon('scale'),'最近一次体重',number(latest?.weight_kg),'kg')}</div><div class="diet-trend-charts"><section class="diet-trend-chart-card"><h3>${dietIcon('scale')}实测体重 · kg</h3>${charts.weight}</section><section class="diet-trend-chart-card"><h3>${secondaryArt('average-empty','diet-chart-title-art')}7日体重均线 · kg</h3>${charts.average}</section><section class="diet-trend-chart-card diet-energy-chart"><h3>${art('nav-aihot')}已记录热量 · 千卡</h3>${charts.energy}</section></div>${secondaryArt('trends-robot','diet-page-robot diet-trends-robot')}</section><details class="diet-card diet-detail diet-trend-details"><summary>查看每日明细</summary>${details}</details>`;
}

export function dietHeading({tab,day,future,btn}){
  return `<header class="diet-header"><div class="diet-title-row">${art('salad','diet-title-art')}<div><h1>饮食记录</h1><p>认真吃饭，稳稳接近自己的目标。</p></div></div><div class="diet-actions diet-primary-actions">${btn(dietIcon('goal')+'<span>设置目标</span>','profile')}${btn(dietIcon('scale')+'<span>记录体重</span>','weight')}</div></header>
  <div class="diet-tabs" role="tablist" aria-label="饮食视图">${[['journal','每日饮食'],['foods','常吃食物'],['trends','体重与趋势']].map(([key,label])=>`<button type="button" role="tab" aria-selected="${tab===key}" data-action="tab" data-tab="${key}">${label}</button>`).join('')}</div>
  <div class="diet-date-row"><div class="diet-date">${btn(dietIcon('left'),'previous','icon','aria-label="前一天"')}<label class="sr-only" for="diet-date">记录日期</label><span class="diet-date-control"><input type="date" id="diet-date" min="1900-01-01" max="2100-12-31" value="${day}" required>${dietIcon('calendar')}</span>${btn(dietIcon('right'),'next','icon','aria-label="后一天"')}${btn('今天','today','today')}</div><span class="diet-record-note">${dietIcon('info')}<span>${future?'未来预记录 · 不计入实际摄入均值':'仅统计已保存记录 · 未填写的营养不计为零'}</span></span></div>`;
}

export function dietJournal({summary,canRecord=true,profile,btn,foodName,amountText,tag,targetText}){
  const t=summary.totals,target=summary.plan.target;
  const entries=summary.entries;
  const pending=summary.drafts.length?`<details class="diet-card diet-pending"><summary>待核对草稿 · ${summary.drafts.length} 项</summary><p>核对食物、用量和热量后才会计入当天。</p>${summary.drafts.map(d=>`<div class="diet-entry"><div><strong>${esc(meals[d.meal])} · ${d.items.length}项食物</strong><p class="diet-entry-meta">${esc(d.items.map(i=>foodName(i.food)).join('、'))}</p></div>${btn('核对','draft','',`data-id="${d.id}"`)}${btn('丢弃','discard','',`data-id="${d.id}"`)}</div>`).join('')}</details>`:'';
  const review=(summary.review||[]).length?`<section class="diet-review-alert" aria-label="当日记录核对"><strong>发现 ${summary.review.length} 项可能重复或热量归属不明的记录</strong><p>下方已标出可疑项目，核对前会保留原记录和热量。</p></section>`:'';
  const warning=e=>{
    const issue=summary.review?.find(r=>r.id===e.id);
    return issue?`<p class="diet-review-reason">${esc(issue.reason)} · ${number(issue.kcal)} 千卡</p>`:'';
  };
  const entry=e=>{
    const repair=summary.review?.some(r=>r.id===e.id&&r.repair);
    const attrs=`data-id="${esc(e.id)}"`;
    const source={personal:'个人历史估算',repeated:'沿用历史餐食',corrected:'手动修正',fixed:'个人固定值',declared:'用户提供',ai:'AI 估算',reference:'通用估算'}[e.energy?.source];
    const itemEdit=!repair&&!e.replaces&&e.energy?.scope!=='meal';
    return `<div class="diet-entry"><div><strong class="diet-entry-name">${esc(foodName(e.food))}</strong>${warning(e)}
    <p class="diet-entry-meta">${e.energy?.scope==='meal'?'整餐合计':esc(amountText(e))} · ${source||tag(e.food)}${e.notes?' · '+esc(e.notes):''}</p>
    ${e.note?'<p class="diet-entry-meta">'+esc(e.note)+'</p>':''}</div>
    <strong class="diet-entry-energy">${e.energy?.approximate?'约 ':''}${number(e.totals.kcal,1)} <small>千卡</small></strong>
    <div class="diet-entry-buttons">${itemEdit?btn('编辑','entry','',attrs):''}
      ${btn(repair?'核对整餐':'修正热量','correct-energy',repair?'primary':'',attrs)}
      ${e.replaces?btn('撤销修正','undo-energy','',attrs):''}
      ${btn('移除','delete','',attrs)}</div></div>`;
  };
  function meal(key){
    const items=entries.filter(e=>e.meal===key),label=meals[key];
    return `<section class="diet-meal ${items.length?'has-entries':''}" data-meal="${key}"><div class="diet-meal-head">${art(key==='snack'?'salad':key,'diet-meal-art')}<div class="diet-meal-copy"><h3>${label}</h3>${!items.length?'<p>还没有这餐的记录。</p>':''}</div><span class="diet-meal-calories ${items.length?'':'is-empty'}">${items.length?number(summary.meals[key].kcal,0)+' 千卡':'尚未记录'}</span></div>${items.length?`<div class="diet-meal-entries">${items.map(entry).join('')}</div>`:''}</section>`;
  }
  const removed=(summary.deleted_entries||[]).length?`<details class="diet-card diet-detail"><summary>已移除记录 · ${summary.deleted_entries.length}项</summary><p class="diet-muted">已从当天统计移除，恢复后会使用原始营养快照重新计入。</p>${summary.deleted_entries.map(e=>`<div class="diet-entry"><div><strong>${esc(foodName(e.food))}</strong><p class="diet-muted">${esc(amountText(e))} · ${number(e.totals.kcal)}千卡</p></div>${btn('恢复记录','restore-entry','',`data-id="${e.id}"`)}</div>`).join('')}</details>`:'';
  return `${review}${pending}<div class="diet-grid"><div class="diet-main-stack"><section class="diet-card diet-quick"><div class="diet-quick-landscape" aria-hidden="true"></div>${animatedChef()}<h2>${art('salad')}<span>${t.items?'当日饮食概览':canRecord?'在对话里记饮食':'开启对话记餐'}</span></h2><p>${!canRecord?'请在设置中打开饮食记录权限，允许对话中的 AI 调用此插件。':t.items?'已记录 '+t.items+' 项食物，可在下方修改餐次和份量。':'例如「早上两个鸡蛋，中午一碗米饭」。'}</p><div class="diet-recap-stats">${Object.entries(meals).filter(([key])=>key!=='snack'||entries.some(e=>e.meal===key)).map(([key,label])=>`<span>${label}<b>${entries.some(e=>e.meal===key)?number(summary.meals[key].kcal,0)+' 千卡':'—'}</b></span>`).join('')}</div></section>
  <section class="diet-card diet-meals-board"><div class="diet-card-heading"><h2>${dietIcon('fork')}<span>当日餐食</span></h2><div class="diet-review-tools"><span class="diet-meal-count">${t.items} 项已记录</span>${btn('检查历史','review-history')}</div></div><div class="diet-meal-list">${['breakfast','lunch','dinner'].map(meal).join('')}</div></section></div>
  <aside class="diet-card diet-nutrition-card"><div class="diet-card-heading"><h2>${art('leaf')}<span>每日营养</span></h2><span class="diet-day-badge">${summary.plan.kind==='training'?'训练日':'休息日'}</span></div><div class="diet-ring" role="img" aria-label="已记录${number(t.kcal,0)}千卡，${target?'当天估算目标'+number(target.kcal,0)+'千卡':'尚未设置目标'}"><svg viewBox="0 0 184 184" aria-hidden="true"><defs><linearGradient id="diet-ring-track" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#d9edb5"/><stop offset=".68" stop-color="#d3e9ab"/><stop offset="1" stop-color="#a7d979"/></linearGradient></defs><circle cx="92" cy="92" r="84" fill="none" stroke="url(#diet-ring-track)" stroke-width="14"/>${target&&t.kcal>0?`<circle class="diet-ring-fill" cx="92" cy="92" r="84" fill="none" stroke="#79bc44" stroke-width="14" stroke-linecap="round" stroke-dasharray="${ratio(t.kcal,target.kcal)*527.788} 527.788" transform="rotate(-90 92 92)"/>`:''}</svg><div class="diet-ring-text"><strong>${number(t.kcal,0)}</strong><span>已记录 · 千卡</span></div></div>
  <div class="diet-energy-info"><span>当天目标</span><strong>${targetText()}</strong></div><p class="diet-target-caption">${target?(t.kcal>target.kcal?'已记录热量超过估算目标，请结合全天完整记录看待。':'距估算目标 '+number(Math.max(0,target.kcal-t.kcal),0)+' 千卡'):'填写身体资料可估算目标，也可只看已记录的摄入。'}</p>
  <div class="diet-macro-list">${[['protein_g','蛋白质','protein'],['carb_g','碳水化合物','carb'],['fat_g','脂肪','fat']].map(([key,label,asset])=>`<div class="diet-macro"><div class="diet-macro-head"><span>${art(asset)}${label}</span><strong>${number(t[key])}${t[key+'_missing']?'（已知小计）':''} / ${number(target?.[key])} g</strong></div><div class="diet-progress"><span style="--bar:${ratio(t[key],target?.[key])*100}%"></span></div>${t[key+'_missing']?`<small>${t[key+'_missing']}项未填，完整总量未知</small>`:''}</div>`).join('')}</div>
  <div class="diet-toggle" aria-label="当天日型">${btn(dietIcon('bed')+'<span>休息日</span>','kind',summary.plan.kind==='rest'?'primary':'',`data-kind="rest" aria-pressed="${summary.plan.kind==='rest'}"`)}${btn(dietIcon('training')+'<span>训练日</span>','kind',summary.plan.kind==='training'?'primary':'',`data-kind="training" aria-pressed="${summary.plan.kind==='training'}"`)}</div>${summary.plan.saved&&profile.profile&&profile.profile.revision!==summary.plan.profile_revision?`<p class="diet-notice">资料已更新，当天仍保留原目标。${btn('应用新目标','kind','',`data-kind="${summary.plan.kind}"`)}</p>`:''}<p class="diet-target-footnote">目标为估算。按当天保存的版本统计，历史目标不会随资料变化。</p></aside></div>
  <div class="diet-secondary"><div class="diet-card diet-snack-board">${meal('snack')}</div><div class="diet-card diet-advice-card"><h2>每日复盘</h2><p class="diet-muted">基于已保存记录，关注饮食结构与记录完整性。</p>${btn('生成饮食建议','advice')}<div id="diet-advice" aria-live="polite"></div></div><div class="diet-card diet-weight-card"><div class="diet-card-heading"><h2>当天体重</h2>${btn('记录','weight')}</div><strong class="diet-weight-value">${number(summary.weight?.weight_kg)} <small>kg</small></strong><p class="diet-muted">尽量在相近的时间和条件下测量。</p></div></div>${removed}`;
}
