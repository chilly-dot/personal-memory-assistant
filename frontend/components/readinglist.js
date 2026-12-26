import {cards, button, textField} from './plugin-cards.js';
import {esc} from './plugin-workspace.js';

export function webLink(value){
  try {
    const u=new URL(value);
    if(['http:','https:'].includes(u.protocol)&&!u.username&&!u.password&&!/[\s\\]/.test(value))return u;
  } catch {}
  return null;
}
export function mount(view){
  return cards(view,{
    id:'readinglist',create:'收藏网页',empty:'收藏一篇想读的文章',title:'文章标题',
    labels:{active:'全部文章',unread:'未读',reading:'在读',done:'已读',archived:'已归档'},stats:['unread','reading','done'],
    tipTitle:'读到哪里，记到哪里',tip:'保存链接时不会访问网页或下载原文。点击网站名会打开外部网页。请避免保存含登录凭证的地址。',
    fields:r=>`<label>网页地址<input type="url" name="url" required maxlength="2048" placeholder="https://" value="${esc(r.url)}"></label>
      <label>阅读进度（%）<input name="progress" type="number" required min="0" max="100" step="1" value="${r.progress??0}"></label>`+textField(r,'摘录和想法（可选）'),
    values:v=>{
      if(!webLink(v.url.trim()))throw Error('请使用不含账号密码的 HTTP 或 HTTPS 网页地址');
      return {url:v.url.trim(),progress:Number(v.progress)};
    },
    detail:r=>{
      const u=webLink(r.url);
      return (u?`<a class="r7-url" href="${esc(u.href)}" target="_blank" rel="noopener noreferrer" title="${esc(u.href)}">${esc(u.host)} ↗</a>`:'')+
        `<div class="r7-meter"><progress aria-label="阅读进度" max="100" value="${r.progress}"></progress> ${r.progress}%</div>`;
    },
    actions:r=>button('finish',r,r.progress===100?'标为未读':'标为已读'),
    toggle:(a,r)=>a==='finish'?{progress:r.progress===100?0:100}:null,
    memory:r=>[r.text,'原文链接 '+r.url].filter(Boolean).join('\n\n')
  });
}
