"""Account-local meal patterns inferred on demand, never a second nutrition database."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from . import chat_records as chat
from .diet import ChatPortion, ReportedMeasure, diet_store, normalized, meal_detail

WINDOW=90


def recent(day, *, include_repeats=False):
    stop=date.fromisoformat(str(day))
    with diet_store.transaction() as db:
        rows=diet_store.rows(db,'diet_entries',start=stop-timedelta(days=WINDOW),
                             end=stop-timedelta(days=1),status='active',limit=50000)
    return [r for r in rows if include_repeats or not r.get('repeated')]


def key(name):
    from .diet_chat import FOOD_ALIAS
    name=normalized(name).removesuffix('(熟)')
    return FOOD_ALIAS.get(name,name)


def observation(word):
    matches=list(chat.QTY.finditer(word))
    if len(matches)!=1 or matches[0][2].lower() in ('毫升','ml'):return
    amount,unit=chat.amount(matches[0])
    return ReportedMeasure(count=amount,label='克' if unit=='g' else matches[0][2])


def attach(portion,word):
    measure=observation(word)
    if measure:
        portion.reported=measure
        if portion.declared and portion.unit=='serving':portion.serving_label=measure.label
    return portion


def stable(samples,minimum,*,exact=False):
    """A day gets at most one vote. Disagreement is a reason to fall back."""
    values=[]
    for day in sorted(samples,reverse=True)[:5]:
        if len(samples[day])!=1:return
        values.append(next(iter(samples[day])))
    if len(values)<minimum:return
    center=median(values)
    if not center or max(values)-min(values)>(0 if exact else center*.1):return
    return center,len(values)


class Patterns:
    def __init__(self,day):
        self.day=day
        self.by_food=None

    def samples(self,meal,place,name):
        if self.by_food is None:
            self.by_food=defaultdict(list)
            for r in recent(self.day) if self.day else []:
                if meal_detail(r) is not None:continue
                f=r['food']
                if not r.get('reported'):
                    # Older records cannot distinguish a default serving from a measured bowl.
                    # Only an explicit gram-based, user-declared snapshot is unambiguous.
                    if not (r['unit']=='g' and f.get('source_note')=='本次用户提供'
                            and r.get('notes')=='本次提供' and not f.get('id') and r['revision']==1):continue
                    r={**r,'reported':dict(count=r['amount'],label='克')}
                self.by_food[r['meal'],normalized(f['brand']),key(f['name'])].append(r)
        return self.by_food.get((meal,normalized(place),key(name)),())

    def resolve(self,word,meal,place,foods,known):
        from .diet_chat import CAL,measured_dish,local
        if CAL.search(word):
            return attach(known,word) if known else None
        dish=measured_dish(word)
        if not dish:return known
        name,count,unit,label=dish
        measure=observation(word)
        if unit=='g':label='克'
        if chat.QTY.search(word) and not measure:return known
        if known and known.food_id and not known.food_id.startswith('ref:') and measure:
            return attach(known,word)
        samples=self.samples(meal,place,name)
        inferred=False
        portion_note=''
        if not measure and samples:
            latest=max(samples,key=lambda r:r['day'])
            proposed=latest['reported']['label']
            qty=defaultdict(set)
            for row in samples:
                observed=row['reported']
                qty[row['day']].add(observed['count'] if observed['label']==proposed else 0)
            habitual=stable(qty,3,exact=proposed!='克')
            if habitual:
                count,days=habitual
                unit='g' if proposed=='克' else 'serving'
                label=proposed
                portion_note=f'沿用常吃份量（{days} 天）'
                inferred=True
                if known:
                    known=local(f'{count:g}{label}{name}',foods,place)
                    if known:known.notes=portion_note
        fallback=attach(known,word) if known else None
        if known and known.food_id and not known.food_id.startswith('ref:'):return fallback
        # Without an observed or established serving, do not assume that one bowl equals one serving.
        if not measure and not inferred:return fallback
        values=defaultdict(set)
        for row in samples:
            f=row['food']
            observed=row['reported']
            if observed['label']!=label or f.get('id') or f['source']!='user':continue
            if '（约）' in row.get('notes',''):continue
            basis=row['totals']['kcal']/observed['count']*(100 if unit=='g' else 1)
            values[row['day']].add(round(basis,3))
        match=stable(values,2)
        if not match:return fallback
        basis,days=match
        if basis>10000 or (unit=='g' and basis>1000):return fallback
        detail=f'同店同餐次的 {days} 天记录' if place else f'同餐次的 {days} 天记录'
        return ChatPortion(name=name,amount=count,unit=unit,kcal=basis,personal=True,
                           serving_label=label,restaurant=place,reported=measure,
                           notes='，'.join(filter(None,[detail,portion_note])))


def same_shop(day,meal,mode):
    groups=defaultdict(set)
    for row in recent(day,include_repeats=mode=='昨天那家'):
        if row['meal']==meal:groups[row['day']].add(row['food']['brand'])
    if mode=='昨天那家':
        dates=[str(date.fromisoformat(day)-timedelta(days=1))]
    else:
        dates=sorted(groups,reverse=True)[:3]
        if len(dates)<3:raise ValueError('常去的店还不够明确，请补充店名。')
    places=set().union(*(groups[d] for d in dates))
    if len(places)!=1 or '' in places:raise ValueError('没有定位到唯一一家店，请说明店名。')
    return next(iter(places))


def copy_meal(day,meal,mode):
    from .diet_reconcile import invalid_label
    groups=defaultdict(list)
    for row in recent(day,include_repeats=True):
        if row['meal']==meal:groups[row['day']].append(row)
    dates=sorted(groups,reverse=True)
    if mode=='昨天':
        dates=[str(date.fromisoformat(day)-timedelta(days=1))]
    if mode=='习惯':
        # A copied meal is not independent evidence for an automatic suggestion.
        dates=[d for d in dates if not any(row.get('repeated') for row in groups[d])]
        def signature(d):
            return sorted((normalized(r['food']['brand']),key(r['food']['name']),r['unit'],r['amount'],
                           r['totals']['kcal'],r['notes'] if meal_detail(r) is not None else '')
                          for r in groups[d])
        if len(dates)<3 or any(signature(d)!=signature(dates[0]) for d in dates[1:3]):
            raise ValueError('最近三次同餐次的记录还不够一致。请说明菜品和份量，或说“和昨天一样”。')
    if not dates or not groups.get(dates[0]):raise ValueError('没有找到可复用的同餐次记录，请说明菜品和份量。')
    original=groups[dates[0]]
    if len(original)>20 or any(invalid_label(r) for r in original):
        raise ValueError('原餐食需要核对，请先查看饮食记录。')
    portions=[(meal,ChatPortion(repeat_id=row['id'],repeat_revision=row['revision'])) for row in original]
    places={r['food']['brand'] for r in original}
    return dates[0],portions,next(iter(places)) if len(places)==1 else ''
