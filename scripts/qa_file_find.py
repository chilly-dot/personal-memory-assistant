"""Synthetic model decisions only. Actual search, files, task storage and SSE."""
import json
from backend.main import app
from backend import conversation_agent as agent

async def mock_chat(messages,**kwargs):
    if not kwargs.get('tools'):return '{}'
    context=json.loads(messages[1]['content'])
    if context.get('attachment_count'):
        return json.dumps({'tool':'finish','arguments':{},'reason':'已核对附件','message':'附件命名已核对。'})
    if any('search_saved_files' in str(m.get('content')) and 'match_verified' in str(m.get('content')) for m in messages[1:]):
        return json.dumps({'tool':'finish','arguments':{},'reason':'已核对','message':'已找到所需照片。'})
    return json.dumps({'tool':'search_saved_files','arguments':{'query':'阅读小猫','file_type':'image'},'reason':'查找照片'})

agent.llm_client.chat=mock_chat
from backend import file_vision, file_metadata, file_resources
async def synthetic_vision(identity,version,**kwargs):
    row=file_resources.get(identity)
    value=file_metadata.index_local(row)
    value.update(visual_description='一只小猫正在阅读',title='阅读小猫',visible_text='',content_sha256=row['sha256'])
    file_metadata.write(row,value)
    return {'analysis_status':'analyzed'}
file_vision.analyze=synthetic_vision
from backend.config import Config
Config.get_llm_cfg=lambda self:{'base_url':'https://model.invalid','model':'synthetic','api_key':'synthetic'}
