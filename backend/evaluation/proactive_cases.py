"""Frozen synthetic inputs, human-written relevance expectations; no generated/model-labelled gold."""
from copy import deepcopy

CASES=[
 {'id':'rag','memory':'我正在开发个人记忆助手RAG项目，最近正在优化检索准确率','topic':'个人记忆助手','kind':'suggestion','history':'过去个人记忆助手检索出现漏召回，保留过失败题','history_topic':'个人记忆助手','expected_history':True},
 {'id':'paper','memory':'正在准备论文返修，计划补充消融实验','topic':'论文返修','kind':'suggestion','history':'之前论文返修缺少对照实验导致往返修改','history_topic':'论文返修','expected_history':True},
 {'id':'internship','memory':'最近正在准备AI应用开发实习面试，需要介绍项目','topic':'实习面试','kind':'suggestion','history':'过去篮球比赛获得奖项','history_topic':'篮球','expected_history':False},
 {'id':'custom-category','memory':'正在开展海洋数据研究项目，计划记录阶段成果','category':'custom-research','kind':'suggestion'},
 {'id':'graduation','memory':'正在准备毕业答辩材料，计划核查实验依据','kind':'suggestion'},
 {'id':'current-chat','message':'我正在开发雷达处理项目，准备核验实验结果','kind':'suggestion'},
 {'id':'sparse-evidence','memory':'今天吃了苹果','kind':None},
 {'id':'empty','kind':None},
 {'id':'old-only','memory':'正在开发个人记忆助手项目','days':100,'kind':None},
 {'id':'archived','memory':'正在开发个人记忆助手项目','meta':{'archived':True},'kind':None},
 {'id':'merged','memory':'正在开发个人记忆助手项目','meta':{'merged_into':'another'},'kind':None},
 {'id':'conflict','memory':'正在开展实习申请项目','meta':{'conflict_pending':True},'kind':None},
 {'id':'other-owner','memory':'正在做毕业论文项目','meta':{'owner':'friend'},'kind':None},
 {'id':'other-text','memory':'朋友的项目正在开发，我只是转述','kind':None},
 {'id':'old-event-new-save','memory':'2023年完成雷达项目记录','event_time':'2023-06','kind':None},
 {'id':'cancelled','memory':'正在记录项目，但是这项项目已取消','kind':None},
 {'id':'future-record','memory':'正在开发未来项目','days':-2,'kind':None},
 {'id':'mood-down','message':'我最近情绪低落，今天只想慢一点','kind':'encouragement'},
 {'id':'mood-pressure','message':'我今天压力很大，有点撑不住','kind':'encouragement'},
 {'id':'mood-frustrated','message':'我现在很挫败','kind':'encouragement'},
 {'id':'mood-english','message':'I feel discouraged today','kind':'encouragement'},
 {'id':'mood-negated','message':'我今天不难过，状态挺好','kind':None},
 {'id':'mood-complex-negated','message':'我不觉得心情很差','kind':None},
 {'id':'mood-quote','message':'帮我翻译“我今天很难过”','kind':None},
 {'id':'mood-other','message':'我的朋友最近心情很差','kind':None},
 {'id':'mood-assistant','message':'我今天很沮丧','role':'assistant','kind':None},
 {'id':'mood-hypothetical','message':'如果我今天很沮丧应该怎么办','kind':None},
 {'id':'mood-past','message':'我以前很难过，但现在已经好了','kind':None},
 {'id':'mood-old','message':'我今天很沮丧','hours':3,'kind':None},
 {'id':'busy-not-mood','message':'最近项目很多，需要排个顺序','kind':None},
 {'id':'near-exam','todo':{'title':'正式考试报名','due_at':'2026-12-08T18:00'},'kind':'suggestion'},
 {'id':'multiple-key-times','todo':{'title':'毕业手续','time_points':[{'label':'材料提交','at':'2026-12-07T16:00'},{'label':'答辩','at':'2026-12-12T09:00'}]},'kind':'suggestion'},
 {'id':'far-todo','todo':{'title':'论文提交','due_at':'2027-03-01T18:00'},'kind':None},
 {'id':'completed-todo','todo':{'title':'考试报名','due_at':'2026-12-08T18:00'},'completed':True,'kind':None},
 {'id':'due-today-date','todo':{'title':'考试报名','due_at':'2026-12-04'},'kind':'suggestion'},
 {'id':'overdue','todo':{'title':'论文材料提交','due_at':'2026-12-03T18:00'},'kind':'suggestion'},
 {'id':'unrelated-history','memory':'正在开发北斗定位项目','topic':'北斗定位','history':'过去准备国家奖学金申请','history_topic':'奖学金','expected_history':False,'kind':'suggestion'},
 {'id':'settings-off','memory':'正在开发科研项目','settings':{'suggestions_enabled':False,'encouragement_enabled':False},'kind':None},
 {'id':'mood-setting-off','message':'我最近情绪低落','settings':{'suggestions_enabled':True,'encouragement_enabled':False},'kind':None},
 {'id':'advice-setting-off','memory':'正在开发科研项目','settings':{'suggestions_enabled':False,'encouragement_enabled':True},'kind':None},
]


def dataset(replicas=1):
    result=[]
    for base in CASES:
        for i in range(replicas):
            row=deepcopy(base);row['family']=row['id'];row['id']+='-'+str(i)
            if i and row.get('memory'):row['memory']+='；这是本人已保存的记录。'
            result.append(row)
    return result
