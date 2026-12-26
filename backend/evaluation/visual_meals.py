"""Offline mock-vision scenarios and end-to-end local persistence timings."""
import json
from collections import Counter, defaultdict
from math import ceil
from statistics import median
from time import perf_counter
from unittest.mock import patch

from backend.tests.test_visual_meals import Visual, ORDER, BOTH, LABEL, SAVE, image, post, chat

def run():
    f=Visual()
    f.setUp()
    counts=Counter()
    durations=defaultdict(list)

    def check(kind,task,scopes):
        start=perf_counter()
        result=post(task)
        durations[kind].append(1000*(perf_counter()-start))
        assert result and result['scopes']==scopes and result['undoable']==bool(scopes), (kind,result)
        counts[kind]+=1
        return result

    try:
        for i in range(50):
            kcal=50+i
            for basis in ('每100克','每份（40g）'):
                name=f'原味燕麦{i}'+('片' if '份' in basis else '粉')
                for unit,energy in [('kJ',round(kcal*4.184,3)), ('千卡',kcal)]:
                    label=LABEL.replace('原味酸奶',name+unit).replace('每100克',basis).replace('418.4kJ',f'{energy}{unit}')
                    task=image(SAVE,label,'包装营养成分表')
                    result=check('label',task,['diet'])
                    assert f' {kcal} 千卡' in result['lines'][0]
                    assert ('每份' in result['lines'][0])==('份' in basis)
                    check('label_retry',image(SAVE,label,'营养成分表'),[])
                    chat.undo(task['id'])
            f.check(0,0)
            raw=ORDER.replace('1234567890',str(1234567890+i)).replace('￥7.00',f'￥{7+i}.00')
            for issue in ['未支付','已退款','已取消','[未转录完整]','实付金额：￥66.50','共5件']:
                check('blocked_order',image(BOTH,raw+'\n'+issue),[])
            for issue in ['每100ml','每100克 每份','净重100克','每份(3g)']:
                check('blocked_label',image(SAVE,label.replace(basis,issue),'包装营养表'),[])
            f.check(0,0)
            task=image(BOTH,raw)
            check('joint',task,['diet','ledger'])
            check('joint_retry',image(BOTH,raw),[])
            f.check(329,(7+i)*100)
            chat.undo(task['id'])
            f.check(0,0)
            counts['joint_undo']+=1
            grams=120+2*i
            with patch('backend.diet_ai.configured',return_value=True),patch('backend.llm.client.llm_client.chat',
                    return_value=json.dumps(dict(items=[dict(name='米饭',source=0,grams=grams,kcal100=500)]))) as model:
                task=image('午餐只吃了一半','记账500元','桌上一碗熟米饭',str(i))
                check('photo',task,['diet'])
                check('photo_retry',image('午餐','记账500元','桌上一碗熟米饭',str(i)),[])
                f.check(round(grams*.58,1),0)
                assert model.call_count==1
                chat.undo(task['id'])
        f.check(0,0)
        print(json.dumps(dict(counts=counts,total=sum(counts.values()))))
        times={key:[round(median(values),2),round(sorted(values)[ceil(.95*len(values))-1],2)]
               for key,values in durations.items()}
        print('milliseconds [median,p95]', json.dumps(times))
    finally:
        f.doCleanups()


if __name__=='__main__':
    run()
