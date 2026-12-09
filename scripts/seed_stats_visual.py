"""Prepare synthetic statistics in a fixed, isolated build directory. No API calls."""
import json
import os
from pathlib import Path
from datetime import datetime, timedelta
import shutil
import sys

repo=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(repo))
root=repo/'build'/'stats-ui-reference'/'data'
root.mkdir(parents=True,exist_ok=True)
if (root.parent/'fixture-manifest.json').exists():
    raise SystemExit('Statistics fixture already exists; left unchanged.')
for name in ('accounts.json','local-session.json'):
    shutil.copy2(repo/'build'/'diet-visual-reference'/'data'/name,root/name)
os.environ['PM_DATA_DIR']=str(root)
from backend.memory.schema import MemoryItem,Attachment
from backend.persistence.jsonl_store import JsonlStore
from backend.runtime_paths import account_scope,DATA_DIR
from backend.persistence.core_store import CoreStore
from backend.todos import TodoItem

accounts=json.loads((root/'accounts.json').read_text(encoding='utf-8'))['accounts']
identity=next(row['id'] for row in accounts if row['username']=='dolly')
today=datetime.now().replace(hour=12,minute=0,second=0,microsecond=0)
increments=[30,15,15,8,20,16,24]
categories=['info']*34+['honor']*28+['project']*24+['work']*20+['other']*22
titles=['项目管理方法论','Python 数据分析','机器学习基础','简历优化技巧','团队协作经验','面试常见问题','时间管理方法','学术写作规范']
visits=[96,82,76,64,58,52,46,40]
with account_scope(identity):
    rows=[]
    for offset,amount in enumerate(increments):
        created=int((today-timedelta(days=6-offset)).timestamp()*1000)
        for _ in range(amount):
            i=len(rows)
            attachments=[]
            if i<56:
                relative=f'attachments/stats-visual/file-{i}.txt'
                path=DATA_DIR/relative
                path.parent.mkdir(parents=True,exist_ok=True)
                content=f'仅供统计页界面验收的合成附件 {i}'.encode('utf-8')
                path.write_bytes(content)
                attachments=[Attachment(file_id=f'stats-visual-{i}',filename=f'合成资料-{i}.txt',path=relative,size=len(content),mime='text/plain')]
            rows.append(MemoryItem(memory_type='semantic',storage_tier='long',category=categories[i],created_at=created,
                text=f'仅用于统计页验收的合成记忆 {i+1}。',metadata={'title':titles[i] if i<8 else f'合成记忆 {i+1}'},access_count=visits[i] if i<8 else 0,attachments=attachments))
    JsonlStore.write_all('semantic','long',rows)
    JsonlStore.write_all('episodic','mid',[MemoryItem(memory_type='episodic',storage_tier='mid',text=f'合成对话 {i+1}',summary=f'仅供验收的摘要 {i+1}') for i in range(32)])
    todos=[TodoItem(title=f'统计验收待办 {i+1}',status='completed' if i<18 else 'pending',due_at='2099-12-30T18:00',alarm_enabled=False,priority_mode='manual',intelligence_version=2) for i in range(20)]
    CoreStore(DATA_DIR).replace('todos',[row.model_dump(mode='json') for row in todos])
(root.parent/'fixture-manifest.json').write_text(json.dumps({'synthetic':True,'semantic':128,'episodic':32,'attachments':56,'todos':{'completed':18,'total':20},'growth':[30,45,60,68,88,104,128],'visits':visits,'lastDay':today.date().isoformat()},ensure_ascii=False,indent=2),encoding='utf-8')
print('Prepared isolated synthetic statistics: 128 memories, 32 episodes, 56 attachments, 18/20 todos.')
