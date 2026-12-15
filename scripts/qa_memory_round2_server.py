"""Real account/API/agent loop, synthetic model only. Never imported by production."""
import asyncio,json
from backend.main import app
from backend.config import Config
from backend.llm.client import llm_client
from backend.runtime_paths import account_id
from backend.persistence.core_store import CoreStore
from backend.todos import todo_store

Config.get_llm_cfg=lambda self:{'base_url':'https://synthetic.invalid/v1','api_key':'synthetic-only','model':'synthetic'}

async def embed(*args,**kwargs):return None,0

async def chat(messages,*args,**kwargs):
    if kwargs.get('on_delta'):
        await kwargs['on_delta']({'answer':'合成回复：已核对本次输入。','reasoning':'合成模型只用于界面验证。'})
    await asyncio.sleep(.02)
    return json.dumps({'tool':'finish','arguments':{},'reason':'合成验证','message':'合成回复：已核对本次输入。'},ensure_ascii=False)

llm_client.embed=embed;llm_client.chat=chat

@app.post('/api/qa/memory/link')
async def link(value:dict):
    if not account_id.get():raise ValueError('account required')
    return todo_store.link_memory(value['todo_id'],value['memory_id']).model_dump(mode='json')
