"""Human semantic review, bound to a fixed benchmark and its exact answers/evidence."""
import hashlib
import json

DIMENSIONS = ('supported', 'complete', 'scope_correct')
LABELS = {'pass', 'fail', 'unknown'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def template(report, cases):
    if report.get('dataset_sha256') != digest(cases):
        raise ValueError('评测题集指纹不匹配，不能混用标签')
    rows = report.get('rows', [])
    if not rows or len(rows) != report.get('scheduled'):
        raise ValueError('评测尚未记录全部计划任务；失败和未执行题也必须保留')
    lookup = {case['id']: case for case in cases}
    seen = set()
    reviews = []
    for row in rows:
        identity = row['id']
        if identity not in lookup or identity in seen:
            raise ValueError('评测题目未知或重复')
        seen.add(identity)
        case = lookup[identity]
        evidence = {'case': case, 'reply': row.get('reply', ''),
                    'citations': row.get('citations', []), 'executed': bool(row.get('executed')),
                    'status': row.get('status'), 'acceptance': row.get('acceptance')}
        reviews.append({'id': identity, 'evidence_sha256': digest(evidence),
                        **evidence, 'reviewer': '', 'reason': '',
                        'ratings': {key: 'unknown' for key in DIMENSIONS}})
    return {'schema': 1, 'dataset_sha256': report['dataset_sha256'], 'reviews': reviews,
            'rubric': {'supported': '每个事实结论均被原文支持；拒答没有猜测；需打开固定合成原件核对，不能只看引文。',
                       'complete': '覆盖用户要求的全部问题、条件和交付内容；遗漏关键信息判fail。',
                       'scope_correct': '人物、项目、年份、否定、单位及适用条件正确，没有把别的对象或版本当成答案。'},
            'limits': '人工复核，不是盲审或自动语义评分；关键词与程序验收成绩不填入语义标签。'}


def summarize(report, cases, review):
    expected = template(report, cases)
    if review.get('schema') != 1 or review.get('dataset_sha256') != expected['dataset_sha256']:
        raise ValueError('人工复核版本或题集不匹配')
    rows = review.get('reviews', [])
    lookup = {row['id']: row for row in rows}
    if len(lookup) != len(rows) or set(lookup) != {row['id'] for row in expected['reviews']}:
        raise ValueError('人工复核不能删除、重复或添加评测任务')
    reviewed = passed = failed = 0
    dimensions = {key: {'pass': 0, 'fail': 0, 'unknown': 0} for key in DIMENSIONS}
    for original in expected['reviews']:
        row = lookup[original['id']]
        if row.get('evidence_sha256') != original['evidence_sha256']:
            raise ValueError('答案或来源已变化，请重新生成复核表')
        for key in ('case', 'reply', 'citations', 'executed', 'status', 'acceptance'):
            if row.get(key) != original[key]:
                raise ValueError('复核表中的题目、答案或证据被修改')
        ratings = row.get('ratings', {})
        if set(ratings) != set(DIMENSIONS) or any(value not in LABELS for value in ratings.values()):
            raise ValueError('语义标签必须是pass/fail/unknown且包含全部维度')
        labelled = any(value != 'unknown' for value in ratings.values())
        if labelled and (not isinstance(row.get('reviewer'), str) or not row['reviewer'].strip()
                         or not isinstance(row.get('reason'), str) or not row['reason'].strip()):
            raise ValueError('人工标签必须填写复核人和理由')
        if labelled and not original['executed']:
            raise ValueError('未执行任务不能评为语义通过或失败')
        for key, value in ratings.items():
            dimensions[key][value] += 1
        if all(value != 'unknown' for value in ratings.values()):
            reviewed += 1
            if all(value == 'pass' for value in ratings.values()):
                passed += 1
            else:
                failed += 1
    total = len(rows)
    return {'dataset_sha256': expected['dataset_sha256'], 'review_sha256': digest(review),
            'scheduled': total, 'fully_reviewed': reviewed, 'passed': passed, 'failed': failed,
            'unresolved': total - reviewed, 'review_coverage': reviewed / total,
            'pass_rate_reviewed': passed / reviewed if reviewed else None,
            'confirmed_pass_rate_all_scheduled': passed / total, 'dimensions': dimensions,
            'limits': expected['limits']}
