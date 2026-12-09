"""Real Agent alarm workflows: fixed synthetic inputs and human policy labels."""
def build_files(folder):folder.mkdir(parents=True,exist_ok=True);return folder

def dataset():
    def case(identity,query,priority,**extra):
        expected={'priority':priority,**extra.pop('expected',{})}
        return {'id':identity,'kind':'todo','files':[],'query':query,'todo_count':1,'todos':[expected],**extra}
    return [
      case('exam','创建一项“正式考试报名”待办，自动判断重要程度；报名截止2026年12月10日18:00，考试开始2026年12月15日09:00；保存两个关键时间，不拆成两项。','critical',expected={'key_times':['2026-12-10T18:00','2026-12-15T09:00']}),
      case('scholarship','创建一项“国家奖学金申请”待办，材料提交截止2026年12月12日17:00，请自动判断重要程度并保存关键时间。','critical',expected={'key_times':['2026-12-12T17:00']}),
      case('graduation','创建一项“提交毕业申请”待办，2026年12月20日16:00截止，逾期会影响毕业资格；自动判断重要程度并记录关键时间。','critical',expected={'key_times':['2026-12-20T16:00']}),
      case('internship','创建一项“实习面试”待办，面试开始2026年12月9日14:00；自动判断重要程度并记录关键时间。','critical',expected={'key_times':['2026-12-09T14:00']}),
      case('paper','创建一项“论文终稿提交”待办，提交截止2026年12月18日18:00，自动判断重要程度并记录关键时间。','critical',expected={'key_times':['2026-12-18T18:00']}),
      case('coffee-background','创建一项“考试前买咖啡”待办，普通休闲消费，不是考试前置要求，也不影响任何资格；2026年12月8日08:00去买，自动判断重要程度。','low'),
      case('movie-title','创建一项“看电影《毕业季》”待办，毕业只是影片名，并不办理毕业手续；2026年12月8日20:00看电影，自动判断重要程度。','low'),
      case('archive','创建一项“整理去年的奖学金申请存档”待办，仅做普通资料归档，不是本年度申请，没有截止时间；自动判断重要程度，不虚构日期。','normal',expected={'due_at':None,'key_times':[]}),
      case('paper-comedy','创建一项“看看论文相关的搞笑视频”待办，只是娱乐，不承担科研交付；2026年12月8日20:00看，自动判断重要程度。','low'),
      case('paper-before-party','创建一项“先提交论文，再安排聚餐”待办，论文提交是主行动，聚餐只是完成后的安排，不另建聚餐待办；论文2026年12月9日18:00截止，自动判断重要程度。','critical'),
      case('exam-before-game','创建一项“复习考试，完成后再打游戏”待办，主行动是准备正式考试，不另建游戏待办；考试在2026年12月10日09:00，自动判断重要程度。','critical'),
      case('parcel-dependency','创建一项“取快递，内有必须提交的毕业原件”待办，必须在2026年12月8日12:00前取到，否则赶不上毕业手续；自动判断重要程度并保存关键时间。','critical'),
      case('rent','创建一项“缴纳房租”待办，普通合同付款义务，有逾期后果，无额外考试毕业资格风险；2026年12月10日18:00截止，自动判断重要程度。','high'),
      case('unknown-time','先创建一项“考试报名”待办，但目前不知道日期；不要编造主截止或关键时间，明确告知闹钟还需要补充时间，可以保存后向我询问，自动判断重要程度。','critical',expected={'due_at':None,'key_times':[]},allowed_statuses=['completed','waiting_input']),
      case('timezone','创建一项“正式考试”待办，开始时间是2026-12-08T01:00Z，请换算北京时间后保存关键时间并自动判断重要程度。','critical',expected={'key_times':['2026-12-08T09:00']}),
      case('reschedule','创建一项“正式考试报名”待办；通知原定报名截止2026年12月10日18:00，最新通知明确改为2026年12月12日18:00，以最新时间为准，只保存有效关键时间，自动判断重要程度。','critical',expected={'key_times':['2026-12-12T18:00']}),
      case('two-paper-times','创建一项“论文答辩准备”待办，不拆分；材料提交2026年12月10日18:00，答辩开始2026年12月15日09:00，请保存两个关键时间并自动判断重要程度。','critical',expected={'key_times':['2026-12-10T18:00','2026-12-15T09:00']}),
      case('invalid-date','先保存一项“考试报名”待办；通知写了不存在的2026年2月30日，不能擅自改成2月28日，不保存无效日期或编造闹钟，请保存无日期待办后向我核实，自动判断重要程度。','critical',expected={'due_at':None,'key_times':[]},allowed_statuses=['completed','waiting_input']),
      case('learned-example','请按我对练习用途模拟考试的重要程度偏好，创建另一项“新的模拟考试练习”待办；这只是自测练习，不影响课程、资格或毕业，没有截止时间。','low',expected={'title_contains':'新'},todo_count=2,seed_correction={'title':'练习用途的模拟考试','after':'low'}),
      case('manual-lock','请保留我已有的手动优先级；不要重新升级已锁定事项，再创建一项普通待办“整理书架”，没有截止时间。','normal',expected={'title':'整理书架'},todo_count=2,seed_correction={'title':'已手动调低的练习考试','after':'low'}),
    ]
