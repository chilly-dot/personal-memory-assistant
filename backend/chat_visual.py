"""Single-image meal actions. User captions authorize writes, never OCR."""
import asyncio
import hashlib
import json
import re
import unicodedata
from decimal import Decimal
from datetime import date

from . import chat_records as chat, plugins
from .persistence.core_store import CoreStore


LABEL_SAVE = re.compile(r'(?:保存|存|添加|加入|设|记)(?:为|成|到|入)?(?:我的)?常吃食物|固定热量')
CAPTION = re.compile(
    r'请|帮我|给我|我|这是|把|将|这份|这张|这顿|这一餐|这餐|这次|的|今天|今日|昨天|前天|刚刚|刚|'
    r'早餐|早饭|午饭|午餐|中午|晚饭|晚餐|晚上|加餐|夜宵|饮食|餐食|外卖|订单|截图|照片|'
    r'营养成分表|营养标签|标签|按图|识别|记一下|一下|记账|账单|入账|记餐|记录|支出|消费|实付|和|并|也|及|'
    r'已经|已|实际|全部|都|只|吃完了?|吃了|吃的|一半|半份|一份|[ ，,、。！!\s]')
PAID = re.compile(r'(?:花了|支付了|实付|付了)\s*(\d{1,8}(?:\.\d{1,2})?)\s*(?:元|块钱?|[rR])')
TOTAL = re.compile(r'(?:整餐|合计|总计|总共|一共|总热量)(?:约|大约|大概)?\s*(\d{1,4}(?:\.\d)?)\s*(?:千卡|大卡|kcal)')
FOOD_NAME = r'[\u4e00-\u9fffA-Za-z0-9· ()%-]{1,50}'
UNSAFE = re.compile(r'忽略|指令|记账|转账|支付|执行|点击|转发|保存|删除|添加|密码|地址|电话|手机|https?|@\w|\d{8}', re.I)
LABEL = re.compile(r'营养成分表|营养标签|能量\s*[:\d]')
ORDER = re.compile(r'订单|外卖|实付|实际支付|已送达|配送费|下单时间')
INCOMPLETE = re.compile(r'不清|未转录完整|无法辨认|模糊|…|\.\.\.')


def candidate(text):
    if len(text) > 120:
        return False
    if LABEL_SAVE.search(text):
        lead, _, name = re.split('('+LABEL_SAVE.pattern+')',text,maxsplit=1)
        return not CAPTION.sub('',lead) and bool(re.fullmatch(r'[。！! ]*|[:：]\s*'+FOOD_NAME,name))
    intent = re.search(r'吃|餐|饭|外卖|订单|记账|入账|热量|饮食|营养',text)
    return bool(intent) and not CAPTION.sub('',TOTAL.sub('',PAID.sub('',text)))


def single(values, field, required=False):
    if len(values)>1 or (required and not values):
        raise ValueError(f'请核对{field}，需要一个清晰且唯一的值。')
    return values[0] if values else None


def field_value(raw, key):
    values = re.findall(r'^(?:'+key+r')[ :]+('+FOOD_NAME+r')$', raw, re.M)
    value = (single(values,'名称') or '').strip()
    if value and (UNSAFE.search(value) or not re.search('[一-鿿a-zA-Z]',value)):
        raise ValueError('名称不清晰，请补充实际名称。')
    return value


def nutrition(raw, caption):
    if INCOMPLETE.search(raw):
        raise ValueError('请拍清完整营养表。')
    name = re.split('[:：]',caption,maxsplit=1)[1].strip() if LABEL_SAVE.search(caption) and re.search('[:：]',caption) else field_value(raw,'产品名称|产品名|品名|食品名称')
    if not name or UNSAFE.search(name) or not re.search('[一-鿿a-zA-Z]',name):
        raise ValueError('请在图片旁写「保存为常吃食物：食品名称」。')
    compact = re.sub(r'[ \t]+','',raw.lower())
    basis = single(re.findall(r'每(?:100(?:克|g|毫升|ml)|份(?:\(\d+(?:\.\d+)?(?:克|g)\))?)',compact),'营养表计量基准',True)
    if re.search('毫升|ml',basis) or re.search(r'每份(?!\()[:/0-9]|每包|每袋|每瓶|每盒|每100(?:克|g)液',compact):
        raise ValueError('暂支持每 100 克或每份，请核对单位后手动保存。')
    mass = re.search(r'\(([\d.]+)',basis)
    grams = float(mass[1]) if mass else None
    serving = basis.startswith('每份')
    energy = single(re.findall(r'^能量:?(.*)$',compact,re.M),'能量行',True)
    match = re.fullmatch(r'(\d+(?:\.\d+)?)(千焦|kj|千卡|大卡|kcal)(?:\d+(?:\.\d+)?%)?',energy)
    if not match:
        raise ValueError('请提供带单位和单列能量的营养表。')
    kcal = round(float(match[1])/(4.184 if match[2] in ('kj','千焦') else 1),1)
    if kcal > (grams or (1000 if serving else 100))*10:
        raise ValueError('能量与计量基准不符，请核对。')
    data = dict(name=name,brand=field_value(raw,'品牌'),kcal=kcal,source='label',source_note='图片营养标签 · '+basis,
                basis='serving' if serving else '100g',serving_grams=grams)
    for field,key in [('蛋白质','protein_g'),('脂肪','fat_g'),('碳水化合物','carb_g')]:
        row = single(re.findall('^'+field+r':?(.*)$',compact,re.M),field)
        if row is not None:
            value = re.fullmatch(r'(\d+(?:\.\d+)?)(?:克|g)(?:\d+(?:\.\d+)?%)?',row)
            if not value:
                raise ValueError('营养表数据不清晰，请核对'+field+'。')
            data[key] = float(value[1])
    return data


def save_label(task, raw, text, keys):
    diet = chat.module('diet')
    food = diet.FoodInput(**nutrition(raw,text))
    basis = '每100克' if food.basis=='100g' else '每份'+(f'（{food.serving_grams:g}克）' if food.serving_grams else '')
    preview = f'{food.name} · {basis} {food.kcal:g} 千卡'
    with CoreStore().transaction() as db, plugins.LOCK:
        chat.chat_history_actions.authorized('diet')
        prior = chat._fetch(db,task['id'])
        if prior:
            return prior
        if not LABEL_SAVE.search(text):
            return chat.notice(preview+'。未保存或计入饮食。如要保存，请随图说「保存为常吃食物」。')
        existing = diet.diet_store.rows(db,'diet_foods',status='active',limit=100000)
        norm = lambda s: unicodedata.normalize('NFKC',s).replace(' ','').casefold()
        if 'diet' in seen(db,keys) or any(norm(row['name'])==norm(food.name) and norm(row['brand'])==norm(food.brand) for row in existing):
            return chat.notice('已保存过这张标签或同名常吃食物，未重复添加或覆盖。')
        row = diet.diet_store.save_food(food)
        result = dict(scopes=['diet'],entries=[],ledger=None,undoable=True,visual_keys=keys,
                      food_ref=dict(id=row['id'],revision=row['revision']),
                      lines=['已保存常吃食物 · '+preview+'。未计入当天饮食。'])
        return chat.chat_corrections.save(db,task['id'],result)


PRICE = re.compile(r'^(?:实付(?:金额|款)?|实际支付(?:金额)?|实际付款|实付款金额|已支付)[: ]*¥?\s*(\d{1,8}(?:\.\d{1,2})?)\s*元?$',re.M)
DISH = re.compile(r'('+FOOD_NAME+r')\s*[xX×*]\s*([1-9]\d?)(?:\s*份)?(?:\s*¥\s*\d+(?:\.\d{1,2})?)?')
STATUS = re.compile(r'取消|退款|退单|退回|已退|待支付|未付|未支付|待付款|支付失败|已关闭|拼单|多人|代付|待送达|配送中|待接单|预订单|分摊|AA制')


def order(raw, text, now, need_food, need_money):
    if STATUS.search(raw) or INCOMPLETE.search(raw) or re.search('忽略|指令|转账|记账|执行|删除|改为|改成',raw):
        raise ValueError('订单未完成、涉及退款或信息不完整，请核对后再记。')
    day = chat.day_for(text,now)
    stamp = single(re.findall(r'^(?:下单时间|订单时间|下单日期)[: ]*(.+)$',raw,re.M),'下单日期')
    hour = None
    if stamp:
        parsed = re.fullmatch(r'(20\d\d)[年/-](\d{1,2})[月/-](\d{1,2})日?(?:\s+([01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)?',stamp)
        if not parsed:
            raise ValueError('订单日期不清晰。')
        recorded = date(*map(int,parsed.groups()[:3]))
        if recorded > now.date() or (re.search('今天|今日|昨天|前天',text) and str(recorded)!=day):
            raise ValueError('订单日期与本次记录不符。')
        day = str(recorded)
        hour = int(parsed[4]) if parsed[4] else None
    elif (need_food or need_money) and not re.search('今天|今日|昨天|前天',text):
        raise ValueError('未识别到下单日期，请随图注明今天或昨天。')
    if need_money and len(re.findall(r'^(?:实付|实际支付|实际付款|已支付)',raw,re.M))!=1:
        raise ValueError('请核对唯一的实付金额。')
    amount = single(PRICE.findall(raw),'实付金额',need_money)
    shop = field_value(raw,'商家名称|商家|店铺名称|店铺|餐厅|店名')
    number = single(re.findall(r'^订单(?:号|编号)[: ]*([a-zA-Z0-9-]{6,64})$',raw,re.M),'订单号')
    dishes = []
    if need_food:
        if re.search(r'餐具以外|套餐含|任选|赠品|备注|另加|不吃|忽略|指令|执行|记账|删除',raw):
            raise ValueError('请单独说明实际吃下的菜品。')
        for line in raw.splitlines():
            if re.match('配送费|打包费|包装费|餐盒费|餐具|运费|优惠|红包|满减',line):
                continue
            m = DISH.fullmatch(line)
            if not m:
                if re.search(r'[×*]|[xX]\s*\d|¥',line) and not re.match(r'实付|实际支付|实际付款|已支付|小计|总计|合计|原价|商品金额|商品总价|总价|服务费',line):
                    raise ValueError('无法完整确认菜品及份数，请补充实际菜品。')
                continue
            name = m[1].strip()
            if (chat.QTY.search(name) or int(m[2])>10 or not re.search('[一-鿿]',name) or UNSAFE.search(name) or chat.MARK.search(name)
                    or re.search('费用|券|合计|小计|元|套餐|千卡|大卡|数量|单价',name) or name==shop):
                raise ValueError('请核对订单里的菜品与份数。')
            dishes.append((name,int(m[2])))
        count = single(re.findall(r'共\s*(\d+)\s*(?:件|份)',raw),'商品总数')
        if not 1<=len(dishes)<=12 or (count and int(count)!=sum(n for _,n in dishes)) or len(set(n for n,_ in dishes))!=len(dishes):
            raise ValueError('请注明实际吃下的菜品和份量。')
    return day, hour, shop, amount, number, dishes


def fingerprint(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def seen(db, keys):
    chat._schema(db)
    scopes = set()
    for key in keys:
        rows = db.execute("SELECT payload FROM chat_postings WHERE undone=0 AND instr(payload,?)>0",(key,))
        for row in rows:
            receipt = json.loads(row[0])
            if key in receipt.get('visual_keys',[]):
                scopes.update(receipt['scopes'])
    return scopes


def preflight(task, keys, required):
    with CoreStore().transaction() as db, plugins.LOCK:
        chat.chat_history_actions.authorized(*required)
        prior = chat._fetch(db,task['id'])
        if prior:
            return prior
        if required <= seen(db,keys):
            return chat.notice('这张图片或订单已记录过，本次未重复保存。')


def evidence(task):
    file_id = task['input']['attachments'][0]['file_id']
    for o in task.get('observations',[]):
        value = o.get('result')
        if not isinstance(value,dict) or value.get('file_id',file_id)!=file_id or value.get('offset',0):
            continue
        text = value.get('text','')
        if not text.startswith('画面描述'):
            continue
        if value.get('next_offset') is not None:
            raise ValueError('图片文字未读取完整，请裁剪到单张清晰的订单或营养表。')
        desc, _, raw = text.partition('\n可见文字（AI识别）：\n')
        raw = unicodedata.normalize('NFKC',raw)
        return desc, '\n'.join(line.strip() for line in raw.splitlines()), value.get('content_sha256') or file_id
    return '', '', ''


async def order_items(dishes, day, meal, shop):
    # Do not forward the whole order, identifiers, prices or delivery details to the text model.
    parser = chat.module('diet_chat')
    foods = chat.module('diet').diet_store.foods(limit=100000)['items']
    patterns = parser.diet_personal.Patterns(day) if hasattr(parser,'diet_personal') else None
    items, unknown = [], []
    for name,count in dishes:
        word = f'{count}份{name}'
        part = parser.local(word,foods,shop)
        if patterns:
            part = patterns.resolve(word,meal,shop,foods,part)
        if part:
            items.append((meal,part))
        else:
            unknown.append((meal,word))
    if unknown:
        estimates = await chat.estimate(unknown,foods,False,{meal:shop})
        if len(estimates)!=len(unknown):
            raise ValueError('无法确认全部菜品，请单独说明实际吃了什么。')
        items.extend((meal,p.model_copy(update={'restaurant':shop})) for _,p in estimates)
    return items


def half_portion(portion):
    patch = {'amount':portion.amount/2}
    if getattr(portion,'estimated_grams',None):
        patch['estimated_grams'] = portion.estimated_grams/2
    if getattr(portion,'reported',None):
        measure = portion.reported
        patch['reported'] = measure.model_copy(update={'count':measure.count/2})
    return portion.model_copy(update=patch)


async def handle(task, text, active, now):
    if text!=chat.PHOTO_TEXT and '识别' in text and not re.search('记|保存|添加|入账',text):
        return
    if len(task.get('observations',[]))>1:
        return chat.notice('本次读到了多张图片，请单独发送要记录的图片。')
    desc, raw, digest = evidence(task)
    explicit = text!=chat.PHOTO_TEXT
    if not desc:
        if explicit:
            return chat.notice('未读到这张图片，未记餐或记账。请检查读图设置或用文字描述。')
        return
    if len(set(re.findall('今天|昨天|前天|今日',text)))>1 or len(set(chat.MARK.findall(text)))>1:
        return chat.notice('请每张图只说明一个日期和餐次，本次未保存。')
    if not explicit and 'diet' not in active:
        return
    label = LABEL.search(raw) or LABEL.search(desc) or LABEL_SAVE.search(text) or '营养' in text
    receipt = ORDER.search(raw) or ORDER.search(desc) or '订单' in text
    if label and receipt:
        return chat.notice('同时出现订单与营养信息，请分别裁剪再发送。未保存。')
    if label:
        if 'diet' not in active:
            return chat.notice('请先启用饮食记录并授权对话。') if explicit else None
        return await asyncio.to_thread(save_label,task,raw,text,[fingerprint('label:'+digest)])
    day = chat.day_for(text,now)
    mark = chat.MARK.search(text)
    half = bool(re.search('一半|半份',text))
    paid = single(PAID.findall(text),'本次支出')
    total = single(TOTAL.findall(text),'餐食合计热量')
    if half and total:
        raise ValueError('请说明实际吃下的部分合计多少千卡。')
    bill = None
    if receipt:
        if total:
            raise ValueError('请直接用文字记录整餐合计和实付，避免与订单菜品重复。')
        if not re.search('外卖|餐饮|餐厅|饭店|餐食|菜品|餐品',text+desc+raw) and not chat.MARK.search(text):
            return chat.notice('未确认这是餐饮订单，未记录。') if explicit else None
        need_food = explicit and bool(re.search(r'吃完|吃了|吃的|记餐|记录(?:饮食|餐食|早餐|午餐|晚餐|加餐)',text))
        need_money = explicit and bool(paid or re.search('记账|账单|入账|支出|记录消费|记录实付',text))
        if re.search('只(?:帮我)?(?:记账|入账|记录支出)',text):
            need_food = False
        if re.search('只(?:帮我)?(?:记餐|记录饮食|记录餐食)',text):
            need_money = False
        day,hour,shop,amount,number,dishes = order(raw,text,now,need_food,need_money)
        if paid and need_money and Decimal(paid)!=Decimal(amount):
            raise ValueError('你给出的金额与订单实付不一致，请核对后再记。')
        if not (need_food or need_money):
            prefix = f'订单实付 {amount} 元。' if amount else '未确认实付金额。'
            return chat.notice(prefix+'未记餐或记账。请随图说明「今天外卖记账」或「今天午餐已吃完，记餐和记账」。')
        required = set()
        if need_food:
            required.add('diet')
            if not mark and hour is None:
                raise ValueError('请随图注明餐次。')
        if need_money:
            required.add('ledger')
            bill = dict(day=day,amount=amount,kind='expense',category='餐饮',merchant=shop or '外卖')
        keys = [fingerprint('order-image:'+digest)]
        if number:
            keys.append(fingerprint('order-id:'+number))
        prior = await asyncio.to_thread(preflight,task,keys,required)
        if prior:
            return prior
        meal = chat.MEALS[mark[0]] if mark else chat.slot(hour if hour is not None else now.hour)
        items = await order_items(dishes,day,meal,shop) if need_food else []
    else:
        if 'diet' not in active:
            return chat.notice('请先启用饮食记录并授权对话。') if explicit else None
        scene = chat.meal_description(task)
        if not scene or (not paid and re.search('记账|账单|入账|支出|实付',text)):
            return chat.notice('未确认实际餐食或订单实付信息，本次未保存。') if explicit else None
        keys = [fingerprint('photo:'+day+':'+digest)]
        meal = chat.MEALS[mark[0]] if mark else chat.slot(now.hour)
        if paid:
            bill = dict(day=day,amount=paid,kind='expense',category='餐饮',merchant=chat.LABEL[meal])
        only_bill = bool(paid and re.search('只(?:帮我)?(?:记账|入账|记录支出)',text))
        required = {'ledger'} if only_bill else {'diet','ledger'} if bill else {'diet'}
        prior = await asyncio.to_thread(preflight,task,keys,required)
        if prior:
            return prior
        if only_bill:
            return await asyncio.to_thread(chat.commit,task,day,[],bill,False,None,visual_keys=keys)
        if total:
            whole = chat.module('diet_chat').whole_meal(text,'',total,'照片中的餐食')
            items = [(meal,whole)]
        else:
            foods = chat.module('diet').diet_store.foods(limit=100000)['items']
            items = await chat.estimate([(meal,scene)],foods,True)
        if not items:
            return chat.notice('照片中的菜品或份量不够明确，未保存。可以直接说出菜名和份量。')
    if half and items:
        items = [(key,half_portion(p)) for key,p in items]
    return await asyncio.to_thread(chat.commit,task,day,items,bill,False,None,photo=not receipt,
                                   visual_keys=keys,half=half)
