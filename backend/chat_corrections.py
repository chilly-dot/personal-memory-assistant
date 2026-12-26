"""Resolve explicit energy / payment corrections against recent, account-local receipts."""
import json
import re
from decimal import Decimal

from fastapi import HTTPException

from . import chat_records as chat, plugins
from .persistence.core_store import CoreStore

CUE = re.compile(r'记错|记多了|写错|报错了|说错|算错|填错|改为|改成|改到|更正|修正|修改|纠正|调成|调整为|改一下|改下|应该是')
REFER = re.compile(r'刚才|刚刚|上一[餐顿笔]|上顿|那[一]?[顿餐笔]|这[一]?[顿餐笔]')
VALUE = re.compile(r'(?<![\d.])(\d{1,8}(?:\.\d{1,2})?)\s*(千卡|大卡|kcal|元|块钱|块|rmb|r)(?![a-zA-Z\d])', re.I)
OLD_NEW = re.compile(r'(?:从|由|不是)\s*'+VALUE.pattern+
                     r'\s*[,，]?\s*(?:改成|改为|改到|调整为|而是|是)\s*'+VALUE.pattern,re.I)
SLOT_REPLY = re.compile(r'(?:是|改|指的是|我说的是)?(早餐|早饭|中午|午餐|午饭|晚饭|晚餐|晚上的|晚上|加餐|夜宵|第[一二三四五六七八九1-9]条)(?:那[顿笔]|的)?[。！!]?')
DAY = re.compile('今天|今日|昨天|昨日|昨晚|昨早|前天')
# Only strip complete conversational markers. Any remaining words must name a saved dish.
FILL = re.compile(
    r'请帮我|帮我|麻烦|请|把|我|刚才|刚刚|上一[餐顿笔]|上顿|[那这]一?顿饭|[那这]一?[顿餐笔]|'
    r'实际(?:上)?|其实|正确|共计|合计|一共|总共|总热量|热量|卡路里|金额|账单|餐费|饭钱|'
    r'实付|支付|付款|消费|花费|花|付|支出|整餐|一共|总价|总计|总额|应为|应是|一下|'
    r'是|为|了|的|才|只|就|和|以及|[,，、。！!：:；;\s]'
)
CONFLICT = '原记录已被修改或撤销，本次没有改动。请在饮食记录或智能记账中核对。'


def intent(text):
    related=VALUE.search(text) or re.search(r'那顿|那餐|那笔|热量|餐费|饮食|金额|账单|[早午晚][餐饭]|加餐|夜宵',text)
    return bool((related and (CUE.search(text) or OLD_NEW.search(text))) or
                (REFER.search(text) and re.search('实际|其实|应为|应是',text) and VALUE.search(text)))


def parse(text,now,*,allow_name=False):
    expected={}
    def final_value(pair):
        def field(unit):
            return 'kcal' if unit.lower() in ('千卡','大卡','kcal') else 'price'
        key=field(pair[2])
        if key!=field(pair[4]) or key in expected:
            raise ValueError('请分别说明更正后的热量和金额。')
        expected[key]=pair[1]
        return pair[3]+pair[4]
    text=OLD_NEW.sub(final_value,text)
    matches=list(VALUE.finditer(text))
    kcal=price=None
    for match in matches:
        number=Decimal(match[1])
        if match[2].lower() in ('千卡','大卡','kcal'):
            if kcal is not None or not 0<number<=10000 or number*10!=int(number*10):
                raise ValueError('请只给出一个最终热量，单位为大卡，最多一位小数。')
            kcal=float(number)
        else:
            if price is not None or number<=0:
                raise ValueError('请只给出一笔更正后的实际支出金额。')
            price=format(number,'.2f')
    dates={chat.day_for(d,now) for d in DAY.findall(text)}
    slots={chat.MEALS[m[0]] for m in chat.MARK.finditer(text)}
    if '昨晚' in text:slots.add('dinner')
    if '昨早' in text:slots.add('breakfast')
    if len(slots)>1 or len(dates)>1:
        raise ValueError('一次请只更正一个日期和餐次。')
    rest=VALUE.sub('',text)
    rest=FILL.sub('',chat.MARK.sub('',DAY.sub('',CUE.sub('',rest))))
    if re.search(r'[\d不没别又再加减每负约左右可能应该或/+\-~～至]|大概|差不多',rest) or (rest and not kcal and not allow_name):
        raise ValueError('请说明唯一的餐次和最终数值，例如「晚餐改为350大卡，实付10元」。')
    if matches and ((kcal is None and re.search('热量|卡路里',text)) or
                    (price is None and re.search('金额|账单|餐费|实付|花费|支付|支出',text))):
        raise ValueError('请补全要修改的热量或金额及单位。')
    return dict(kcal=kcal,price=price,day=next(iter(dates),''),meal=next(iter(slots),''),
                name=rest,latest=bool(REFER.search(text)),expected=expected)


def previous(db,task):
    """Newest first. Never search the entire journal or use model-generated text."""
    seen=set()
    for r in task.get('recent_task_results',[])[:3]:
        identity=r['task_id']
        receipt=chat._fetch(db,identity)
        if not receipt or receipt['undone']:continue
        root=receipt.get('root',identity)
        if root in seen:continue
        seen.add(root)
        context=receipt.get('context',receipt)
        if context.get('entries') or context.get('ledger'):
            parent=context['parent'] if receipt.get('correction') and not receipt['undoable'] else identity
            yield dict(parent=parent,root=root,entries=context['entries'],ledger=context['ledger'],
                       payment_slot=context.get('payment_slot',''))


def options(db,req,contexts):
    diet=chat.module('diet') if req['kcal'] else None
    ledger=chat.module('api.ledger') if req['price'] else None
    result=[]
    for context in contexts:
        groups={}
        bill=None
        if ledger and context['ledger']:
            ref=context['ledger']
            bill=ledger.find(CoreStore(),ref['id'])
            if not bill or bill['kind']!='expense' or bill['status']!='posted' or bill['revision']!=ref['revision']:
                raise ValueError(CONFLICT)
        if diet:
            for ref in context['entries']:
                row=diet.diet_store.one(db,'diet_entries',ref['id'])
                if not row or row['status']!='active' or row['revision']!=ref['revision']:
                    raise ValueError(CONFLICT)
                groups.setdefault((row['day'],row['meal']),[]).append(row)
        elif bill:
            groups[(bill['day'],bill.get('meal_slot') or context['payment_slot'])]=[]
        for (day,meal),rows in groups.items():
            if req['meal'] and req['meal']!=meal or req['day'] and req['day']!=day:continue
            if req['name']:
                rows=[r for r in rows if diet.normalized(req['name']) in
                      {diet.normalized(a) for a in chat.aliases(r['food'])}]
                if not rows:continue
                if len(rows)!=1:raise ValueError('同名菜品有多条记录，请在饮食记录里选择要修改的一项。')
            if ledger:
                if not bill:raise ValueError('没有找到这次记录对应的支出，两项都未改动。请先核对原账单。')
                slot=bill.get('meal_slot') or context['payment_slot']
                if bill['day']!=day or (diet and (slot!=meal or bill['category']!='餐饮')):
                    raise ValueError('无法确认这笔支出属于该餐，未修改饮食或账单。请先核对原账单。')
            result.append((context,day,meal,rows,bill))
        if req['latest']:break
    return result


def write_bill(ledger,row,amount):
    fields={key:row[key] for key in ledger.Entry.model_fields}
    fields['amount']=amount
    return ledger.save_entry(row['id'],ledger.Edit(**fields,revision=row['revision']))


def ref(row):
    return dict(id=row['id'],revision=row['revision'])


def apply(req,choice):
    context,day,meal,rows,bill=choice
    title=day+' · '+chat.LABEL.get(meal,'支出')
    if req.get('history') and bill:
        from .chat_history_actions import display
        title+=' · '+display(bill['merchant'])
    lines=[]
    refs=[]
    posted=None
    scopes=[]
    expected=req['expected']
    if 'price' in expected and Decimal(bill['amount'])!=Decimal(expected['price']):
        raise ValueError('原支出与所说的金额不一致，请核对账单后再改。')
    if rows:
        diet=chat.module('diet')
        before=diet.totals(rows)['kcal']
        if 'kcal' in expected and Decimal(str(before))!=Decimal(expected['kcal']):
            raise ValueError('原热量与所说的数值不一致，请核对餐食后再改。')
        if before!=req['kcal']:
            try:
                repair=chat.module('diet_reconcile')
            except ModuleNotFoundError:
                raise ValueError('请先升级饮食记录插件至 1.6.0 或更高版本。') from None
            scope='item' if len(rows)==1 and diet.meal_detail(rows[0]) is None else 'meal'
            change=repair.correct(repair.Correction(day=day,meal=meal,scope=scope,
                                     kcal=req['kcal'],entries=list(map(ref,rows))))
            refs=[ref(change)]
            removed={r['id'] for r in rows}
            context['entries']=[r for r in context['entries'] if r['id'] not in removed]+refs
            scopes.append('diet')
            label=rows[0]['food']['name'] if scope=='item' else '本次餐食'
            lines.append(f"{label} {before:g} → {change['after_kcal']:g} 千卡")
            daily=diet.diet_store.summary(day)
            lines.append(f"当日已记录合计 {daily['totals']['kcal']:g} 千卡")
            lines.extend(chat.chat_nutrition.feedback(daily))
        else:lines.append(f'热量已是 {before:g} 千卡')
    if bill:
        if bill['amount']!=req['price']:
            updated=write_bill(chat.module('api.ledger'),bill,req['price'])
            posted={**ref(updated),'before_amount':bill['amount'],'before_revision':bill['revision']}
            context['ledger']=ref(updated)
            scopes.append('ledger')
            lines.append(f"支出 {bill['amount']} → {updated['amount']} 元")
        else:lines.append(f"支出已是 {bill['amount']} 元")
    lines.insert(0,('已更正' if scopes else '数值相同，未重复修改')+' · '+title)
    return dict(lines=lines,entries=refs,ledger=posted,undoable=bool(scopes),scopes=scopes,
                correction=True,root=context['root'],context=context)


def save(db,identity,result):
    db.execute('INSERT INTO chat_postings(task,payload) VALUES (?,?)',
               (identity,json.dumps(result,ensure_ascii=False)))
    return result


def run(task,now,*,historical=False):
    text=task['input']['text'].strip()
    reply=SLOT_REPLY.fullmatch(text)
    with CoreStore().transaction() as db, plugins.LOCK:
        existing=chat._fetch(db,task['id'])
        if existing:return existing
        selected=None
        if historical:
            from .chat_history_actions import candidates
            req,contexts=candidates(db,text,now,task['id'])
        elif reply or not intent(text):
            recent=task.get('recent_task_results',[])
            pending=chat._fetch(db,recent[0]['task_id']) if recent else None
            ask=(pending or {}).get('clarification')
            if not ask:return None
            if not 0<=now.timestamp()-ask['time']<=600:
                raise ValueError('上次核对已过期，请重新说明餐次和更正后的数值。')
            req=ask['request']
            contexts=ask['contexts']
            if ask.get('missing_values'):
                update=parse(text,now)
                if not (update['price'] or update['kcal']):
                    raise ValueError('请同时给出更正后的数值和单位。')
                for key in ('day','meal'):
                    if update[key] and req[key] and update[key]!=req[key]:
                        raise ValueError('日期或餐次不一致，请重新说明更正内容。')
                    update[key]=update[key] or req[key]
                update['latest']=req['latest']
                req=update
            elif not reply:
                raise ValueError('还未选定记录，请重新说明餐次和更正后的数值。')
            elif reply[1].startswith('第'):
                answer=reply[1]
                selected='一二三四五六七八九'.find(answer[1])+1 or int(answer[1])
            else:
                meal=chat.MEALS[reply[1].removesuffix('的')]
                if req['meal'] and req['meal']!=meal:raise ValueError('餐次不一致，请重新说明更正内容。')
                req['meal']=meal
        else:
            req=parse(text,now)
            contexts=list(previous(db,task))
            if not req['kcal'] and not req['price']:
                if not contexts:raise ValueError('最近对话没有对应记录，请在原记录上修改。')
                return save(db,task['id'],dict(lines=['尚未修改。请回复最终数值和单位，例如「350大卡，实付10元」。'],
                            entries=[],ledger=None,scopes=[],undoable=False,
                            clarification=dict(request=req,contexts=contexts,time=now.timestamp(),missing_values=True)))
        active=set(plugins.agent_plugins())
        if req['kcal'] and 'diet' not in active or req['price'] and 'ledger' not in active:
            raise ValueError('请先启用并授权需要更正的插件，本次没有改动。')
        choices=options(db,req,contexts)
        if selected is not None:
            choices=choices[selected-1:selected]
        if not choices:
            raise ValueError('没有在最近对话里定位到对应记录。请核对餐次、菜名，或在原记录上修改。')
        if len(choices)>1:
            lines=['找到多条记录，尚未修改。请回复餐次或「第2条」这样的序号。']
            for i,(_,day,meal,rows,bill) in enumerate(choices,1):
                label=f"第{i}条 · {day} · "+chat.LABEL.get(meal,'支出')
                from .chat_history_actions import display
                if rows:
                    names=display('、'.join(r['food']['name'] for r in rows))
                    label+=f" · {names} {sum(r['totals']['kcal'] for r in rows):g} 千卡"
                if bill:label+=f" · {display(bill['merchant'])} {bill['amount']} 元"
                lines.append(label)
            result=dict(lines=lines,entries=[],ledger=None,scopes=[],undoable=False,
                        clarification=dict(request=req,contexts=contexts,time=now.timestamp()))
        else:
            result=apply(req,choices[0])
        return save(db,task['id'],result)


def undo(db,saved):
    """Revert both plugins atomically, and rebind only the exact parent revisions restored."""
    versions={}
    try:
        for entry in saved['entries']:
            diet=chat.module('diet')
            current=diet.diet_store.one(db,'diet_entries',entry['id'])
            if not current:raise ValueError(CONFLICT)
            chat.module('diet_reconcile').undo(entry['id'],entry['revision'])
            for old in current['replaces']:
                versions[old['id']]=(old['revision']-1,old['revision']+1)
        prior=saved['ledger']
        if prior:
            ledger=chat.module('api.ledger')
            row=ledger.checked(CoreStore(),prior['id'],prior['revision'])
            restored=write_bill(ledger,row,prior['before_amount'])
            versions[row['id']]=(prior['before_revision'],restored['revision'])
    except (ValueError,HTTPException):
        raise HTTPException(409,'记录已变化或有重复风险，未撤销本次更正。') from None
    parent=saved['context']['parent']
    seen=set()
    while parent and parent not in seen:
        seen.add(parent)
        receipt=chat._fetch(db,parent)
        if not receipt or receipt.pop('undone'):break
        changed=False
        for group in (receipt,receipt.get('context',{})):
            for item in [*group.get('entries',[]),group.get('ledger')]:
                if item and item['id'] in versions:
                    before,after=versions[item['id']]
                    if item['revision']==before:
                        item['revision']=after
                        changed=True
        if not changed:break
        db.execute('UPDATE chat_postings SET payload=? WHERE task=?',(json.dumps(receipt,ensure_ascii=False),parent))
        parent=receipt.get('context',{}).get('parent')
