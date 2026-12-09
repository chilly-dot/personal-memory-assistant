"""Create synthetic offline showcase data in a NEW build/ directory only."""
import argparse,asyncio,json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def destination(path):
    target=Path(path).expanduser().resolve()
    if target==ROOT/'build' or not target.is_relative_to((ROOT/'build').resolve()):raise ValueError('演示目录必须是项目build下全新的子目录')
    if target.exists():raise ValueError('演示目录已存在，拒绝覆盖或混入已有数据；请指定新目录')
    return target

async def worker(target):
    os.environ.update(PM_DATA_DIR=str(target),PM_TEAM_PREWARM='off');sys.path.insert(0,str(ROOT))
    from backend import accounts
    from backend.runtime_paths import account_scope
    from backend.config import config
    from backend.api.attachments import save_upload
    from backend.evaluation.workflow_cases import build_files
    from backend.memory import semantic_memory
    from backend.memory.schema import MemoryItem
    from backend.todos import todo_store,TodoInput,local_now
    from backend.daily_reminders import daily_reminders
    from backend.llm import client
    from unittest.mock import AsyncMock,patch
    record=accounts.register('DemoStudent','synthetic-demo-password')
    await accounts.activate(record)
    with account_scope(record['id']),patch.object(client,'post_model_json',AsyncMock(side_effect=RuntimeError('Demo preparation must not call a model'))),patch.object(client.llm_client,'embed',AsyncMock(return_value=(None,0))):
        config.update({'llm':{'base_url':'','api_key':'','model':''},'embedding':{'base_url':'','api_key':''},'memory':{'auto_semantic':False}})
        samples=[('project','[演示] 星帆检索服务','合成案例：星帆检索服务使用FastAPI与SQLite，负责资料检索和任务执行；仅供演示，不代表用户真实经历。'),
                 ('skill','[演示] Python与文档处理','合成技能资料：Python、FastAPI、SQLite、PDF与Word处理，仅供界面演示。'),
                 ('work','[演示] 会议记录','合成会议决定：先核对数据，再复核图表，最后整理引用；资料不足时保留待补充状态。'),
                 ('other','[演示] 使用偏好','合成偏好：答复附上原文位置，文件提供下载，任务执行过程默认折叠。')]
        for category,title,text in samples:
            await semantic_memory.write(MemoryItem(memory_type='semantic',storage_tier='long',category=category,text=text,metadata={'title':title,'source':'synthetic_demo','synthetic':True}))
        today=local_now().date().isoformat()
        for title in ('[演示] 检查数据','[演示] 复核图表','[演示] 整理引用'):
            todo_store.create(TodoInput(title=title,due_at=today+'T18:00',notes='固定合成演示资料，不代表真实安排。'))
        folder=build_files(target/'synthetic-fixtures')
        for name in ('Atlas_policy.pdf','课程通知.docx','讲座通知.txt'):save_upload('[演示]'+name,None,(folder/name).read_bytes())
        snap=daily_reminders.snapshot();daily_reminders.acknowledge(snap['date'],snap['review_id'])
    marker={'schema':1,'synthetic_only':True,'paid_calls':0,'username':'DemoStudent','memory_count':4,'todo_count':3,'attachment_count':3}
    (target/'demo-manifest.json').write_text(json.dumps(marker,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(marker,ensure_ascii=False))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data-dir',type=Path,required=True);p.add_argument('--worker',action='store_true');args=p.parse_args()
    target=destination(args.data_dir)
    if args.worker:asyncio.run(worker(target));return
    target.parent.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'PM_DATA_DIR':str(target),'PM_TEAM_PREWARM':'off','PYTHONIOENCODING':'utf-8'}
    subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker','--data-dir',str(target)],cwd=ROOT,env=env,check=True,timeout=120)

if __name__=='__main__':main()
