export const routeViews=new Set(['home','goals','routines','chat','library','todos','diet','stats','aihot','career','skills','ppt','settings','help','teams']);
export function viewFromHash(hash){const view=String(hash||'').replace(/^#/,'');return routeViews.has(view)?view:null;}
export function routeChange(current,next,mode){return routeViews.has(next)&&mode!=='none'&&(current!==next||mode==='replace');}
