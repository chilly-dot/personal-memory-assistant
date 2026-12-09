"""Standalone, offline comparison dashboard; no external assets or user data."""
import json


def dashboard(report):
    data=json.dumps({'summary':report['summary'],'limits':report['limits'],
                     'dataset_sha256':report['dataset_sha256'],'local_semantic':report.get('local_semantic',{}),'ingestion':report.get('ingestion',[])},ensure_ascii=False).replace('<','\\u003c')
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>团队 RAG 离线评测</title>
<style>
*{box-sizing:border-box}body{font:15px/1.65 "Microsoft YaHei",sans-serif;color:#292e38;background:#faf8f2;margin:0;padding:32px}main{max-width:1320px;margin:auto}h1{margin:0}p{color:#687080}section{background:#fff;border:1px solid #e6e2d8;border-radius:14px;padding:24px;margin:20px 0}label{display:inline-flex;gap:10px;align-items:center;margin:8px 24px 8px 0}select{padding:8px;border:1px solid #ddd;border-radius:7px;background:#fff}table{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}th,td{text-align:right;border-bottom:1px solid #eee;padding:11px}th:first-child,td:first-child{text-align:left}.scroll{overflow:auto}.good{color:#18774a}.bad{color:#b54736}.chart{display:grid;gap:12px}.barrow{display:grid;grid-template-columns:130px 1fr 80px;align-items:center;gap:12px}.track{height:13px;background:#eee;border-radius:10px;overflow:hidden}.bar{height:100%;background:#f6a52a}.old{background:#a8b4c5}small{color:#777}a{color:#8a551a}code{overflow-wrap:anywhere}@media(max-width:600px){body{padding:14px}section{padding:16px}.barrow{grid-template-columns:100px 1fr 60px}}
</style><main><h1>团队 RAG：离线优化对照</h1><p>合成资料 · 88 道固定问题 · 真实团队检索入口 · 无付费调用</p>
<section><label>干扰强度<select id="noise"><option value="high">高相似干扰</option><option value="low">低相似噪声</option></select></label>
<label>对照版本<select id="baseline"><option value="passage_v3">提速前（句段版）</option><option value="round6">上一版（第六轮）</option><option value="round5">第五轮</option></select></label><label>K<select id="k"></select></label><label>问题分组<select id="group"><option value="overall|all">全部问题</option><option value="partition|development">开发集</option><option value="partition|confirmation">确认集</option></select></label>
<p>K=8 对应当前 Agent 工具；Precision 使用固定 K 作分母，只有一条相关资料的题，P@8 理论上限为 12.5%。</p><div class="scroll"><table id="table"></table></div></section>
<section><h2>规模与召回率</h2><div class="chart" id="chart"></div><p>灰色为所选对照版本，橙色为当前实现；相同问题和资料下比较。</p></section>
<section><h2>延迟与无答案问题</h2><div class="scroll"><table id="ops"></table></div><p>P50/P95 包括权限检查、SQLite 查询与审计写入；实际 K8 为单独调用，先于 K20 诊断调用；重复 K8 在首次 K8 与 K20 之后单独调用，可使用进程内缓存；本地语义模型首次建索引成本另见独立跨语言报告。单进程串行测试，不能视为并发性能。候选召回用于区分漏召回和排序问题，仅当前实现可用。工具 JSON 字符包括来源信息，不等于模型 token。</p></section>
<section><h2>索引与资料装入成本</h2><div class="scroll"><table id="storage"></table></div><p>数据库体积包括原文、派生索引和各对照版本的测试审计；没有旧数据库体积对照。装入耗时使用每批 100 条的事务，不能视为线上写入吞吐。</p></section>
<section><h2>阅读边界</h2><ul><li>证据覆盖率：必要事实的原文是否出现在检索上下文中。</li><li>上下文充分率：一题所需的全部标注事实是否都在上下文中。</li><li>无答案非空率：没有标注答案时仍返回资料的比例；仅有明确编号类无答案题，不能外推所有拒答能力。</li><li>MRR 为截断于当前 K 的 MRR@K，NDCG 增益为 2^相关等级−1。</li><li>确认集与开发集共享模板；是否启用本地语义模型及其版本以完整 JSON 为准；结果不代表生成回答或真实用户测试。</li><li>词法候选池上限 256 条，启用本地语义补充时还会检查异文字资料；规模扩大后仍可能漏召回；P@20 等数值不能掩盖生产 K=8 的限制。</li></ul>
<p><a href="summary.csv">下载分组指标 CSV</a> · <a href="questions.csv">下载逐题 CSV</a> · <a href="report.json">完整 JSON 与区间估计</a></p><small>数据指纹：<code id="hash"></code></small></section></main>
<script id="data" type="application/json">'''+data+'''</script><script>
const data=JSON.parse(document.getElementById('data').textContent),$=id=>document.getElementById(id);
const option=(select,value,text)=>{const o=document.createElement('option');o.value=value;o.textContent=text;select.append(o)};
for(const k of [1,3,5,8,10,20])option($('k'),k,k);$('k').value=8;
const kinds=[...new Set(data.summary.filter(s=>s.dimension==='kind').map(s=>s.value))];for(const kind of kinds)option($('group'),'kind|'+kind,kind);
const pct=v=>v==null?'—':(100*v).toFixed(2)+'%',num=v=>v==null?'—':v.toFixed(2);
const headers=['规模 / 版本','Precision','Recall','Hit','MRR@K','NDCG','证据覆盖','上下文充分'];
const fields=['precision','recall','hit','mrr_at_k','ndcg','evidence_recall','context_answerability'];
function table(id,headers,rows){const t=$(id);t.replaceChildren();const tr=document.createElement('tr');for(const h of headers){const th=document.createElement('th');th.textContent=h;tr.append(th)}t.append(tr);for(const row of rows){const tr=document.createElement('tr');for(const value of row){const td=document.createElement('td');td.textContent=value;tr.append(td)}t.append(tr)}}
function update(){const [dim,val]=$('group').value.split('|');const part=data.summary.filter(s=>s.k===+$('k').value&&s.noise===$('noise').value&&s.dimension===dim&&s.value===val);const scales=[...new Set(part.map(s=>s.scale))].sort((a,b)=>a-b),rows=[],ops=[];$('chart').replaceChildren();
for(const scale of scales){let a=part.find(s=>s.scale===scale&&s.strategy===$('baseline').value),b=part.find(s=>s.scale===scale&&s.strategy==='current');for(const s of [a,b]){if(!s)continue;const name=s.strategy==='current'?'当前':$('baseline').selectedOptions[0].textContent;rows.push([scale+' / '+name,...fields.map(f=>pct(s.metrics[f]))]);ops.push([scale+' / '+name,num(s.p50_k8_ms),num(s.p95_k8_ms),num(s.p95_repeat_k8_ms),num(s.p95_ms),pct(s.metrics.candidate_recall),num(s.mean_payload_chars),pct(s.metrics.unanswerable_nonempty_rate)]);const line=document.createElement('div');line.className='barrow';const label=document.createElement('span');label.textContent=scale+' / '+name;const track=document.createElement('div');track.className='track';const bar=document.createElement('div');bar.className='bar'+(s.strategy!=='current'?' old':'');bar.style.width=(100*(s.metrics.recall||0))+'%';track.append(bar);const value=document.createElement('span');value.textContent=pct(s.metrics.recall);line.append(label,track,value);$('chart').append(line)}if(a&&b)rows.push([scale+' / 变化',...fields.map(f=>a.metrics[f]==null||b.metrics[f]==null?'—':((b.metrics[f]-a.metrics[f])*100).toFixed(2)+' pp')])}
table('table',headers,rows);table('ops',['规模 / 版本','实际 K8 P50 ms','实际 K8 P95 ms','重复 K8 P95 ms','K20 P95 ms（可命中缓存）','候选召回率','平均工具 JSON 字符','无答案非空率'],ops)}
for(const id of ['noise','k','group','baseline'])$(id).addEventListener('change',update);table('storage',['干扰','资料数','数据库 MB','本批装入秒'],data.ingestion.map(s=>[s.noise,s.scale,num(s.database_bytes/1048576),num(s.incremental_seconds)]));$('hash').textContent=data.dataset_sha256;update();
</script></html>'''
