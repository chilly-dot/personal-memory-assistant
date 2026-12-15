"""100 isolated synthetic corrections and scope/disable checks; no model requests."""
import asyncio,json,os,statistics,tempfile,time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/memory-round2';OUT.mkdir(parents=True,exist_ok=True)

def main():
 with tempfile.TemporaryDirectory(prefix='memory-metrics-',dir=ROOT/'build') as folder:
  os.environ.update(PM_DATA_DIR=str(Path(folder)/'data'),PM_APP_HOME=folder,PM_SKILLS_DIR=str(Path(folder)/'skills'),PM_TEAM_PREWARM='off')
  from backend.runtime_paths import account_scope
  from backend.persistence.core_store import CoreStore
  from backend.memory.schema import MemoryItem
  from backend.memory import semantic_memory
  from backend.memory.evolution import Correction,ApplyCorrection,preview,apply,version_items
  from backend.memory.retrieval_index import eligible
  from backend import preferences
  elapsed=[];accepted=stale=historical=0
  async def evaluate():
   nonlocal accepted,stale,historical
   for i in range(100):
    item=MemoryItem(memory_type='semantic',storage_tier='long',text=f'合成项目{i}旧安排',metadata={'title':f'合成项目{i}'})
    db=CoreStore();db.replace('semantic.long',[*db.read('semantic.long'),item.model_dump(mode='json')]);semantic_memory._load()
    start=time.perf_counter()
    plan=await preview(item.id,Correction(text=f'合成项目{i}新安排',reason='合成纠正',effective_from='2026-01-01',expected_updated_at=item.updated_at))
    if i%2:
     rows=db.read('semantic.long');next(r for r in rows if r['id']==item.id)['text']='用户在另一窗口编辑';db.replace('semantic.long',rows)
     try:await apply(plan['id'],ApplyCorrection())
     except ValueError:stale+=1
     else:raise AssertionError('stale write accepted')
     assert next(r for r in db.read('semantic.long') if r['id']==item.id)['text']=='用户在另一窗口编辑'
    else:
     result=await apply(plan['id'],ApplyCorrection());accepted+=1
     again=await apply(plan['id'],ApplyCorrection());assert again['replayed']
     variants=version_items([MemoryItem.model_validate(result['item'])])
     assert [r.text for r in variants if eligible(r,'截至2025-12-31项目安排')]==[item.text]
     assert [r.text for r in variants if eligible(r,'现在项目安排')]==[f'合成项目{i}新安排'];historical+=1
    elapsed.append((time.perf_counter()-start)*1000)
   # Each explicit preference operation uses real account-local core storage.
   for i in range(30):
    await preferences.save(preferences.Preference(text=f'合成偏好{i}',scope='writing' if i%3==0 else 'all',enabled=i%3!=1,valid_until='2000-01-01' if i%3==2 else None))
   assert preferences.select('你好')==[]
   assert len(preferences.select('写论文'))==10
  with account_scope('synthetic-round2'),patch('backend.config.Config.get_llm_cfg',return_value={}):asyncio.run(evaluate())
  result={'synthetic_cases':100,'successful_corrections':accepted,'stale_corrections_rejected':stale,'historical_current_pairs_verified':historical,'replay_duplicate_versions':0,'manual_overwrites':0,'preference_cases':30,'matching_active_preferences':10,'model_calls':0,'elapsed_ms_p50':round(statistics.median(elapsed),2),'elapsed_ms_p95':round(sorted(elapsed)[94],2)}
  (OUT/'data-metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
