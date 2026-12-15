import {mdToHtml} from './markdown.js?v=table1';
import {reduceStream,outputStatus} from './stream-state.js';
export function createStreamedReply(append,{taskId='',runId=''}={}){
  let node=null,details=null,reason=null,answer=null,status=null,last={},pendingTimer=null,paintedAnswer=null,paintedReason=null,paintedFinal=false;
  const paint=()=>{
    pendingTimer=null;const value=last;
    if(!node){
      node=[...document.querySelectorAll('#chat-log .msg.assistant')].find(n=>n.dataset.taskId===taskId&&n.dataset.runId===runId)||append('assistant','');
      node.dataset.taskId=taskId;node.dataset.runId=runId;const bubble=node.querySelector('.bubble');bubble.replaceChildren();
      details=document.createElement('details');details.className='reply-thinking';details.open=true;
      const summary=document.createElement('summary');summary.textContent='思考过程';reason=document.createElement('div');reason.className='reply-reasoning';details.append(summary,reason);
      answer=document.createElement('div');answer.className='reply-answer';status=document.createElement('small');status.className='reply-stream-status';status.setAttribute('role','status');bubble.append(details,answer,status);
    }
    const scroller=node.closest('.chat-main');const follow=scroller&&scroller.scrollHeight-scroller.scrollTop-scroller.clientHeight<100;
    details.hidden=!value.reasoning;
    if(paintedReason!==value.reasoning){reason.textContent=value.reasoning||'';paintedReason=value.reasoning;}
    if(paintedAnswer!==value.answer||value.final&&!paintedFinal){
      if(value.final)answer.innerHTML=mdToHtml(value.answer||'');else answer.textContent=value.answer||'';
      paintedAnswer=value.answer;paintedFinal=Boolean(value.final);
    }
    status.textContent=outputStatus(value);node.dataset.streaming=String(!value.final);
    if(follow)scroller.scrollTop=scroller.scrollHeight;
    return node;
  };
  return value=>{
    if(value.final&&value.status!=='completed')value={...value,answer:value.answer||last.answer||'',reasoning:value.reasoning||last.reasoning||''};
    value={...last,...value};last=value;
    if(value.final||!node){clearTimeout(pendingTimer);paint();}
    else if(!pendingTimer)pendingTimer=setTimeout(paint,100);
    return node;
  };
}

export async function readTaskStream(id,signal,onValue){
  let state=null,attempt=0;
  while(!signal.aborted){
  try{
  const cursor=state?.epoch?state.epoch+':'+state.seq:'';
  const response=await fetch('/api/conversation-agent/tasks/'+encodeURIComponent(id)+'/stream?protocol=2&cursor='+encodeURIComponent(cursor),{signal});
  if(!response.ok||!response.headers.get('content-type')?.includes('text/event-stream'))throw Error('流式接口暂不可用');
  const reader=response.body.getReader(),decoder=new TextDecoder();let pending='';
  try{
    while(true){
      const {value,done}=await reader.read();if(done)break;
      pending+=decoder.decode(value,{stream:true});let split;
      while((split=pending.indexOf('\n\n'))>=0){const event=pending.slice(0,split);pending=pending.slice(split+2);const raw=event.split('\n').filter(l=>l.startsWith('data:')).map(l=>l.slice(5).trimStart()).join('\n');if(raw){let next;try{next=reduceStream(state,JSON.parse(raw));}catch(error){state=null;throw error;}if(next!==state){state=next;onValue(state);attempt=0;}if(state.final){await reader.cancel();return;}}}
    }
  }finally{reader.releaseLock();}
  throw Error('流式连接在任务结束前断开');
  }catch(error){
    if(signal.aborted||error.name==='AbortError')throw error;
    if(++attempt>6)throw error;
    if(state)onValue({...state,error:true});
    await new Promise((resolve,reject)=>{const abort=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};const timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},Math.min(250*2**(attempt-1),4000));signal.addEventListener('abort',abort,{once:true});});
  }
  }
}
