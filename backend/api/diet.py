"""Private account nutrition endpoints; all writes remain behind existing auth/origin checks."""
import csv
from datetime import date
import io
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import Field
from ..diet import (DietError, FoodInput, ProfileSave, DraftInput, DraftEdit, Revision, EntryEdit,
                    DayInput, WeightInput, diet_store, Input, MEALS, JournalDate)
from .. import diet_ai, diet_chat, diet_reconcile
from ..diet import source_info, meal_detail

router = APIRouter(prefix='/diet', tags=['diet'])


def invoke(function, *args, **kwargs):
    try: return function(*args, **kwargs)
    except DietError as error: raise HTTPException(error.status, str(error)) from None


class FoodEdit(FoodInput):
    expected_revision: int = Field(ge=1)


@router.get('/foods')
def foods(q: str = Query('', max_length=100), archived: bool = False, limit: int = Query(100, ge=1, le=300)):
    return invoke(diet_store.foods, q, archived, limit)


@router.post('/foods', status_code=201)
def create_food(data: FoodInput): return invoke(diet_store.save_food, data)


@router.put('/foods/{identity}')
def edit_food(identity: str, data: FoodEdit):
    return invoke(diet_store.save_food, FoodInput.model_validate(data.model_dump(exclude={'expected_revision'})), identity, data.expected_revision)


@router.post('/foods/{identity}/archive')
def archive_food(identity: str, data: Revision): return invoke(diet_store.archive_food, identity, data.expected_revision)


@router.post('/foods/{identity}/restore')
def restore_food(identity: str, data: Revision): return invoke(diet_store.archive_food, identity, data.expected_revision, True)


@router.get('/profile')
def profile(): return diet_store.profile()


@router.put('/profile')
def save_profile(data: ProfileSave): return invoke(diet_store.save_profile, data)


@router.get('/day')
def day(day: JournalDate = Query(default_factory=date.today)):
    result=invoke(diet_store.summary, day)
    result['review']=invoke(diet_chat.review,result['entries'])
    for row in result['entries']:
        row['energy']=source_info(row)
    return result


@router.get('/review')
def review():
    return {'items':invoke(diet_chat.review)}


@router.put('/days/{day}')
def set_day(day: JournalDate, data: DayInput): return invoke(diet_store.set_day, day, data)


@router.post('/drafts', status_code=201)
def draft(data: DraftInput): return invoke(diet_store.make_draft, data)


@router.put('/drafts/{identity}')
def edit_draft(identity: str, data: DraftEdit):
    pure = DraftInput.model_validate(data.model_dump(exclude={'expected_revision'}))
    return invoke(diet_store.make_draft, pure, identity=identity, expected=data.expected_revision)


@router.post('/drafts/parse', status_code=201)
async def parse(data: diet_ai.NaturalInput):
    try: return await diet_ai.natural_draft(data)
    except DietError as error: raise HTTPException(error.status, str(error)) from None


@router.post('/drafts/{identity}/confirm')
def confirm(identity: str, data: Revision): return invoke(diet_store.confirm, identity, data.expected_revision)


@router.post('/drafts/{identity}/discard')
def discard(identity: str, data: Revision): return invoke(diet_store.discard_draft, identity, data.expected_revision)


@router.post('/corrections')
def correct_calories(data: diet_reconcile.Correction):
    return invoke(diet_reconcile.correct,data)


@router.post('/corrections/{identity}/undo')
def undo_calories(identity: str, data: Revision):
    return invoke(diet_reconcile.undo,identity,data.expected_revision)


@router.patch('/entries/{identity}')
def edit_entry(identity: str, data: EntryEdit): return invoke(diet_store.entry, identity, data, data.expected_revision)


@router.post('/entries/{identity}/delete')
def delete_entry(identity: str, data: Revision): return invoke(diet_store.entry, identity, expected=data.expected_revision, deleted=True)


@router.post('/entries/{identity}/restore')
def restore_entry(identity: str, data: Revision): return invoke(diet_store.entry, identity, expected=data.expected_revision, deleted=False)


@router.put('/weight')
def weight(data: WeightInput): return invoke(diet_store.save_weight, data)


@router.get('/trends')
def trends(end: JournalDate = Query(default_factory=date.today), days: int = Query(30, ge=7, le=90)):
    return invoke(diet_store.trends, end, days)


class AdviceInput(Input):
    day: JournalDate


@router.post('/advice')
async def advice(data: AdviceInput):
    try: return await diet_ai.advice(data.day)
    except DietError as error: raise HTTPException(error.status, str(error)) from None


@router.get('/export.csv')
def export(end: JournalDate = Query(default_factory=date.today), days: int = Query(30, ge=1, le=366)):
    from datetime import timedelta
    start = str(end - timedelta(days=days - 1))
    with diet_store.transaction() as db:
        rows = invoke(diet_store.rows, db, 'diet_entries', status='active', limit=50000, start=start, end=end)
    output = io.StringIO(newline=''); writer = csv.writer(output)
    writer.writerow(['日期', '餐次', '食物', '品牌', '数量', '单位', '千卡', '蛋白质g', '碳水g', '脂肪g', '来源', '食物版本', '热量范围', '热量依据', '餐食明细'])
    def safe(value):
        value = str(value)
        return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else value
    for row in rows:
        if not start <= row['day'] <= str(end): continue
        writer.writerow([safe(row['day']), MEALS[row['meal']], safe(row['food']['name']), safe(row['food']['brand']),
                         row['amount'], row['unit'], *[row['totals'][key] if row['totals'][key] is not None else '' for key in ('kcal', 'protein_g', 'carb_g', 'fat_g')],
                         row['food']['source'], row['food']['revision'],
                         '整餐' if meal_detail(row) is not None else '单项',
                         {'personal':'个人历史估算','repeated':'沿用历史餐食','corrected':'手动修正','declared':'用户提供','ai':'AI 估算','fixed':'固定值','reference':'通用估算'}[source_info(row)['source']],
                         safe(meal_detail(row) or '')])
    return Response('\ufeff' + output.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="nutrition-{end}.csv"', 'Cache-Control': 'no-store'})
