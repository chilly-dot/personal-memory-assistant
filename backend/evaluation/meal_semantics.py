"""Offline, synthetic. Run with python -m backend.evaluation.meal_semantics. No external requests."""
import asyncio
from collections import Counter
from datetime import timedelta
import json
from statistics import median
from time import perf_counter
from unittest.mock import patch
from backend.tests.test_chat_records import ChatRecords,request,chat,diet,ledger


def cases():
    dishes=['一份南瓜，一份青菜，一份花菜','一碗米饭、两个鸡蛋','一份豆腐和一份西兰花','一杯牛奶，还有一根香蕉','一份土豆丝、半份水煮鱼']
    prices=['花了8r','付了12.5元','消费20块钱','支付9.99元','花了15R']
    amounts=[800,1250,2000,999,1500]
    for meal,key in zip(['早餐','午饭','晚上','加餐'],chat.LABEL):
        for j,(parts,price,cents) in enumerate(zip(dishes,prices,amounts)):
            kcal=400+j*37
            for qualifier in ['大概{}大卡','差不多{}千卡','{}大卡左右','估计{}kcal','总共约{}大卡','合计{}千卡','这顿大约{}大卡','{}千卡','加起来{}大卡','约莫{}卡路里']:
                yield 'total',f'我今天{meal}吃的食堂，{parts}，{qualifier.format(kcal)}，{price}',key,[kcal],cents
            for phrase,expected in [
                ('一份香辣鱿鱼330大卡，还有600g米饭',[330,696]),
                ('一份牛排大概250大卡，一杯牛奶120千卡',[250,120]),
                ('两份牛肉每份145大卡，100克米饭',[290,116]),
                ('一份鸡肉210大卡，一份花菜',[210,23]),
                ('200克豆腐，青菜约90千卡',[162,90])]:
                yield 'item',f'{meal}在学校食堂吃了{phrase}，{price}',key,expected,cents
            for template in ['明天{meal}打算吃{parts}','朋友{meal}吃了{parts}，{price}','{meal}吃了{parts}，大概多少大卡？','{meal}吃了{parts}，不要记录','如果{meal}吃了{parts}，{price}']:
                yield 'blocked',template.format(meal=meal,parts=parts,price=price),None,[],0
            for text,cost in [(f'{meal}{price}',cents),(f'{meal}在食堂{price}',cents),
                              (f'{meal}两个人一共花了40元，我付了{cents/100:g}元',cents),
                              (f'{meal}吃了一份南瓜，{price}',cents),
                              (f'{meal}吃了一份南瓜，花了30元，又付了{cents/100:g}元',0)]:
                yield 'money' if cost else 'blocked',text,key if cost and '南瓜' in text else None,[20] if cost and '南瓜' in text else [],cost


async def evaluate():
    test=ChatRecords()
    test.setUp()
    errors=[]
    stats=Counter(false_writes=0,repeat_failures=0)
    times=[]
    samples=list(cases())
    assert len(set(s[1] for s in samples))==len(samples)
    now=chat.local_now()-timedelta(days=len(samples))
    try:
        with patch('backend.diet_ai.configured',return_value=False),patch('backend.llm.client.llm_client.chat',side_effect=AssertionError('offline')):
            for i,(group,text,meal,energies,cents) in enumerate(samples):
                dt=now+timedelta(days=i)
                day=dt.date().isoformat()
                with patch.object(chat,'local_now',return_value=dt):
                    start=perf_counter()
                    receipt=await chat.handle(request(text))
                    times.append((perf_counter()-start)*1000)
                    with diet.diet_store.transaction() as db:
                        entries=diet.diet_store.rows(db,'diet_entries',status='active',day=day)
                        bills=[json.loads(v[0]) for v in db.execute("select body from records where collection=? and status='posted' and json_extract(body,'$.day')=?",(ledger.BOOK,day))]
                    stats[group]+=1
                    if bool(entries)==bool(meal) and all(e['meal']==meal for e in entries):stats['intent_ok']+=1
                    energy_ok=sorted(r['totals']['kcal'] for r in entries)==sorted(energies)
                    if group=='total':
                        energy_ok=energy_ok and entries[0]['food']['name']=='整餐' and ' · ' in entries[0]['notes']
                    if energies and energy_ok:stats['kcal_ok']+=1
                    if energies:stats['kcal_cases']+=1
                    amount_ok=len(bills)==int(bool(cents)) and all(round(float(b['amount'])*100)==cents and b['kind']=='expense' for b in bills)
                    if cents:stats['amount_cases']+=1
                    if cents and amount_ok:stats['amount_ok']+=1
                    if group=='blocked' and (bills or entries):stats['false_writes']+=1
                    if not (amount_ok and energy_ok and all(e['meal']==meal for e in entries)):
                        errors.append([text,str(receipt)[:180]])
                    if group in ('total','item') and i%3==0 and entries:
                        again=await chat.handle(request(text))
                        stats['repeat_probes']+=1
                        if not again or again.get('entries')!=[] or again.get('ledger') or '跳过' not in str(again):
                            stats['repeat_failures']+=1
                if i%50==49:print('completed',i+1,'errors',len(errors),flush=True)
    finally:
        test.doCleanups()
    print(json.dumps(dict(n=len(times),counts=stats,p50_ms=round(median(times),1),
                          p95_ms=round(sorted(times)[int(.95*len(times))-1],1),errors=len(errors),examples=errors[:6]),ensure_ascii=False))
    return int(bool(errors or stats['repeat_failures']))


if __name__=='__main__':
    raise SystemExit(asyncio.run(evaluate()))
