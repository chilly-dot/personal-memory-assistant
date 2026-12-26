"""Offline correction benchmark. Uses temporary accounts and synthetic meals only."""
import csv
import io
import json
from datetime import date,timedelta
from statistics import median
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from backend import diet_backup, diet_reconcile
from backend.tests.test_chat_records import ChatRecords,chat,diet,ledger,post,request


def run(n=100):
    test=ChatRecords()
    test.setUp()
    elapsed=[]
    blocked=duplicates=undo_count=0
    cases=[]
    try:
        with patch('backend.diet_ai.configured',return_value=False),patch('backend.llm.client.llm_client.chat',side_effect=AssertionError('offline')):
            for i in range(n):
                day=date.today()-timedelta(days=i)
                meal=list(chat.LABEL)[i%4]
                kcal=400+3*i
                label=['大概','差不多','大约','约','估计'][i%5]
                names=['pumpkin','greens','cauliflower'] if i%3==0 else ['rice','egg']
                items=[diet.ChatPortion(food_id='ref:'+name,amount=1,unit='serving' if name in ('pumpkin','greens','cauliflower') else 'g',restaurant='食堂') for name in names]
                for item in items:
                    if item.unit=='g':item.amount=100
                items.append(diet.ChatPortion(name=label,amount=1,unit='serving',kcal=kcal,restaurant='食堂',declared=True))
                draft=diet.diet_store.make_draft(diet.DraftInput(day=day,meal=meal,items=items),origin='ai')
                entries=diet.diet_store.confirm(draft['id'],1)['entries']
                old=diet.totals(entries)['kcal']
                entry=ledger.create(ledger.Create(day=str(day),merchant='食堂',category='餐饮',amount=str(8+i%17),token=uuid4().hex))
                data=dict(day=day,meal=meal,entries=[dict(id=r['id'],revision=r['revision']) for r in entries],scope='meal',kcal=kcal)
                cases.append((day,meal,kcal,old,entry,data))
            review=test.pc.get('/api/diet/review').json()['items']
            assert len(review)==n and all(r['repair'] for r in review)
            for day,meal,kcal,old,entry,data in cases:
                req=diet_reconcile.Correction(**data)
                start=perf_counter()
                changed=diet_reconcile.correct(req)
                elapsed.append(1000*(perf_counter()-start))
                assert changed['before_kcal']==old and changed['after_kcal']==kcal
                try:diet_reconcile.correct(req)
                except diet.DietError as exc:
                    assert exc.status==409
                    blocked+=1
                result=diet.diet_store.summary(day)
                assert result['totals']['kcal']==result['meals'][meal]['kcal']==kcal
                assert not result['deleted_entries'] and len(result['entries'])==1
                parts='菜花、小白菜、南瓜' if '南瓜' in result['entries'][0]['notes'] else '鸡蛋和白米饭'
                dt=chat.local_now().replace(year=day.year,month=day.month,day=day.day)
                with patch.object(chat,'local_now',return_value=dt):
                    msg=post(request(f'{chat.LABEL[meal]}在食堂吃了{parts}，合计约{kcal}大卡，付了{entry["amount"]}元'))
                    assert not msg['undoable'] and '跳过' in str(msg) and '未重复保存' in str(msg),msg
                    duplicates+=1
            assert not test.pc.get('/api/diet/review').json()['items']
            trends=[]
            for offset in range(0,n,90):
                end=date.today()-timedelta(days=offset)
                trends.extend(test.pc.get(f'/api/diet/trends?end={end}&days={min(n-offset,90)}').json()['points'])
            exported=test.pc.get(f'/api/diet/export.csv?days={n}').content.decode('utf-8-sig')
            rows=list(csv.DictReader(io.StringIO(exported)))
            expected={str(d):k for d,_,k,_,_,_ in cases}
            assert {x['day']:x['kcal'] for x in trends}==expected
            assert len(rows)==n and {r['日期']:float(r['千卡']) for r in rows}==expected
            data,size=diet_backup.export_bytes()
            with diet.diet_store.transaction() as db:diet_backup.restore(db,diet_backup.validate(data),'replace')
            for day,meal,kcal,old,entry,original in cases:
                row=diet.diet_store.summary(day)['entries'][0]
                assert row['totals']['kcal']==kcal
                diet_reconcile.undo(row['id'],row['revision'])
                result=diet.diet_store.summary(day)
                assert result['totals']['kcal']==old
                assert {r['id'] for r in result['entries']}=={r['id'] for r in original['entries']}
                assert ledger.find(chat.CoreStore(),entry['id'])==entry
                undo_count+=1
            diet_backup.validate(diet_backup.export_bytes()[0])
            assert blocked==duplicates==undo_count==n
            print(json.dumps(dict(history=len(review),correct=len(elapsed),stale_blocked=blocked,rephrased_skipped=duplicates,
                trend=len(trends),csv=len(rows),backup_restore_undo=undo_count,bill_unchanged=undo_count,
                p50_ms=round(median(elapsed),1),p95_ms=round(sorted(elapsed)[int(.95*n)-1],1))))
    finally:
        test.doCleanups()


if __name__=='__main__':
    run()
