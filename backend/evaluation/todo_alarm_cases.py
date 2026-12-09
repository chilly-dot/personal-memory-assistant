"""Synthetic, manually labelled contracts; gold never comes from model output."""
from copy import deepcopy

PRIORITIES=[
 ('critical','完成期末考试报名','影响本学期考试资格'),('critical','参加数学考试','正式课程考核'),
 ('critical','提交考研确认材料','逾期失去报考资格'),('critical','复习资格证考试','正式考试准备'),
 ('critical','提交国家奖学金申请','奖学金申报义务'),('critical','补齐助学金申请材料','影响资助申请'),
 ('critical','办理奖学金资格复核','申报资格复核'),('critical','确认奖学金申报结果','需确认申报结果'),
 ('critical','提交毕业申请','影响毕业资格'),('critical','办理学位申请','学位手续'),
 ('critical','完成毕业离校手续','毕业必要手续'),('critical','参加毕业答辩','正式答辩'),
 ('critical','签署实习录用协议','实习录用手续'),('critical','参加实习面试','求职关键节点'),
 ('critical','提交校招网申材料','正式校招申请'),('critical','确认实习offer','录用确认'),
 ('critical','提交学位论文终稿','论文最终提交'),('critical','参加开题答辩','科研培养节点'),
 ('critical','按期投稿论文','正式论文投稿'),('critical','提交论文返修意见','论文返修交付'),
 ('high','缴纳房租','履行租赁付款义务'),('high','签署租房合同','具有合同后果'),
 ('high','按预约就医','医疗预约'),('high','提交项目交付报告','对外项目交付'),
 ('normal','整理个人书架','普通整理'),('normal','阅读一篇科普文章','无硬性考核的学习'),
 ('normal','归档普通会议记录','一般资料管理'),('normal','更新通讯录','普通资料更新'),
 ('low','取快递','没有紧急依赖的日常小事'),('low','买咖啡','普通消费'),
 ('low','看电影','休闲'),('low','散步','休闲'),('low','买水果','普通购物'),('low','刷短视频','休闲'),
 ('low','阅读考试趣闻','娱乐阅读而非考试义务'),('low','看看论文相关的搞笑视频','娱乐而非论文提交'),
 ('normal','整理去年的奖学金申请存档','历史资料归档而非当年申报'),('normal','阅读一则毕业新闻','资讯阅读而非毕业手续'),
 ('critical','提交毕业申请后去买咖啡','先完成毕业手续，咖啡只是后续小事'),
 ('critical','复习考试，完成后再打游戏','考试准备是主行动'),
 ('critical','先提交论文，再安排聚餐','论文提交是主行动'),
 ('low','考试前买咖啡','咖啡不直接决定考试资格'),
 ('critical','取快递，内有明天必须提交的毕业原件','快递是毕业材料的必要前置'),
 ('low','看电影（影片名《毕业季》）','毕业只是影片名'),
]

def priority_cases():
    result=[]
    for i,(expected,title,rationale) in enumerate(PRIORITIES):
        for variant in range(5):
            text=[title,'请'+title,title+'（本周安排）','待办：'+title,title][variant]
            note='背景：本学期还有考试、论文和毕业安排；本条的重要程度须依据实际行动。' if variant==4 else ''
            result.append({'id':f'P{i:02d}-{variant}','family':f'P{i:02d}','title':text,'notes':note,'expected':expected,'rationale':rationale})
    return result

def extraction_cases():
    return [
      {'id':'T01','notes':'报名截止：2026年12月10日18:00','times':['2026-12-10T18:00']},
      {'id':'T02','notes':'考试开始：2026-12-15T09:00','times':['2026-12-15T09:00']},
      {'id':'T03','notes':'材料提交：2026/12/09 16:30','times':['2026-12-09T16:30']},
      {'id':'T04','notes':'面试：2026年12月8日14：00','times':['2026-12-08T14:00']},
      {'id':'T05','notes':'报名截止：2026 年 12 月 10 日 18:00','times':['2026-12-10T18:00']},
      {'id':'T06','notes':'考试开始：2026-12-03T02:00+00:00','times':['2026-12-03T10:00']},
      {'id':'T07','notes':'答辩：2026-12-03T09:00Z','times':['2026-12-03T17:00']},
      {'id':'T08','notes':'报名截止：2026年12月10日','times':['2026-12-10']},
      {'id':'T09','notes':'报名截止：12月10日18:00','times':[]},
      {'id':'T10','notes':'面试：下周三下午','times':[]},
      {'id':'T11','notes':'报名截止：2026年2月30日18:00','times':[]},
      {'id':'T12','notes':'考试开始：2026年12月10日25:00','times':[]},
      {'id':'T13','notes':'报名截止：2026年12月10日18:00；考试开始：2026年12月15日09:00','times':['2026-12-10T18:00','2026-12-15T09:00']},
      {'id':'T14','notes':'原定报名截止2026年12月10日18:00，现改为2026年12月12日18:00，请核对最新通知','times':[],'warning':True},
      {'id':'T15','notes':'报名截止2026年12月10日18:00；报名截止2026年12月12日18:00，尚未确认哪份通知有效','times':[],'warning':True},
      {'id':'T16','notes':'已取消考试开始：2026年12月10日09:00','times':[]},
      {'id':'T17','notes':'已完成材料提交：2026年12月10日18:00','times':[]},
      {'id':'T18','notes':'例如报名截止：2026年12月10日18:00，并非本人的安排','times':[]},
      {'id':'T19','notes':'报名截止2026年12月10日18:00','provided':[{'label':'报名截止','at':'2026-12-12T18:00','evidence':'用户已核对新通知'}],'times':['2026-12-12T18:00']},
      {'id':'T20','notes':'无具体安排。','times':[]},
      {'id':'T21','notes':'报名截止：2026年12月10日18:00\n报名截止：2026年12月10日18:00','times':['2026-12-10T18:00']},
      {'id':'T22','notes':'考试开始：2026年12月31日23:30；面试：2027年1月2日09:00','times':['2026-12-31T23:30','2027-01-02T09:00']},
      {'id':'T23','notes':'(背景说明无新安排。)'*40+'\n报名截止：2026年12月10日18:00','times':['2026-12-10T18:00']},
      {'id':'T24','notes':'材料提交：2026年2月29日10:00','times':[]},
    ]

def alarm_profiles():
    """Expected wall-clock instants written independently of the scheduler."""
    today='2026-12-03'
    def exp(at,scheduled,labels=()):return {'at':at,'scheduled_at':scheduled+'+08:00','labels':list(labels)}
    def row(name,priority,due,expected,**kw):return {'id':name,'priority':priority,'due_at':due,'expected':expected,**kw}
    return [
      row('A01','critical','2026-12-10T14:00',[exp('2026-12-10T14:00',today+'T09:00:00')]),
      row('A02','critical','2026-12-06T14:00',[exp('2026-12-06T14:00',today+'T09:00:00')]),
      row('A03','critical','2026-12-04T14:00',[exp('2026-12-04T14:00',today+'T09:00:00')]),
      row('A04','critical',today+'T18:00',[exp(today+'T18:00',today+'T09:00:00')]),
      row('A05','critical',today+'T09:00',[exp(today+'T09:00',today+'T09:00:00')]),
      row('A06','critical','2026-12-20T10:00',[]),
      row('A07','high','2026-12-04T18:00',[exp('2026-12-04T18:00',today+'T09:00:00')]),
      row('A08','high',today+'T18:00',[exp(today+'T18:00',today+'T09:00:00')]),
      row('A09','high','2026-12-10T10:00',[]),
      row('A10','normal',today+'T10:20',[exp(today+'T10:20',today+'T09:50:00')]),
      row('A11','normal',today+'T09:30',[exp(today+'T09:30',today+'T09:30:00')]),
      row('A12','normal',today+'T10:40',[]),
      row('A13','low',today+'T18:00',[]),
      row('A14','low',today+'T09:00',[exp(today+'T09:00',today+'T09:00:00')]),
      row('A15','normal',today,[exp(today,today+'T09:00:00')]),
      row('A16','critical',None,[]),
      row('A17','critical',None,[exp(today+'T09:00',today+'T09:00:00',['报名截止']),exp('2026-12-06T10:00',today+'T09:00:00',['考试开始'])],points=[{'label':'报名截止','at':today+'T09:00'},{'label':'考试开始','at':'2026-12-06T10:00'}]),
      row('A18','normal',today+'T09:00',[exp(today+'T09:00',today+'T09:00:00',['报名截止','缴费截止'])],points=[{'label':'报名截止','at':today+'T09:00'},{'label':'缴费截止','at':today+'T09:00'}]),
      row('A19','normal','2026-12-03T02:00Z',[exp(today+'T10:00',today+'T10:00:00')]),
      row('A20','critical',today+'T09:00',[],status='completed'),
      row('A21','critical',today+'T09:00',[],alarm_enabled=False),
      row('A22','critical',today+'T09:00',[],deleted=True),
      row('A23','normal','2026-11-01T10:00',[exp(today+'T10:00',today+'T10:00:00')],repeat='daily'),
      row('A24','normal','2026-11-04T10:00',[exp('2026-12-02T10:00','2026-12-02T10:00:00')],repeat='weekly'),
      row('A25','normal','2026-01-31T09:00',[exp('2026-11-30T09:00','2026-11-30T09:00:00')],repeat='monthly',anchor_day=31),
    ]

def dataset():
    return {'schema':1,'synthetic_only':True,'clock':'2026-12-03T10:00:00+08:00','priority':priority_cases(),'extraction':extraction_cases(),'alarms':alarm_profiles(),'replicas_per_alarm_profile':40,'notes':['Labels are manually specified policy expectations, not model-generated truth.','Template variants and repeated profiles are correlated; counts do not imply independent statistical samples.']}
