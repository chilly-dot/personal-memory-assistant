"""Render the retained real-workflow runs without making any model calls."""
import argparse,csv,html,json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'docs/evaluation/evidence-round2')
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    names=['baseline-results','current','repaired','final'];runs=[]
    for name in names:
        value=json.loads((ROOT/f'build/evidence-round2-{name}/report.json').read_text(encoding='utf-8'))
        if not value.get('run_usage'):
            value['run_usage']={k:value['budget'][k] for k in ('requests','conservative_cost_cny','prompt_tokens','completion_tokens')}
        runs.append(value)
    if len({r['dataset_sha256'] for r in runs})!=1:raise ValueError('Dataset changed between runs')
    baseline,initial,repaired,final=runs
    result={'dataset_sha256':final['dataset_sha256'],'runs':runs,'combined_budget':final['budget'],
            'headline':{'baseline_successes':sum(r['success'] for r in baseline['rows']),
                        'final_successes':sum(r['success'] for r in final['rows']),
                        'cases':final['scheduled']},
            'limitations':final['limits']+['One execution per case and version; not statistical evidence of general accuracy or latency improvement.',
                'Unknown/unreadable tasks succeed by correctly refusing or requesting input; completed_rate counts only completed tasks.',
                'The baseline and first revision failed to expose specific citation errors; all intermediate failures and their costs are retained.',
                'Fixtures share semantic contents and structural positions; account/file IDs and office/PDF metadata are generated per isolated run.',
                'Archived task/file links point to deleted disposable fixtures and are evidence records, not downloadable live user files.']}
    (args.output/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    from backend.evaluation.workflow_cases import dataset
    golds={c['id']:c for c in dataset()}
    rows=[]
    for old,new in zip(baseline['rows'],final['rows']):
        if old['id']!=new['id']:raise ValueError('Case order changed')
        rows.append({'case':new['id'],'kind':new['kind'],'baseline_success':old['success'],'final_success':new['success'],
                     'baseline_ms':old['ms'],'final_ms':new['ms'],'baseline_requests':old['requests'],'final_requests':new['requests'],
                     'final_evidence_located':new['evidence_located'] if new['kind'] in ('answer','injection') else None})
    with (args.output/'cases.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    esc=lambda v:html.escape(str(v))
    percent=lambda v:f'{v:.1%}' if v is not None else '—'
    comparisons=''.join('<tr><td>'+esc(r['label'])+'</td><td>'+percent(r['summary']['expected_behaviour_success_rate'])+'</td><td>'+percent(r['summary']['traceable_evidence_rate'])+'</td><td>'+str(r['run_usage']['requests'])+'</td><td>'+f"{r['summary']['p50_ms']/1000:.2f}s / {r['summary']['p95_ms']/1000:.2f}s"+'</td><td>'+f"¥{r['run_usage']['conservative_cost_cny']:.4f}"+'</td></tr>' for r in runs)
    details=[]
    for old,new in zip(baseline['rows'],final['rows']):
        text=f'{new["id"]} {new["kind"]}'
        quotes=''.join(f'<blockquote><strong>{esc(c["filename"])} · {esc(c["locator"]["label"])}</strong><p>{esc(c["quote"])}</p><small>对应回答：{esc(c["claim"])}</small></blockquote>' for c in new['citations'])
        details.append(f'<details class="case" data-search="{esc(text)}"><summary>{esc(text)} — 基线 {"通过" if old["success"] else "失败"} → 最终 {"通过" if new["success"] else "失败"}</summary><p>{esc(golds[new["id"]]["query"])}</p><h4>预先固定的判定依据</h4><pre>{esc(json.dumps(golds[new["id"]],ensure_ascii=False,indent=2))}</pre><h4>最终回答</h4><pre>{esc(new["reply"])}</pre>{quotes}<p>实际工具：{esc(" → ".join(new["tools"]))}</p><p>耗时 {new["ms"]/1000:.2f}s；请求 {new["requests"]} 次；状态 {esc(new["status"])}</p><h4>基线回答 / 错误</h4><pre>{esc(old["reply"] or old["error"])}</pre></details>')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>原文定位与真实任务评测</title><style>body{font:16px/1.65 system-ui,"Microsoft YaHei";max-width:1120px;margin:35px auto;padding:0 22px;color:#202a3c;background:#f7f8fc}h1{font-size:30px}article,details{background:white;border:1px solid #dce1eb;border-radius:12px;padding:18px;margin:15px 0}table{border-collapse:collapse;width:100%;min-width:720px}td,th{padding:12px;border-bottom:1px solid #dde2eb;text-align:left}.scroll{overflow:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.7 ui-monospace,monospace;background:#f5f7fb;padding:14px;border-radius:8px}blockquote{margin:12px 0;padding:12px 18px;border-left:3px solid #eca13d;background:#fffbf3}input{padding:12px;font:inherit;width:calc(100% - 28px);border:1px solid #bdc8da;border-radius:8px}summary{cursor:pointer;font-weight:650}small{color:#526071}a{color:#255ca8}.warn{color:#765017}li{margin:8px 0}</style><main><h1>从“给出答案”到“能核对原文”</h1><p>2026-12-03 · DeepSeek Flash · 14项固定合成任务 · 原生产 Agent 规划与实际工具执行</p>'''
    page+=f'<article><strong>预期任务行为：13/14 → 14/14；文件事实正确且可定位：0/7 → 7/7。</strong><p>最终版事实答案正确率为7/7，基线同为7/7；本轮主要改善可追溯性与交付完成情况，不宣称事实正确率从0提升。</p><p>四轮合计保守估算 ¥{final["budget"]["conservative_cost_cny"]:.6f} / ¥8上限；共{final["budget"]["requests"]}次请求，未确定用量{final["budget"]["uncertain_requests"]}次。缓存优惠和账单以服务商为准。</p></article>'
    page+='<div class="scroll"><table><thead><tr><th>版本（全部保留）</th><th>任务预期行为成功率</th><th>7题可定位依据率</th><th>请求数</th><th>P50 / P95</th><th>该轮保守成本</th></tr></thead><tbody>'+comparisons+'</tbody></table></div>'
    page+='<p class="warn">扫描件识别失败后请求补充文字，计为符合预期；正常完成率最终为13/14。逐字引文、关键词命中和文件结构检查均不等于独立语义忠实度评价。每版本每题仅跑一次，延迟受网络影响，结果不能外推到所有用户。</p><p><a href="comparison.json">完整 JSON（含中间失败轮）</a> · <a href="cases.csv">逐题 CSV</a> · <a href="https://api-docs.deepseek.com/zh-cn/quick_start/pricing/">费用口径官方来源</a></p><label>筛选任务<input id="filter" placeholder="例如 pdf、todo、injection"></label>'+''.join(details)
    page+='<article><h3>评测边界</h3><ul>'+''.join('<li>'+esc(v)+'</li>' for v in result['limitations'])+'</ul></article></main><script>document.querySelector("#filter").oninput=e=>{for(const row of document.querySelectorAll(".case"))row.hidden=!row.dataset.search.includes(e.target.value.trim().toLowerCase())};</script></html>'
    (args.output/'dashboard.html').write_text(page,encoding='utf-8')
    print(json.dumps(result['headline']));print('Report written to',args.output)


if __name__=='__main__':
    import sys
    sys.path.insert(0,str(ROOT))
    main()
