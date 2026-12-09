"""Cheap deterministic fallback; model judgements use the existing Agent call."""
import re
from datetime import datetime, timedelta

LEVELS={'low':10,'normal':40,'high':70,'critical':100}
LABELS={'low':'低','normal':'普通','high':'高','critical':'最高'}
DOMAINS={
    'exam':('考试/考核',r'考试|考研|考公|期末|期中|考证|资格证|\bexam\b'),
    'scholarship':('奖学金',r'奖学金|助学金|\bscholarship\b'),
    'graduation':('毕业',r'毕业|学位|毕业答辩|\bgraduat\w*\b'),
    'internship':('实习/求职',r'实习|校招|面试|录用|offer|internship'),
    'paper':('论文/科研交付',r'论文|投稿|开题|答辩|thesis|dissertation|paper submission'),
}
SMALL=r'买咖啡|买奶茶|买零食|买水果|取快递|看电影|打游戏|刷短视频|散步|聚餐|段子|八卦|趣闻|搞笑'

def category(title,notes=''):
    small=bool(re.search(SMALL,title))
    passive=bool(re.search(r'新闻|存档|归档|往年|去年|历史',title))
    for key,(_,pattern) in DOMAINS.items():
        match=re.search(pattern,title,re.I)
        if not match:continue
        # An actual submission/preparation or necessary dependency takes precedence
        # over leisure mentioned later; mere temporal/background references do not.
        action=bool(re.search(r'提交|复习|备考|办理|补齐|签署|确认|返修',title[:match.start()+1]))
        dependency=bool(re.search(r'必须.{0,12}(?:提交|出示|携带).{0,12}(?:'+pattern+')',title,re.I))
        if passive:return 'general'
        if small and not (action or dependency):return 'small'
        return key
    if small:return 'small'
    if re.search(r'提交|申请|报名|材料|签字|缴费|办理',title):
        for key,(_,pattern) in DOMAINS.items():
            if re.search(r'(?:用于|影响|涉及|关系到|属于|必须.{0,8}(?:提交|出示)).{0,15}(?:'+pattern+')',notes,re.I):return key
    return 'general'

def fallback(title,notes=''):
    kind=category(title,notes)
    if kind in DOMAINS:return 'critical',f'本地保底判断：涉及{DOMAINS[kind][0]}，按重要事项安排；可手动修改。'
    if kind=='small':return 'low','本地保底判断：日常小事，重要程度较低；临近时间仍会提醒。'
    if re.search(r'合同|医疗|就医|缴费|缴纳|房租|法律|提交报告|项目交付',title):return 'high','本地保底判断：存在明确交付或后果，列为高重要级。'
    return 'normal','本地保底判断：普通待办；AI可结合完整语境进一步判断。'

DATE=re.compile(r'(?<!\d)(\d{4})\s*[-/年]\s*(\d{1,2})\s*[-/月]\s*(\d{1,2})\s*日?(?:[ T]*(\d{1,2})[:：](\d{2})(?:[:：]\d{2})?(Z|[+-]\d{2}:\d{2})?)?(?!\d)')
TIME_LABEL=re.compile(r'报名(?:截止|开始)?|材料提交|提交截止|截止|考试(?:开始)?|答辩|开题|面试|缴费|活动(?:开始)?|开始时间|结束时间')

def analyse_points(item):
    """Only full, explicitly labelled dates; never guess an omitted year/hour."""
    from .todos import TodoTimePoint,clean_due
    from .todo_windows import todo_window
    found=[];warnings=[]
    explicit=[p for p in item.time_points if p.origin!='rules']
    window=todo_window(item)
    if window:found.append(TodoTimePoint(label='事项开始',at=window[0],origin='rules',evidence='原待办中与截止时间对应的明确时间范围'))
    for line in re.split(r'[\n；;。]',item.title+'\n'+item.notes):
        if re.search(r'取消|无需|不需要|已经完成|已完成|例如|示例|去年',line):continue
        dates=list(DATE.finditer(line))
        if len(dates)>1 and re.search(r'原定|改为|改期|延期|为准|未确认|尚未确认',line):
            if not explicit:warnings.append('备注包含改期或冲突时间，请核对有效日期后填写关键时间；未自动采用旧安排。')
            continue
        for match in dates:
            nearby=line[max(0,match.start()-18):match.start()]
            labels=list(TIME_LABEL.finditer(nearby))
            if not labels:continue
            label=labels[-1].group()
            if any(label in p.label or p.label in label for p in explicit):continue
            y,m,d,h,minute,zone=match.groups()
            try:
                at=datetime(int(y),int(m),int(d),int(h or 0),int(minute or 0))
                value=clean_due(at.isoformat(timespec='minutes')+(zone or '')) if h else at.date().isoformat()
                evidence=line[max(0,match.start()-80):match.end()+120][:300]
                found.append(TodoTimePoint(label=label,at=value,evidence=evidence,origin='rules'))
            except ValueError:continue
    conflict={p.label for p in found if len({x.at for x in found if x.label==p.label})>1}
    if conflict:
        warnings.extend('“'+label+'”存在多个不同日期，请核对后手动填写有效时间。' for label in sorted(conflict))
        found=[p for p in found if p.label not in conflict]
    unique={(p.label,p.at):p for p in found}
    return list(unique.values())[:16],warnings[:20]

def inferred_points(item):return analyse_points(item)[0]

def enrich(item):
    if item.priority_mode=='manual':
        item.priority_origin='manual'
        item.priority_reason=f'你已手动设置为{LABELS[item.priority]}重要级，自动判断不会覆盖。'
    elif item.priority_reason and item.priority_origin=='ai':
        pass
    else:
        item.priority,item.priority_reason=fallback(item.title,item.notes)
        item.priority_origin='rules'
    explicit=[p for p in item.time_points if p.origin!='rules']
    inferred,warnings=([],[]) if item.source=='repeat' else analyse_points(item)
    points=explicit+[p for p in inferred if p.at not in {e.at for e in explicit}]
    unique={}
    for point in points:unique.setdefault((point.label,point.at),point)
    item.time_points=list(unique.values())[:20]
    item.time_warnings=warnings
    item.intelligence_version=2
    return item

def urgency(item,now):
    from .todos import LOCAL_TZ
    dates=[p.at for p in item.time_points]+([item.due_at] if item.due_at else [])
    stamps=[]
    for value in dates:
        d=datetime.fromisoformat(value)
        if 'T' not in value:d=d.replace(hour=23,minute=59)
        stamps.append(d.replace(tzinfo=LOCAL_TZ))
    future=[d for d in stamps if d>=now]
    target=min(future) if future else max(stamps) if stamps else None
    hours=(target-now).total_seconds()/3600 if target else None
    score,label=(30,'已逾期') if hours is not None and hours<0 else (25,'24小时内') if hours is not None and hours<=24 else (15,'3天内') if hours is not None and hours<=72 else (8,'7天内') if hours is not None and hours<=168 else (0,'未临近')
    return {'label':label,'score':LEVELS[item.priority]+score,'next_time':target.isoformat() if target else None}

def shift_points(points,old_due,new_due):
    delta=datetime.fromisoformat(new_due).date()-datetime.fromisoformat(old_due).date()
    return [p.model_copy(update={'at':((datetime.fromisoformat(p.at)+delta).isoformat(timespec='minutes') if 'T' in p.at else (datetime.fromisoformat(p.at)+delta).date().isoformat()),'origin':'repeat'}) for p in points]
