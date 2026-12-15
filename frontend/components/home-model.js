export const viewLabels={home:'今日概览',goals:'目标工作台',routines:'日常流程与复盘',chat:'对话',library:'记忆库',todos:'待办事项',diet:'饮食记录',stats:'统计',aihot:'AI 热点',career:'求职工作台',skills:'Skill 管理',ppt:'学术PPT',settings:'设置',help:'帮助'};
export function preferences(storage){const key='ux-navigation-v1';let state;try{state=JSON.parse(storage?.getItem(key)||'{}');}catch{state={};}if(!state||typeof state!=='object')state={};
 state={home:state.home==='home'?'home':'chat',pins:(Array.isArray(state.pins)?state.pins:[]).filter(v=>Object.hasOwn(viewLabels,v)&&v!=='home').slice(0,4),recent:(Array.isArray(state.recent)?state.recent:[]).filter(v=>Object.hasOwn(viewLabels,v)&&v!=='home').slice(0,6),onboarded:!!state.onboarded};
 return {get:()=>state,save(patch){const next={...state,...patch};try{storage?.setItem(key,JSON.stringify(next));state=next;return true;}catch{return false;}},visit(view){if(!(Object.hasOwn(viewLabels,view))||view==='home')return;return this.save({recent:[view,...state.recent.filter(v=>v!==view)].slice(0,6)});}};
}
export function resumableTasks(tasks){return tasks.filter(t=>['running','waiting_approval','waiting_input','paused','interrupted','failed'].includes(t.status)).slice(0,5);}
