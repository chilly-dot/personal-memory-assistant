"""Calendar-scoped chat actions. Query the active account, never infer row IDs from prose."""
import asyncio
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException

from . import chat_corrections as fixes, chat_records as chat, plugins, chat_nutrition
from .persistence.core_store import CoreStore
from .todos import LOCAL_TZ


DATE = re.compile(r'(?<!\d)(?:20\d{2}[-/]\d{1,2}[-/]\d{1,2}|(?:20\d{2}年)?\d{1,2}月\d{1,2}[日号]|'
                  r'(?:上上|上|本|这)?(?:周|星期)[一二三四五六日天]|今天|今日|昨天|昨日|前天|大前天|昨晚|昨早)(?!\d)')
WEEK = re.compile(r'(?:请|帮我|请帮我)?(?:看看|分析一下|分析|总结一下|总结|回顾一下|回顾|查看|复盘一下|复盘)?'
                  r'(?:我|我的)?(上周|最近一周|近一周|最近七天|近七天|近7天|最近7天|过去一周|过去7天)'
                  r'(?:我的|我|的)?(?:饮食|吃饭|膳食|记餐)(?:记录|情况)?(?:怎么样|有什么问题|如何|总结|回顾|分析|复盘|报告|统计)?[吗呢？?。！!]*')
ADD = re.compile(r'(?:少记|漏记|忘记记录|忘了记|补记|补录|补上)(?:了|一下)?')
DELETE = re.compile(r'删除|删掉|删去|移除|去掉')
DUP = re.compile(r'重复|记重|多记')
CONFIRM = re.compile(r'确认(?:删除|移除)重复支出[。！!]?')
EXPENSE = re.compile(r'那一?笔(?:餐费|饭钱|支出|账单|费用|钱)?|这笔(?:支出|账单|钱)?')
REJECT = re.compile(r'不想|不要|不应|不改|别|暂不|先不|没有|没吃|还没|不要|计划|可能|还是|或者|假设|取消|[？?吗]|不确定|暂缓|[“”「」"\x60]')
SLOT = {'昨晚':'dinner','昨早':'breakfast'}
LOOKUP = re.compile(r'(?:请|帮我|请帮我)?(?:查一下|查看|看看|查询|查查)?(?:我的|我)?'
                    r'(?:早餐|早饭|早上|午餐|午饭|中午|晚餐|晚饭|晚上|加餐|夜宵|宵夜)?(?:我的|我|的)?'
                    r'(?:(?:饮食记录|记录|餐食|吃了什么|吃的什么|吃了啥|吃了哪些|热量多少|多少大卡)'
                    r'(?:[，,、 ]?(?:花了多少钱|花了多少|支出多少))?|花了多少钱|花了多少|支出多少|餐费多少)[。？?]*')


def route(text):
    if chat_nutrition.BALANCE.fullmatch(text):return 'balance'
    if chat_nutrition.ERROR.fullmatch(text):return 'calibration'
    if WEEK.fullmatch(text):return 'week'
    if CONFIRM.fullmatch(text):return 'confirm'
    if not DATE.search(text):return
    if LOOKUP.fullmatch(DATE.sub('',text)):return 'lookup'
    if DELETE.search(text) and DUP.search(text):return 'duplicate'
    if ADD.search(text):return 'add'
    if (fixes.CUE.search(text) or fixes.OLD_NEW.search(text)) and fixes.VALUE.search(text):
        # Preserve the recent-receipt guard for explicit references to the last turn.
        if not re.search('刚才|刚刚|上一顿|上一餐',text):return 'edit'


def allowed(text,action):
    if action in ('week','confirm','lookup','balance','calibration'):return True
    clean=DATE.sub('',text)
    if action=='duplicate':clean=DELETE.sub('',clean)
    return not (REJECT.search(clean) or chat.BLOCK.search(clean.replace('应该是','应是')))


def calendar_day(token,today):
    relative={'今天':0,'今日':0,'昨天':1,'昨日':1,'昨晚':1,'昨早':1,'前天':2,'大前天':3}
    if token in relative:return today-timedelta(days=relative[token])
    if '周' in token or '星期' in token:
        weekday='一二三四五六日'.index(token[-1].replace('天','日'))
        weeks=2 if token.startswith('上上') else int(token.startswith('上'))
        return today+timedelta(days=weekday-today.weekday()-7*weeks)
    parts=list(map(int,re.findall(r'\d+',token)))
    try:
        if len(parts)==2:
            if tuple(parts)>(today.month,today.day):parts.insert(0,today.year-1)
            else:parts.insert(0,today.year)
        return date(*parts)
    except ValueError:
        raise ValueError('日期无效，请用年、月、日说明要核对的日期。') from None


def target(text,now):
    dates=DATE.findall(text)
    if len(dates)!=1:raise ValueError('请一次只指定一天的记录。')
    day=calendar_day(dates[0],now.date())
    if day>now.date():raise ValueError('只支持核对今天及以前的记录。')
    clean=DATE.sub('',text)
    slots={chat.MEALS[m[0]] for m in chat.MARK.finditer(clean)}
    if dates[0] in SLOT:slots.add(SLOT[dates[0]])
    if len(slots)>1:raise ValueError('请一次只指定一餐。')
    return str(day),next(iter(slots),''),clean


def authorized(*scopes):
    if not set(scopes)<=set(plugins.agent_plugins()):
        raise ValueError('请先启用并授权本次操作需要的插件。')


def weekly(db,text,today):
    authorized('diet')
    end=today-timedelta(days=today.weekday()+1) if WEEK.fullmatch(text)[1]=='上周' else today
    start=end-timedelta(days=6)
    diet=chat.module('diet')
    rows=diet.diet_store.rows(db,'diet_entries',status='active',start=start,end=end,limit=50000)
    lines=[f'饮食回顾 · {start} 至 {end}']
    # Saved day types reflect the user's plan. They are not workout logs.
    weights=sorted(diet.diet_store.rows(db,'diet_weights',start=start,end=end),key=lambda r:r['day'])
    if weights:
        last=weights[-1]['weight_kg']
        weight_line=f"体重实测 {len(weights)} 天，最近 {last:g} kg"
        if len(weights)>=2:
            weight_line+=f"，与这段时间首次实测相比 {last-weights[0]['weight_kg']:+.1f} kg"
        lines.append(weight_line+'。未测日期不补值。')
    if not rows:
        lines.append('这七天暂无已确认的餐食记录。')
        return dict(lines=lines,undoable=False,scopes=[])
    totals=defaultdict(float)
    meals=defaultdict(set)
    estimates=0
    for row in rows:
        totals[row['day']]+=row['totals']['kcal']
        meals[row['meal']].add(row['day'])
        estimates+=int(diet.source_info(row)['approximate'])
    recorded=len(totals)
    total=sum(totals.values())
    lines.append(f'有记录 {recorded}/7 天，合计 {total:g} 千卡，记录日平均 {total/recorded:.1f} 千卡。')
    lines.append(' · '.join(f'{chat.LABEL[k]} {len(meals[k])} 天' for k in chat.LABEL))
    plans=diet.diet_store.rows(db,'diet_days',start=start,end=end)
    days={p['day']:p for p in plans if p['day'] in totals}
    if any(p['kind']=='training' or p.get('profile_revision') for p in days.values()):
        comparison=[]
        for kind,label in [('training','训练日'),('rest','休息日')]:
            values=[totals[d] for d,p in days.items() if p['kind']==kind]
            if values:comparison.append(f'{label} {len(values)} 天，日均记录 {sum(values)/len(values):.1f} 千卡')
        lines.append('；'.join(comparison)+'。按保存的日型统计，不代表已完成训练。')
    frequency=defaultdict(set)
    for row in rows:
        if diet.meal_detail(row) is None:
            food=row['food']
            frequency[food['brand'],food['name']].add(row['day'])
    if frequency:
        popular=max(frequency,key=lambda k:len(frequency[k]))
        if len(frequency[popular])>=2:
            lines.append(f"常吃菜品 · {display(' '.join(popular))}，共 {len(frequency[popular])} 天。")
    low=min(totals,key=totals.get)
    high=max(totals,key=totals.get)
    if totals[high]!=totals[low]:
        lines.append(f'记录最高 {high}（{totals[high]:g} 千卡），最低 {low}（{totals[low]:g} 千卡）。')
    if recorded<7:lines.append(f'有 {7-recorded} 天完全没有记录，未按零摄入计算。')
    least=min(('breakfast','lunch','dinner'),key=lambda k:len(meals[k]))
    if len(meals[least])<recorded:
        lines.append(f'{chat.LABEL[least]}记录较少，可以先检查是否有漏记。')
    if estimates:lines.append(f'有 {estimates} 条记录含估算值，可优先核对份量。')
    lines.append('这里只统计已记录的内容，不能据此判断实际摄入是否充足。')
    return dict(lines=lines,undoable=False,scopes=[])


def bills(db,day):
    ledger=chat.module('api.ledger')
    rows=db.execute("""SELECT body FROM records WHERE collection=? AND status='posted'
                       AND json_extract(body,'$.day')=? AND json_extract(body,'$.kind')='expense'
                       ORDER BY position""",(ledger.BOOK,day))
    return [json.loads(row[0]) for row in rows]


def display(value):
    return re.sub(r'[\r\n\[\]<>*_\x60\\]',' ',value).strip()[:65]


def lookup(db,text,now):
    day,meal,clean=target(text,now)
    money=bool(re.search('花了|支出|餐费',clean))
    food=not money or bool(re.search('吃|餐食|热量|大卡|记录',clean))
    authorized(*(pid for pid,needed in [('diet',food),('ledger',money)] if needed))
    lines=[day+' · '+chat.LABEL.get(meal,'全天')+'记录']
    if food:
        diet=chat.module('diet')
        rows=[r for r in diet.diet_store.rows(db,'diet_entries',day=day,status='active')
              if not meal or r['meal']==meal]
        for key,label in chat.LABEL.items():
            group=[r for r in rows if r['meal']==key]
            if group:
                dishes='、'.join(display(diet.meal_detail(r) or r['food']['name']) for r in group[:10])
                lines.append(f"{label} · {dishes}{'等' if len(group)>10 else ''} · {diet.totals(group)['kcal']:g} 千卡")
        if not rows:lines.append('未找到已确认的饮食记录。')
    if money:
        ledger=chat.module('api.ledger')
        payments=[r for r in bills(db,day) if r['category']=='餐饮' and
                  (not meal or ledger.merchant_parts(r)[1]==meal)]
        if payments:
            total=sum(Decimal(r['amount']) for r in payments)
            lines.append(f'已入账餐饮支出 {len(payments)} 笔，共 {total:.2f} 元。')
        else:lines.append('未找到对应的已入账餐饮支出。')
    return dict(lines=lines,undoable=False,scopes=[])


def duplicate_groups(db,day,meal):
    ledger=chat.module('api.ledger')
    groups=defaultdict(list)
    for row in bills(db,day):
        name,slot=ledger.merchant_parts(row)
        if slot!=meal or row['category']!='餐饮' or row.get('confirmed_separate'):continue
        groups[name,row['amount']].append(row)
    return [sorted(group,key=lambda r:r['created']) for group in groups.values() if len(group)>1]


def preview_duplicate(db,text,now):
    authorized('ledger')
    day,meal,clean=target(text,now)
    rest=chat.MARK.sub('',DELETE.sub('',EXPENSE.sub('',clean)))
    if not meal or not re.fullmatch(r'(?:重复|记录|记重|多记|餐费|饭钱|支出|账单|一笔|那笔|的|帮我|请|把|里|了|[，,。！!\s])+',rest):
        raise ValueError('请指定日期和餐次，例如“把今天重复记录的那笔早餐支出删掉”。')
    groups=duplicate_groups(db,day,meal)
    if not groups:return chat.notice('没有找到符合条件的重复餐饮支出，未删除任何记录。')
    if len(groups)!=1 or len(groups[0])!=2:
        return chat.notice('有多笔疑似重复的支出，无法唯一确定，请在智能记账中逐笔核对。')
    pair=groups[0]
    title=day+' · '+chat.LABEL[meal]
    lines=[title+'有两笔相似支出，尚未删除。']
    for label,row in zip(('保留','拟移除'),pair):
        stamp=datetime.fromtimestamp(row['created']/1000,LOCAL_TZ).strftime('%m-%d %H:%M:%S')
        lines.append(f"{label} · {display(row['merchant'])} {row['amount']} 元 · {row['origin']}录入于 {stamp}")
    lines.append('如果确实重复，请在 10 分钟内直接回复“确认删除重复支出”。仅移除后一笔，不改变饮食，可撤销。')
    return dict(lines=lines,entries=[],ledger=None,scopes=[],undoable=False,
                duplicate_review=dict(time=now.timestamp(),day=day,meal=meal,refs=list(map(fixes.ref,pair))))


def confirm_duplicate(db,task,now):
    authorized('ledger')
    recent=task.get('recent_task_results',[])
    prior=chat._fetch(db,recent[0]['task_id']) if recent else None
    review=(prior or {}).get('duplicate_review')
    if not review or review.get('used') or not 0<=now.timestamp()-review['time']<=600:
        raise ValueError('没有有效的重复支出核对请求，请重新检查。')
    groups=duplicate_groups(db,review['day'],review['meal'])
    if len(groups)!=1 or list(map(fixes.ref,groups[0]))!=review['refs']:raise ValueError(fixes.CONFLICT)
    keep,remove=groups[0]
    ledger=chat.module('api.ledger')
    row=ledger.change_status(remove['id'],'delete',ledger.Revision(revision=remove['revision']))
    review['used']=True
    prior.pop('undone',None)
    db.execute('UPDATE chat_postings SET payload=? WHERE task=?',(json.dumps(prior,ensure_ascii=False),recent[0]['task_id']))
    return dict(lines=[f"已移除 {row['day']} {chat.LABEL[review['meal']]}重复支出 {row['amount']} 元，保留另一笔。饮食未改变。"],
                entries=[],ledger=fixes.ref(row),retained=fixes.ref(keep),scopes=['ledger'],undoable=True,duplicate_removed=True)


def restore_duplicate(saved):
    ledger=chat.module('api.ledger')
    store=CoreStore()
    kept,deleted=[ledger.checked(store,x['id'],x['revision']) for x in (saved['retained'],saved['ledger'])]
    if kept['status']!='posted' or deleted['status']!='deleted' or deleted.get('previous')!='posted':
        raise HTTPException(409,fixes.CONFLICT)
    # Restore just the verified pre-delete pair. Normal undo rejects intentional duplicates.
    if set(ledger.possible_duplicates([kept,{**deleted,'status':'posted'}]))!={kept['id'],deleted['id']}:
        raise HTTPException(409,fixes.CONFLICT)
    deleted.update(status=deleted.pop('previous'),revision=deleted['revision']+1)
    ledger._put(store,ledger.BOOK,deleted)


def parent_receipt(db,bill,rows):
    """Only associate the same IDs. Never infer a joint purchase from totals or timing."""
    refs={r['id'] for r in rows}
    # A manual bill may have been corrected in chat. Match by immutable record ID.
    if bill:
        sql="""SELECT task,payload FROM chat_postings WHERE undone=0 AND
               (json_extract(payload,'$.ledger.id')=? OR json_extract(payload,'$.context.ledger.id')=?)
               ORDER BY rowid DESC"""
        receipts=db.execute(sql,(bill['id'],bill['id']))
    else:
        # Limit JSON decoding to receipts mentioning this particular entry.
        receipts=db.execute("""SELECT task,payload FROM chat_postings WHERE undone=0 AND
                            (instr(payload,?)>0) ORDER BY rowid DESC""",(rows[0]['id'],))
    for identity,payload in receipts:
        receipt=json.loads(payload)
        if not receipt.get('undoable') or receipt.get('duplicate_removed'):continue
        context=receipt.get('context',receipt)
        if refs<={r['id'] for r in context.get('entries',[])}:
            return identity,receipt.get('root',identity)
    return '',None


def candidates(db,text,now,task_id):
    day,meal,clean=target(text,now)
    if not meal:raise ValueError('请指明日期和餐次，例如“昨天午餐实付改为28元”。')
    req=fixes.parse(EXPENSE.sub('',clean),now,allow_name=True)
    keyword=req.pop('name').removeprefix('在').strip('的 ')
    req.update(day=day,meal=meal,name='',latest=False,history=True)
    if not req['price'] and not req['kcal']:raise ValueError('请补充要更正的数值和单位。')
    authorized(*(pid for key,pid in [('price','ledger'),('kcal','diet')] if req[key]))
    groups=defaultdict(list)
    matching_bills=[]
    if req['price']:
        ledger=chat.module('api.ledger')
        for row in bills(db,day):
            merchant,slot=ledger.merchant_parts(row)
            if slot!=meal or row['category']!='餐饮':continue
            if keyword and keyword.casefold() not in (merchant,row['merchant'].casefold()):continue
            if 'price' in req['expected'] and Decimal(req['expected']['price'])!=Decimal(row['amount']):continue
            matching_bills.append(row)
    else:matching_bills=[None]
    if req['kcal']:
        diet=chat.module('diet')
        for row in diet.diet_store.rows(db,'diet_entries',day=day,status='active'):
            if row['meal']!=meal:continue
            food=row['food']
            if keyword and not req['price'] and diet.normalized(keyword) not in {
                    diet.normalized(x) for x in [*chat.aliases(food),food.get('brand','')] if x}:continue
            groups[row.get('draft_id') or row['id']].append(row)
    else:groups['payment']=[]
    contexts=[]
    if len(matching_bills)*len(groups)>64:raise ValueError('该餐记录较多，请用商家或菜名缩小范围。')
    for bill in matching_bills:
        for rows in groups.values():
            parent,root=parent_receipt(db,bill,rows)
            if bill and rows and not parent:continue
            if 'kcal' in req['expected'] and Decimal(str(diet.totals(rows)['kcal']))!=Decimal(req['expected']['kcal']):continue
            contexts.append(dict(root=root or task_id,parent=parent,entries=list(map(fixes.ref,rows)),
                                 ledger=fixes.ref(bill) if bill else None,payment_slot=meal))
    if not contexts:
        raise ValueError(f'{day} {chat.LABEL[meal]}未找到相符的原记录或关联凭据，请核对日期、商家和原数值。')
    if len(contexts)>9:raise ValueError('候选记录较多，请补充商家、菜名或原数值。')
    return req,contexts


async def supplement(task,text,now):
    day,meal,clean=target(text,now)
    if not meal or len(ADD.findall(clean))!=1:
        raise ValueError('请一次补记一餐，注明日期、餐次、食物及份量。')
    body=ADD.sub('',chat.MARK.sub('',clean))
    body=re.sub(r'^(?:请|帮我|把|我|的|给|还|吃了|喝了|[，,：:\s])+','',body).strip('。！! ')
    if (not body or not (chat.QTY.search(body) or fixes.VALUE.search(body)) or
        chat.PAY.search(body) or chat.PRICE.search(body) or re.search(r'转账|支出|收入|账单|[￥¥]|删|改|[负\-]|假如|不|别|取消|又|另加|再加|再吃|再喝|多吃|多喝',body)):
        raise ValueError('请只说明漏记的食物和份量，例如“上周五晚餐少记了一份鸡胸肉”。')
    authorized('diet')
    parser=chat.module('diet_chat')
    items,_,pending=await parser.parse(body,meal,'',False,day=day)
    if pending or not items or any(slot!=meal for slot,_ in items):
        raise ValueError('未能确定漏记的食物和餐次，请补充菜名与份量。')
    # Reuse the regular posting transaction, duplicate checks and undo receipt.
    return await asyncio.to_thread(chat.commit,task,day,items,None,False,None)


def transact(task,text,now,action):
    if action=='edit':return fixes.run(task,now,historical=True)
    with CoreStore().transaction() as db,plugins.LOCK:
        existing=chat._fetch(db,task['id'])
        if existing:return existing
        if action in ('balance','calibration'):
            authorized('diet')
            diet=chat.module('diet')
            if action=='balance':
                return chat.notice(chat_nutrition.feedback(diet.diet_store.summary(str(now.date())),True)[0])
            return chat.notice(chat_nutrition.calibration(db,diet,now.date()))
        if action=='week':return weekly(db,text,now.date())
        if action=='lookup':return lookup(db,text,now)
        result=preview_duplicate(db,text,now) if action=='duplicate' else confirm_duplicate(db,task,now)
        return fixes.save(db,task['id'],result)
