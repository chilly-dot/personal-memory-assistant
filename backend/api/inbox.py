"""Local triage. Never send notification text to a model or execute its instructions."""
import hashlib
import re
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import plugins
from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import LOCAL_TZ, TodoInput, TodoPatch, local_now, todo_store
from ..tool_registry import EmptyInput, ToolSpec

router=APIRouter(prefix='/inbox')
MANUAL='inbox_manual'
MOBILE='mobile_notifications'
ACTIONS='inbox_actions'
SENSITIVE=re.compile(r'验证码|校验码|动态码|一次性密码|支付密码|安全码|取件码|\b(?:otp|verification code)\b',re.I)
DATE=re.compile(r'(?:(?:(\d{4})[年./-])?(\d{1,2})[月./-](\d{1,2})[日号]?|(今天|明天|后天))'
                r'[T\s]*(?:(凌晨|上午|中午|下午|晚上)?\s*(\d{1,2})(?:[：:点时])(\d{1,2}|半)?分?)?')
CHANGE=re.compile('延期|推迟|延长|改为|改到|调整至|提前至|变更')
PAY=re.compile('支付|付款|消费|扣款|支出|花了|实付|收款|到账|收入')
AMOUNT=re.compile(r'(?:[¥￥]\s*|(?<![\d.,]))(\d{1,8}(?:\.\d{1,2})?)\s*(?:元|块)|[¥￥]\s*(\d{1,8}(?:\.\d{1,2})?)(?![\d.,])')
ACTION=re.compile(r'提交|报名|上交|上传|参加|填写|缴纳|领取|开会|交付|截止|会议|面试|考试')
BLOCK=re.compile(r'取消|作废|无需|不用|不要|请勿|已完成|忽略|失败|退款|撤销|待支付|待付款|链接|https?://|转账|执行|密码')


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def stamp(row):
    try:
        return datetime.fromtimestamp(row['posted_at']/1000, LOCAL_TZ)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def parse_date(match, base):
    year,month,day,relative,period,hour,minute=match.groups()
    try:
        if relative:
            result=base+timedelta(days=['今天','明天','后天'].index(relative))
        else:
            result=base.replace(year=int(year or base.year),month=int(month),day=int(day))
        if hour is None:
            return result.date().isoformat()
        h=int(hour)
        if period in ('下午','晚上','中午') and h<12:
            h+=12
        if period=='凌晨' and h==12:
            h=0
        result=result.replace(hour=h,minute=30 if minute=='半' else int(minute or 0))
        return result.strftime('%Y-%m-%dT%H:%M')
    except (ValueError,OverflowError):
        return ''


def suggest(row):
    text=row['text'].strip()
    raw=(row['title']+' '+text).strip()
    dates=list(DATE.finditer(raw))
    change=bool(CHANGE.search(raw))
    when=parse_date(dates[-1],stamp(row)) if dates and (change or len(dates)==1) else ''
    amounts=[m[1] or m[2] for m in AMOUNT.finditer(raw)]
    payment=bool(PAY.search(raw) and amounts)
    amount=amounts[0] if payment and len(amounts)==1 and not re.search('退款|撤销|失败|待支付|待付款|转账',raw) else ''
    body=DATE.sub(' ',text)
    ambiguous_time=re.search(r'\d{1,2}(?:[：:点时])|清晨|傍晚|早上|夜里|[上下]午|晚上|上午',DATE.sub('',raw))
    match=re.search(r'(?:提交|上交|报名|上传|参加|填写|缴纳|领取|交付)[^，。；、！!\n]{1,60}',body)
    title=match[0] if match else re.split('[，。；！!\n]',body)[0]
    title=re.split(r'提交时间|截止时间|延期|推迟|延长|改为|改到|调整至|提前至|变更',title)[0]
    title=re.sub(r'\s+','',title).strip(' ，,。于前请')
    merchant=re.search(r'(?:向|商户[：:]?|商家[：:]?|在)\s*([^，：:。；\s]{1,50}?)(?:付款|支付|消费|花了|吃了|[，。；\s]|$)',text)
    trade=merchant[1] if merchant else re.split(r'支付|消费|付款|花了|实付|扣款|到账|收入|收款',text)[0].strip('， ：:')
    return dict(kind='bill' if payment else 'change' if change else 'todo' if ACTION.search(raw) or when else 'other',
                title=(title or row['title'] or text)[:100],due=when,amount=amount,
                merchant=(trade or row['title'])[:100],income=bool(re.search('收款|收入|到账',raw) and not re.search('支付|付款|扣款',raw)),
                safe=bool(len(dates)==1 and 'T' in when and ACTION.search(text) and not payment
                          and not change and not ambiguous_time and not BLOCK.search(raw) and len(text)<=350 and len(title)>=3))


def source(row, mobile):
    when=stamp(row)
    if not when or SENSITIVE.search(row['title']+' '+row['text']):
        return None
    return dict(id=('n-' if mobile else 'm-')+row['id'],text=row['text'],title=row['title'],
                package=row['package'],posted_at=row['posted_at'],mobile=mobile,day=when.date().isoformat())


def lookup(store,identity):
    mobile=identity.startswith('n-')
    if not mobile and not identity.startswith('m-'):
        raise HTTPException(404,'无效的消息')
    items=store.read_ids(MOBILE if mobile else MANUAL,[identity[2:]])
    row=source(items[0],mobile) if items else None
    if not row:
        raise HTTPException(404,'消息不存在或含敏感验证码')
    return row


def matches(hint, todos):
    if hint['kind'] not in ('todo','change'):
        return []
    def norm(s):
        return re.sub(r'[\s，。！：]|提交|上交|上传|报名|填写|截止时间|通知','',s)
    needle=norm(hint['title'])
    return [dict(id=t.id,title=t.title,due=t.due_at,revision=t.revision) for t in todos
            if len(needle)>=3 and len(norm(t.title))>=3 and (needle in norm(t.title) or norm(t.title) in needle)][:5]


def all_sources(store):
    for collection in (MANUAL,MOBILE):
        for item in store.read(collection):
            row=source(item,collection==MOBILE)
            if row:
                yield row


@router.get('/overview')
def overview():
    """Notification badge: counts only. Never include source texts or suggestions."""
    store = CoreStore()
    with store.transaction():
        processed = {r['id'] for r in store.read(ACTIONS)}
        days = [r['day'] for r in all_sources(store) if r['id'] not in processed]
    return dict(pending=len(days), today=days.count(str(local_now().date())))


@router.get('')
def messages(status:Literal['open','done','all']='open', q:str=Query('',max_length=100), offset:int=Query(0,ge=0),
             start: date | None=None, end: date | None=None):
    store=CoreStore()
    with store.transaction():
        actions={r['id']:r for r in store.read(ACTIONS)}
        rows=sorted(all_sources(store),key=lambda r:r['posted_at'],reverse=True)
    if start and end:
        rows=[r for r in rows if str(start)<=r['day']<=str(end)]
    pending=sum(r['id'] not in actions for r in rows)
    filtered=[r for r in rows if (status=='all' or (r['id'] in actions)==(status=='done'))
              and q.casefold() in (r['title']+' '+r['text']+' '+r['package']).casefold()]
    todos=todo_store.list()
    page=filtered[offset:offset+30]
    for row in page:
        row['action']=actions.get(row['id'])
        row['hint']=suggest(row)
        row['matches']=matches(row['hint'],todos) if not row['action'] else []
    rule=plugins.states()['inbox'].get('rule')
    return dict(items=page,total=len(filtered),pending=pending,done=len(rows)-pending,
                linked=plugins.linked('inbox'),rule=rule)


class Model(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)


class SavedPaste(Model):
    id:str=Field(pattern='^[a-f0-9]{64}$')
    text:str=Field(min_length=1,max_length=4000)
    package:Literal['手动粘贴']
    title:Literal['']
    posted_at:int=Field(ge=0,le=253402271999000)


class Receipt(Model):
    id:str=Field(pattern=r'^[nm]-[a-zA-Z0-9_-]{1,80}$')
    action:Literal['todo','update','bill','ignore','minutes']
    automatic:bool
    created:int=Field(ge=0)
    target:str=Field(default='',max_length=80)
    label:str=Field(default='',max_length=180)
    month:str=Field(default='',max_length=7)


BACKUP={MANUAL:SavedPaste,ACTIONS:Receipt}


class Paste(Model):
    text:str=Field(min_length=1,max_length=4000)


@router.post('/paste')
def paste(req:Paste):
    if SENSITIVE.search(req.text):
        raise HTTPException(422,'请先移除验证码或敏感口令')
    store=CoreStore()
    now=local_now()
    identity=digest(str(now.date())+req.text)
    with store.transaction():
        existing=store.read_ids(MANUAL,[identity])
        if not existing:
            _put(store,MANUAL,dict(id=identity,title='',text=req.text,package='手动粘贴',posted_at=int(now.timestamp()*1000)))
        return {'id':'m-'+identity,'duplicate':bool(existing)}


class Decision(Model):
    action:Literal['todo','update','bill','ignore']
    title:str=Field(default='',max_length=180)
    due:str=Field(default='',max_length=32)
    target:str=Field(default='',max_length=80)
    revision:int=Field(default=0,ge=0)
    amount:str=Field(default='',max_length=11)
    category:str=Field(default='其他',max_length=10)
    income:bool=False


def apply(store,row,req,automatic=False):
    identity=row['id']
    previous=store.read_ids(ACTIONS,[identity])
    if previous:
        return {**previous[0],'duplicate':True}
    receipt=dict(id=identity,action=req.action,automatic=automatic,created=int(local_now().timestamp()*1000))
    if req.action=='todo':
        item=todo_store.create(TodoInput(title=req.title,due_at=req.due or None,
            notes='来自智能消息中心 · '+row['package'][:200]),source_id='inbox:'+identity)
        receipt.update(target=item.id,label=item.title)
    elif req.action=='update':
        item=todo_store.get(req.target)
        if not item or item.status!='pending' or item.revision!=req.revision or not req.due:
            raise HTTPException(409,'原待办已变化或未指定新时间，请刷新后核对')
        if not matches(suggest(row),[item]):
            raise HTTPException(409,'请重新核对关联的待办')
        updated=todo_store.update(item.id,TodoPatch(due_at=req.due,expected_revision=req.revision))
        receipt.update(target=item.id,label=updated.title)
    elif req.action=='bill':
        if not plugins.linked('inbox'):
            raise HTTPException(403,'请启用智能记账并在消息中心权限中允许转为记账草稿')
        from .ledger import Entry,insert
        item=Entry(day=row['day'],amount=req.amount,merchant=req.title,
                   kind='income' if req.income else 'expense',category=req.category)
        bill=insert(store,item,'inbox:'+identity,'消息中心')
        receipt.update(target=bill['id'],label='记账草稿',month=row['day'][:7])
    _put(store,ACTIONS,receipt)
    return receipt


@router.post('/decide/{identity}')
def decide(identity:str,req:Decision):
    if req.action=='bill':
        if not plugins.linked('inbox'):
            raise HTTPException(403,'请先授权记账草稿联动')
        plugins.require('ledger')
    store=CoreStore()
    try:
        with todo_store.lock,store.transaction():
            return apply(store,lookup(store,identity),req)
    except (ValidationError,ValueError):
        raise HTTPException(422,'请核对标题、时间、类别及金额，金额最多两位小数') from None


class Rule(Model):
    source_id:str=Field(default='',max_length=95)
    keyword:str=Field(default='',max_length=40)


@router.put('/rule')
def rule(req:Rule):
    with plugins.LOCK:
        plugins.require('inbox')
        data=plugins.states()
        if req.source_id:
            row=lookup(CoreStore(),req.source_id)
            if not row['mobile'] or len(req.keyword)<2:
                raise HTTPException(422,'请选择已同步应用并填写至少两个字的关键词')
            data['inbox']['rule']=dict(package=row['package'],keyword=req.keyword,since=int(local_now().timestamp()*1000))
        else:
            data['inbox'].pop('rule',None)
        plugins.save(data)
    return {'ok':True}


def on_notification(item_id):
    """Only the native sync endpoint calls this. A rule can only create a local todo."""
    store=CoreStore()
    with plugins.LOCK:
        rule=plugins.states().get('inbox',{}).get('rule')
        if not rule or not plugins.enabled('inbox'):
            return
        with todo_store.lock,store.transaction():
            row=lookup(store,'n-'+item_id)
            now=local_now()
            if (row['package']!=rule['package'] or row['posted_at']<=rule['since'] or stamp(row)>now
                    or rule['keyword'] not in row['text']):
                return
            hint=suggest(row)
            if not hint['safe'] or hint['due']<=now.strftime('%Y-%m-%dT%H:%M') or matches(hint,todo_store.list()):
                return
            if sum(r.get('automatic',False) and r['created']>now.timestamp()*1000-86400000
                   for r in store.read(ACTIONS))>=10:
                return
            apply(store,row,Decision(action='todo',title=hint['title'],due=hint['due']),automatic=True)


def register(registry):
    async def count(task,args):
        store=CoreStore()
        done={r['id'] for r in store.read(ACTIONS)}
        return {'pending':sum(r['id'] not in done for r in all_sources(store)),
                'view':'inbox','note':'仅提供待处理数量，原文请在智能消息中心查看'}
    registry.register(ToolSpec('inbox_count','查询智能消息中心待处理数量，不读取通知原文给模型',EmptyInput,'read',count))
