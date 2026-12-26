"""Account-local nutrition journal. Confirmed snapshots, reversible edits and bounded estimates."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import re
import unicodedata
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from .persistence.core_store import CoreStore

Number = Annotated[float, Field(ge=0, le=10000, allow_inf_nan=False, strict=True)]
Amount = Annotated[float, Field(gt=0, le=20000, allow_inf_nan=False, strict=True)]
JournalDate = Annotated[date, Field(ge=date(1900, 1, 1), le=date(2100, 12, 31))]
Meal = Literal['breakfast', 'lunch', 'dinner', 'snack']
Kind = Literal['training', 'rest']
COLLECTIONS = ('diet_foods', 'diet_entries', 'diet_drafts', 'diet_days', 'diet_profile', 'diet_weights', 'diet_audit')
NUTRIENTS = ('kcal', 'protein_g', 'carb_g', 'fat_g')
MEALS = {'breakfast': '早餐', 'lunch': '午餐', 'dinner': '晚餐', 'snack': '加餐'}
SOURCES = {
    'formula': 'https://pubmed.ncbi.nlm.nih.gov/2305711/',
    'energy_guard': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC5819889/',
    'dri': 'https://www.nal.usda.gov/human-nutrition-and-food-safety/dri-calculator',
}


class DietError(ValueError):
    def __init__(self, message, status=422):
        self.status = status
        super().__init__(message)


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class FoodInput(Input):
    name: str = Field(min_length=1, max_length=100)
    brand: str = Field(default='', max_length=80)
    aliases: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(default_factory=list, max_length=10)
    basis: Literal['100g', 'serving'] = '100g'
    serving_label: str = Field(default='份', min_length=1, max_length=15)
    serving_grams: Amount | None = None
    kcal: Number
    protein_g: Number | None = None
    carb_g: Number | None = None
    fat_g: Number | None = None
    source: Literal['user', 'label', 'estimate'] = 'user'
    source_note: str = Field(default='', max_length=500)
    pinned: bool = True

    @model_validator(mode='after')
    def plausible_basis(self):
        if self.basis == '100g' and self.kcal > 1000:
            raise ValueError('每100克热量超过合理范围，请核对计量基准')
        mass = 100 if self.basis == '100g' else self.serving_grams
        if mass and sum(value or 0 for value in (self.protein_g, self.carb_g, self.fat_g)) > mass * 1.05:
            raise ValueError('营养素重量合计超过食物重量，请核对每份与每100克的基准')
        return self


class ProfileInput(Input):
    age: int = Field(ge=19, le=78)
    sex: Literal['male', 'female']
    height_cm: Annotated[float, Field(ge=120, le=230, allow_inf_nan=False)]
    weight_kg: Annotated[float, Field(ge=35, le=250, allow_inf_nan=False)]
    rest_factor: Annotated[float, Field(ge=1.2, le=2.2, allow_inf_nan=False)] = 1.375
    training_factor: Annotated[float, Field(ge=1.2, le=2.2, allow_inf_nan=False)] = 1.55
    deficit_percent: Annotated[float, Field(ge=0, le=20, allow_inf_nan=False)] = 15
    protein_percent: Annotated[float, Field(ge=10, le=35, allow_inf_nan=False)] = 25
    fat_percent: Annotated[float, Field(ge=20, le=35, allow_inf_nan=False)] = 30
    training_weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(default_factory=lambda: [0, 2, 4], max_length=7)
    general_adult_confirmed: bool = False

    @model_validator(mode='after')
    def balanced(self):
        if not 45 <= 100 - self.protein_percent - self.fat_percent <= 65:
            raise ValueError('碳水比例需在45%至65%之间，请调整蛋白质或脂肪比例')
        if self.training_factor < self.rest_factor:
            raise ValueError('训练日活动系数不能小于休息日')
        self.training_weekdays = sorted(set(self.training_weekdays))
        return self


class ProfileSave(ProfileInput):
    expected_revision: int | None = Field(default=None, ge=1)


class PortionInput(Input):
    food_id: str | None = Field(default=None, max_length=80)
    name: str = Field(default='', max_length=100)
    amount: Amount | None = None
    unit: Literal['g', 'serving'] = 'g'
    kcal: Number | None = None
    protein_g: Number | None = None
    carb_g: Number | None = None
    fat_g: Number | None = None
    notes: str = Field(default='', max_length=300)


class ReportedMeasure(Input):
    count: Amount
    label: str = Field(pattern=r'^(克|个|枚|碗|份|杯|盒|根|片|瓶|盘|只|袋)$')


class ChatPortion(PortionInput):
    """Internal only. The public draft schema cannot override a linked food."""
    restaurant: str = Field(default='', max_length=80)
    declared: bool = False
    reported: ReportedMeasure | None = None
    personal: bool = False
    repeat_id: str | None = None
    repeat_revision: int | None = None
    estimated_grams: Amount | None = None  # Total weight across the reported servings.
    serving_label: str = Field(default='份', min_length=1, max_length=15)


class DraftInput(Input):
    day: JournalDate
    meal: Meal = 'lunch'
    items: list[PortionInput] = Field(min_length=1, max_length=20)
    note: str = Field(default='', max_length=500)
    client_token: str | None = Field(default=None, min_length=8, max_length=80, pattern=r'^[\w-]+$')


class DraftEdit(DraftInput):
    expected_revision: int = Field(ge=1)


class Revision(Input):
    expected_revision: int = Field(ge=1)


class EntryEdit(Revision):
    amount: Amount
    unit: Literal['g', 'serving']
    meal: Meal
    note: str = Field(default='', max_length=500)


class DayInput(Input):
    kind: Kind
    expected_revision: int = Field(default=0, ge=0)


class WeightInput(Input):
    day: JournalDate
    weight_kg: Annotated[float, Field(ge=25, le=300, allow_inf_nan=False, strict=True)]
    expected_revision: int = Field(default=0, ge=0)
    note: str = Field(default='', max_length=300)


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def normalized(value):
    return re.sub(r'[\s·•的,，、]+', '', unicodedata.normalize('NFKC', value).casefold())


def rounded(value):
    return float(Decimal(str(value)).quantize(Decimal('.1'), rounding=ROUND_HALF_UP))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def calculate_targets(profile):
    """Mifflin–St Jeor REE; activity factors/deficit are visible app assumptions."""
    p = ProfileInput.model_validate(profile)
    bmi = p.weight_kg / (p.height_cm / 100) ** 2
    if not p.general_adult_confirmed or not 18.5 <= bmi < 40:
        return {'available': False, 'bmi': rounded(bmi), 'reason': '自动估算仅适用于已确认的一般健康成人场景及BMI 18.5至39.9；仍可继续记录饮食和体重。', 'sources': SOURCES}
    ree = 10 * p.weight_kg + 6.25 * p.height_cm - 5 * p.age + (5 if p.sex == 'male' else -161)
    floor = 1500 if p.sex == 'male' else 1200
    days = {}
    for kind, factor in [('rest', p.rest_factor), ('training', p.training_factor)]:
        maintenance = ree * factor
        energy = max(floor, round(maintenance * (1 - p.deficit_percent / 100) / 10) * 10)
        if energy > maintenance:
            return {'available': False, 'bmi': rounded(bmi), 'reason': '计算结果不适合自动设置减脂目标，请按专业建议核对；记餐仍可使用。', 'sources': SOURCES}
        days[kind] = {'kcal': energy, 'protein_g': rounded(energy * p.protein_percent / 400),
                      'fat_g': rounded(energy * p.fat_percent / 900),
                      'carb_g': rounded(energy * (100 - p.protein_percent - p.fat_percent) / 400),
                      'factor': factor, 'maintenance_kcal': round(maintenance), 'floor_applied': energy == floor}
    return {'available': True, 'bmi': rounded(bmi), 'ree_kcal': round(ree), **days, 'sources': SOURCES,
            'method': 'Mifflin–St Jeor + 用户选择的活动系数与热量缺口；均为估算，不是个体医疗处方。'}


# Explicit generic estimates, not restaurant/brand facts or a certified food database.
_ESTIMATES = [
    ('rice', '米饭（熟）', ['米饭'], 116, 2.6, 25.9, .3),
    ('chicken', '鸡胸肉（熟）', ['鸡胸肉'], 165, 31, 0, 3.6),
    ('egg', '鸡蛋（熟）', ['鸡蛋'], 155, 13, 1.1, 10.6),
    ('milk', '纯牛奶', ['牛奶'], 61, 3.2, 4.8, 3.3),
    ('oats', '燕麦片（干）', ['燕麦片', '燕麦'], 379, 13.2, 67.7, 6.5),
    ('banana', '香蕉（可食部分）', ['香蕉'], 89, 1.1, 22.8, .3),
    ('broccoli', '西兰花', [], 34, 2.8, 6.6, .4),
    ('tofu', '豆腐', [], 81, 8.1, 4.2, 3.7),
    ('oil', '食用油', [], 900, 0, 0, 100),
    # USDA SR28, boiled/drained, NDB 11423, 11117 (pak choi proxy), 11136.
    ('pumpkin', '南瓜', ['熟南瓜','水煮南瓜'], 20, .72, 4.90, .07),
    ('greens', '青菜', ['小青菜','小白菜','上海青','油菜','水煮青菜'], 12, 1.56, 1.78, .16),
    ('cauliflower', '花菜', ['菜花','花椰菜','白花菜','水煮花菜'], 23, 1.84, 4.11, .45),
]
VEGETABLE_PORTIONS = {'ref:pumpkin', 'ref:greens', 'ref:cauliflower'}
REFERENCE_FOODS = {
    'ref:' + key: {'id': 'ref:' + key, 'name': name, 'brand': '', 'aliases': aliases, 'basis': '100g',
        'serving_label': '份', 'serving_grams': None, 'kcal': kcal, 'protein_g': protein,
        'carb_g': carbs, 'fat_g': fat, 'source': 'estimate', 'source_note': '通用食物估算；实际数值随品种和烹饪变化，可用自己的标签或数据新建常吃食物。',
        'pinned': False, 'revision': 1, 'status': 'active', 'reference': True}
    for key, name, aliases, kcal, protein, carbs, fat in _ESTIMATES}
for _key in VEGETABLE_PORTIONS:
    REFERENCE_FOODS[_key].update(serving_grams=100,
        source_note='按水煮熟重估算，每份暂按 100 克，未计额外用油和调料。青菜以小白菜为参考。')


def portion_totals(food, amount, unit):
    if amount is None:
        return {key: None for key in NUTRIENTS}
    grams = Decimal(str(amount)) if unit == 'g' else (Decimal(str(amount)) * Decimal(str(food['serving_grams'])) if food.get('serving_grams') else None)
    if food['basis'] == '100g':
        if grams is None:
            raise DietError('该食物按100克计量，请填写克重或先设置每份克重')
        scale = Decimal(str(grams)) / 100
    else:
        if unit == 'g' and not food.get('serving_grams'):
            raise DietError('该餐品按份固定热量，尚未设置每份克重，请按份记录')
        scale = Decimal(str(amount)) if unit == 'serving' else Decimal(str(amount)) / Decimal(str(food['serving_grams']))
    return {key: None if food.get(key) is None else rounded(Decimal(str(food[key])) * scale) for key in NUTRIENTS}


def meal_detail(item):
    if item['food']['name'] not in ('整餐','套餐') or '合计热量' not in item.get('notes',''):
        return None
    return item['notes'].partition(' · ')[2]


def detail_foods(detail):
    """Rebuild comparable dish names from older snapshots as well as current records."""
    from . import diet_chat as parser
    result=set()
    for piece in parser.words(detail,[]):
        text=parser.strip_qualifiers(parser.CAL.sub('',piece))
        name=normalized(parser.chat.QTY.sub('',text).strip('的 ：:（）()'))
        if not name or parser.modifier_only(name):continue
        # Old note trimming could leave the final 熟 marker without its closing parenthesis.
        name=re.sub(r'\(熟\)?$','',name)
        name=parser.FOOD_ALIAS.get(name,name)
        ref=next((f for f in REFERENCE_FOODS.values()
                  if name in {normalized(f['name']),*map(normalized,f['aliases'])}),None)
        result.add(normalized(ref['name']) if ref else name)
    return frozenset(result)


def covers(detail,food):
    names={normalized(n) for n in (food['name'],*food.get('aliases',[])) if n}
    dishes=detail_foods(detail)
    return bool(names & dishes) or any(dishes & detail_foods(name) for name in names)


def source_info(item):
    f=item['food']
    scope='meal' if meal_detail(item) is not None else 'item'
    if item.get('replaces'):source='corrected'
    elif item.get('repeated'):source='repeated'
    elif f.get('source_note')=='个人历史估算':source='personal'
    elif f.get('reference'):source='reference'
    elif f.get('id'):source='fixed'
    elif f['source']=='estimate':source='ai'
    else:source='declared'
    return dict(scope=scope,source=source,approximate=source in ('reference','ai','personal') or
                (source=='repeated' and f['source']=='estimate') or '沿用常吃份量' in item.get('notes','') or
                '（约）' in item.get('notes','') or '估算份量' in item.get('notes',''))


def portion_identity(item):
    """Match actual food snapshots across chat, manual drafts and restored data."""
    food=item['food']
    brand=normalized(food.get('brand',''))
    names={normalized(n) for n in (food['name'],*food.get('aliases',[])) if n}
    names|={n[len(brand):] for n in names if brand and n.startswith(brand) and len(n)>len(brand)}
    names|={n.removesuffix('(熟)') for n in names}
    for key in ('米饭','鸡蛋','鸡胸肉'):
        if names & {key,'熟'+key,'白'+key,'水煮'+key}:
            names.add(key)
    detail=meal_detail(item)
    if detail is not None:
        names={'整餐|'+ '|'.join(sorted(detail_foods(detail)))}
        brand=''
    grams=item['amount'] if item['unit']=='g' else (
        item['amount']*food['serving_grams'] if food.get('serving_grams') else None)
    amount=('g',round(grams,5)) if grams is not None else (item['unit'],item['amount'])
    # AI weight can vary between two concurrent estimates of the same serving.
    serving=(food.get('serving_label','份'),item['amount']) if item['unit']=='serving' else None
    return brand,names,amount,item['totals']['kcal'],serving


def same_portion(a,b):
    brand,names,amount,kcal,serving=a
    other,aliases,qty,energy,prior_serving=b
    if brand and other and brand!=other:return False
    if not names.intersection(aliases):return False
    if serving and prior_serving:return serving==prior_serving
    return amount==qty or (amount[0]!=qty[0] and kcal and kcal==energy)


def totals(items):
    result = {'items': len(items), 'estimated_items': sum(item['food']['source'] == 'estimate' for item in items)}
    for key in NUTRIENTS:
        values = [item['totals'].get(key) for item in items]
        known = [value for value in values if value is not None]
        result[key] = rounded(sum(known)) if known else (0 if not items else None)
        result[key + '_missing'] = len(items) - len(known)
    return result


class DietStore:
    @contextmanager
    def transaction(self):
        with CoreStore().transaction() as db:
            db.executemany('INSERT OR IGNORE INTO collections(name) VALUES (?)', [(name,) for name in COLLECTIONS])
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS diet_draft_token ON records(source_id) WHERE collection='diet_drafts' AND source_id IS NOT NULL")
            yield db

    @staticmethod
    def one(db, collection, identity):
        row = db.execute('SELECT body FROM records WHERE collection=? AND id=?', (collection, identity)).fetchone()
        return json.loads(row[0]) if row else None

    @staticmethod
    def rows(db, collection, *, day=None, status=None, limit=10000, start=None, end=None, newest=False):
        sql = 'SELECT body FROM records WHERE collection=?'; args = [collection]
        if day is not None: sql += ' AND category=?'; args.append(str(day))
        if status is not None: sql += ' AND status=?'; args.append(status)
        if start is not None: sql += ' AND category>=?'; args.append(str(start))
        if end is not None: sql += ' AND category<=?'; args.append(str(end))
        rows = [json.loads(row[0]) for row in db.execute(sql + (' ORDER BY position DESC' if newest else ' ORDER BY position') + ' LIMIT ?', (*args, limit + 1))]
        if len(rows) > limit: raise DietError('记录数量超出本次读取范围，请缩小日期范围或搜索条件', 413)
        return rows

    @staticmethod
    def put(db, collection, row):
        position = db.execute('SELECT position FROM records WHERE collection=? AND id=?', (collection, row['id'])).fetchone()
        if position is None:
            position = (db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM records WHERE collection=?', (collection,)).fetchone()[0],)
        db.execute('''INSERT INTO records(collection,id,position,body,category,status,source_id) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(collection,id) DO UPDATE SET body=excluded.body,category=excluded.category,status=excluded.status,source_id=excluded.source_id''',
            (collection, row['id'], position[0], json.dumps(row, ensure_ascii=False), row.get('day'), row.get('status'), row.get('source_id')))

    def audit(self, db, kind, identity, before=None, after=None):
        self.put(db, 'diet_audit', {'id': uuid4().hex, 'kind': kind, 'entity_id': identity, 'at': now(),
            'before_revision': (before or {}).get('revision'), 'after_revision': (after or {}).get('revision')})

    @staticmethod
    def check_revision(row, expected):
        if (row or {}).get('revision', 0) != expected:
            raise DietError('数据已在其他页面更新，请刷新后再保存，当前改动未覆盖新版本', 409)

    def foods(self, query='', include_archived=False, limit=100):
        with self.transaction() as db: rows = self.rows(db, 'diet_foods', status=None if include_archived else 'active')
        rows += list(REFERENCE_FOODS.values())
        query = normalized(query)
        rows = [row for row in rows if not query or query in normalized(row['name'] + row['brand'] + ' '.join(row['aliases']))]
        rows.sort(key=lambda row: (not row['pinned'], bool(row.get('reference')), row['name']))
        return {'items': rows[:limit], 'total': len(rows), 'has_more': len(rows) > limit}

    def food(self, db, identity):
        row = REFERENCE_FOODS.get(identity) or self.one(db, 'diet_foods', identity)
        if not row or row['status'] != 'active': raise DietError('食物不存在、已归档或不属于当前账号', 404)
        return row

    def save_food(self, data: FoodInput, identity=None, expected=None):
        body = data.model_dump(mode='json')
        with self.transaction() as db:
            before = self.food(db, identity) if identity else None
            if before and before.get('reference'): raise DietError('通用估算条目不可修改，请另存为自己的常吃食物')
            if before: self.check_revision(before, expected)
            body.update(id=identity or 'food_' + uuid4().hex, revision=(before or {}).get('revision', 0) + 1,
                        status='active', created_at=(before or {}).get('created_at', now()), updated_at=now(), reference=False)
            self.put(db, 'diet_foods', body); self.audit(db, 'food.saved', body['id'], before, body)
            return body

    def archive_food(self, identity, expected, restore=False):
        with self.transaction() as db:
            row = self.one(db, 'diet_foods', identity)
            if not row: raise DietError('常吃食物不存在', 404)
            self.check_revision(row, expected)
            before = dict(row); row.update(status='active' if restore else 'archived', revision=row['revision'] + 1, updated_at=now())
            self.put(db, 'diet_foods', row); self.audit(db, 'food.restored' if restore else 'food.archived', identity, before, row)
            return row

    def profile(self):
        with self.transaction() as db: row = self.one(db, 'diet_profile', 'profile')
        return {'profile': row, 'targets': calculate_targets({key: value for key, value in row.items() if key in ProfileInput.model_fields}) if row else None}

    def save_profile(self, data: ProfileSave):
        body = data.model_dump(mode='json', exclude={'expected_revision'})
        with self.transaction() as db:
            old = self.one(db, 'diet_profile', 'profile')
            self.check_revision(old, data.expected_revision if old else (data.expected_revision or 0))
            body.update(id='profile', revision=(old or {}).get('revision', 0) + 1, updated_at=now())
            self.put(db, 'diet_profile', body); self.audit(db, 'profile.saved', 'profile', old, body)
        return self.profile()

    def day_plan(self, db, day, kind=None, save=False):
        day = str(day)
        old = self.one(db, 'diet_days', day)
        if old and kind is None: return old
        profile = self.one(db, 'diet_profile', 'profile')
        if kind is None:
            kind = 'training' if profile and date.fromisoformat(day).weekday() in profile['training_weekdays'] else 'rest'
        targets = calculate_targets({k: v for k, v in profile.items() if k in ProfileInput.model_fields}) if profile else None
        row = {'id': day, 'day': day, 'kind': kind, 'target': targets[kind] if targets and targets['available'] else None,
               'profile_revision': profile['revision'] if profile else None, 'revision': (old or {}).get('revision', 0) + 1,
               'saved': save, 'updated_at': now()}
        if save: self.put(db, 'diet_days', row)
        else: row['revision'] = 0
        return row

    def set_day(self, day, data: DayInput):
        with self.transaction() as db:
            old = self.one(db, 'diet_days', str(day)); self.check_revision(old, data.expected_revision)
            result = self.day_plan(db, str(day), data.kind, True)
            self.audit(db, 'day.updated', str(day), old, result)
            return result

    def resolve(self, db, item: PortionInput, origin):
        if isinstance(item,ChatPortion) and item.repeat_id and origin=='ai':
            original=self.one(db,'diet_entries',item.repeat_id)
            if not original or original['status']!='active' or original['revision']!=item.repeat_revision:
                raise DietError('原餐食已有变化，请核对后再试。',409)
            return dict(item_id=uuid4().hex,repeated=True,
                        **{k:original[k] for k in ('food','amount','unit','totals','notes')})
        if isinstance(item, ChatPortion) and (item.declared or item.personal):
            # A one-off report is an independent snapshot, never an edit to a preset.
            food = FoodInput(name=item.name, brand=item.restaurant, kcal=item.kcal,
                             basis='100g' if item.unit=='g' else 'serving',
                             serving_label=item.serving_label,
                             source='estimate' if item.personal else 'user',
                             source_note='个人历史估算' if item.personal else '本次用户提供').model_dump()
            food.update(id=None, revision=1)
        elif isinstance(item, ChatPortion) and item.estimated_grams is not None and origin=='ai':
            # Internal estimate only. Do not create or replace a saved favorite.
            per_serving=item.estimated_grams/item.amount if item.unit=='serving' else None
            food=FoodInput(name=item.name,brand=item.restaurant,kcal=item.kcal,basis='100g',
                           serving_label=item.serving_label,serving_grams=per_serving,pinned=False,
                           source='estimate',source_note='AI 根据菜名和做法估算，实际用油和份量可能不同。').model_dump()
            food.update(id=None,revision=1)
        elif item.food_id:
            food = self.food(db, item.food_id)
        else:
            names = normalized(item.name)
            custom = self.rows(db, 'diet_foods', status='active')
            matches = [f for f in custom if names and names in {normalized(f['name']), normalized(f['brand'] + f['name']), *map(normalized, f['aliases'])}]
            if len(matches) > 1: raise DietError('同名食物不止一项，请从常吃食物中选择具体餐品')
            references = [f for f in REFERENCE_FOODS.values() if names in {normalized(f['name']), *map(normalized, f['aliases'])}]
            food = next(iter(matches or references), None)
            if not food:
                if not item.name: raise DietError('请填写食物名称或选择常吃食物')
                food = {'id': None, 'name': item.name, 'brand': '', 'aliases': [], 'basis': '100g' if item.unit == 'g' else 'serving',
                        'serving_label': '份', 'serving_grams': None, 'source': 'estimate' if origin == 'ai' else 'user',
                        'source_note': 'AI估算，确认前请核对' if origin == 'ai' else '本次手动填写', 'revision': 1,
                        **{key: getattr(item, key) for key in NUTRIENTS}}
                try:
                    FoodInput.model_validate({**{k:v for k,v in food.items() if k in FoodInput.model_fields},'kcal': food['kcal'] if food['kcal'] is not None else 0})
                except ValueError: raise DietError('食物的营养值与计量基准不匹配，请核对每份或每100克的数据') from None
        if isinstance(item, ChatPortion) and item.restaurant:
            food = {**food, 'brand': item.restaurant}
        # A model's nutrient guess never overrides a linked food.
        observed={'reported':item.reported.model_dump()} if isinstance(item,ChatPortion) and item.reported else {}
        return {**observed,'item_id': uuid4().hex, 'food': json.loads(json.dumps(food)), 'amount': item.amount, 'unit': item.unit,
                'notes': item.notes, 'totals': portion_totals(food, item.amount, item.unit)}

    def make_draft(self, data: DraftInput, *, origin='manual', raw_text='', identity=None, expected=None):
        signature = digest({'data': data.model_dump(mode='json'), 'origin': origin, 'text': raw_text})
        with self.transaction() as db:
            if data.client_token and not identity:
                found = db.execute("SELECT body FROM records WHERE collection='diet_drafts' AND source_id=?", ('diet-draft:' + data.client_token,)).fetchone()
                if found:
                    old = json.loads(found[0])
                    if old['request_hash'] != signature: raise DietError('同一请求标识不能用于不同的记餐内容', 409)
                    return old
            old = self.one(db, 'diet_drafts', identity) if identity else None
            if identity and not old: raise DietError('草稿不存在', 404)
            if old:
                if old['status'] != 'draft': raise DietError('草稿已确认，不能再次编辑', 409)
                self.check_revision(old, expected)
                origin, raw_text = old['origin'], old['raw_text']
                for previous in old['items']:
                    food = previous['food']
                    if food.get('id') and not food.get('reference') and any(item.food_id == food['id'] for item in data.items):
                        if self.food(db, food['id'])['revision'] != food['revision']:
                            raise DietError('常吃食物已更新，请重新生成草稿并核对新数值', 409)
            items = [self.resolve(db, item, origin) for item in data.items]
            row = {'id': identity or 'draft_' + uuid4().hex, 'day': str(data.day), 'meal': data.meal, 'items': items,
                   'note': data.note, 'origin': origin, 'raw_text': raw_text, 'status': 'draft', 'totals': totals(items),
                   'revision': (old or {}).get('revision', 0) + 1, 'created_at': (old or {}).get('created_at', now()),
                   'updated_at': now(), 'request_hash': old.get('request_hash', signature) if old else signature,
                   'source_id': old.get('source_id') if old else ('diet-draft:' + data.client_token if data.client_token else None)}
            self.put(db, 'diet_drafts', row); self.audit(db, 'draft.saved', row['id'], old, row)
            return row

    @staticmethod
    def check_meal_overlap(items, existing):
        seen=list(existing)
        for new in items:
            for old in seen:
                a,b=meal_detail(new),meal_detail(old)
                if a is None and b is None:continue
                if a is not None and b is not None:
                    first,second=detail_foods(a),detail_foods(b)
                    if first==second and new['totals']['kcal']==old['totals']['kcal']:
                        continue
                    overlap=not first or not second or bool(first & second)
                else:
                    detail,other=(a,old) if a is not None else (b,new)
                    overlap=not detail or covers(detail,other['food'])
                if overlap:
                    raise DietError('这餐的合计与已有内容可能重叠。请在饮食记录中使用「修正热量」核对，避免重复计算。',409)
            seen.append(new)

    def confirm(self, identity, expected, *, separate=False):
        with self.transaction() as db:
            draft = self.one(db, 'diet_drafts', identity)
            if not draft: raise DietError('草稿不存在或不属于当前账号', 404)
            if draft['status'] == 'confirmed':
                return {'entries': [self.one(db, 'diet_entries', key) for key in draft['entry_ids']], 'already_confirmed': True}
            if draft['status'] != 'draft': raise DietError('草稿已丢弃，请重新添加', 409)
            self.check_revision(draft, expected)
            entries = []
            skipped = []
            existing=[] if separate else [r for r in self.rows(db,'diet_entries',day=draft['day'],status='active')
                                          if r['meal']==draft['meal']]
            self.check_meal_overlap(draft['items'],existing)
            prior=[portion_identity(r) for r in existing]
            for item in draft['items']:
                if item['amount'] is None or item['food'].get('kcal') is None:
                    raise DietError('请先补充每项食物的用量和热量，再确认入账')
                food = item['food']
                if food['id'] and not food.get('reference'):
                    current = self.food(db, food['id'])
                    if current['revision'] != food['revision']: raise DietError('常吃食物已更新，请刷新草稿并核对新数值', 409)
                key=portion_identity(item)
                match=next((old for old in prior if same_portion(key,old)),None)
                if match is not None:
                    if source_info(item)['source']=='declared' and key[3]!=match[3]:
                        raise DietError('同一道菜已记录不同热量，请在饮食记录中使用「修正热量」核对。',409)
                    skipped.append(food['name'])
                    continue
                prior.append(key)
                row = {'id': 'entry_' + uuid4().hex, 'day': draft['day'], 'meal': draft['meal'], **item,
                       'note': draft['note'], 'draft_id': identity, 'revision': 1, 'status': 'active', 'created_at': now(), 'updated_at': now()}
                self.put(db, 'diet_entries', row); entries.append(row)
            if entries:self.day_plan(db, draft['day'], save=True)
            draft.update(status='confirmed', entry_ids=[entry['id'] for entry in entries], revision=draft['revision'] + 1, updated_at=now())
            self.put(db, 'diet_drafts', draft); self.audit(db, 'draft.confirmed', identity, after=draft)
            return {'entries': entries, 'already_confirmed': False, 'skipped':skipped}

    def entry(self, identity, patch=None, expected=None, deleted=None):
        with self.transaction() as db:
            row = self.one(db, 'diet_entries', identity)
            if not row: raise DietError('饮食记录不存在或不属于当前账号', 404)
            self.check_revision(row, expected)
            if row.get('superseded_by') or row.get('correction_undone'):
                raise DietError('这是热量修正保留的原记录，请使用撤销修正',409)
            if patch and (row.get('replaces') or meal_detail(row) is not None):
                raise DietError('请使用修正热量调整合计或修正记录',409)
            before = dict(row)
            if patch:
                if row['status'] != 'active': raise DietError('请先恢复这条记录', 409)
                if (row['amount'],row['unit'])!=(patch.amount,patch.unit):
                    row.pop('reported',None)
                row.update(amount=patch.amount, unit=patch.unit, meal=patch.meal, note=patch.note)
                row['totals'] = portion_totals(row['food'], patch.amount, patch.unit)
            if deleted is not None: row['status'] = 'deleted' if deleted else 'active'
            if row['status']=='active' and any(before[k]!=row[k] for k in ('meal','unit','amount','status')):
                others=[r for r in self.rows(db,'diet_entries',day=row['day'],status='active')
                        if r['meal']==row['meal'] and r['id']!=identity]
                self.check_meal_overlap([row],others)
                key=portion_identity(row)
                if any(same_portion(key,portion_identity(old)) for old in others):
                    raise DietError('这一餐已有相同食物和份量，未重复添加。',409)
            row.update(revision=row['revision'] + 1, updated_at=now())
            self.put(db, 'diet_entries', row); self.audit(db, 'entry.deleted' if deleted else 'entry.updated', identity, before, row)
            return row

    def save_weight(self, data: WeightInput):
        if data.day > date.today(): raise DietError('体重只能记录今天或过去的实测值')
        with self.transaction() as db:
            old = self.one(db, 'diet_weights', str(data.day)); self.check_revision(old, data.expected_revision)
            row = {'id': str(data.day), 'day': str(data.day), 'weight_kg': data.weight_kg, 'note': data.note,
                   'revision': (old or {}).get('revision', 0) + 1, 'updated_at': now()}
            self.put(db, 'diet_weights', row); self.audit(db, 'weight.saved', row['id'], old, row)
            return row

    def summary(self, day):
        day = str(day)
        with self.transaction() as db:
            entries = self.rows(db, 'diet_entries', day=day, status='active')
            deleted = [r for r in self.rows(db, 'diet_entries', day=day, status='deleted')
                       if not r.get('superseded_by') and not r.get('correction_undone')]
            drafts = self.rows(db, 'diet_drafts', day=day, status='draft', newest=True)
            plan = self.day_plan(db, day)
            weight = self.one(db, 'diet_weights', day)
        return {'day': day, 'plan': plan, 'totals': totals(entries), 'entries': entries,
                'drafts': sorted(drafts, key=lambda item: item['created_at'], reverse=True), 'weight': weight, 'deleted_entries': deleted,
                'future': day > date.today().isoformat(), 'meals': {meal: totals([row for row in entries if row['meal'] == meal]) for meal in MEALS},
                'note': '仅统计已确认的记录；未记录不代表未进食，营养未填不按零处理。'}

    def trends(self, end: date, days=30):
        start = end - timedelta(days=days - 1)
        with self.transaction() as db:
            entries = self.rows(db, 'diet_entries', status='active', limit=50000, start=start, end=end)
            weights = self.rows(db, 'diet_weights', limit=20000, start=start - timedelta(days=6), end=min(end, date.today()))
            plans = {row['day']: row for row in self.rows(db, 'diet_days', limit=20000, start=start, end=end)}
        entries = [row for row in entries if str(start) <= row['day'] <= str(end)]
        weights = sorted([row for row in weights if str(start - timedelta(days=6)) <= row['day'] <= str(end)], key=lambda row: row['day'])
        points = []
        for offset in range(days):
            day = start + timedelta(days=offset); key = str(day)
            rows = [row for row in entries if row['day'] == key]
            measured = next((row['weight_kg'] for row in weights if row['day'] == key), None)
            window = [row['weight_kg'] for row in weights if str(day - timedelta(days=6)) <= row['day'] <= key]
            points.append({'day': key, 'kcal': totals(rows)['kcal'] if rows else None, 'entry_count': len(rows),
                           'weight_kg': measured, 'weight_average_7d': rounded(sum(window) / len(window)) if window and day<=date.today() else None,
                           'weight_samples_7d': len(window), 'target_kcal': (plans.get(key, {}).get('target') or {}).get('kcal')})
        actual = [point for point in points if point['day'] <= date.today().isoformat()]
        logged = [point for point in actual if point['entry_count']]
        return {'points': points, 'days': days, 'recorded_days': len(logged),
                'average_recorded_kcal': rounded(sum(point['kcal'] for point in logged) / len(logged)) if logged else None,
                'note': '热量均值仅基于有记录的日期，不代表完整摄入；体重均线按过去7个自然日内的实测值计算，缺测不补零。'}

    def discard_draft(self, identity, expected):
        with self.transaction() as db:
            row = self.one(db, 'diet_drafts', identity)
            if not row: raise DietError('草稿不存在', 404)
            self.check_revision(row, expected)
            if row['status'] != 'draft': raise DietError('只能丢弃未确认草稿', 409)
            before = dict(row); row.update(status='discarded', revision=row['revision'] + 1, updated_at=now())
            self.put(db, 'diet_drafts', row); self.audit(db, 'draft.discarded', identity, before, row)
            return row


diet_store = DietStore()
