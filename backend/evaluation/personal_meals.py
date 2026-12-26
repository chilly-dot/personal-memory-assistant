"""Reproducible offline evaluation of scoped meal recall and explicit overrides."""
import asyncio
import json
from collections import Counter,defaultdict
from datetime import timedelta
from statistics import median
from time import perf_counter
from unittest.mock import patch

from backend import diet_chat
from backend.tests.test_diet_personal import Personal,chat,diet,post,request

DISHES=('照烧鸡腿肉','香辣鱿鱼','番茄炒蛋','葱爆牛肉','红烧排骨','鱼香茄子','清蒸鲈鱼','宫保鸡丁',
        '烤鳕鱼','木耳炒肉','麻婆豆腐','虾仁炒蛋','肉末蒸蛋','椒盐虾','香菇滑鸡','回锅肉',
        '香辣牛柳','蚝油生菜','炖牛腩','照烧豆腐')
SHOPS=('米村拌饭','老乡鸡','食堂')


def run():
    fixture=Personal()
    fixture.setUp()
    checks=Counter()
    elapsed=defaultdict(list)
    def sample(label,start):elapsed[label].append(1000*(perf_counter()-start))
    def inspect(text,meal,brand,expected):
        start=perf_counter()
        try:
            items,_,_=asyncio.run(diet_chat.parse(text,'lunch','',False,day=fixture.day,report=text))
        except ValueError as e:
            assert expected is None and '配置文字模型' in str(e),(text,e)
            checks['no_transfer']+=1
            return
        assert expected and len(items)==1,(text,items)
        slot,item=items[0]
        assert (slot,item.restaurant)==(meal,brand),(text,slot,item)
        assert (item.name,item.amount,item.kcal,item.personal)==expected,(text,item,expected)
        checks['personal' if item.personal else 'explicit']+=1
        sample('parse',start)
    try:
        for j,brand in enumerate(SHOPS):
            for i,name in enumerate(DISHES):
                basis=180+13*i+55*j
                for ago in (5,3,1):
                    fixture.seed(ago,f'午餐在{brand}吃了一份{name}{basis}大卡')
        for j,brand in enumerate(SHOPS):
            for i,name in enumerate(DISHES):
                basis=180+13*i+55*j
                for count,template in [(1,'中午在{}吃了一份{}'),(2,'午餐{}，两份{}'),(1,'午饭去{}点了{}'),
                                       (.5,'今天中午在{}吃了半份{}'),(1,'午饭{}一份{}'),(3,'午餐在{}吃了3份{}'),
                                       (1,'午饭在{}，{}'),(1,'中午吃的{}，一份{}'),(2,'午饭{}点了两份{}'),
                                       (1,'午餐{}，吃了{}，记一下')]:
                    inspect(template.format(brand,name),'lunch',brand,(name,count,basis,True))
                for k in (1,2):
                    inspect(f'午餐{brand}，{k}份{name}420大卡','lunch',brand,(name,k,420/k,False))
                for text in (f'晚餐{brand}一份{name}',f'午餐{brand}一碗{name}',f'午餐{brand}100克{name}',
                             f'午餐在沙县小吃吃了一份{name}',f'午餐{brand}一份{name}加辣版'):
                    inspect(text,None,None,None)
                start=perf_counter()
                task,result=fixture.seed(0,f'午餐在{brand}吃了两份{name}')
                sample('record',start)
                assert '个人历史估算' in str(result['lines'])
                assert fixture.summary()['totals']['kcal']==basis*2
                assert not post(request(f'中午{brand}，两份{name}'))['undoable']
                chat.undo(task['id'])
                assert not fixture.summary()['entries']
                checks['persist_retry_undo']+=1
            print('completed',brand,flush=True)
        assert checks==dict(personal=600,explicit=120,no_transfer=300,persist_retry_undo=60)
        timing={label:dict(p50_ms=round(median(v),1),p95_ms=round(sorted(v)[int(len(v)*.95)-1],1)) for label,v in elapsed.items()}
        print(json.dumps(dict(checks=checks,timing=timing)))
    finally:
        fixture.doCleanups()


if __name__=='__main__':
    run()
