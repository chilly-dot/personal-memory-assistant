export function newsUrl(value,aihotOnly=false) {
  try {const url=new URL(value);return url.protocol==='https:'&&!url.username&&!url.password&&(!aihotOnly||url.hostname==='aihot.news')?url.href:'';} catch{return '';}
}
const text=value=>typeof value==='string'?value:'';
export function normalizeNews(raw) {
  return (Array.isArray(raw)?raw:[]).filter(row=>row&&typeof row==='object').map(row=>({...row,title:text(row.title).trim(),url:newsUrl(row.url,true),summary:text(row.summary),reason:text(row.reason),source:text(row.source),category:text(row.category),time:text(row.time),original:newsUrl(row.original),story:newsUrl(row.story)})).filter(row=>row.url&&row.title);
}
export function newsTopic(item) {
  const content=[item.title,item.summary,item.category].join(' ');
  if(/论文|研究|paper|research|arxiv/i.test(content))return 'research';
  if(/模型|大模型|LLM|GPT[-\d]|Claude|Gemini|DeepSeek|Llama/i.test(content))return 'model';
  if(/发布|上线|推出|产品|release|launch|product/i.test(content))return 'product';
  return 'industry';
}
export function filterNews(items,{category='全部',topic='all',query=''}={}) {
  const terms=query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return items.filter(row=>(category==='全部'||row.category===category)&&(topic==='all'||newsTopic(row)===topic)&&terms.every(term=>[row.title,row.summary,row.source,row.category].join(' ').toLocaleLowerCase().includes(term)));
}
export function newsArt(item) {return /安全|密码|漏洞|security|ECC\b/i.test(item.title)?'shield':/OpenAI/i.test(item.title)?'chat':'chip';}
export function newsTags(item) {
  const labels=['Anthropic','OpenAI','Claude','Gemini','DeepSeek','Llama','GPT','Artifacts','ECC','安全','研究','产品'];
  const content=[item.title,item.summary].join(' ').toLowerCase();
  return labels.filter(label=>content.includes(label.toLowerCase())).slice(0,3);
}
