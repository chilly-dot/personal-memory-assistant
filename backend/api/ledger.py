"""Account-local CNY ledger. Only explicit confirmation contributes to totals."""
import csv
import json
import unicodedata
from collections import defaultdict
import hashlib
import io
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal


from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import plugins
from ..mobile_workspace import _put
from ..persistence.core_store import CoreStore
from ..todos import local_now
from ..tool_registry import ToolSpec

router = APIRouter(prefix='/ledger')
BOOK = 'ledger_entries'
BUDGET = 'ledger_budgets'
Category = Literal['餐饮','交通','购物','居住','学习','娱乐','医疗','工资','其他']
MONTH = r'^(?:19|20)\d{2}-(?:0[1-9]|1[0-2])$'


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Entry(Model):
    day: str = Field(pattern=r'^(?:19|20)\d{2}-\d{2}-\d{2}$')
    amount: str = Field(pattern=r'^[0-9]{1,8}(?:\.[0-9]{1,2})?$')
    merchant: str = Field(min_length=1, max_length=100)
    kind: Literal['expense','income'] = 'expense'
    category: Category = '其他'
    note: str = Field(default='', max_length=200)

    @field_validator('day')
    @classmethod
    def valid_day(cls, v):
        date.fromisoformat(v)
        return v

    @field_validator('amount')
    @classmethod
    def positive(cls, v):
        if Decimal(v) <= 0:
            raise ValueError('金额须大于零')
        return format(Decimal(v), '.2f')


class SavedEntry(Entry):
    confirmed_separate:bool=False
    meal_slot:Literal['','breakfast','lunch','dinner','snack']=''
    id:str=Field(pattern=r'^[a-f0-9]{64}$')
    fingerprint:str=Field(pattern=r'^[a-f0-9]{64}$')
    revision:int=Field(ge=1)
    origin:Literal['手动','账单导入','对话','消息中心']
    created:int=Field(ge=0)
    status:Literal['draft','posted','deleted']
    previous:Literal['draft','posted']|None=None


class SavedBudget(Model):
    id:str=Field(pattern=MONTH)
    revision:int=Field(ge=1)
    amount:str=Field(pattern=r'^[0-9]{1,8}\.[0-9]{2}$')


BACKUP={BOOK:SavedEntry,BUDGET:SavedBudget}


class Create(Entry):
    separate: bool = Field(default=False, strict=True)
    token: str = Field(pattern=r'^[a-zA-Z0-9_-]{8,80}$')
    draft: bool = False


class Revision(Model):
    revision: int = Field(ge=1)


class Edit(Entry, Revision):
    separate: bool = Field(default=False, strict=True)


class Budget(Model):
    month: str = Field(pattern=MONTH)
    amount: str = Field(pattern=r'^[0-9]{1,8}(?:\.[0-9]{1,2})?$')
    revision: int = Field(ge=0)


def key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def find(store, identity, collection=BOOK):
    return next(iter(store.read_ids(collection, [identity])), None)


# Compare actual saved amounts, not the original request or assigned category.
SLOTS = {
    '早餐':'breakfast','早饭':'breakfast','早上':'breakfast','早晨':'breakfast',
    '午餐':'lunch','午饭':'lunch','中午':'lunch','中饭':'lunch',
    '晚餐':'dinner','晚饭':'dinner','晚上':'dinner',
    '加餐':'snack','夜宵':'snack','宵夜':'snack','下午茶':'snack',
}
MEAL_WORDS = re.compile('|'.join(SLOTS))


def merchant_parts(row):
    raw = unicodedata.normalize('NFKC', row['merchant']).casefold()
    text = re.sub(r'\s+', '', raw)
    # Early chat versions stored the entire food description as the merchant.
    if row.get('origin')=='对话':
        text = re.split(r'[,、;。]|吃了一份|还有', text)[0] or text
    marks = {SLOTS[m] for m in MEAL_WORDS.findall(text)}
    slot = row.get('meal_slot') or (next(iter(marks)) if len(marks)==1 else '')
    text = re.sub(r'^(?:帮我|记录一下|记一笔|我|今天|今日|昨日|昨天|前天|刚才|刚刚|这次|在|去|吃了?|喝了?|点了|买了|支付|消费|花了|记账|支出|收入|[:，,。·\-]|'
                  + MEAL_WORDS.pattern + ')+', '', text)
    text = re.sub(r'(?:用餐|吃饭|消费|支付|付款|记账|记录一下|记一下|花了|[。.,!！:])+$', '', text)
    if row.get('origin')=='对话' and row['category']=='餐饮' and re.search(r'(?:\d+(?:\.\d+)?|[一两二三四五六七八九十半]+)(?:克|g|大卡|千卡|杯|份|碗|个)', text):
        text=''
    if text in ('餐饮','餐费','饭钱','饭费','餐饮费','吃饭','饭','饮食','其他'):
        text=''
    return text,slot


def money_key(row):
    return row['day'],row['kind'],Decimal(row['amount'])


class DuplicateBill(HTTPException):
    def __init__(self, old):
        self.draft=old['status']=='draft'
        label='待核对的草稿' if self.draft else '已入账的记录'
        super().__init__(409, f"当天已有相同金额和用途的{label}（{old['amount']} 元），本次未重复保存。")


class BillIndex:
    """Use inside the caller's write transaction, once per batch."""
    def __init__(self,store,day=None):
        self.rows=defaultdict(list)
        with store.transaction() as db:
            sql="SELECT body FROM records WHERE collection=? AND status IN ('posted','draft')"
            params=[BOOK]
            if day:
                sql+=" AND json_extract(body,'$.day')=?"
                params.append(day)
            for (body,) in db.execute(sql,params):
                self.add(json.loads(body))
            # R14 retained meal slots on the receipt only.
            legacy={r['id']:r for group in self.rows.values() for r in group
                    if r['origin']=='对话' and 'meal_slot' not in r}
            if legacy and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_postings'").fetchone():
                for identity,slot in db.execute("""SELECT json_extract(payload,'$.ledger.id'),
                        json_extract(payload,'$.payment_slot') FROM chat_postings
                        WHERE undone=0 AND json_extract(payload,'$.payment_slot')!=''"""):
                    if identity in legacy:
                        legacy[identity]['meal_slot']=slot

    def add(self,row):
        self.rows[money_key(row)].append(row)

    def check(self,row):
        name,slot=merchant_parts(row)
        for old in self.rows[money_key(row)]:
            if old['id']==row.get('id'):continue
            other,old_slot=merchant_parts(old)
            if slot and old_slot and slot!=old_slot:continue
            # A generic "午饭" may refer to a payment already labelled with a shop.
            meal_a=bool(slot or row['category']=='餐饮')
            meal_b=bool(old_slot or old['category']=='餐饮')
            if name and other:
                if name!=other:continue
            elif not (meal_a and meal_b):
                if name!=other or old['category']!=row['category']:continue
            raise DuplicateBill(old)


def insert(store, data, source, label, draft=True, *, slot='', separate=False, index=None):
    identity = key(source)
    with store.transaction():
        old = find(store, identity)
        fields = data.model_dump(include=set(Entry.model_fields))
        fingerprint = key(str(sorted(fields.items())) + str(draft))
        if old:
            if old['fingerprint'] != fingerprint:
                raise HTTPException(409, '请求内容已变化，请刷新后核对原记录')
            return old
        row = dict(fields, id=identity, revision=1, origin=label, fingerprint=fingerprint,meal_slot=slot,
                   confirmed_separate=separate,
                   created=int(local_now().timestamp()*1000), status='draft' if draft else 'posted')
        if not separate:
            (index or BillIndex(store,row['day'])).check(row)
        _put(store, BOOK, row)
        if index is not None:index.add(row)
        return row


def summary(month):
    store = CoreStore()
    with store.transaction():
        budget = find(store, month, BUDGET) or {'amount':'0.00','revision':0}
        records=store.read(BOOK)
        rows=[r for r in records if r['day'][:7]==month and r['status']!='deleted']
    year,number=map(int,month.split('-'))
    end=year*12+number-1
    trend={f'{m//12:04}-{m%12+1:02}':0 for m in range(end-5,end+1)}
    for r in records:
        period=r['day'][:7]
        if period in trend and r['kind']=='expense' and r['status']=='posted':
            trend[period]+=int(Decimal(r['amount'])*100)
    rows.sort(key=lambda r:(r['day'],r['created']), reverse=True)
    totals = {'expense':0, 'income':0, 'drafts':0}
    groups = {}
    for row in rows:
        if row['status']=='draft':
            totals['drafts'] += 1
            continue
        cents = int(Decimal(row['amount'])*100)
        totals[row['kind']] += cents
        if row['kind']=='expense':
            group=row['category']
            groups[group]=groups.get(group,0)+cents
    return dict(month=month, entries=rows, budget=budget, totals=totals, groups=groups, trend=trend,
                linked=plugins.linked('ledger'))


def possible_duplicates(rows):
    """Conservative review list for older books. Never change historical totals."""
    groups=defaultdict(list)
    for row in rows:
        if row['status']!='posted' or row.get('confirmed_separate'):
            continue
        name,slot=merchant_parts(row)
        groups[money_key(row),name or row['category'],slot].append(row['id'])
    return [identity for group in groups.values() if len(group)>1 for identity in group]


@router.get('')
def listing(month: str = ''):
    month=month or local_now().strftime('%Y-%m')
    if not re.fullmatch(MONTH,month):
        raise HTTPException(422,'月份无效')
    result=summary(month)
    result['possible_duplicates']=possible_duplicates(result['entries'])
    return result


@router.post('/entries')
def create(req: Create):
    return insert(CoreStore(),req,'manual:'+req.token,'手动',req.draft,separate=req.separate)


def checked(store, identity, revision):
    row = find(store, identity)
    if not row:
        raise HTTPException(404,'找不到这笔记录')
    if row['revision'] != revision:
        raise HTTPException(409,'记录已变化，请刷新后核对')
    return row


@router.put('/entries/{identity}')
def save_entry(identity: str, req: Edit):
    store = CoreStore()
    with store.transaction():
        row = checked(store, identity, req.revision)
        if row['status']=='deleted':
            raise HTTPException(409,'记录已删除')
        updated={**row, **req.model_dump(include=set(Entry.model_fields))}
        if updated['merchant']!=row['merchant']:updated['meal_slot']=''
        if row['status']=='draft' or money_key(updated)!=money_key(row) or updated['merchant']!=row['merchant']:
            updated['confirmed_separate']=req.separate
            if not req.separate:
                BillIndex(store,updated['day']).check(updated)
        row.update(updated, status='posted', revision=req.revision+1)
        _put(store, BOOK, row)
        return row


@router.post('/entries/{identity}/{action}')
def change_status(identity:str, action:Literal['delete','undo'], req: Revision):
    store = CoreStore()
    with store.transaction():
        row = checked(store,identity,req.revision)
        if (action=='undo') != (row['status']=='deleted'):
            raise HTTPException(409,'记录状态已变化')
        if action=='delete':
            row.update(previous=row['status'],status='deleted')
        else:
            row['status']=row.pop('previous')
            if not row.get('confirmed_separate'):
                BillIndex(store,row['day']).check(row)
        row['revision'] += 1
        _put(store, BOOK, row)
        return row


@router.put('/budget')
def set_budget(req: Budget):
    store = CoreStore()
    with store.transaction():
        old = find(store,req.month,BUDGET)
        if (old or {}).get('revision',0) != req.revision:
            raise HTTPException(409,'预算已被更新，请刷新')
        row = dict(id=req.month, amount=format(Decimal(req.amount),'.2f'), revision=req.revision+1)
        _put(store,BUDGET,row)
        return row


def categorize(text):
    for category, words in [('餐饮','饭|餐|面馆|咖啡|奶茶|外卖|鸡腿|早餐|午餐|晚餐|美团|饿了么'),
                            ('交通','地铁|公交|打车|滴滴|火车|加油'),('居住','水电|房租|物业'),
                            ('学习','课程|教材|书店'),('娱乐','电影|游戏'),('医疗','药房|医院'),
                            ('工资','薪资|工资'),('购物','超市|淘宝|京东')]:
        if re.search(words,text):
            return category
    return '其他'


@router.post('/preview')
def preview(file: UploadFile):
    raw = file.file.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:
        raise HTTPException(413,'单次最多导入 4 MB 的 CSV')
    try:
        text=raw.decode('utf-8-sig')
    except UnicodeError:
        try:
            text=raw.decode('gb18030')
        except UnicodeError:
            raise HTTPException(422,'请选择 UTF-8 或 GBK 编码的 CSV') from None
    if '\x00' in text:
        raise HTTPException(422,'请导出为 CSV 文件')
    header=None
    items=[]
    skipped=0
    seen=set()
    try:
        for index, line in enumerate(csv.reader(io.StringIO(text))):
            if index>=3000:
                raise HTTPException(413,'请分批导入，每次最多 3000 行')
            cells=[v.strip() for v in line]
            if not header:
                if any(v in cells for v in ('交易时间','日期','交易创建时间')) and any('金额' in v for v in cells):
                    header=[re.sub(r'[（(].*','',v) for v in cells]
                continue
            if not any(cells):
                continue
            data=dict(zip(header,cells))
            def pick(*names):
                return next((data[n] for n in names if data.get(n)),'')
            try:
                direction=pick('收/支','收支类型','类型','收支')
                if direction not in ('收入','支出') or re.search('失败|关闭|撤销|退款|未支付|待付款',pick('交易状态','当前状态')):
                    raise ValueError()
                stamp=pick('交易时间','日期','交易创建时间').replace('/','-')
                merchant=pick('交易对方','商户','名称')
                note=pick('商品','商品说明','商品名称','备注')[:200]
                group=pick('分类','交易分类')
                item=Entry(day=datetime.strptime(stamp.split()[0],'%Y-%m-%d').date().isoformat(),
                           amount=pick('金额','交易金额').lstrip('¥￥').replace(',',''), merchant=merchant,
                           kind='expense' if direction=='支出' else 'income', note=note,
                           category=group if group in Category.__args__ else categorize(merchant+note+group))
                token=key(pick('交易单号','交易订单号','交易号') or str((stamp,merchant,item.amount,direction,note)))
                if token in seen:
                    raise ValueError()
                seen.add(token)
                items.append(dict(item.model_dump(),token=token))
            except (ValueError,IndexError):
                skipped+=1
    except csv.Error:
        raise HTTPException(422,'CSV 格式异常，请检查分隔符和长字段') from None
    if not header:
        raise HTTPException(422,'未找到表头，请包含日期、收支、商户、金额四列')
    return dict(items=items,skipped=skipped)


class ImportRow(Entry):
    token: str = Field(pattern='^[a-f0-9]{64}$')


class Batch(Model):
    items: list[ImportRow] = Field(min_length=1,max_length=3000)


@router.post('/import')
def save_batch(req: Batch):
    store=CoreStore()
    count=0
    with store.transaction():
        index=BillIndex(store)
        for item in req.items:
            source='csv:'+item.token
            if not find(store,key(source)):
                try:
                    insert(store,item,source,'账单导入',index=index)
                except DuplicateBill:
                    continue
                count+=1
    return {'created':count,'skipped':len(req.items)-count}


@router.get('/export.csv')
def export(month:str):
    stream=io.StringIO()
    out=csv.writer(stream)
    out.writerow(['日期','收支','商户','金额','分类','备注'])
    def safe(v):
        return "'"+v if v.lstrip().startswith(('=','+','-','@')) else v
    for row in listing(month)['entries']:
        if row['status']=='posted':
            out.writerow([row['day'],'支出' if row['kind']=='expense' else '收入',safe(row['merchant']),
                          row['amount'],row['category'],safe(row['note'])])
    return Response(stream.getvalue().encode('utf-8-sig'),media_type='text/csv',
                    headers={'Content-Disposition':f'attachment; filename="ledger-{month}.csv"'})


class Meal(Revision):
    meal: Literal['breakfast','lunch','dinner','snack']
    name: str=Field(min_length=1,max_length=100)


@router.post('/meal/{identity}')
def meal(identity:str,req:Meal):
    if not plugins.linked('ledger'):
        raise HTTPException(403,'请启用饮食记录，并在智能记账权限中允许生成饮食草稿')
    plugins.require('diet')
    from ..diet import DraftInput, PortionInput, diet_store
    store=CoreStore()
    with store.transaction():
        row=checked(store,identity,req.revision)
        if row['status']!='posted' or row['kind']!='expense' or row['category']!='餐饮':
            raise HTTPException(409,'只能从已确认的餐饮支出生成草稿')
        try:
            draft=diet_store.make_draft(DraftInput(day=row['day'],meal=req.meal,
                items=[PortionInput(name=req.name,amount=None,unit='serving')],client_token='bill-'+identity))
        except ValueError as exc:
            raise HTTPException(422,'请核对食物与日期，已有草稿请去饮食记录中修改') from exc
        return {'id':draft['id'],'day':row['day']}


class Month(Model):
    month: str = Field(pattern=MONTH)


def register(registry):
    async def read(task,args):
        data=summary(args['month'])
        return dict(month=data['month'],totals=data['totals'],groups=data['groups'],
                    unit='人民币分，收支只统计已确认账目，drafts 为草稿笔数')
    async def draft(task,args):
        entry=Entry.model_validate(args)
        source='agent:'+task['id']+':'+key(str(sorted(args.items())))
        row=insert(CoreStore(),entry,source,'对话')
        return dict(id=row['id'],status=row['status'],view='ledger',day=row['day'],
                    instruction='仅保存草稿，须由用户在智能记账中确认入账。')
    registry.register(ToolSpec('ledger_summary','按月查已确认收支汇总与分类，月份 YYYY-MM',Month,'read',read))
    registry.register(ToolSpec('draft_ledger_entry','根据用户明确提供的消费或收入生成记账草稿，金额用元的十进制字符串，不能直接入账',Entry,'confirm',draft))
