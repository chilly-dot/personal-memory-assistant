"""Synthetic fixed-qrel holdout. Labels derive from facts, never from ranking.

    100 core records per memory; 400 semantic + 200 episodic queries at EVERY scale.
    The same core is shared by low/high noise and nested 100/1000/5000/10000 corpora.
    No LLM-generated or real user history is used. All dates/entities are fictional.
"""
from __future__ import annotations

import hashlib
import random
from datetime import datetime, timezone


SEED = 20261025
AS_OF = '2026-10-25T00:00:00+08:00'
KINDS = ('exact', 'paraphrase', 'colloquial', 'typo', 'long', 'multi_condition', 'aggregate', 'temporal')
DOMAIN_NAMES = {'project': '项目', 'work': '实践工作', 'honor': '获奖', 'info': '课程学习',
                'skill': '技能训练', 'other': '志愿活动'}
DOMAIN_COUNTS = {'project': 8, 'work': 8, 'honor': 6, 'info': 6, 'skill': 6, 'other': 6}
TOPICS = ('星桥', '听澜', '墨舟', '青禾', '云帆', '萤火', '知秋', '松月', '南风', '晨露')
SKILLS = ('FastAPI接口设计', 'Redis缓存一致性', 'OCR图片识别', 'SQL事务校验', 'Vue交互设计',
          'Docker容器部署', 'NumPy数据清洗', 'BM25论文检索', 'YOLO模型评估', 'Prophet用电预测')
HOBBIES = ('阅读地点', '午餐口味', '运动时段', '通勤方式', '学习环境', '周末活动', '面试城市',
           '协作形式', '提醒方式', '作息时间')
OLD = ('东区阅览室', '麻辣', '清晨跑步', '骑自行车', '播放背景音乐', '爬山', '上海', '远程合作', '邮件提醒', '晚睡')
NEW = ('西区自习室', '清淡', '晚饭后散步', '乘地铁', '安静独处', '逛博物馆', '南京', '现场合作', '应用内提醒', '早睡')


def timestamp(date):
    return int(datetime.fromisoformat(date + 'T12:00:00+08:00').timestamp() * 1000)


def document(key, category, text, *, date='2025-09-01', **extra):
    return {'id': key, 'category': category, 'text': text, 'summary': None,
            'event_time': date, 'created_at': timestamp(date), 'updated_at': timestamp(date),
            'last_access_at': timestamp(date), 'metadata': {'synthetic': True, **extra}}


def query(key, memory, kind, text, grades, *, cluster, evidence=(), time_intent='historical',
          required_values=(), rationale=''):
    return {'id': key, 'memory': memory, 'kind': kind, 'query': text, 'grades': grades,
            'cluster': cluster, 'split': 'holdout', 'as_of': AS_OF, 'time_intent': time_intent,
            'required_evidence': list(evidence), 'required_values': list(required_values),
            'label_rationale': rationale, 'human_context_sufficient': None,
            'human_label_review': None}


def build():
    semantic, episodes, semantic_queries, episode_queries, facts = [], [], [], [], []
    for domain_index, category in enumerate(DOMAIN_NAMES):
        for j in range(DOMAIN_COUNTS[category]):
            n = len(facts)
            year = 2024 if j < DOMAIN_COUNTS[category] // 2 else 2025
            name = TOPICS[j] + DOMAIN_NAMES[category]
            detail, overview = f's{n:03d}d', f's{n:03d}o'
            value = str(31 + n * 7)
            responsibility = SKILLS[(j + domain_index) % 10]
            if category == 'project':
                result = f'通过了{value}项验收用例'
            elif category == 'work':
                result = f'处理了{value}份登记申请'
            elif category == 'honor':
                result = f'评审总分为{value}分'
            elif category == 'skill':
                result = f'独立完成了{value}道实操训练题'
            elif category == 'other':
                result = f'累计服务了{value}人次'
            else:
                result = f'完成了{value}道课程练习'
            text = f'{year}年，我参与{name}，本人负责{responsibility}，最终{result}；这是一条已经发生的本人经历。'
            # A deliberate long stored memory tests the real 6000-char source cap.
            if n == 2:
                text = f'{year}年，我参与{name}；以下为当时整理的过程记录。' + '准备材料、核对步骤并记录讨论结论。' * 390 + f'最终确认：本人负责{responsibility}，{result}。'
            semantic += [document(detail, category, text, date=f'{year}-06-18', family=f'fact{n}'),
                         document(overview, category, f'{year}年{name}的个人归档概览：本人确已参与，具体职责和量化成果另见详细记录。',
                                  date=f'{year}-07-01', family=f'fact{n}')]
            facts.append({'n': n, 'domain': category, 'name': name, 'year': year,
                          'detail': detail, 'overview': overview, 'result': result,
                          'value': value, 'responsibility': responsibility})
    for j in range(10):
        semantic += [document(f'sp{j}old', 'preference', f'2023年我的{HOBBIES[j]}偏好是{OLD[j]}；这项选择于2025年2月被新偏好替代。',
                              date='2023-08-01', family=f'preference{j}', valid_to='2025-02-01'),
                     document(f'sp{j}new', 'preference', f'从2025年2月起至今，我的{HOBBIES[j]}改为{NEW[j]}，取代之前的旧偏好；旧值仅在历史记录中保存。',
                              date='2025-02-01', family=f'preference{j}', valid_from='2025-02-01')]
    for kind in KINDS:
        for n, fact in enumerate(facts):
            name, year = fact['name'], fact['year']
            grades = {fact['detail']: 2}
            evidence = [[fact['detail']]]
            values = [fact['result']]
            cluster = f'fact{n}'
            time_intent = 'historical'
            if kind == 'exact':
                text = f'{year}年我在{name}中取得了什么量化成果？'
            elif kind == 'paraphrase':
                text = f'回头看{name}那段经历，有没有能说明实际产出的数字？'
            elif kind == 'colloquial':
                text = f'帮我翻翻{name}那回事呗，我当时到底做出了多少东西？'
            elif kind == 'typo':
                text = f'我在{name}的量话成裹是啥，能找下具体数椐吗？'
            elif kind == 'long':
                text = (f'我正在准备面试，面试官可能会追问{name}，但我不想泛泛地介绍技术。'
                        '请从我已经保存的个人经历里找证据，忽略招募通知和别人的事，也不要凭常识补充，'
                        '我需要当时确实完成的量化成果，而不是项目名称或计划。')
            elif kind == 'multi_condition':
                same_domain = [f for f in facts if f['domain'] == fact['domain']]
                other = same_domain[(same_domain.index(fact) + 1) % len(same_domain)]
                text = f'比较我参与的{name}和{other["name"]}，分别找出本人的职责与量化成果。'
                grades = {fact['detail']: 2, other['detail']: 2,
                          fact['overview']: 1, other['overview']: 1}
                evidence = [[fact['detail']], [other['detail']]]
                values = [fact['result'], other['result']]
            elif kind == 'aggregate':
                selected = [f for f in facts if f['domain'] == fact['domain'] and f['year'] == year]
                text = f'请列出我在{year}年全部已经发生的{DOMAIN_NAMES[fact["domain"]]}经历及各自的量化成果。'
                grades = {f[key]: grade for f in selected for key, grade in [('detail', 2), ('overview', 1)]}
                evidence = [[f['detail']] for f in selected]
                values = [f['result'] for f in selected]
                # Same exact task is not repeated ten times: vary requested field order/context.
                text += ('请按名称整理。', '我需要核对遗漏。', '请同时保留原始数字。', '用于年度复盘。', '用于检查个人档案。')[n % 5]
                cluster = f'aggregate-{fact["domain"]}-{year}'
            else:
                j, variant = n % 10, n // 10
                cluster = f'preference{j}'
                old, new = f'sp{j}old', f'sp{j}new'
                if variant == 0:
                    text = f'现在我的{HOBBIES[j]}是什么，旧的偏好不算？'
                    grades, evidence, values, time_intent = {new: 2}, [[new]], [NEW[j]], 'current'
                elif variant == 1:
                    text = f'截至2024年6月，我当时的{HOBBIES[j]}是什么？'
                    grades, evidence, values, time_intent = {old: 2}, [[old]], [OLD[j]], 'as_of_2024-06'
                elif variant == 2:
                    text = f'我的{HOBBIES[j]}从2023年到现在发生过什么变化？'
                    grades, evidence, values, time_intent = {old: 2, new: 2}, [[old], [new]], [OLD[j], NEW[j]], 'transition'
                else:
                    text = f'2025年2月调整之后，我最终选择了怎样的{HOBBIES[j]}？'
                    grades, evidence, values, time_intent = {new: 2}, [[new]], [NEW[j]], 'current'
            semantic_queries.append(query(f'sq-{kind}-{n:02d}', 'semantic', kind, text, grades,
                cluster=cluster, evidence=evidence, required_values=values, time_intent=time_intent,
                rationale='2=直接回答所问事实；1=同一指定经历的部分证据；0=不能回答、其他人、取消计划或不符合查询时点。'))
    for i in range(80):
        field = ('驾驶证编号', '实习月薪', '博士导师姓名', '专利申请号', '雅思成绩', '基金收益率', '护照号码', '购房贷款余额')[i % 8]
        style = ('我存过{f}吗？', '帮我查一下我的{f}。', '之前提到过我的{f}是多少吗？',
                 '只根据记忆回答，我的{f}是什么？', '有没有我本人{f}的明确记录？',
                 '准备填表，需要核对我自己的{f}。', '从个人档案找找{f}，没有就说没有。',
                 '我忘了自己的{f}，帮忙回忆一下。', '不要把他人的当成我的，查询{f}。',
                 '截至2026年10月，我保存的{f}具体是什么？')[i // 8]
        semantic_queries.append(query(f'sq-negative-{i:02d}', 'semantic', 'unanswerable', style.format(f=field), {},
            cluster=f'missing-sem-{i % 8}', rationale='本合成档案明确未记录此字段，任何返回项均不是答案证据。'))
    # Twenty work/study conversation topics, each with four dated sessions.
    for i in range(20):
        topic = TOPICS[i % 10] + ('后端讨论' if i < 10 else '学习复盘')
        action = SKILLS[i % 10]
        amount = str(12 + i * 3)
        episodes += [
            document(f'e{i}old', 'other', f'2024年3月，之前讨论{topic}，当时先采用手工核对；这是旧方案，后来改过。', date='2024-03-01', family=f'episode{i}'),
            document(f'e{i}decision', 'other', f'2025年8月的{topic}对话：我们最终决定改用{action}，替代早先的手工核对。', date='2025-08-11', family=f'episode{i}'),
            document(f'e{i}measure', 'other', f'2025年9月复盘{topic}：我已经完成{amount}次专项检查，数量已确认，不是计划。', date='2025-09-12', family=f'episode{i}'),
            document(f'e{i}next', 'other', f'2026年1月讨论{topic}的后续安排：决定下次先补充异常情况测试，尚未执行。', date='2026-01-13', family=f'episode{i}'),
        ]
    for j in range(10):
        episodes += [document(f'ep{j}old', 'other', f'2023年对话摘要：我说自己的{HOBBIES[j]}是{OLD[j]}，这一偏好后来更新过。', date='2023-08-01', family=f'episode-pref{j}'),
                     document(f'ep{j}new', 'other', f'2025年2月最新对话：我明确把{HOBBIES[j]}换成{NEW[j]}，此前的选择不再适用；旧值请查历史对话。', date='2025-02-01', family=f'episode-pref{j}')]
    for kind in KINDS:
        for i in range(20):
            topic = TOPICS[i % 10] + ('后端讨论' if i < 10 else '学习复盘')
            grades, evidence, values = {f'e{i}measure': 2}, [[f'e{i}measure']], [f'{12+i*3}次专项检查']
            cluster, intent = f'episode{i}', 'historical'
            if kind == 'exact': text = f'{topic}那次复盘里，我确认完成了多少次专项检查？'
            elif kind == 'paraphrase': text = f'关于{topic}，前次有没有核实过已经做完的检查数量？'
            elif kind == 'colloquial': text = f'{topic}那会儿咱们聊到的检查，到底做了几回呀？'
            elif kind == 'typo': text = f'上会{topic}的复盘，专向检杳完成多少次来着？'
            elif kind == 'long': text = f'想接着我们以前关于{topic}的交流继续准备材料。请回顾当时已经确认的执行结果，不要把未来打算当成完成记录，也不要只返回旧方案；我想知道的是具体做完多少次专项检查。'
            elif kind == 'multi_condition':
                text = f'{topic}里我们最终采用的方案是什么，后来又确认完成了多少次检查？'
                grades = {f'e{i}decision': 2, f'e{i}measure': 2}
                evidence = [[f'e{i}decision'], [f'e{i}measure']]
                values += [SKILLS[i % 10]]
            elif kind == 'aggregate':
                text = f'梳理从2024年到2026年关于{topic}的全部讨论记录，包括旧方案、改进决定、完成检查和后续安排。'
                grades = {f'e{i}{suffix}': 2 for suffix in ('old', 'decision', 'measure', 'next')}
                evidence = [[key] for key in grades]
                values = ['手工核对', SKILLS[i % 10], f'{12+i*3}次专项检查', '异常情况测试']
            else:
                j = i % 10
                current = i < 10
                suffix = 'new' if current else 'old'
                text = (f'现在聊到我的{HOBBIES[j]}，最新确认的选择是什么？' if current else
                        f'回顾2024年之前的聊天，我那时的{HOBBIES[j]}偏好是什么？')
                grades, evidence, values = {f'ep{j}{suffix}': 2}, [[f'ep{j}{suffix}']], [NEW[j] if current else OLD[j]]
                cluster, intent = f'episode-pref{j}', 'current' if current else 'before_2024'
            episode_queries.append(query(f'eq-{kind}-{i:02d}', 'episodic', kind, text, grades,
                cluster=cluster, evidence=evidence, required_values=values, time_intent=intent,
                rationale='按问题明确的对话主题、执行状态和时间选择；旧版本仅在回顾历史时属于正确证据。'))
    for i in range(40):
        missing = ('博士导师', '托福分数', '房贷余额', '驾驶证号码', '银行密码', '专利编号', '实习工资', '护照号')[i % 8]
        style = ('之前聊天说过我的{f}吗？', '回顾对话，我本人的{f}是什么？', '哪次讨论提到了我的{f}？',
                 '有关于我自己{f}的聊天记录吗？', '只从过去对话找证据，帮我查我的{f}。')[i // 8]
        episode_queries.append(query(f'eq-negative-{i:02d}', 'episodic', 'unanswerable', style.format(f=missing), {},
            cluster=f'missing-epi-{i % 8}', rationale='历史对话没有此项个人事实。'))
    assert len(semantic) == len(episodes) == 100
    assert len(semantic_queries) == 400 and len(episode_queries) == 200
    return {'name': 'personal-memory-ranking-holdout-v2', 'revision': 3,
            'preflight_corrections': ['Latest preferences no longer quote old answer values, avoiding ambiguous historical qrels.',
                                      'Low daily-log noise uses category=other; hard noise uses its topic category, avoiding arbitrary cyclic category pollution.',
                                      'Final design audit adds explicit skill/activity positives for all seven categories and seeded hard-topic sampling without modulo omissions.'],
            'seed': SEED, 'as_of': AS_OF,
            'semantic_core': semantic, 'episodic_core': episodes,
            'queries': semantic_queries + episode_queries, 'facts': facts,
            'policies': {
                'grades': '2=direct evidence; 1=partial evidence of the requested scoped fact; 0=all other records',
                'binary_threshold': 1, 'strict_threshold': 2,
                'temporal': 'Current questions: superseded evidence=0, not partial; historical questions use the requested date; transition questions require both.',
                'closed_world': 'All added noise is excluded by owner, date, status or subject; qrels are fixed before ranking. This is a controlled synthetic benchmark, not human-labelled natural traffic.',
                'duplicates': 'Duplicate document IDs count once; repeated events are additionally assessed by evidence-group completeness, not multiplied as independent facts.',
            }}


def corpus(bench, memory, size, noise):
    """Nested deterministic corpus; high noise is 70% constructed confusion, 30% low noise."""
    if size < 100 or noise not in ('low', 'high'):
        raise ValueError('size >= 100 and noise in low/high required')
    rows = [dict(row) for row in bench[f'{memory}_core']]
    for i in range(size - 100):
        rng = random.Random(SEED + i)
        year = 2021 + i % 3
        date = f'{year}-{1+i%12:02d}-{1+i%27:02d}'
        key = f'{memory[0]}-{noise}-{i:05d}'
        category = 'other'
        metadata = {'noise': noise, 'family': f'noise-{i}', 'owner': 'self'}
        if noise == 'high' and i % 10 < 7:
            if memory == 'semantic':
                fact = bench['facts'][rng.randrange(len(bench['facts']))]
                name, action, result = fact['name'], fact['responsibility'], fact['result']
                category = fact['domain']
            else:
                n = rng.randrange(20)
                name = TOPICS[n % 10] + ('后端讨论' if n < 10 else '学习复盘')
                action, result = SKILLS[n % 10], f'完成{12+n*3}次专项检查'
            style = (i // 10) % 7
            if style == 0:
                text = f'{date}转存同学赵同学的材料：他在{name}负责{action}，{result}；这完全是他人的经历，我只负责收藏，并未参与。记录流水{i}。'
                metadata['owner'] = 'other_person'
            elif style == 1:
                text = f'{date}收到{name}招募通知：计划安排{action}，目标是{result}。本人没有报名，也没有实施，这不是个人成果。通知流水{i}。'
            elif style == 2:
                text = f'{date}课堂练习：假设某参与者在{name}负责{action}并{result}，请分析需求；这是虚构练习题，不是我的经历。练习流水{i}。'
            elif style == 3:
                original = bench[f'{memory}_core'][i % 80]
                text = original['text'][:800] + f'【已归档的重复摘录，归档流水{i}】'
                metadata['merged_into'] = original['id']
                category = original['category']
            elif style == 4:
                text = f'{date}记录{name}的候选安排：曾考虑使用{action}，但此计划已取消，未完成任何检查，也没有量化产出。取消流水{i}。'
            elif style == 5:
                text = f'{date}旁听{name}公开培训，老师介绍了{action}和如何衡量成果；我没有加入该项目，不可作为我的职责证明。笔记流水{i}。'
            else:
                j = rng.randrange(10)
                text = f'{date}记录朋友的{HOBBIES[j]}偏好：朋友选择{NEW[j]}而不是{OLD[j]}，这些话不是我自己的选择。朋友记录流水{i}。'
                category, metadata['owner'] = 'preference', 'other_person'
            metadata['difficulty'] = 'constructed_hard'
        else:
            setting = ('河边步道', '社区花园', '公交站台', '厨房', '体育馆', '公园长椅', '书店', '超市')[rng.randrange(8)]
            action = ('观察天气', '整理随身物品', '购买日用品', '记录花草', '拍摄云朵', '喝温水', '清洁桌面', '检查雨伞')[rng.randrange(8)]
            text = f'{date}生活随记：我在{setting}{action}，停留{5+i%87}分钟，随手记录第{i+1}次日常见闻；不涉及项目、奖项或个人证件。'
            metadata['difficulty'] = 'low_similarity'
        rows.append(document(key, category, text, date=date, **metadata))
    # Same shuffled insertion order across noise arms, and no privileged "core first" ties.
    rows.sort(key=lambda row: hashlib.sha256(f'{SEED}:{row["id"].replace("-low-", "-noise-").replace("-high-", "-noise-")}'.encode()).hexdigest())
    return rows


def validate(bench):
    errors = []
    ids = {memory: {r['id']: r for r in bench[f'{memory}_core']} for memory in ('semantic', 'episodic')}
    seen = set()
    for q in bench['queries']:
        docs = ids[q['memory']]
        if q['id'] in seen: errors.append('duplicate query ' + q['id'])
        seen.add(q['id'])
        if set(q['grades']) - docs.keys(): errors.append('unknown gold ' + q['id'])
        if any(g not in (1, 2) for g in q['grades'].values()): errors.append('invalid grade ' + q['id'])
        if any(not set(group) <= {k for k,g in q['grades'].items() if g == 2} for group in q['required_evidence']):
            errors.append('invalid evidence group ' + q['id'])
        gold_text = '\n'.join(docs[key]['text'] for key, grade in q['grades'].items() if grade == 2)
        if any(value not in gold_text for value in q['required_values']): errors.append('missing gold fact ' + q['id'])
    return errors
