"""Independent fictional bilingual topics; not the four directional seed cases."""


def dataset():
    seeds=[
        ('Travel reimbursement','Expense claims must be submitted within fourteen days after travel ends.',
         ['出差结束后报销申请最晚什么时候提交？','差旅费用可以在回来多久以后报销？'],'fourteen days'),
        ('Guest appointment','Visitors must reserve an appointment at least two working days before arrival.',
         ['外来访客需要提前几天预约？','来访人员最迟何时预约入场？'],'two working days'),
        ('Library loans','Books may be borrowed for twenty eight days and renewed once.',
         ['图书可以借多久，能续借几次？','借书期限和续借次数是什么？'],'twenty eight days'),
        ('Frozen sample storage','Biological samples must be kept at minus eighty degrees Celsius.',
         ['生物样本应该保存在哪个温度？','冷冻标本的保存温度要求是什么？'],'minus eighty'),
        ('Laptop warranty','Company laptops are covered by a three year warranty.',
         ['公司的笔记本电脑保修多久？','办公便携电脑的保修期限是几年？'],'three year'),
        ('Dinner service','The evening cafeteria service ends at seven thirty in the evening.',
         ['食堂晚饭供应到几点结束？','晚上最晚什么时候还能在餐厅吃饭？'],'seven thirty'),
        ('加密归档保管','加密归档需要保留九十天，期满后由管理员审核删除。',
         ['How long are encrypted archives retained?','What is the retention period for encrypted records?'],'九十天'),
        ('带薪休假申请','带薪年假至少提前七个工作日提交申请。',
         ['How early must paid annual leave be requested?','What is the notice period for a paid vacation request?'],'七个工作日'),
        ('打印额度','每位成员每月可免费打印五十张纸，额度不结转。',
         ['How many pages can a member print for free each month?','What is the monthly complimentary printing quota?'],'五十张'),
        ('访客无线网络','临时无线网络凭证在发放后二十四小时失效。',
         ['When do temporary wireless network credentials expire?','How long is a guest wireless access credential valid?'],'二十四小时'),
        ('丢失门卡','门卡遗失应立即向保卫部门报告，并缴纳二十元补办费。',
         ['What should I do if my access card is lost?','How much does a replacement entry card cost?'],'二十元'),
        ('周末快递领取','周末领取快递需要前往西侧收发室，开放时间为下午两点至五点。',
         ['Where can weekend parcels be collected?','What are the weekend package pickup hours?'],'西侧收发室'),
    ]
    docs=[];cases=[]
    for i,(title,body,questions,fact) in enumerate(seeds):
        if i in (2,8):
            padding=('Catalog formatting notes and editorial style guidance.\n' if i<6 else '背景编排说明，仅用于描述材料的整理方式。\n')*120
            body=padding+body
        ident='bilingual-'+str(i)
        docs.append({'id':ident,'title':title,'body':body})
        for q in questions:cases.append({'id':'cross-'+str(len(cases)),'query':q,'grades':{ident:2},'fact':fact})
    for i in range(1000):
        docs.append({'id':'cross-noise-'+str(i),'title':'Synthetic equipment catalogue '+str(i),
                     'body':'Equipment inventory and shelf organization notes. This catalogue is not an operational policy.'})
    probes=['如何饲养海马？','量子引力的最终理论是什么？','What is the best treatment for a rare tropical disease?']
    return docs,cases,probes
