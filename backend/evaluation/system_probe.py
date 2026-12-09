"""Deterministic scale, HTTP contract, durability, parsing and export measurements."""
from __future__ import annotations
import argparse
import asyncio
import io
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock,patch

from .rag import distribution


def run(args):
    out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
    report={'phase':args.phase,'checks':[],'timings':{},'scope':'Isolated ASGI process; no external model/network calls; excludes native network/UI latency'}
    def check(name,value,**detail):report['checks'].append({'name':name,'passed':bool(value),**detail})
    with tempfile.TemporaryDirectory(prefix='pm-system-probe-') as temp:
        os.environ['PM_DATA_DIR']=temp;os.environ['PM_SKILLS_DIR']=str(Path(temp)/'skills')
        import numpy as np
        from fastapi.testclient import TestClient
        from backend.main import app
        from backend.runtime_paths import account_scope
        from backend import accounts
        from backend.llm.client import llm_client
        from backend.memory.schema import MemoryItem
        from backend.memory.semantic import SemanticMemory
        from backend.memory.episodic import EpisodicMemory
        from backend.memory.retriever import Retriever
        from backend.persistence.vector_store import VectorStore
        from backend.todos import TodoStore,TodoInput,TodoPatch
        from backend.api import resume
        from backend.api.importer import _extract_text_bytes
        rng=np.random.default_rng(20261025)
        for count in (100,1000,10000):
            store=VectorStore();store.vectors=rng.normal(size=(count,2560)).astype(np.float32)
            store.index={'ids':[str(i) for i in range(count)],'count':count,'dimension':2560}
            query=store.vectors[count//2].tolist()
            store.search(query,top_k=12);times=[]
            for _ in range(25):
                start=time.perf_counter();found=store.search(query,top_k=12);times.append((time.perf_counter()-start)*1000)
            check(f'vector_exact_self_{count}',found[0][0]==str(count//2))
            report['timings'][f'vector_{count}_2560d_ms']=distribution(times)
        with patch.object(llm_client,'embed',AsyncMock(return_value=(None,0))):
            for count in (100,1000,10000):
                memory=SemanticMemory();memory._items=[MemoryItem(id=str(i),memory_type='semantic',storage_tier='long',category='project',text=f'第{i}个项目使用Python开发接口，负责人记录{i}。') for i in range(count)]
                times=[]
                for _ in range(10):
                    start=time.perf_counter();asyncio.run(memory.read('Python接口负责人',top_k=12));times.append((time.perf_counter()-start)*1000)
                report['timings'][f'keyword_{count}_ms']=distribution(times)
            memory=SemanticMemory();memory._items=[MemoryItem(id=f'h{i}',memory_type='semantic',storage_tier='long',category='honor',text=f'荣誉奖项第{i}项') for i in range(60)]
            retriever=Retriever();retriever.semantic=memory
            result=asyncio.run(retriever.recall('列出我的全部荣誉'))
            report['category_cap']={'gold':60,'returned':len(result['semantic']),'recall':len(result['semantic'])/60}
            episodic=EpisodicMemory();episodic._items=[MemoryItem(id='e1',memory_type='episodic',storage_tier='mid',text='上次讨论图书系统的库存一致性与事务控制。')]+[MemoryItem(id=f'e{i}',memory_type='episodic',storage_tier='mid',text=f'最近聊天第{i}次：周末散步与饮食。') for i in range(2,8)]
            found=asyncio.run(episodic.read('之前图书系统的库存一致性怎么解决',top_k=4))
            check('episodic_chinese_long_question','e1' in [x.id for x in found],ids=[x.id for x in found])
            # Stale vector rows after repeated edits must not crowd out active rows.
            v=VectorStore();v.vectors=np.asarray([[1.,0.]]*20+[[.9,.1]],dtype=np.float32)
            v.index={'ids':['edited']*20+['other'],'count':21,'dimension':2}
            memory=SemanticMemory();memory._items=[MemoryItem(id='edited',vector_id=19,memory_type='semantic',storage_tier='long',text='已编辑的新资料'),MemoryItem(id='other',vector_id=20,memory_type='semantic',storage_tier='long',text='另一条资料')]
            with patch('backend.memory.semantic.vector_store',v):
                found=asyncio.run(memory._read_vector([1.,0.],2))
            check('vector_active_rows_not_crowded_by_orphans',len(found)==2,ids=[x.id for x in found])
        # Concurrent TodoStore writes + reload, with real JSON serialization.
        with account_scope('todo-stress'):
            store=TodoStore()
            def add(i):return store.create(TodoInput(title=f'并发事项{i}',notes='合成说明')).id
            with ThreadPoolExecutor(max_workers=12) as pool:ids=list(pool.map(add,range(120)))
            check('todo_concurrent_120_no_loss',len(store.list('all'))==120 and len(set(ids))==120)
            check('todo_reload_120_no_loss',len(TodoStore().list('all'))==120)
            following=store.create(TodoInput(title='月末周期',due_at='2027-01-31T18:00',repeat='monthly'))
            completed,next_item=store.complete(following.id)
            check('todo_month_end_rollover',next_item.due_at=='2027-02-28T18:00',actual=next_item.due_at)
        # Parser round-trips actual TXT, DOCX and text PDF fixtures.
        from docx import Document
        import fitz
        text='Synthetic parser reference 2026 FastAPI'
        doc=Document();doc.add_paragraph(text);buffer=io.BytesIO();doc.save(buffer)
        pdf=fitz.open();page=pdf.new_page();page.insert_text((40,50),text);pdf_bytes=pdf.tobytes();pdf.close()
        for name,raw in [('fixture.txt',text.encode()),('fixture.docx',buffer.getvalue()),('fixture.pdf',pdf_bytes)]:
            start=time.perf_counter();extracted=_extract_text_bytes(name,raw)
            check('parse_'+name,text in extracted,duration_ms=(time.perf_counter()-start)*1000)
        state={'personalInfo':{'name':'Synthetic Student','applicationPosition':'Backend Engineer'},'projects':[{
            'projectName':'FastAPI Memory','role':'负责后端检索与测试',
            'description':'主要工作：开发检索和API测试\n成果亮点：完成12项API测试'}]}
        start=time.perf_counter();document=resume._docx_build(state);buffer=io.BytesIO();document.save(buffer)
        extracted=_extract_text_bytes('resume.docx',buffer.getvalue())
        check('resume_docx_content_roundtrip','Synthetic Student' in extracted and 'FastAPI Memory' in extracted,bytes=len(buffer.getvalue()),duration_ms=(time.perf_counter()-start)*1000)
        # HTTP authentication surface and latency; actual network not involved.
        app.state.allow_legacy_test_access=False
        with TestClient(app,raise_server_exceptions=False) as client:
            inventory=[(r.path,m) for r in app.routes for m in getattr(r,'methods',[]) if r.path.startswith('/api/') and m in ('GET','POST','PUT','PATCH','DELETE')]
            auth_rows=[]
            for path,method in inventory:
                if path.startswith('/api/auth/'):continue
                url=re.sub(r'\{[^}]+\}','0'*32,path)
                response=client.request(method,url,json={} if method!='GET' else None)
                auth_rows.append({'path':path,'method':method,'status':response.status_code})
            check('all_private_routes_require_auth',all(r['status']==401 for r in auth_rows),routes=len(auth_rows),exceptions=[r for r in auth_rows if r['status']!=401])
            report['unauthenticated_routes']=auth_rows
            reg=client.post('/api/auth/register',json={'username':'system-eval-alice','password':'synthetic-eval-password'})
            check('auth_register',reg.status_code==200)
            report['authenticated_gets']=[]
            safe_gets=['/health','/api/todos','/api/todos/stats','/api/memory/entries','/api/memory/episodes','/api/memory/stats','/api/conversation-agent/capabilities','/api/skills','/api/resume/list','/api/backup/source-info']
            for path in safe_gets:
                times=[];statuses=[]
                for _ in range(10):
                    start=time.perf_counter();response=client.get(path);times.append((time.perf_counter()-start)*1000);statuses.append(response.status_code)
                report['authenticated_gets'].append({'path':path,'statuses':sorted(set(statuses)),'ms':distribution(times)})
                check('get_'+path,all(s==200 for s in statuses))
            failures=[]
            for title,body in [('blank',{'title':' '}),('too_long',{'title':'a'*181}),('bad_date',{'title':'ok','due_at':'2026-02-30'}),('bad_repeat',{'title':'ok','repeat':'monthly'})]:
                response=client.post('/api/todos',json=body);check('reject_todo_'+title,response.status_code==422)
            todo=client.post('/api/todos',json={'title':'Alice private synthetic marker'}).json()
            alice_cookie=dict(client.cookies)
            client.post('/api/auth/logout')
            client.post('/api/auth/register',json={'username':'system-eval-bob','password':'synthetic-eval-password'})
            response=client.patch('/api/todos/'+todo['id'],json={'title':'foreign change'})
            check('cross_account_todo_invisible',response.status_code==404 and 'Alice private' not in client.get('/api/todos?status=all').text)
            client.cookies.clear();client.cookies.update(alice_cookie)
            response=client.get('/api/todos')
            check('revoked_session_rejected',response.status_code==401)
    report['passed']=sum(r['passed'] for r in report['checks']);report['total']=len(report['checks'])
    (out/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'total':report['total'],'failures':[x['name'] for x in report['checks'] if not x['passed']]}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True);parser.add_argument('--phase',required=True)
    run(parser.parse_args())
