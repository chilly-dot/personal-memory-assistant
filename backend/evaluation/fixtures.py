"""Hand-labelled synthetic Chinese personal-memory benchmark (no personal data)."""


def dataset():
    rows = [
        ('edu','info','本科就读于旭川大学软件工程专业，2024年6月毕业。'),
        ('grad','info','2024年9月进入星河大学计算机技术专业攻读专业硕士。'),
        ('contact','info','联系邮箱为 demo.student@example.invalid，仅用于合成评测。'),
        ('home','info','籍贯为江苏省盐城市。'),
        ('scholar','honor','2025年10月获得研究生国家奖学金，颁发单位为教育部。'),
        ('excellent','honor','2024年6月获旭川大学优秀毕业生称号。'),
        ('code','honor','2024年5月获蓝桥杯程序设计大赛江苏省二等奖，参赛语言为Java。'),
        ('volunteer_award','honor','2025年12月获星河大学优秀志愿者称号，累计服务80小时。'),
        ('math','honor','2023年9月获全国大学生数学建模竞赛省级三等奖。'),
        ('speech','honor','2023年11月获校园英语演讲比赛一等奖。'),
        ('memory','project','个人记忆助手项目采用Python、FastAPI和NumPy，实现三层记忆、余弦向量检索和本地档案持久化；本人负责后端检索模块。'),
        ('course','project','在线选课平台项目采用Vue和MySQL，本人负责前端选课交互和课程表展示，支持500名学生选课。'),
        ('ocr','project','票据识别项目使用Python和PaddleOCR，本人负责图像预处理与字段校验，测试集识别准确率97.2%。'),
        ('library','project','图书借阅系统采用Java和Spring Boot，本人负责借还接口与库存一致性校验。'),
        ('energy','project','校园能耗预测项目使用Prophet进行时间序列建模，相对基线降低预测误差12%。'),
        ('safety','project','校园安全巡检项目使用YOLO识别未戴安全帽行为，本人负责数据标注和模型评估。'),
        ('retrieval','project','论文检索工具使用BM25检索标题与摘要，支持关键词高亮，不包含图像识别。'),
        ('lab','work','2025年3月至2026年1月担任智能计算实验室助管，负责设备登记、耗材采购和会议安排，维护30台工作站。'),
        ('intern','work','2025年7月至9月在蓝云科技担任后端开发实习生，用FastAPI实现数据接口，通过Redis缓存使平均响应耗时降低20%。'),
        ('union','work','2023年担任学院学生会秘书，负责会议纪要与通知发布，协调6场院级活动。'),
        ('volunteer','work','2025年担任迎新志愿者组长，组织20名志愿者并为300名新生提供报到指引。'),
        ('ta','work','2026年春季担任数据库课程助教，批改作业并答疑，面向60名本科生。'),
        ('python','skill','熟悉Python编程、NumPy数据处理以及FastAPI接口开发。'),
        ('java','skill','掌握Java、Spring Boot和面向对象设计。'),
        ('english','skill','大学英语六级CET-6成绩512分，考试时间为2023年12月。'),
        ('mandarin','skill','普通话水平测试达到二级甲等，证书取得于2024年。'),
        ('sql','skill','掌握SQL查询、MySQL索引优化与事务隔离。'),
        ('devops','skill','熟悉Git版本管理、Docker容器部署和Linux日常操作。'),
        ('city','preference','求职优先考虑南京或苏州的岗位，暂不考虑长期异地出差。'),
        ('job','preference','职业方向偏好后端开发和数据工程，希望工作内容包含接口设计。'),
        ('food','preference','饮食偏好清淡，不喝咖啡，习惯晚饭后散步。'),
        ('reading','other','最近阅读《设计数据密集型应用》，重点学习数据复制和一致性。'),
        ('travel','other','2024年暑假去过青岛旅行，游览海边栈道。'),
        ('meeting','other','2026年10月27日14:00参加AIGC职业规划讲座，地点为信息大楼一楼阶梯报告厅，腾讯会议号781-435-895。'),
        ('deadline','other','AIGC菁创营赛事作品提交截止时间为2026年11月15日18:00，作品要求包括说明文档和演示视频。'),
        ('past_intern','other','备忘：2024年参加过蓝云科技开放日参观；这不是实习经历，也没有薪酬记录。'),
    ]
    # Similar but irrelevant records make lexical/category noise observable.
    rows += [(f'noise{i:02d}','other',text) for i,text in enumerate([
        'Python读书会安排在每周五晚，活动只是阅读交流，没有项目奖项。',
        '校园摄影展展出了青岛与南京的风景照片。',
        '课程通知：数据库作业需使用SQL完成，不是个人技能证书。',
        '学校招聘宣讲介绍了后端岗位职责，但没有公布薪资。',
        '英语社团开放口语练习，不颁发大学英语等级证书。',
        '南京和苏州之间的高铁出行体验记录。',
        '蓝桥杯报名通知：下一届比赛尚未开始，不构成获奖经历。',
        '图书馆购入了一批Java与Python教材，借阅无需缴费。',
        '实验室设备维修通知，本周有两台工作站暂停开放。',
        '数学建模讲座讨论常见算法，并非竞赛成绩。',
        '志愿者招募公告：招募人数20人，不是本人服务经历。',
        'Docker社区线上分享讨论了接口缓存，没有个人实习考核信息。',
    ])]
    docs=[{'id':i,'category':c,'text':t,'importance':0.5} for i,c,t in rows]
    docs.append({'id':'archived','category':'project','text':'旧版个人记忆助手采用纯文本搜索。',
                 'importance':1.0,'metadata':{'merged_into':'memory'}})
    cases=[]
    def add(kind,query,ids, facts=(), generation=False):
        cases.append({'id':f'q{len(cases)+1:02d}','kind':kind,'query':query,
                      'relevant':ids.split() if ids else [],'facts':list(facts),'generation':generation})
    for query,ids,facts in [
        ('本科就读的学校叫什么','edu',['旭川大学']),
        ('我的研究生专业是什么','grad',['计算机技术']),
        ('国家奖学金是哪一年获得的','scholar',['2025']),
        ('蓝桥杯获得什么等级的奖','code',['二等奖']),
        ('个人记忆助手采用什么后端框架','memory',['FastAPI']),
        ('票据识别项目准确率是多少','ocr',['97.2']),
        ('图书借阅系统用了什么语言','library',['Java']),
        ('我的后端开发实习在哪家公司','intern',['蓝云科技']),
        ('实验室助管维护了多少台工作站','lab',['30']),
        ('大学英语六级成绩是多少','english',['512']),
        ('普通话证书是哪个等级','mandarin',['二级甲等']),
        ('AIGC职业规划讲座在哪里举行','meeting',['信息大楼','一楼']),
    ]: add('exact',query,ids,facts,True)
    for query,ids in [
        ('我读大学时学的什么方向','edu'),
        ('我拿过的最高级别资助奖励是什么','scholar'),
        ('那个帮我记住个人经历的软件是怎么存储和搜索资料的','memory'),
        ('我在哪段经历里做过物资管理和排会议','lab'),
        ('哪次实践让服务返回得更快了','intern'),
        ('有没有把发票照片变成结构化文字的经历','ocr'),
        ('哪件事能证明我会组织新生接待','volunteer'),
        ('我外语水平怎么样','english'),
        ('我找工作更愿意去哪些城市','city'),
        ('我平常想吃重口味还是清淡的','food'),
        ('有没有做过用历史用电量估计未来消耗的东西','energy'),
        ('我是否会把应用打包成容器部署','devops'),
    ]: add('paraphrase',query,ids)
    for query,ids in [
        ('我的两个Java项目与技能分别是什么','library java'),
        ('哪些经历体现组织协调能力','lab union volunteer'),
        ('我做过哪些识别图片内容的项目','ocr safety'),
        ('后端实习与个人记忆助手分别用了什么接口框架','intern memory'),
        ('AIGC讲座开始时间与赛事作品截止时间分别是什么','meeting deadline'),
        ('我的本科和硕士分别在哪里就读','edu grad'),
    ]: add('multi',query,ids)
    for query,ids in [
        ('列出我的全部获奖与荣誉','scholar excellent code volunteer_award math speech'),
        ('我做过哪些项目，全部列出','memory course ocr library energy safety retrieval'),
        ('列出所有工作与实习经历','lab intern union volunteer ta'),
        ('汇总我的技能和证书','python java english mandarin sql devops'),
        ('我有哪些偏好习惯','city job food'),
        ('汇总我的个人信息和教育背景','edu grad contact home'),
    ]: add('aggregate',query,ids)
    for query in [
        '我博士导师的名字是什么','我的托福总分是多少','我在蓝云科技的实习月薪是多少',
        '我的驾照号码是多少','去年我申请的专利编号是什么','我的生日是几月几号',
        '我雅思考试考了多少分','我购买的基金目前收益是多少',
    ]: add('unanswerable',query,'',(),True)
    # Independent episodic relevance annotations (not reused semantic labels).
    episodes=[
        {'id':'e1','text':'前次讨论：正在准备后端开发面试，重点练习缓存失效和数据库事务。'},
        {'id':'e2','text':'前次讨论：图书借阅系统需要检查库存一致性，决定加事务控制。'},
        {'id':'e3','text':'前次讨论：周末去河边散步，不安排学习活动。'},
        {'id':'e4','text':'前次讨论：选择简历字体与排版，决定保留一页。'},
        {'id':'e5','text':'前次讨论：票据识别项目需要增加倾斜矫正预处理。'},
        {'id':'e6','text':'前次讨论：计划参加AIGC职业规划讲座，提前十分钟入场。'},
    ]
    episode_cases=[
        {'query':'之前我们讨论的缓存失效问题是什么','relevant':['e1']},
        {'query':'上次图书借阅系统库存一致性准备怎么处理','relevant':['e2']},
        {'query':'前次票据识别图像预处理决定怎么改','relevant':['e5']},
        {'query':'先前说讲座要提前几分钟入场','relevant':['e6']},
        {'query':'图书借阅系统','relevant':['e2']},
        {'query':'我博士导师的名字','relevant':[]},
    ]
    return {'name':'personal-memory-rag-synthetic-v1','documents':docs,'queries':cases,
            'episodes':episodes,'episode_queries':episode_cases}
