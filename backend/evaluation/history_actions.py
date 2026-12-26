"""Offline benchmark for calendar-based actions, using temporary account storage."""
import json
from collections import Counter,defaultdict
from datetime import timedelta
from statistics import median
from time import perf_counter
from unittest.mock import patch

from backend.tests.test_chat_history_actions import (
    History,chat,post,request,payment,legacy_pair,ledger,diet,DELETE,CONFIRM,
)


def run(n=100):
    fixture=History()
    fixture.setUp()
    timing=defaultdict(list)
    checks=Counter()
    now=chat.local_now()
    def send(action,task):
        start=perf_counter()
        result=post(task)
        timing[action].append(1000*(perf_counter()-start))
        return result
    try:
        store=chat.CoreStore()
        for i in range(n):
            dt=now-timedelta(days=n-1-i)
            day=str(dt.date())
            with patch.object(chat,'local_now',return_value=dt):
                bill=payment(day)
                other=payment(day,'另一家店')
                stamp=[day,dt.strftime('%Y年%m月%d日'),dt.strftime('%m月%d号'),'今天'][i%4]
                value=28+i%10
                command=request(f'{stamp}中午米村拌饭那笔钱改成{value}元')
                result=send('edit',command)
                assert result['undoable'] and result['ledger']['id']==bill['id'],(i,result)
                assert ledger.find(store,bill['id'])['amount']==f'{value}.00'
                assert ledger.find(store,other['id'])==other
                checks['correct_merchant']+=1
                chat.undo(command['id'])
                assert ledger.find(store,bill['id'])['amount']=='26.00'
                checks['bill_undo']+=1

                food=['一份鸡胸肉','一个鸡蛋','一碗米饭','100克鸡胸肉'][i%4]
                energy=[247.5,77.5,174,165][i%4]
                meal=request(f'{stamp}晚餐少记了{food}')
                added=send('add',meal)
                assert added['undoable'],(i,added)
                duplicate=post(request(f'{day}晚饭补记{food}'))
                assert not duplicate['undoable'] and '跳过' in str(duplicate),(i,duplicate)
                summary=diet.diet_store.summary(day)
                assert len(summary['entries'])==1 and summary['meals']['dinner']['kcal']==energy
                checks['supplement_once']+=1

                a,b=legacy_pair(day)
                preview=request(DELETE)
                result=send('preview',preview)
                assert not result['undoable'] and result.get('duplicate_review')
                assert ledger.find(store,a['id'])==a and ledger.find(store,b['id'])==b
                checks['preview_unchanged']+=1
                yes=request(CONFIRM,preview)
                removed=send('delete',yes)
                assert removed['undoable'] and removed['ledger']['id']==b['id']
                assert ledger.find(store,b['id'])['status']=='deleted' and ledger.find(store,a['id'])==a
                assert not post(request(CONFIRM,preview))['undoable']
                checks['confirmed_once']+=1
                chat.undo(yes['id'])
                assert ledger.find(store,b['id'])['status']=='posted'
                assert diet.diet_store.summary(day)['totals']['kcal']==energy
                checks['restored']+=1
                # Leave every fourth day blank so a 7-day mean cannot be calculated with a fixed denominator.
                if i%4==0:chat.undo(meal['id'])
                energies=[[247.5,77.5,174,165][k%4] for k in range(max(0,i-6),i+1) if k%4]
                report=send('week',request('最近一周我的饮食有什么问题？'))
                assert not report['undoable']
                if energies:
                    assert f'{len(energies)}/7' in str(report) and f'{sum(energies)/len(energies):.1f} 千卡' in str(report),report
                else:assert '暂无' in str(report)
                checks['week']+=1
                if i%20==19:print('completed',i+1,flush=True)
        times={k:{'median_ms':round(median(v),1),'p95_ms':round(sorted(v)[int(.95*n)-1],1)}
               for k,v in timing.items()}
        print(json.dumps({'days':n,'checks':checks,'time':times}))
    finally:
        fixture.doCleanups()


if __name__=='__main__':
    run()
