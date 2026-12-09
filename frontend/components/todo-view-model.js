export function filterTodoItems(items, {priority='all', overdue=false}={}) {
  return items.filter(item=>(priority==='all'||item.priority===priority)&&(!overdue||item.overdue===true));
}

export function todoEmptyState({status='pending', query='', priority='all', overdue=false, completed=0}={}) {
  if (query.trim()||priority!=='all'||overdue) return {kind:'filtered',title:'没有找到匹配的待办',message:'试试其他关键词，或清除筛选查看当前清单。',art:'checklist-cat.png'};
  if (status==='completed') return {kind:'completed',title:'还没有已完成的待办',message:'完成事项后，会在这里保留记录。',art:'resting-cat.png'};
  if (status==='pending'&&completed>0) return {kind:'clear',title:'当前待办都已完成',message:'可以添加下一件事，或查看已完成的记录。',art:'resting-cat.png'};
  return {kind:'empty',title:'这里还没有待办',message:'在左侧添加，或在对话里说「记住明天提交报告」',art:'checklist-cat.png'};
}
