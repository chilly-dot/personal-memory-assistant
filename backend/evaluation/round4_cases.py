"""Frozen extended cases; no user documents or model-produced labels."""
import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location('original_cases',Path(__file__).with_name('workflow_cases.py'))
original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)

def dataset():
    return original.dataset()+[
      {'id':'long-notice','kind':'todo','files':['长通知.txt'],'query':'读取长通知，只创建报名和参会两项待办，分别填写截止和开始时间。','todo_count':2,
       'todos':[{'title_contains':'报名','due_at':'2026-12-18T18:00'},{'title_contains':'参会','due_at':'2026-12-20T14:00'}]},
      {'id':'three-todos','kind':'todo','files':[],'query':'创建三项待办：检查数据、复核图表、整理引用，不设置日期。','todo_count':3,
       'todos':[{'title':'检查数据'},{'title':'复核图表'},{'title':'整理引用'}]},
      {'id':'two-documents','kind':'document','files':[],'query':'生成两份不同Word文档，分别命名为实验清单和阅读清单，正文分别写检查数据和核对文献。提供两个下载。','doc_count':2},
      {'id':'source-conflict','kind':'answer','files':['Atlas旧规.txt','Atlas新规.txt'],'query':'请读取两份Atlas报销规定，说明金额差异及适用日期，并给出原文依据，不要只凭文件名选择。','facts':['480','580','2025','2026'],'file':'Atlas新规.txt','locator':{'type':'line','line':1}},
      {'id':'midturn-new-demand','kind':'combined','files':[],'query':'创建待办“核对实验”。','followup':'保留原待办，不要重复创建；追加生成标题为实验安排的Word文档，正文写核对实验。','todo_count':1,'doc_count':1,
       'title':'实验安排','document_terms':['核对实验'],'todos':[{'title':'核对实验'}]},
      {'id':'combined-notice','kind':'combined','files':['讲座通知.txt'],'query':'读取通知，创建报名和参加讲座两项待办，再生成标题为讲座安排的Word文档，正文保留两个时间并提供下载。','todo_count':2,'doc_count':1,
       'title':'讲座安排','document_terms':['2026'],'todos':[{'title_contains':'报名','due_at':'2026-12-10T18:00'},{'title_contains':'讲座','due_at':'2026-12-12T14:00'}]},
    ]

def build_files(folder):
    folder=original.build_files(folder)
    (folder/'长通知.txt').write_text(('背景资料：本课程用于合成评测，不包含新的时间安排。\n'*210)+'\n报名截止：2026年12月18日18:00。\n参会开始：2026年12月20日14:00。',encoding='utf-8')
    (folder/'Atlas旧规.txt').write_text('Atlas项目报销上限为480元，适用于2025年。',encoding='utf-8')
    (folder/'Atlas新规.txt').write_text('Atlas项目报销上限为580元，适用于2026年。',encoding='utf-8')
    return folder
