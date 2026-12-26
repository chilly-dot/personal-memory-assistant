import {cards, button, textField} from './plugin-cards.js';
import {esc, today, shiftDay} from './plugin-workspace.js';

export function mount(view){
  return cards(view,{
    id:'decisions',create:'记录决策',empty:'留下一次选择和当时的理由',title:'做了什么决定',requireText:true,
    labels:{active:'全部决策',due:'待复查',planned:'未到期',reviewed:'已复查',archived:'已归档'},stats:['due','planned','reviewed'],
    tipTitle:'给决定留个复查日',tip:'记下当时的取舍，到了复查日再补上实际结果。待复查的决定会排在前面，不会自动创建待办。',
    fields:r=>textField(r,'选择的理由和预期',true)+`<label>备选方案（可选）<textarea name="alternatives" maxlength="1200">${esc(r.alternatives)}</textarea></label>
      <label>复查日期<input type="date" name="review" required min="1900-01-01" max="2099-12-31" value="${r.review||shiftDay(today(),30)}"></label>
      <label>复查结果（填写后标为已复查）<textarea name="outcome" maxlength="2000">${esc(r.outcome)}</textarea></label>`,
    values:v=>({alternatives:v.alternatives.trim(),review:v.review,outcome:v.outcome.trim()}),
    detail:(r,day)=>`<b>${r.outcome?'已复查':r.review<=day?'待复查':'计划复查'} · ${r.review}</b>
      ${r.alternatives?`<p>备选方案　${esc(r.alternatives)}</p>`:''}${r.outcome?`<p>复查结果　${esc(r.outcome)}</p>`:''}`,
    actions:r=>r.outcome?'':button('review',r,'复查'),
    memory:r=>[r.text,r.alternatives&&'备选方案 '+r.alternatives,'复查日期 '+r.review,r.outcome&&'复查结果 '+r.outcome].filter(Boolean).join('\n\n')
  });
}
