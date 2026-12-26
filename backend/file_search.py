"""Strict, account-local search over original-file evidence and image hints."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import file_metadata as metadata, file_resources as files


class FileSearchInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    query: str = Field(default='', max_length=400, description='内容或文件名关键词；不要只填“文件/照片”这类泛词')
    file_type: str = Field(default='any', pattern=r'^(any|image|document)$')
    required_terms: list[str] = Field(default_factory=list, max_length=12, description='必须同时满足的主题关键词，不要放日期或“文件”这类泛词')
    exclude_terms: list[str] = Field(default_factory=list, max_length=12)
    exact_filename: str = Field(default='', max_length=180)
    date_from: str | None = Field(default=None, max_length=10)
    date_to: str | None = Field(default=None, max_length=10)
    date_basis: str = Field(default='auto', pattern=r'^(auto|captured|uploaded)$')
    limit: int = Field(default=10, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=20000)

    @field_validator('required_terms', 'exclude_terms')
    @classmethod
    def terms_valid(cls, values):
        if any(not isinstance(v, str) or not v.strip() or len(v) > 100 for v in values):
            raise ValueError('检索词须为1～100字')
        return list(dict.fromkeys(v.strip() for v in values))

    @field_validator('date_from', 'date_to')
    @classmethod
    def valid_date(cls, value):
        if value is not None:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                raise ValueError('日期须为YYYY-MM-DD')
            date.fromisoformat(value)
        return value

    @model_validator(mode='after')
    def ordered_dates(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError('开始日期不能晚于结束日期')
        return self


def today():
    from .todos import LOCAL_TZ
    return datetime.now(LOCAL_TZ).date()


def normalize(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', str(value)).casefold()).strip()


DATE_PATTERN = re.compile(r'(20\d{2})[-年/.](\d{1,2})(?:[-月/.](\d{1,2})日?)?月?')
RELATIVE_MONTH = re.compile(r'(去年|今年)\s*(1[012]|0?[1-9]|十一|十二|[一二三四五六七八九十])月')


def expand_month(text):
    def expand(match):
        month=match[2]
        if not month.isdigit():
            month=('一','二','三','四','五','六','七','八','九','十','十一','十二').index(month)+1
        return f"{today().year-int(match[1]=='去年')}年{month}月"
    return RELATIVE_MONTH.sub(expand,text)


def dates_in(text):
    text=expand_month(text)
    ranges=list(DATE_PATTERN.finditer(text))
    if len(ranges)==2 and re.fullmatch(r'\s*(?:至|到|~|～|—|–)\s*',text[ranges[0].end():ranges[1].start()]):
        start,_=dates_in(ranges[0][0]);_,end=dates_in(ranges[1][0])
        if start>end:raise ValueError('查询开始日期不能晚于结束日期')
        return start,end
    match = DATE_PATTERN.search(text)
    if match:
        year, month, day = match.groups()
        try:
            first = date(int(year), int(month), int(day or 1))
            last = first if day else date(int(year), int(month), calendar.monthrange(int(year), int(month))[1])
            return first.isoformat(), last.isoformat()
        except ValueError:
            raise ValueError('查询中的日期不存在') from None
    current = today()
    year = re.search(r'(20\d{2})年', text)
    if year or '去年' in text or '今年' in text:
        number = int(year[1]) if year else current.year - int('去年' in text)
        return f'{number}-01-01', f'{number}-12-31'
    if '上个月' in text or '本月' in text or '这个月' in text:
        first = current.replace(day=1)
        if '上个月' in text:
            first = (first - timedelta(days=1)).replace(day=1)
        return first.isoformat(), first.replace(day=calendar.monthrange(first.year, first.month)[1]).isoformat()
    if '昨天' in text or '今天' in text:
        day = current - timedelta(days=int('昨天' in text))
        return day.isoformat(), day.isoformat()
    return None, None


def keywords(text):
    text = DATE_PATTERN.sub(' ', expand_month(normalize(text)))
    text = re.sub(r'^(?:请|麻烦)?(?:帮我把|帮忙把|请把|把|帮我调出|调出|我想看看|我想看|我想要|我要)', ' ', text)
    text = re.sub(r'(?:请|能否|麻烦)?(?:帮我|给我)?(?:找到|找出|调出|找回|发给我|给我发|发我|发一下|找一找|搜一下|查一下|传给我)|(?:提供|附上|给出)?(?:可点击的|直接)?下载链接|以前的|以往的|之前的|之前|以前|原图|原件|那份|一份|这份|当时|给个链接|一下|谢谢', ' ', text)
    text = re.sub(r'20\d{2}年|去年|今年|上个月|这个月|本月|昨天|今天', ' ', text)
    for phrase in ('帮我找一下', '帮我找找', '帮我查找', '帮我找', '帮我搜索', '查找一下', '找一下',
                   '能不能', '有没有', '请帮忙', '请帮我', '我想要', '以前保存的', '以前存的',
                   '之前保存的', '拍摄的', '拍的', '保存的', '存入的', '下载链接', '原始文件',
                   '原文件', '照片', '图片', '截图', '文件', '文档', '附件', '资料', '查找',
                   '寻找', '检索', '搜索', '下载', '给我', '一张', '几张', '那张', '所有', '全部', '上传的', '中的', '找'):
        text = text.replace(phrase, ' ')
    text = re.sub(r'(?:不要|不含|排除)[^，,。;；]+', ' ', text)
    text = re.sub(r'(?<!\S)(?:至|到|~|～|—|–)(?!\S)', ' ', text)
    return [v.strip(' 的请在我') for v in re.split(r'[\s,，。;；、？！!?“”"「」]+', text)
            if v.strip(' 的请在我') not in ('','把','并','并且','给','能','帮','和','时','拍摄','拍','上传','保存','链接','直接','需要','想','能不能','所有的')]


def criteria(query, raw_request=''):
    value = FileSearchInput.model_validate(query if isinstance(query, dict) else {'query': query}).model_dump()
    request = normalize(raw_request or value['query'])
    content = normalize(value['query'])
    # In the file picker the type selector is authoritative. “合照” can
    # also occur in a document title. Only chat carries implicit type intent.
    photo_request=bool(raw_request and re.search(r'照片|图片|截图|合照|毕业照|\b(?:photo|image)s?\b', request))
    mixed=photo_request and bool(re.search(r'文档|简历|证书|pdf|docx|xlsx|pptx',request,re.I))
    if photo_request and not mixed:
        if value['file_type'] == 'document':
            value['impossible'] = True
        value['file_type'] = 'image'
    start, end = dates_in(request)
    value['date_from'] = max(filter(None, (value['date_from'], start)), default=None)
    value['date_to'] = min(filter(None, (value['date_to'], end)), default=None)
    if value['date_from'] and value['date_to'] and value['date_from'] > value['date_to']:
        value['impossible'] = True
    if value['date_basis'] == 'auto':
        value['date_basis'] = 'uploaded' if re.search(r'上传|存入|保存时间', request) else 'auto'
    terms = [*value['required_terms'], *keywords(content)]
    if not raw_request and content and not terms and not (start or end or value['exclude_terms'] or re.search('不要|不含|排除',content)):
        terms=[content]
    # A model may refine the query but cannot silently drop the user's topic.
    if raw_request and not mixed:
        terms=[*terms,*keywords(request)]
        if re.search(r'拍摄|拍的|拍于',request) and not re.search(r'登记|上传|存入',request):
            value['date_basis']='captured'
    value['terms'] = list(dict.fromkeys(normalize(t) for t in terms if normalize(t)))
    exclusions = re.findall(r'(?:不要|不含|排除)([^，,。;；]+)', request)
    value['exclude_terms'] = list(dict.fromkeys([*map(normalize, value['exclude_terms']),
                                               *(t for v in exclusions for t in keywords(v))]))
    extension = re.search(r'\.(pdf|docx|xlsx|pptx|jpe?g|png|webp|txt)\b', request)
    value['extension'] = extension[0] if extension and not (mixed and value['file_type']=='image') else None
    return value


def _term(term, fields):
    for name, text, weight in fields:
        if term and term in text:
            return weight + 2, name
    # Chinese free text has no guaranteed word boundaries. Require substantial
    # multi-gram coverage; a single generic shared word is not enough.
    if re.fullmatch(r'[\u4e00-\u9fff]{4,}', term):
        grams = {term[i:i+2] for i in range(len(term)-1)}
        for name, text, weight in fields:
            overlap = sum(g in text for g in grams)
            if overlap >= max(2, math.ceil(len(grams) * .7)):
                return weight * overlap / len(grams), name
    return None


def match(row, constraint, value=None):
    if constraint.get('impossible') or files.status(row) != 'available':
        return None
    value = value if value is not None else metadata.index_local(row)
    image = bool(value.get('is_image')) or (not value.get('local_indexed') and Path(row['filename']).suffix.lower() in metadata.IMAGE_SUFFIXES)
    if constraint['file_type'] == 'image' and not image or constraint['file_type'] == 'document' and image:
        return None
    names = [row['filename'], value.get('original_filename', ''), *value.get('aliases', [])]
    if constraint.get('exact_filename') and normalize(constraint['exact_filename']) not in map(normalize, names):
        return None
    if constraint.get('extension') and Path(row['filename']).suffix.casefold() != constraint['extension']:
        return None
    fields = [('文件名', normalize(row['filename']), 8), ('原文件名/别名', normalize(' '.join(names[1:])), 7),
              ('图片内容（AI描述）', normalize(value.get('visual_description', '')), 5),
              ('图片文字（AI识别）', normalize(value.get('visible_text', '')), 5),
              ('标签', normalize(' '.join(value.get('tags', []))), 5),
              ('正文', normalize(value.get('text', '')), 3)]
    haystack = ' '.join(text for _, text, _ in fields)
    if any(t and t in haystack for t in constraint['exclude_terms']):
        return None
    evidence = []
    score = 0
    for term in constraint['terms']:
        result = _term(term, fields)
        if result is None:
            return None
        weight, source = result
        score += weight
        evidence.append(source + '匹配“' + term + '”')
    basis = constraint['date_basis']
    if basis=='auto':basis='captured' if image else 'uploaded'
    if constraint['date_from'] or constraint['date_to']:
        from .todos import LOCAL_TZ
        day = value.get('captured_at') if basis == 'captured' else datetime.fromtimestamp(value.get('uploaded_at',row.get('created_at',row['recorded_at']))/1000,LOCAL_TZ).date().isoformat()
        if not day:
            return None
        day = day[:10]
        if constraint['date_from'] and day < constraint['date_from'] or constraint['date_to'] and day > constraint['date_to']:
            return None
        evidence.append(('拍摄日期（EXIF）' if basis == 'captured' else '登记日期') + '：' + day)
        score += 4
    if not evidence:
        evidence.append('符合当前文件类型筛选' if constraint['file_type'] != 'any' else '当前账号可访问的原文件')
    return {**files.public(row), 'match_reasons': list(dict.fromkeys(evidence)), 'score': round(score, 3),
            'index_truncated': bool(value.get('index_truncated')), 'match_verified': True}


def search(query, raw_request='', *, refresh=False):
    constraint = criteria(query, raw_request)
    if refresh:
        files.refresh_attachments()
    with files.connection() as db:
        rows = [json.loads(r['body']) for r in db.execute('SELECT body FROM resources ORDER BY rowid DESC LIMIT 20000')]
    matches = []
    indexed=0
    pending=0
    vision_pending=0
    for row in rows:
        try:
            if files.status(row)!='available':continue
            value=metadata.current(row)
            if not value.get('local_indexed'):
                if indexed<40:
                    value=metadata.index_local(row);indexed+=1
                else:pending+=1
            if constraint['file_type']!='document' and value.get('is_image') and not value.get('visual_description'):vision_pending+=1
            result = match(row, constraint,value)
            if result:
                matches.append(result)
        except (ValueError, OSError):
            continue
    matches.sort(key=lambda r: (r['score'], r.get('captured_at') or '', r['recorded_at']), reverse=True)
    offset, limit = constraint['offset'], constraint['limit']
    return {'items': matches[offset:offset+limit], 'total': len(matches),
            'next_offset': offset+limit if offset+limit < len(matches) else None,
            'criteria': {k: constraint[k] for k in ('file_type', 'date_from', 'date_to', 'date_basis', 'terms', 'exclude_terms')},
            'strict': True, 'coverage': '当前账号已登记的原文件；没有拍摄日期的图片不会被当成满足拍摄日期筛选',
            'index_pending':pending,'vision_pending':vision_pending,
            'message': '；'.join(filter(None,[
                '' if matches else '未找到同时满足条件的原文件，请核对条件',
                '还有部分原文件待建立本地索引，不能断言已经查遍全部正文' if pending else '',
                f'{vision_pending}张照片尚未分析内容，内容检索范围仍不完整' if vision_pending else '']))}


async def tool_search(task, arguments):
    import asyncio
    result = await asyncio.to_thread(search, arguments, task.get('input', {}).get('text', ''), refresh=True)
    task['last_file_search'] = {'ids': [row['resource_id'] for row in result['items']], 'criteria': result['criteria']}
    return result


def register(registry):
    from .tool_registry import ToolSpec
    registry.register(ToolSpec('search_saved_files',
        '查找当前账号保存的原文件和照片，按文件名、历史别名、正文和图片内容描述检索；支持拍摄日期/上传日期及必须同时满足的关键词。'
        '找照片或以往资料优先调用；没有匹配时如实说明，不用列举无关文件。照片内容未分析时不会猜测。',
        FileSearchInput, 'read', tool_search))
