"""Additional synthetic bilingual confusables; separate from frozen original gate."""


def dataset():
    seeds=[
        ('Research travel limit','研究差旅上限',
         'The research travel reimbursement limit is 1350 yuan per journey.',
         ['科研出差每趟最高能报销多少元？','研究差旅的 reimbursement cap 是多少？'],'1350',
         'Conference travel has a different limit of 1850 yuan per journey.'),
        ('Weekend visitor access','周末访客准入',
         'Weekend visitors must obtain approval three working days before arrival.',
         ['周末访客需提前几个工作日获批？','Weekend 访客至少提前多久审批？'],'three working days',
         'Weekday visitors need approval only one working day before arrival.'),
        ('Archive access retention','档案访问留存',
         'Archive access logs are kept for 180 days; archive content is kept for 365 days.',
         ['档案访问日志保留多久？','Archive 的访问日志 retention 是多少天？'],'180 days',
         'Archive contents remain available for 365 days; this is not the access log policy.'),
        ('Cooling alarm threshold','冷却报警阈值',
         'A cooling alarm is triggered above 42 degrees Celsius for five consecutive minutes.',
         ['冷却报警要超过多少摄氏度并持续多久？','Cooling alarm 的温度阈值是多少？'],'42 degrees',
         'The heating alarm threshold is 68 degrees Celsius for ten consecutive minutes.'),
        ('Equipment inspection','设备巡检',
         '设备例行巡检每隔十四天一次，年度安全检验每年三月开展。',
         ['How often is routine equipment inspection performed?','Equipment 例行巡检的周期是多少？'],'十四天',
         '设备年度安全检验每年三月进行，与日常巡检周期不同。'),
        ('Night shift transport','夜班交通',
         '夜班交通补贴为每班四十五元，白班没有该项补贴。',
         ['How much transport allowance is paid per night shift?','Night shift 的交通补贴每班多少？'],'四十五元',
         '夜班餐费补助为每班二十五元，餐费与交通补贴分别核算。'),
        ('Sample review deadline','样本复核期限',
         '样本复核结果应在采集后七十二小时内提交，初检报告应在二十四小时内提交。',
         ['When must the sample review results be submitted after collection?','Sample review 结果提交期限是多久？'],'七十二小时',
         '样本初检报告应在采集后二十四小时内提交，初检不等同于复核。'),
        ('Training room booking','培训教室预约',
         '培训教室预约须提前五个工作日，实验室预约须提前两个工作日。',
         ['How early must a training classroom be booked?','Training classroom 预约需要提前多久？'],'五个工作日',
         '实验室预约提前两个工作日，培训教室采用独立预约规则。'),
    ]
    docs=[];cases=[]
    for i,(en,cn,body,queries,fact,noise) in enumerate(seeds):
        ident='challenge-'+str(i)
        # Late evidence checks windowing, not only first-paragraph translations.
        if i in (2,6):body=('Editorial layout notes only.\n' if i<4 else '仅用于描述编排方式的背景说明。\n')*100+body
        docs.append({'id':ident,'title':en if i<4 else cn,'body':body})
        docs.append({'id':ident+'-near','title':en+' related policy' if i<4 else cn+'相关规定','body':noise})
        for query in queries:cases.append({'id':'challenge-q-'+str(len(cases)),'query':query,'grades':{ident:2},'fact':fact})
    for i in range(500):
        docs.append({'id':'challenge-noise-'+str(i),'title':'Synthetic office catalogue '+str(i),
                     'body':'Storage organization and editorial notes; no operational reimbursement or access policy.'})
    return docs,cases,['团队的海马许可费用是多少？']
