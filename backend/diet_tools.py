"""Diet Agent tools may read records or prepare drafts; only the UI can confirm intake."""
from datetime import date
from pydantic import Field
from .diet import Input, DraftInput, diet_store, JournalDate
from .tool_registry import ToolSpec


class DietQuery(Input):
    day: JournalDate = Field(description='查询日期YYYY-MM-DD；按用户说的今天、昨天等计算实际日期')


class FoodQuery(Input):
    query: str = Field(default='',max_length=100)


def register(registry):
    async def foods(task, args):
        return {**diet_store.foods(args.get('query',''),limit=40),'view':'diet',
                'instruction':'自定义固定营养值优先，不可被AI重新估算覆盖；未填的营养未知。'}
    async def summary(task, args):
        import json
        from .diet import digest
        value = diet_store.summary(args['day'])
        value['pending_drafts'] = len(value.pop('drafts'))
        value.pop('deleted_entries', None)
        value['entry_count']=len(value['entries'])
        value['entries_has_more']=len(value['entries'])>40
        value['entries']=value['entries'][:40]
        source_id = 'diet:' + str(args['day']) + ':' + digest(value)[:16]
        sources=task.setdefault('sources', {})
        if len(sources)>=100 and source_id not in sources: raise ValueError('已达引用数量上限，请缩小查询范围')
        t=value['totals']
        sentence=f"{value['day']}已确认饮食记录的热量已知小计为{t['kcal']}千卡，热量缺失{t['kcal_missing']}项。"
        evidence_text=sentence+f"\n仅统计用户已确认饮食，共{value['entry_count']}项。\n"+'\n'.join(
            f"{label}已知小计{t[key]}克，缺失{t[key+'_missing']}项，"+('完整总量未知。' if t[key+'_missing'] else '已填数据完整。') for key,label in [('protein_g','蛋白质'),('carb_g','碳水'),('fat_g','脂肪')])+'\n未填营养不是0，未记录不代表未进食。'
        sources[source_id] = {'id': source_id, 'source_id': source_id,
            'title': str(args['day']) + ' 饮食记录', 'text': evidence_text, 'category': 'other',
            'kind':'diet','locator':{'type':'nutrition','label':str(args['day'])+' 已确认饮食统计快照'}}
        value['source_id'] = source_id
        value['evidence']=[{'source_id':source_id,'text':evidence_text}]
        value['summary_sentence']=sentence
        value['citation_template']={'source_id':source_id,'quote':evidence_text,'claim':sentence}
        value['view'] = 'diet'
        value['instruction'] = '只使用已确认记录；缺失营养不是0，未记录不代表未进食。有缺失时完整总量未知，不能断言实际总量一定大于小计或由此判断不足。将summary_sentence原样写进message，finish.citations使用citation_template，保留其完整quote和claim，不要改写claim；已有模板足够支持汇总，不需拆成多条。不能只在回复中写来源ID。'
        return value

    async def draft(task, args):
        from .diet import digest
        data = DraftInput.model_validate(args)
        token = 'agent-' + digest({'task': task['id'], 'operation': (task.get('active_operation') or {}).get('id'), 'args': args})[:48]
        data.client_token = token
        value = diet_store.make_draft(data, origin='ai', raw_text=task.get('input', {}).get('text', ''))
        return {'draft_id': value['id'], 'status': 'draft', 'view': 'diet', 'day': value['day'],
                'items': value['items'], 'totals': value['totals'], 'requires_confirmation': True,
                'instruction': '仅生成待确认草稿，尚未计入摄入。请用户打开饮食记录核对，再点击确认入账；不能声称已经记录或已吃了这些热量。'}

    registry.register(ToolSpec('get_diet_summary', '查询当前账号指定日期的饮食、热量、宏量营养和目标；只统计用户已确认记录', DietQuery, 'read', summary))
    registry.register(ToolSpec('search_diet_foods', '搜索当前账号的常吃食物及固定营养值，生成饮食草稿前优先查询', FoodQuery, 'read', foods))
    registry.register(ToolSpec('draft_diet_meal', '根据用户明确的饮食描述生成可编辑草稿；常吃食物用真实food_id或精确名称，缺量用null；此工具不能正式入账，必须用户在饮食页面确认', DraftInput, 'confirm', draft))
