"""Conservative deterministic fact guards, not a general entailment model."""
from decimal import Decimal,InvalidOperation
import re
import unicodedata


def plain(text):
    return unicodedata.normalize('NFKC',text).replace('**','').replace('`','')


def anchors(text):
    text=plain(text);used=[];values=[]
    # Display spacing around calendar units does not change a date. Keep
    # whitespace between separate numbers, so "1 2" never becomes "12".
    text=re.sub(r'(?<=\d)\s+(?=[年月日])','',text)
    text=re.sub(r'(?<=[年月])\s+(?=\d)','',text)
    # Normalize year/month notation before extracting quantities. Otherwise
    # 2024-09 becomes two numbers (including a negative one) while 2024年9月
    # is a year and a calendar month. Do not consume full dates or decimals.
    text=re.sub(r'(?<![\d.])((?:19|20)\d{2})[-/](0?[1-9]|1[0-2])(?![\d./-])',r'\1年\2月',text)
    def take(pattern,convert):
        for match in re.finditer(pattern,text,re.I):
            if any(match.start()<end and match.end()>start for start,end in used):continue
            used.append(match.span());values.append(convert(match))
    take(r'(?<!\d)(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?',lambda m:('date',f'{int(m[1]):04}-{int(m[2]):02}-{int(m[3]):02}'))
    take(r'(?<!\d)(\d{1,2})月(\d{1,2})日?',lambda m:('month_day',f'{int(m[1]):02}-{int(m[2]):02}'))
    take(r'(?<!\d)(\d{4})年',lambda m:('year',m[1]))
    take(r'(?<!\d)(\d{1,2})[:：](\d{2})(?::(\d{2}))?',lambda m:('time',f'{int(m[1]):02}:{int(m[2]):02}'+(':'+m[3] if m[3] and int(m[3]) else '')))
    take(r'(上午|下午|晚上|中午)?\s*(\d{1,2})[点时](?:(\d{1,2})分?)?',lambda m:('time',f'{(int(m[2])+12 if m[1] in ("下午","晚上") and int(m[2])<12 else int(m[2])):02}:{int(m[3] or 0):02}'))
    for match in re.finditer(r'(?<![\d.])([+-]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:\s*(万元|万|元|人民币|CNY|RMB|USD|美元|%|个月|月|年|years?|months?|天|days?|小时|hours?|分钟|minutes?|秒|seconds?|ms|MB|GB|KB))?',text,re.I):
        if any(match.start()<end and match.end()>start for start,end in used):continue
        try:value=Decimal(match[1].replace(',',''))
        except InvalidOperation:continue
        unit=(match[2] or '').lower()
        if unit in ('万元','万'):value*=10000
        if unit in ('年','year','years'):value*=12;unit='month'
        if unit in ('小时','hour','hours'):value*=3600;unit='second'
        if unit in ('分钟','minute','minutes'):value*=60;unit='second'
        if unit=='ms':value/=1000;unit='second'
        units={'万元':'cny','万':'','元':'cny','人民币':'cny','rmb':'cny','cny':'cny','美元':'usd','usd':'usd',
               '个月':'month','月':'month','month':'month','months':'month','天':'day','day':'day','days':'day',
               '小时':'hour','hours':'hour','hour':'hour','分钟':'minute','minute':'minute','minutes':'minute',
               '秒':'second','second':'second','seconds':'second'}
        values.append(('number',str(value.normalize()),units.get(unit,unit)))
    return values


def contradiction(quote,claim,filename=''):
    """Block only direct unmatched quantities or an explicit same-object reversal."""
    text=plain(claim).replace(filename,'')
    text=re.sub(r'(?:PDF|PPT|Word)?第\s*\d+\s*(?:页|段|张|行)|表格\s*\d+','',text,flags=re.I)
    expected=anchors(text);available=anchors(quote);issues=[];review=[]
    derived=bool(re.search(r'计算|推算|换算|合计|总计|相差|差值|比例|增加|下降|相当于|derived|calculated|total',text,re.I))
    for value in expected:
        supported=value in available
        if value[0]=='month_day':supported=supported or any(a[0]=='date' and a[1][5:]==value[1] for a in available)
        elif value[0]=='year':supported=supported or any(a[0]=='date' and a[1][:4]==value[1] for a in available)
        elif value[0]=='number':
            candidates=[a for a in available if a[0]=='number' and a[1]==value[1]]
            if not value[2]:supported=bool(candidates)
            elif not supported and any(not a[2] for a in candidates):
                review.append('unit_not_explicit');supported=True
        if not supported:
            if derived:review.append('derived_quantity_requires_review')
            else:issues.append('quantity_or_date_mismatch')
    def polarity(value):
        rows=[]
        for m in re.finditer(r'(不)?(允许|支持|需要|要求)\s*([^，。；;!?！？\n]{2,35})',plain(value)):
            target=re.sub(r'[\s*_`#：:]','',m[3]).strip('。')
            rows.append((m[2],target,bool(m[1])))
        return rows
    for verb,target,negative in polarity(text):
        if any(v==verb and obj==target and neg!=negative for v,obj,neg in polarity(quote)):
            issues.append('explicit_negation_reversed')
    for m in re.finditer(r'(负责人|主讲人|会议地点)\s*(?:是|为|[:：])\s*([^，。；;\n]{2,30})',text):
        actual=re.search(re.escape(m[1])+r'\s*(?:是|为|[:：])\s*([^，。；;\n]{2,30})',plain(quote))
        if actual and m[2].strip()!=actual[1].strip():review.append('named_field_requires_review')
    if re.search(r'仅|只限|不少于|不超过|至少|至多|前提|条件',quote):review.append('condition_requires_review')
    return {'status':'blocked' if issues else 'needs_review' if review else 'checked',
            'issues':sorted(set(issues)),'review':sorted(set(review)),
            'scope':'直接数字/日期及同对象明确否定；不等于完整语义、人物身份或条件关系已验证'}


def conflicts(task):
    """Read-source warnings only. Never select the newest-looking filename as truth."""
    groups={}
    for source in task.get('evidence_sources',{}).values():
        text=source.get('text','')
        entity=re.search(r'([A-Za-z\u4e00-\u9fff0-9]{2,20})(?:项目|设备)',text)
        if not entity:continue
        for match in re.finditer(r'(报销上限|保修期|负责人)\s*(?:为|是|[:：])?\s*([^，。；;\n]{1,35})',text):
            key=(entity[1],match[1]);group=groups.setdefault(key,{})
            value=re.sub(r'\s+','',match[2]);group.setdefault(value,source)
    result=[]
    for (entity,field),values in groups.items():
        if len(values)<2:continue
        result.append({'entity':entity,'field':field,'status':'requires_review',
                       'sources':[{'source_id':s['source_id'],'filename':s['filename'],'value':v} for v,s in list(values.items())[:4]],
                       'guidance':'已读取来源存在不同说法，需说明对象、时间与版本依据，不能仅按文件名自动选定事实'})
        if len(result)>=8:break
    return result
