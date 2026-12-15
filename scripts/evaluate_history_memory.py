"""Fixed synthetic long-history retrieval evaluation, not model answer accuracy."""
import asyncio,json,os,statistics,tempfile,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));OUT=ROOT/'build/history-memory';OUT.mkdir(parents=True,exist_ok=True)

async def evaluate():
 from unittest.mock import AsyncMock,patch
 from uuid import uuid4
 from backend.conversation_history import HistoryQuery,HistoryRead,search,read,status
 from backend.tests.test_conversation_agent import task
 from backend.job_agent import TaskStore
 store=TaskStore();cases=[];facts=[]
 topics=[('力量训练','周三晚上七点，膝盖不舒服时改成散步。','健身时间和膝盖注意事项'),('读书分享','周五下午三点，只分享已读完的章节。','阅读交流安排'),('报销材料','发票及交通凭证要保留，缺件时先补材料。','报销需要什么凭据'),('项目演示','使用灰绿色界面，小屏按钮至少四十二像素。','产品展示界面要求'),('饮食计划','午餐固定食物按半份计算，未知营养不要填零。','午饭份量怎么算')]
 # Labels and expected IDs are fixed before any query runs. IDs/labels are not
 # added as hidden retrieval metadata; project identifiers are real corpus text.
 for i in range(75):
  topic,detail,rewrite=topics[i%len(topics)];name=f'方案{i:03d}';text=f'{name}的{topic}：'+detail
  if i%3==0:text='当时的背景说明。'*150+text+'后续补充说明。'*150
  row=task();row['input']['text']=text;row['created_at']=f'2026-11-{i%28+1:02d}T10:00:00+08:00';store.save(row);facts.append((row['id'],text))
  cases.append({'query':f'{name}{topic}','alternate_queries':[],'expected':row['id'],'kind':'direct'} if i<50 else {'query':f'{name}{rewrite}','alternate_queries':[f'{name}{topic}'],'expected':row['id'],'kind':'rewrite'})
 for i in range(300):
  row=task();row['input']['text']=f'无关日记{i}：天气晴朗，整理书桌和收纳盒。';store.save(row)
 for i in range(25):cases.append({'query':f'南极科考签证许可编号Z{i:03d}','alternate_queries':[],'expected':None,'kind':'no_answer'})
 results=[];latencies=[];hit=direct=rewrite=reject=restored=0
 with patch('backend.llm.client.llm_client.embed',AsyncMock(return_value=(None,0))) as embed:
  for case in cases:
   start=time.perf_counter();r=await search(HistoryQuery(query=case['query'],alternate_queries=case['alternate_queries']),store);latencies.append((time.perf_counter()-start)*1000)
   ids=[v['task_id'] for v in r['items']]
   passed=not ids if case['expected'] is None else case['expected'] in ids
   if case['expected'] is None:reject+=passed
   else:
    hit+=passed;direct+=passed and case['kind']=='direct';rewrite+=passed and case['kind']=='rewrite'
    if passed:
     item=next(x for x in r['items'] if x['task_id']==case['expected']);part=read(HistoryRead(message_id=item['message_id'],limit=8000),store)
     expected=next(text for tid,text in facts if tid==case['expected']);restored+=part['text']==expected
   results.append({**case,'returned_task_ids':ids,'passed':passed})
  model_calls=embed.call_count
 data=dict(cases=len(cases),corpus_tasks=len(store.all()),direct_hit_at_8=f'{direct}/50',rewrite_with_explicit_alternates_hit_at_8=f'{rewrite}/25',positive_hit_at_8=f'{hit}/75',no_answer_empty_candidates=f'{reject}/25',originals_exactly_reconstructed=f'{restored}/75',duplicate_tasks_created=len(store.all())-375,embedding_calls=model_calls,paid_calls=0,
           search_p50_ms=round(statistics.median(latencies),2),search_p95_ms=round(sorted(latencies)[94],2),scope='Fixed synthetic local retrieval; rewrites supplied, no actual model paraphrasing or answer faithfulness evaluation; no real semantic embedding benchmark.')
 (OUT/'data-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8');(OUT/'data-metrics.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(data,ensure_ascii=False))
 if hit!=75 or reject!=25 or restored!=75 or model_calls:raise SystemExit(1)

with tempfile.TemporaryDirectory(prefix='history-eval-',dir=ROOT/'build') as folder:
 os.environ.update(PM_APP_HOME=folder,PM_DATA_DIR=str(Path(folder)/'data'),PM_SKILLS_DIR=str(Path(folder)/'skills'),PM_TEAM_PREWARM='off')
 from backend.runtime_paths import account_scope
 with account_scope('synthetic-history-eval'):asyncio.run(evaluate())
