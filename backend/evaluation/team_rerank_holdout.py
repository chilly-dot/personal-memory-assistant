"""Independent frozen facts, authored before examining reranker outputs."""
import hashlib,json


def dataset():
    seeds=[
      ('Parental leave','Parental leave lasts 15 days; maternity leave lasts 30 days.',
       'Maternity leave lasts 30 days, under a separate leave policy.',
       ['育儿假有多少天？','Parental leave 的天数是多少？'],'15 days'),
      ('Standard delivery','Standard delivery takes three working days.',
       'Fragile goods delivery takes seven working days.',
       ['普通货物配送需要几个工作日？','Standard delivery 需要多长时间？'],'three working days'),
      ('API retry timeout','The API retry timeout is five seconds.',
       'Deployment rollback must finish within thirty minutes.',
       ['接口重试的超时时间是多少？','API retry 的超时限制是多久？'],'five seconds'),
      ('Daily backup retention','Daily backups are retained for fourteen days.',
       'Monthly backups are retained for six months.',
       ['每日备份保留多久？','Daily backup 的保留期限是多少？'],'fourteen days'),
      ('Colour printing price','Colour printing costs 0.8 yuan per page.',
       'Black-and-white printing costs 0.1 yuan per page.',
       ['彩色打印每页多少钱？','Colour printing 的每页单价是多少？'],'0.8 yuan'),
      ('Steam sterilization','Steam sterilization requires 121 degrees Celsius for twenty minutes.',
       'Drying requires 70 degrees Celsius for forty minutes.',
       ['蒸汽灭菌需要什么温度并持续多久？','Steam sterilization 的温度和时长要求是什么？'],'121 degrees'),
      ('Exam reimbursement','The certification exam reimbursement limit is 800 yuan.',
       'Coaching course reimbursement has a separate limit of 1200 yuan.',
       ['资格认证考试最多报销多少钱？','Certification exam 的报销上限是多少？'],'800 yuan'),
      ('Air filter replacement','Air filters must be replaced every ninety days.',
       'Water filters must be replaced every thirty days.',
       ['空气滤芯多久更换一次？','Air filter 的更换周期是多少？'],'ninety days'),
      ('电池回收规定','锂电池应放入红色专用回收箱。','碱性电池应放入绿色专用回收箱。',
       ['Which bin is used to recycle lithium batteries?','Lithium batteries 应放入什么颜色的回收箱？'],'红色'),
      ('客户退款时限','普通退款须在七个工作日内处理完毕。','商品换货须在十四个工作日内处理完毕。',
       ['How long does processing a standard refund take?','Standard refund 的处理时限是多少？'],'七个工作日'),
      ('电动自行车充电','电动自行车免费充电时长为两小时。','电动汽车免费充电时长为四小时。',
       ['How many hours of free charging are available for electric bicycles?','Electric bicycles 可以免费充电多久？'],'两小时'),
      ('稿件匿名评审','期刊投稿使用双盲匿名评审制度。','学生作业采用实名评分制度。',
       ['What anonymity system is used for reviewing journal submissions?','Journal submissions 采用什么匿名评审制度？'],'双盲匿名'),
      ('安全事件报告','安全事件必须在两小时内上报。','设备维护记录必须在两天内提交。',
       ['How quickly must a safety incident be reported?','Safety incident 必须在多久之内报告？'],'两小时'),
      ('发票材料要求','线上购物报销应提交电子发票。','合同归档应提交签字后的扫描件。',
       ['What invoice is required to reimburse online purchases?','Online purchases 的报销需要哪种发票？'],'电子发票'),
      ('普通包裹限重','普通包裹每件重量不得超过二十千克。','精密仪器每件重量不得超过十千克。',
       ['What is the weight limit for a standard parcel?','Standard parcel 的单件重量上限是多少？'],'二十千克'),
      ('博物馆开放时间','博物馆工作日上午九点开放。','博物馆周末上午十点开放。',
       ['What time does the museum open on weekdays?','Museum 在工作日几点开放？'],'九点'),
    ]
    docs=[];cases=[]
    for i,(title,body,near,queries,fact) in enumerate(seeds):
        ident='heldout-'+str(i)
        docs.extend([{'id':ident,'title':title,'body':body},
                     {'id':ident+'-near','title':title+' related notes','body':near}])
        for query in queries:cases.append({'id':'heldout-q-'+str(len(cases)),'query':query,'grades':{ident:2},'fact':fact})
    for i in range(500):
        docs.append({'id':'heldout-noise-'+str(i),'title':'Synthetic catalogue '+str(i),
                     'body':'General editorial layout and storage organization.' if i%2 else '合成资料的编排和收纳记录。'})
    return docs,cases


def fingerprint():
    return hashlib.sha256(json.dumps(dataset(),sort_keys=True,ensure_ascii=False).encode()).hexdigest()
