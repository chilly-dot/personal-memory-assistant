"""Preserve both complete runs and the focused fix; do not call it a third full run."""
import hashlib,html,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main():
    runs=[json.loads((ROOT/f'build/{name}/report.json').read_text(encoding='utf-8')) for name in ('round4-baseline-results','round4-final-results','round4-focused-results')]
    assert len({r['dataset_sha256'] for r in runs})==1
    out=ROOT/'docs/evaluation/round4';out.mkdir(parents=True,exist_ok=True)
    value={'runs':runs,'budget':runs[-1]['budget'],'limits':['Two full 20-case runs each scored 19/20; last run retested only the failed long notice and passed.',
       'No third full run after the final pagination fix. Do not report 20/20 as a fresh full-run result.',
       'Lexical fact checks, document counts and stored fields are deterministic checks, not independent semantic faithfulness scoring.',
       'The inherited traceable_evidence_rate assumes one file per question and is unsuitable for the multi-file conflict case; it is retained in raw data but excluded from headline comparisons.',
       'All cases are synthetic. Archived download links refer to deleted disposable fixtures. Costs use conservative peak prices, not provider invoices.']}
    (out/'comparison.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    esc=lambda s:html.escape(str(s))
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>第四轮真实模型与反馈闭环</title><style>body{font:16px/1.7 system-ui,"Microsoft YaHei";max-width:1100px;margin:30px auto;padding:0 20px;background:#f7f8fc;color:#25334b}article,details{padding:18px;margin:14px 0;background:white;border:1px solid #d6deeb;border-radius:12px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.7 ui-monospace,monospace}table{border-collapse:collapse;min-width:700px;width:100%}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left}input{padding:10px;font:inherit}summary{cursor:pointer}</style><main><h1>第四轮：真实模型实测与反馈闭环</h1><p>2026-12-03 · DeepSeek Flash · 固定合成数据 · 实际生产Agent与工具</p><article><strong>两轮完整20题均19项通过；长通知最后定向复测通过。</strong>'''
    page+=f'<p>本轮合计 {runs[-1]["budget"]["requests"]} 次请求，保守估算 {runs[-1]["budget"]["conservative_cost_cny"]:.6f} 元，上限8元；未知用量 {runs[-1]["budget"]["uncertain_requests"]} 次。</p><p>最后只重测长通知，不将多轮结果拼成新版整套100%成功率。没有把网络耗时变化当作稳定提速结论。</p></article><div style="overflow:auto"><table><tr><th>运行</th><th>样本数</th><th>任务预期成功率</th><th>请求数</th><th>P50 / P95秒</th><th>本轮次费用</th></tr>'
    for r in runs:
        s=r['summary'];u=r['run_usage'];page+=f'<tr><td>{esc(r["label"])}</td><td>{r["scheduled"]}</td><td>{s["expected_behaviour_success_rate"]:.1%}</td><td>{u["requests"]}</td><td>{s["p50_ms"]/1000:.2f} / {s["p95_ms"]/1000:.2f}</td><td>{u["conservative_cost_cny"]:.6f}</td></tr>'
    page+='</table></div><p><a href="comparison.json">全部逐题JSON与原始失败轮</a></p><label>筛选<input id="filter" placeholder="如 long-notice、baseline"></label>'
    for r in runs:
        for row in r['rows']:
            page+=f'<details data-case="{esc(r["label"]+" "+row["id"])}"><summary>{esc(r["label"])} · {esc(row["id"])} · {"符合预期" if row["success"] else "未完成"}</summary><pre>{esc(json.dumps(row,ensure_ascii=False,indent=2))}</pre></details>'
    page+='<article><h3>评测边界</h3><ul>'+''.join('<li>'+esc(v)+'</li>' for v in value['limits'])+'</ul></article></main><script>document.querySelector("#filter").oninput=e=>{for(const r of document.querySelectorAll("[data-case]"))r.hidden=!r.dataset.case.includes(e.target.value.trim())}</script></html>'
    (out/'dashboard.html').write_text(page,encoding='utf-8');print('Saved report; cost',value['budget']['conservative_cost_cny'])

if __name__=='__main__':main()
