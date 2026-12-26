// Stable component IDs keep old bookmarks, backups and separate grants working.
export function meetingText(value){
  const s=value.trim();
  return s.length>=8 && s.length<=60000 && (/(会议纪要|会议记录|例会记录|周会记录|会议决议)/.test(s) ||
    /(?:决议|议题)\s*[:：]/.test(s)&&/(?:行动项|负责人|参会人)\s*[:：]/.test(s));
}

export const groups=[
  {id:'library',name:'记忆库',icon:'folder',sections:[
    ['资料',['library','quicknotes','files','filedesk','organizer','atlas']],
    ['学习',['readinglist','reviewcards']],
    ['回顾',['timeline','journal','decisions']]]},
  {id:'todos',name:'待办事项',icon:'tasks',sections:[
    ['任务与计划',['todos','priorities','agenda','habits','goals','roadmap']],
    ['执行与提醒',['focus','playbooks','expiry','routines']]]},
  {id:'chat',name:'对话',icon:'chat',sections:[['对话与会议',['chat','minutes']]]},
  {id:'messages',name:'消息中心',icon:'expiry-bell',sections:[['提醒与通知',['reminders','inbox']]]},
  {id:'stats',name:'统计',icon:'stats',sections:[['统计与回顾',['stats','weekly','reviewWeek']]]},
  {id:'life',name:'生活管理',icon:'diet',sections:[['生活管理',['ledger','diet']]]},
  {id:'professional',name:'专业工具',icon:'cap',sections:[['专业工具',['career','ppt']]]}
];
// Inline navigation keeps the full catalog searchable without loading its modules.
export const workspaces={
  stats:[['统计总览',['stats']],['个人周报',['weekly']],['流程复盘',['reviewWeek']]],
  library:[
    ['浏览',['library']],['资料',['quicknotes','files','filedesk','organizer','atlas']],
    ['学习',['readinglist','reviewcards']],['回顾',['timeline','journal','decisions']]
  ],
  todos:[
    ['清单',['todos']],['今天',['priorities']],['日历',['agenda']],
    ['目标与习惯',['goals','roadmap','habits']],['执行',['focus','playbooks','expiry','routines']]
  ]
};
export const defaults={
  files:['文件与照片','检索文件、查看来源、下载原件或修改名称'],
  library:['个人记忆','浏览档案、摘要和关联图谱'],
  todos:['待办清单','管理日常任务和截止时间'],
  goals:['目标工作台','关联资料与待办，查看进度'],
  routines:['日常流程与复盘','执行固定步骤，回顾过去七天'],
  chat:['对话','向助手提问或发送文件'],
  reminders:['待办提醒','查看今天、明天和逾期事项'],
  reviewWeek:['过去 7 天复盘','按选定的截止日回看七天的待办、饮食和目标进度'],
  stats:['记忆统计','查看记忆增长和类别分布']
};
export const destinations = Object.fromEntries(groups.flatMap(g=>g.sections.flatMap(([section,ids])=>
  ids.map(id=>[id,{group:g.id,section}]))));
export const bundles={life:['ledger','diet'],career:['career'],ppt:['ppt']};
export const bundleOf=id=>Object.keys(bundles).find(k=>bundles[k].includes(id));
export function activeNav(id,layout){
  if(layout.classic)return id;
  const bundle=bundleOf(id);
  if(bundle)return layout.pinned.includes(bundle)?bundle:'';
  return destinations[id]?.group||id;
}
export function matchesTool(p,term){
  const area=destinations[p.id];
  const text=[p.name,p.id,p.id+'.pmplugin',p.description,p.short,area?.section,
    groups.find(g=>g.id===area?.group)?.name].join(' ').toLowerCase();
  return term.trim().toLowerCase().split(/\s+/).every(w=>text.includes(w));
}
