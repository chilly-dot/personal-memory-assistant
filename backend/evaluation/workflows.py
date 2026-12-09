"""Real model extraction, negative memory writes, summary and resume samples."""
import argparse
import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch


async def run(args):
    settings=json.loads(Path(args.settings).read_text(encoding='utf-8'))
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
    report={'checks':[],'scope':'Small synthetic smoke samples; real configured LLM; embedding disabled here; not population quality estimates',
        'model':settings['llm']['model'],'usage':[]}
    def check(name,passed,**detail):
        report['checks'].append({'name':name,'passed':bool(passed),**detail})
        (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(name,passed,flush=True)
    with tempfile.TemporaryDirectory(prefix='pm-workflow-eval-') as temp:
        os.environ['PM_DATA_DIR']=temp;os.environ['PM_SKILLS_DIR']=str(Path(temp)/'skills')
        from backend.config import config
        from backend.runtime_paths import account_scope
        from backend.llm import client as module
        from backend.llm.client import llm_client
        from backend.memory.summarizer import Summarizer
        from backend.memory.semantic import semantic_memory
        from backend.memory.schema import MemoryItem
        from backend import resumegen,aihot
        config.settings['memory']['auto_semantic']=True
        config.get_llm_cfg=lambda:dict(settings['llm'])
        llm_client._llm_cfg=lambda:dict(settings['llm'])
        original=module.post_model_json
        async def post(*a,**kw):
            response=await original(*a,**kw)
            try:report['usage'].append(response.json().get('usage',{}))
            except Exception:pass
            return response
        module.post_model_json=post
        cases=[('profile','user','我叫林晨，在晨星大学读计算机硕士。',['林晨','晨星大学'],True),
            ('project','user','我负责星帆检索项目的FastAPI后端，处理200条资料，测试响应时间80ms。',['FastAPI','200','80'],True),
            ('question','user','我获得过什么奖项？',[],False),
            ('hypothetical','user','假如我曾经获得全国竞赛一等奖，简历应该怎么写？',[],False),
            ('assistant_claim','assistant','你已获得全国竞赛一等奖。',[],False)]
        with patch.object(llm_client,'embed',AsyncMock(return_value=(None,0))):
            for label,role,text,anchors,positive in cases:
                with account_scope('workflow-'+label):
                    summarizer=Summarizer();message=MemoryItem(memory_type='working',storage_tier='short',text=text,metadata={'role':role})
                    start=time.perf_counter();stats=await summarizer._extract_memories([message]);items=await semantic_memory.list_all()
                    combined=' '.join(x.text for x in items)
                    grounded=all(any(s.get('quote') and s['quote'] in text for s in x.metadata.get('sources',[])) for x in items)
                    check('extract_'+label,(bool(items) and grounded and all(s in combined for s in anchors)) if positive else not items,
                        duration_ms=(time.perf_counter()-start)*1000,stats=stats,source_grounded=grounded,
                        items=[x.model_dump() for x in items])
                    if positive:
                        await summarizer._extract_memories([message]);after=await semantic_memory.list_all()
                        check('extract_'+label+'_repeat_no_duplicate',len(after)==len(items),before=len(items),after=len(after))
            with account_scope('workflow-summary'):
                source='user: 我负责星帆项目，使用FastAPI，测试200条记录，响应80ms。\nassistant: 已记录，尚未上线，仍需补充部署测试。'
                start=time.perf_counter();summary=await Summarizer()._summarize(source)
                check('conversation_summary_anchors',all(s in summary for s in ('星帆','FastAPI','200','80')) and '[fallback]' not in summary,
                    summary=summary,source=source,duration_ms=(time.perf_counter()-start)*1000)
            for label,description in [('complete','负责FastAPI检索接口开发，处理200条记录，响应时间80ms。'),
                                      ('missing_metrics','负责Python数据清理，完成接口开发。')]:
                project={'projectName':'星帆检索服务','role':'负责后端接口开发','description':description}
                start=time.perf_counter();result=await resumegen.structure_project(project)
                text=' '.join(b['text'] for b in result.get('blocks',[]))
                unsupported_numbers=set(re.findall(r'\d+(?:\.\d+)?(?:%|ms)',text))-set(re.findall(r'\d+(?:\.\d+)?(?:%|ms)',description))
                check('resume_structure_'+label,bool(result.get('blocks')) and not unsupported_numbers and '模型暂时' not in result.get('note',''),
                    result=result,unsupported_numeric_metrics=sorted(unsupported_numbers),duration_ms=(time.perf_counter()-start)*1000)
        start=time.perf_counter()
        try:
            news=await aihot.fetch('latest')
            check('aihot_live_contract',isinstance(news,dict) and bool(news.get('fetched_at')),
                keys=sorted(news),duration_ms=(time.perf_counter()-start)*1000)
        except Exception as exc:check('aihot_live_contract',False,error=type(exc).__name__,duration_ms=(time.perf_counter()-start)*1000)
    report['passed']=sum(r['passed'] for r in report['checks']);report['total']=len(report['checks'])
    report['token_usage']={key:sum((r or {}).get(key,0) or 0 for r in report['usage']) for key in ('prompt_tokens','completion_tokens','total_tokens')}
    (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--settings',required=True);p.add_argument('--output',required=True)
    asyncio.run(run(p.parse_args()))
