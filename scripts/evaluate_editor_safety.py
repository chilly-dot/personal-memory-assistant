"""Local synthetic stale-write and reversible-delete metrics, with no model calls."""
import asyncio,json,os,statistics,tempfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/editor-safety'

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='editor-metrics-',dir=ROOT/'build') as folder:
        os.environ.update(PM_APP_HOME=folder,PM_DATA_DIR=str(Path(folder)/'data'),
                          PM_SKILLS_DIR=str(Path(folder)/'skills'),LOCALAPPDATA=str(Path(folder)/'local'),PM_TEAM_PREWARM='off')
        import sys
        sys.path.insert(0,str(ROOT))
        from backend.todos import todo_store,TodoInput,TodoPatch,TodoConflict
        from backend.recycle_bin import move_todo,restore,purge,listing
        from backend.persistence.core_store import CoreStore
        async def evaluate():
            times={'conflict_cycle_ms':[],'delete_restore_ms':[]}
            rejected=kept=restored=idempotent=0
            for i in range(100):
                item=todo_store.create(TodoInput(title=f'synthetic-{i}',notes='original'))
                start=time.perf_counter()
                newer=todo_store.update(item.id,TodoPatch(notes='other window',expected_revision=item.revision))
                try:todo_store.update(item.id,TodoPatch(title='stale overwrite',expected_revision=item.revision))
                except TodoConflict:rejected+=1
                current=todo_store.get(item.id)
                kept+=current.title==item.title and current.notes=='other window'
                merged=todo_store.update(item.id,TodoPatch(title='explicitly merged',expected_revision=newer.revision))
                assert merged.notes=='other window'
                times['conflict_cycle_ms'].append((time.perf_counter()-start)*1000)
                start=time.perf_counter();deleted=await move_todo(item.id)
                assert todo_store.get(item.id) is None
                await restore(deleted['recycle_id']);again=await restore(deleted['recycle_id'])
                current=todo_store.get(item.id)
                restored+=current.id==item.id and current.title=='explicitly merged' and current.notes=='other window' and current.revision>merged.revision
                idempotent+=again.get('already_restored',False)
                times['delete_restore_ms'].append((time.perf_counter()-start)*1000)
                deleted=await move_todo(item.id);await purge(deleted['recycle_id'])
            assert rejected==kept==restored==idempotent==100 and not todo_store.list('all') and not listing()
            assert all(not r['records'] for r in CoreStore().read('recycle.bin'))
            result={'scope':'single-process synthetic local SQLite; not cross-device or sustained load',
                    'samples':100,'stale_writes_rejected':rejected,'latest_content_preserved':kept,
                    'same_id_restore_correct':restored,'repeat_restore_idempotent':idempotent,
                    'remaining_live_todos':0,'remaining_deleted_entries':0,'model_calls':0,
                    'latency':{k:{'median':round(statistics.median(v),2),'p95':round(sorted(v)[94],2)} for k,v in times.items()}}
            (OUT/'metrics.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result))
        asyncio.run(evaluate())

if __name__=='__main__':main()
