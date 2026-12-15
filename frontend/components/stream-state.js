// Pure reducer: a gap requires a fresh snapshot, never guessing or appending twice.
export function reduceStream(previous,frame){
  if(frame.protocol!==2)return {...previous,...frame};
  if(!Number.isSafeInteger(frame.seq)||frame.seq<1||typeof frame.epoch!=='string')throw Error('无效的流式序号');
  if(frame.type==='snapshot')return previous?.epoch===frame.epoch&&frame.seq<previous.seq?previous:{...frame};
  if(previous?.epoch===frame.epoch&&frame.seq<=previous.seq)return previous;
  if(!previous||previous.epoch!==frame.epoch||frame.seq!==previous.seq+1)throw Error('流式片段有缺口，需要重新读取快照');
  const result={...previous,...frame};
  for(const field of ['reasoning','answer'])if(Object.hasOwn(frame,field+'_delta'))result[field]=(previous[field]||'')+frame[field+'_delta'];
  delete result.reasoning_delta;delete result.answer_delta;return result;
}
export function outputStatus(value){
  if(value.error===true)return '连接中断，正在重新连接；已收到的内容保留。';
  if(value.final)return value.result_label||({completed:'已回复，请核对结果。',waiting_input:'需要补充信息，可在右侧任务中继续。',waiting_approval:'等待确认，请在右侧核对操作。',cancelled:'已停止；以下内容可能尚未完成核对。',paused:'已暂停，已收到的内容保留。',interrupted:'执行已中断，需手动核对后继续。',failed:'执行失败，已收到的内容保留。'})[value.status]||'任务已结束，请核对右侧状态。';
  if(value.answer)return '正在输出 · 尚未完成核对';
  if(value.reasoning)return '正在思考…';
  return '正在等待模型输出…';
}
