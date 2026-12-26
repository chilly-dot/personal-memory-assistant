"""Deterministic local end-to-end checks. No external model, no user records."""
import json
from datetime import timedelta
from statistics import median
from time import perf_counter
from unittest.mock import patch
from backend.tests.test_chat_corrections import Corrections,MEAL,chat,request,post,follow,ledger


def run(n=100):
    test=Corrections()
    test.setUp()
    elapsed=[]
    now=chat.local_now()
    checks=dict(changed=0,ambiguous=0,clarified=0,repeat=0,stale=0,guard=0,undo=0)
    try:
        for i in range(n):
            with patch.object(chat,'local_now',return_value=now-timedelta(days=i)):
                day=test.day=chat.local_now().date().isoformat()
                original=request(MEAL)
                prior=post(original)
                receipt=prior['ledger']['id']
                def verify(kcal,price):
                    summary=test.summary()
                    assert len(summary['entries'])==1 and summary['totals']['kcal']==kcal
                    assert '南瓜' in summary['entries'][0]['notes']
                    rows=[r for r in ledger.summary(day[:7])['entries'] if r['day']==day and r['status']=='posted']
                    assert len(rows)==1 and rows[0]['id']==receipt and rows[0]['amount']==price
                verify(400,'8.00')
                k=300+i
                p=f'{10+i/10:.2f}'
                case=[f'刚才晚餐记错了，实际是{k}大卡，花了{p}块钱',
                      f'这顿的热量改成{k}千卡，实付{p}元',
                      f'今天晚饭更正为{k}kcal，花了{p}R',
                      f'更正一下晚餐，合计{k}大卡，金额{p}元',
                      f'刚刚说错了，晚餐改为{k}千卡，支付{p}元'][i%5]
                t=request(case,original)
                start=perf_counter()
                result=post(t)
                elapsed.append(1000*(perf_counter()-start))
                assert result['undoable'] and result.get('correction'),(i,case,result)
                verify(k,p)
                checks['changed']+=1
                assert post(t)['entries']==result['entries']
                replay=post(follow(case,t,original))
                assert not replay['undoable'] and '数值相同' in str(replay)
                checks['repeat']+=1
                assert not post(request('晚餐更正为600大卡，实付30元',original))['undoable']
                checks['stale']+=1
                guard=['不要把晚餐改成450大卡','如果晚餐改成500大卡','朋友的晚餐记错了，改为800大卡',
                       '晚餐改为380或490大卡','昨天晚餐改为350大卡','晚餐实付改成0元',
                       '晚餐改成-300大卡','能把晚餐改成350大卡吗？','晚餐改成600大卡，实付12元或13元',
                       '晚餐改为300大卡，实付100美元'][i%10]
                assert not (post(request(guard,t)) or {}).get('undoable'),guard
                verify(k,p)
                checks['guard']+=1
                chat.undo(t['id'])
                verify(400,'8.00')
                checks['undo']+=1
                multi=request('早餐一个鸡蛋，午餐一碗米饭')
                post(multi)
                snapshot=test.summary()['entries']
                question=request('刚才记错了，改成330大卡',multi)
                assert post(question).get('clarification') and test.summary()['entries']==snapshot
                checks['ambiguous']+=1
                answer=request('午餐' if i%2 else '第2条',question)
                assert post(answer)['undoable']
                meals=test.summary()['meals']
                assert meals['lunch']['kcal']==330 and meals['breakfast']['kcal']==77.5
                checks['clarified']+=1
                if i%20==19:print('completed',i+1,flush=True)
        print(json.dumps(dict(n=n,checks=checks,p50_ms=round(median(elapsed),1),
                              p95_ms=round(sorted(elapsed)[int(.95*n)-1],1))))
    finally:
        test.doCleanups()


if __name__=='__main__':
    run()
