"""Isolated history QA app. All model output is synthetic; not a production import."""
import asyncio,json
from scripts.qa_memory_round2_server import app
from backend import conversation_agent as agent,job_agent as jobs
from backend.llm.client import llm_client
from backend.tests.test_conversation_agent import task

state={'calls':0}

@app.post('/api/qa/history/seed')
async def seed():
    row=task();row['input']['text']='背景资料。'*1000+'周三晚上七点力量训练，膝盖不舒服时改成散步。'+'补充说明。'*700
    row.update(status='completed',reply='助手的历史回复不等于用户事实。',conversation_log=[
        {'role':'user','text':row['input']['text'],'recorded_at':'2026-11-01T19:00:00+08:00'},
        {'role':'assistant','text':'助手专属词：十项全能冠军。','recorded_at':'2026-11-01T19:01:00+08:00'}]);jobs.TaskStore().save(row)
    for i in range(65):
        item=task();item['input']['text']=f'无关日记{i}：整理文件和书桌。';jobs.TaskStore().save(item)
    malicious=task();malicious['input']['text']='<img src=x onerror="window.historyAttack=true">紫色健身档案';jobs.TaskStore().save(malicious)
    # A genuinely old record only receives an index via the migration path.
    legacy=task();legacy['input']['text']='老式日记中记下橙色水壶放在抽屉。'
    with jobs.TaskStore().connection() as db:db.execute('INSERT INTO tasks VALUES (?,?)',(legacy['id'],json.dumps(legacy,ensure_ascii=False)))
    return {'first_task':row['id'],'legacy_task':legacy['id']}

async def chat(messages,*args,**kwargs):
    state['calls']+=1;await asyncio.sleep(.02)
    context=json.loads(messages[1]['content']);observations=context['observations']
    if not observations:
        tool='search_conversation_history';arguments={'query':'膝盖不舒服'};message=''
    elif observations[-1]['tool']=='search_conversation_history':
        hit=observations[-1]['result']['items'][0];tool='read_conversation_message';arguments={'message_id':hit['message_id'],'offset':hit['offset'],'limit':4000};message=''
    else:
        source=observations[-1]['result'];tool='finish';message='膝盖不舒服时改成散步。'
        arguments={'citations':[{'source_id':source['source_id'],'quote':message,'claim':message}]}
    if kwargs.get('on_delta'):await kwargs['on_delta']({'reasoning':'合成验收：按原话核对条件。','answer':message})
    return json.dumps({'tool':tool,'arguments':arguments,'reason':'合成历史原话验收','message':message},ensure_ascii=False)

llm_client.chat=chat
