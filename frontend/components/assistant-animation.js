// Scope activity to the current output; historical messages keep static avatars.
export function taskIsProducing(task) {
  return task?.status==='running';
}

export function outputPlaceholder(task) {
  return {running:'助手正在处理你的请求…',waiting_input:'需要你补充信息后继续。',
    waiting_approval:'等待你确认下一步操作。',failed:'本次处理未完成，请查看错误信息。',
    paused:'任务已暂停，可检查记录后继续。',interrupted:'任务已中断，可检查记录后继续。',
    cancelled:'本次处理已停止。',completed:'本次处理已结束。'}[task?.status]||'正在准备处理请求…';
}

export function setAssistantActivity(root,active) {
  if(root)root.dataset.assistantOutput=active?'active':'idle';
}
