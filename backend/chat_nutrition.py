"""Feedback based on saved day plans and single-item corrections."""
import re
from datetime import timedelta

BALANCE = re.compile(r'(?:我|今天|今日|的)*(?:还剩多少热量|热量还剩多少|还能吃多少(?:大卡|千卡)?|剩余热量|营养进度|热量进度)[？?。]?')
ERROR = re.compile(r'(?:我|最近|近|90天|的)*(?:热量估算误差|估算误差|热量估算准不准|热量估算偏差)(?:怎么样|是多少|有多大)?[？?。]?')


def feedback(summary, requested=False):
    target = summary['plan'].get('target')
    if not target:
        return ['当天没有可用的热量目标，可在饮食记录中设置。'] if requested else []
    totals = summary['totals']
    if not totals['items']:
        return [f"当天目标 {target['kcal']:g} 千卡，还没有餐食记录，暂不计算余量。"]
    parts, missing = [], []
    for key, name in [('kcal','热量'), ('protein_g','蛋白质'), ('carb_g','碳水'), ('fat_g','脂肪')]:
        if totals[key+'_missing'] or totals[key] is None:
            missing.append(name)
            continue
        diff = round(target[key]-totals[key], 1)
        unit = '千卡' if key == 'kcal' else '克'
        state = f'还剩 {diff:g} {unit}' if diff > 0 else f'超出 {-diff:g} {unit}' if diff < 0 else '已达目标'
        parts.append(name+state)
    if missing:
        parts.append('、'.join(missing)+'数据不全，未计算余量')
    return ['按当天已记录量估算 · '+'，'.join(parts)+'。']


def calibration(db, diet, today):
    rows = diet.diet_store.rows(db, 'diet_entries', start=today-timedelta(days=89), end=today, limit=50000)
    index = {row['id']:row for row in rows}
    errors = []
    for row in rows:
        refs = row.get('replaces', [])
        if row['status'] != 'active' or len(refs) != 1 or row['revision'] != 1:
            continue
        ref = refs[0]
        old = index.get(ref['id'])
        if not old or old.get('superseded_by') != row['id'] or old['status'] != 'deleted' or old['revision'] != ref['revision']:
            continue
        if diet.source_info(old)['source'] not in ('ai', 'personal', 'reference'):
            continue
        if diet.meal_detail(row) or diet.meal_detail(old) or row['food']['name'] != old['food']['name']:
            continue
        errors.append(old['totals']['kcal']-row['totals']['kcal'])
    n = len(errors)
    base = f'近 90 天可比较的单项更正 {n} 次'
    if n < 3:
        return base+'，至少需要 3 次才显示偏差。'
    mean = sum(errors)/n
    bias = f"平均{'高' if mean > 0 else '低'}估 {abs(mean):.1f} 千卡" if abs(mean) >= .05 else '平均偏差接近零'
    return f'{base}，{bias}，平均绝对偏差 {sum(map(abs,errors))/n:.1f} 千卡。仅与更正值比较，不能代表全部餐食的准确率。'
