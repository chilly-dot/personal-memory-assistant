"""Independent development / prospective synthetic tests, frozen before optimization.

Neither IDs, split names nor qrels are supplied to retrieval. The two new splits
use different entities, values, wording families and noise seeds from V2.
"""
from __future__ import annotations

import hashlib
import random
from .ranking_dataset import document, query, KINDS


def build(split):
    assert split in ('development', 'prospective')
    rng = random.Random(67319 if split == 'development' else 92573)
    stems = (('岚汀', '石榴', '银杉', '海鸥', '绣球', '白鹭', '枫港', '苔原') if split == 'development'
             else ('鹤鸣', '橡果', '榆湾', '桔梗', '栗原', '栀子', '鹿溪', '竹影'))
    domains = ('project','work','honor','info','skill','other')
    labels = ('数据平台','企业实践','创新评选','课程研习','技术训练','社区服务')
    skills = ('日志审计','权限校验','索引设计','数据脱敏','表单校对','消息调度','容错演练','报表统计')
    facts=[]; semantic=[]; episodes=[]; questions=[]
    for i in range(40):
        domain=domains[i%6]; name=stems[i%8]+labels[i%6]+f'第{i//24+1}期'; year=2022+i%4
        amount=rng.randrange(18,680); action=skills[(i//3)%8]
        result=f'交付{amount}份核验记录'
        detail=f'{split[0]}s{i}a'; overview=f'{split[0]}s{i}b'
        text=(f'个人履历：在{year}年的{name}中，我承担{action}，实际{result}。'
              if split=='development' else f'已核实的{year}年{name}经历：我做了{action}；结项时{result}。')
        if i==3: text=f'{year}年我参加{name}。'+'过程材料逐项复核并留存。'*610+f'结项确认：本人负责{action}，{result}。'
        semantic.extend([document(detail,domain,text,date=f'{year}-05-16'),
            document(overview,domain,f'{year}年{name}参与概览：我参加过此项活动，职责及交付数量需查看原始明细。',date=f'{year}-06-01')])
        facts.append(dict(name=name,year=year,action=action,result=result,detail=detail,overview=overview,category=domain))
    aspects=('早餐选择','听歌方式','办公地点','练习时间','出行路线','交流渠道','假日去处','求职方向','阅读工具','健身项目')
    for j, aspect in enumerate(aspects):
        old=f'{stems[j%8]}旧选项{j}'; new=f'{stems[(j+3)%8]}新选项{j}'
        for memory,rows in (('s',semantic),('e',episodes)):
            rows.extend([document(f'{split[0]}{memory}p{j}old','preference',f'2021年我选择的{aspect}是{old}，后来这项偏好在2025年1月失效。',date='2021-07-01',valid_to='2025-01-01'),
                         document(f'{split[0]}{memory}p{j}new','preference',f'自2025年1月开始，我将{aspect}定为{new}；这就是目前的选择。',date='2025-01-01',valid_from='2025-01-01')])
    for i in range(20):
        name=stems[i%8]+('接口复核' if i<8 else '论文讨论' if i<16 else '实习交流')+str(i//8)
        for suffix,year,content in [('old',2022,'最初设想逐页手工处理'),('decision',2024,f'后来决定改为{skills[i%8]}'),
                                    ('measure',2025,f'已确认做完{43+i*11}轮回归验证'),('next',2026,'接下来安排边界条件演练')]:
            episodes.append(document(f'{split[0]}e{i}{suffix}','other',f'{year}年与助手回顾{name}：{content}。',date=f'{year}-03-12'))
    for memory,n in (('semantic',25),('episodic',12)):
        for kind in KINDS:
            for i in range(n):
                if memory=='semantic':
                    f=facts[i]; name=f['name']; grades={f['detail']:2}; values=[f['result']]
                    variants=(f"{f['year']}年我的{name}交付了多少份核验记录？",f'{name}结项的可核实产出数量是多少？',
                        f'{name}那件事，我最后交上去几份材料呀？',f'{name}的核验记碌交付了多少？',
                        f'我要准备个人材料，请从已经发生的{name}经历查找具体交付数量；只接受有记录支持的数字，不将设想和别人的材料当作我的成绩。',
                        f'{name}这段经历里，我承担哪项工作并交付多少份记录？',f"列出我{f['year']}年参加{name}的明细和参与概览。",'')
                    if kind=='multi_condition': values.append(f['action'])
                    if kind=='aggregate': grades[f['overview']]=2;values=[]
                else:
                    name=stems[i%8]+('接口复核' if i<8 else '论文讨论')+str(i//8)
                    grades={f'{split[0]}e{i}measure':2}; values=[f'{43+i*11}轮回归验证']
                    variants=(f'{name}讨论中，已确认做完几轮回归验证？',f'查一下{name}后来核实的验证轮数。',f'{name}咱们最后到底验了几轮？',
                        f'{name}的回归验怔完成多少轮？',f'接续之前关于{name}的交流，我需要的是实际执行结果，不能拿最初设想当作已经完成，请给出核实过的回归验证轮数。',
                        f'{name}后来决定采用什么方法，又完成几轮验证？',f'把{name}的初始设想、决定、已做验证及后续安排全部列出来。','')
                    if kind=='multi_condition':grades[f'{split[0]}e{i}decision']=2;values.append(skills[i%8])
                    if kind=='aggregate':grades={f'{split[0]}e{i}{suffix}':2 for suffix in ('old','decision','measure','next')};values=[]
                text=variants[KINDS.index(kind)]; intent='historical'
                if kind=='temporal':
                    j=i%10; current=i%2==0; suffix='new' if current else 'old'
                    text=(f'我目前的{aspects[j]}确定为什么？' if current else f'2022年以前，我的{aspects[j]}选的是什么？')
                    grades={f'{split[0]}{"s" if memory=="semantic" else "e"}p{j}{suffix}':2};values=[];intent='current' if current else 'before_2022'
                if split=='prospective':text='请根据已有记录回答：'+text.replace('交付','提交').replace('后来','此后').replace('核实','确认')
                q=query(f'{split}-{memory}-{kind}-{i}',memory,kind,text,grades,cluster=f'{memory}-anchor-{i}',
                        evidence=[[key] for key in grades],required_values=values,time_intent=intent,rationale='事实和时间预先标注；噪声不含已发生的指定本人事实。')
                q['split']=split;questions.append(q)
        for i in range(40 if memory=='semantic' else 24):
            missing=('出生医院','签证编号','配偶姓名','租房押金','外语证书分数','论文DOI','驾驶证档案号','银行卡尾号')[i%8]
            templates=('请查找我的{f}，具体是什么？','已有记录里有没有提到本人的{f}？','只根据过去的记录，我的{f}是什么？','帮我确认个人材料中是否保存了{f}。','我想知道自己的{f}，有证据吗？')
            q=query(f'{split}-{memory}-negative-{i}',memory,'unanswerable',templates[i//8].format(f=missing),{},cluster=f'{memory}-missing-{i%8}')
            q['split']=split;questions.append(q)
    return dict(name=split,semantic_core=semantic,episodic_core=episodes,facts=facts,queries=questions,seed=67319 if split=='development' else 92573)


def corpus(bench,memory,size,noise):
    rows=[dict(r) for r in bench[memory+'_core']]; rng=random.Random(bench['seed'])
    for i in range(size-len(rows)):
        f=rng.choice(bench['facts']);name=f['name']
        if memory=='episodic':
            core=rng.choice([r for r in bench['episodic_core'] if 'measure' in r['id']]);name=core['text'].split('回顾')[1].split('：')[0]
        if noise=='high' and i%10<7:
            texts=[f'我保存了同事的{name}资料，他承担{f["action"]}并{f["result"]}，这些并非本人经历。',
                   f'{name}需求讨论：仅是拟议方案，尚未实施；预期{f["result"]}。',
                   f'{name}课程案例讲义：假定有人完成{f["action"]}，可{f["result"]}，不是实际履历。',
                   f'关于{name}的邀约，我决定不参加，未实施其中任务。',
                   f'朋友提到{name}，这份核验记录属于朋友，不能算作我完成的工作。']
            text=texts[(i//10)%5];category=f['category'] if memory=='semantic' else 'other'
        else:text=f'日常便签：第{i}次整理阳台盆栽，记录浇水和落叶情况。';category='other'
        rows.append(document(f'{bench["name"]}-{memory}-{noise}-{i}',category,text+f' 备忘号{i}。',date='2020-04-15'))
    return sorted(rows,key=lambda r:hashlib.sha256(r['id'].encode()).hexdigest())
