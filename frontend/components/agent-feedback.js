import {esc} from './ui.js';
export function feedbackButton(task){return ['completed','failed','paused','waiting_input','interrupted'].includes(task.status)?`<button type="button" class="sb-btn" data-task-feedback="${esc(task.id)}">反馈问题</button>`:'';}
export function initFeedback(region){
 if(region.dataset.feedbackReady)return;region.dataset.feedbackReady='true';
 const dialog=document.createElement('dialog');dialog.className='agent-tool-dialog';dialog.setAttribute('aria-labelledby','feedback-title');
 dialog.innerHTML='<header class="agent-section-heading"><h2 id="feedback-title">反馈这次任务</h2><button type="button" class="sb-btn" data-close>关闭</button></header><form><label>问题类型<select name="category"><option value="wrong_answer">回答有误</option><option value="wrong_citation">引用不对</option><option value="missing_step">漏做事项</option><option value="other">其他问题</option></select></label><label>补充说明（可选）<textarea name="note" maxlength="1000" rows="3"></textarea></label><p>默认只记录问题类型和你填写的说明，不复制原对话；反馈仅保存到当前账号本机数据。</p><details><summary>保存可导出的测试样例（可选）</summary><label>已去除个人信息的问题<textarea name="query" maxlength="2000" rows="3"></textarea></label><label>预期包含的内容，每行一条<textarea name="expected" rows="3"></textarea></label><label><input type="checkbox" name="reviewed">我已手动确认问题及预期内容已脱敏，并同意保存为测试样例</label><p>常见敏感格式检查不能保证完整脱敏；样例不会自动上传或运行模型。</p></details><button type="submit" class="sb-btn primary">保存反馈</button><p data-feedback-status role="status"></p><a data-feedback-download class="sb-btn" hidden download>下载测试样例</a></form>';
 document.body.append(dialog);let task='',fid='',opener,ticket=0;
 dialog.querySelector('[data-close]').onclick=()=>dialog.close();
 dialog.addEventListener('close',()=>{ticket++;if(opener?.isConnected)opener.focus();});
 region.addEventListener('click',event=>{const b=event.target.closest('[data-task-feedback]');if(!b)return;opener=b;task=b.dataset.taskFeedback;fid='';ticket++;dialog.querySelector('form').reset();dialog.querySelector('[name=category]').disabled=false;dialog.querySelector('[name=note]').disabled=false;dialog.querySelector('[data-feedback-status]').textContent='';dialog.querySelector('[data-feedback-download]').hidden=true;dialog.showModal();});
 dialog.querySelector('form').onsubmit=async event=>{
  event.preventDefault();const current=ticket,identity=task,form=event.currentTarget,button=form.querySelector('[type=submit]'),status=dialog.querySelector('[data-feedback-status]');button.disabled=true;
  const data=Object.fromEntries(new FormData(form));
  const call=async(path,payload)=>{const r=await fetch('/api/conversation-agent/tasks/'+encodeURIComponent(identity)+path,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(payload)});const v=await r.json();if(!r.ok)throw new Error(typeof v.detail==='string'?v.detail:'保存失败，请检查字段');return v;};
  try{
   if((data.query.trim()||data.expected.trim())&&!data.reviewed)throw new Error('请先手动确认样例已脱敏，或清空样例字段后只提交反馈');
   if(!fid){const value=await call('/feedback',{category:data.category,note:data.note});if(current!==ticket)return;fid=value.id;form.querySelector('[name=category]').disabled=true;form.querySelector('[name=note]').disabled=true;}
   if(data.reviewed){await call('/feedback/'+fid+'/sample',{query:data.query,expected_terms:data.expected.split('\n').map(s=>s.trim()).filter(Boolean),reviewed:true});if(current!==ticket)return;const link=dialog.querySelector('[data-feedback-download]');link.href='/api/conversation-agent/tasks/'+encodeURIComponent(identity)+'/feedback/'+fid+'/sample';link.hidden=false;}
   if(current===ticket)status.textContent=data.reviewed?'反馈及经确认的测试样例已保存，可下载；未调用模型。':'反馈已保存；没有复制原对话。';
  }catch(error){if(current===ticket)status.textContent=error.message;}finally{button.disabled=false;}
 };
}
