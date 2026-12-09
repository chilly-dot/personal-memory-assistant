"""Deterministic, fictional team documents. Qrels never enter production storage."""
import hashlib
import json

VERSION='team-lexical-v1'
KS=(1,3,5,8,10,20)


def dataset():
    documents=[];cases=[]
    names=('晨岚','青穗','星汐','砺川','栖鹭','霁禾','霜杉','澄舟','映川','云砚','晴枫','萤谷')
    padding='资料编排说明：讨论记录仅说明背景，不包含报名截止时间、活动地点、考勤要求或负责人。\n'
    for i,name in enumerate(names):
        project=name+'研究计划';key=f'group-{i:02d}';code=f'TEAM-{7100+i}'
        deadline=f'2027-03-{i+10:02d} 17:30'
        place=f'{name}实验楼 {310+i} 室'
        attendance=f'有效参与时长不少于 {81+i}%'
        contact=f'合成联系人 {chr(65+i)}'
        long=i%2==0
        text=f'{project}（编号 {code}）执行细则。\n报名截止时间：{deadline}。\n'
        text+=(padding*85 if long else '')+f'活动地点：{place}。\n'
        text+=(padding*85 if long else '')+f'考勤要求：{attendance}。\n'
        documents.extend([
            {'id':key,'title':project+'执行细则','body':text},
            {'id':key+'-contact','title':project+'联系人安排','body':f'{project}的联络说明。负责人为{contact}。'},
            {'id':key+'-draft','title':project+'前期讨论','body':f'{project}正在讨论研究背景、资料整理和团队协作，未确认正式活动要求。'},
            {'id':key+'-noise','title':project+'阅读练习','body':f'{project}的活动地点、报名截止时间和考勤要求是阅读练习的话题；本练习没有正式数值，不能用于安排活动。'},
        ])
        def add(kind,query,grades,facts):
            cases.append({'id':f'q-{len(cases)+1:03d}','cluster':key,'partition':'development' if i<6 else 'confirmation',
                          'kind':kind,'query':query,'grades':grades,'facts':facts})
        add('fact',f'{project}的报名截止时间是什么？',{key:2},[deadline])
        verbose=('请基于当前团队已有资料详细帮忙查询并核对有关研究安排与执行规范的信息，'
                 '请先查清楚资料里面已经记录的具体要求，然后再帮我核对一下：')
        add('verbose',verbose*2+f'{project}的活动地点是什么？',{key:2},[place])
        add('multi_passage_long' if long else 'multi_passage_short',f'{project}的报名截止时间、活动地点和考勤要求分别是什么？',{key:2},[deadline,place,attendance])
        add('identifier',f'编号 {code} 对应的活动地点在哪里？',{key:2},[place])
        add('multi_document',f'汇总{project}的活动地点、考勤要求以及负责人。',{key:2,key+'-contact':2},[place,attendance,contact])
        add('contact',f'{project}由谁负责联系？',{key+'-contact':2,key:1},[contact])
    for i in range(12):
        cases.append({'id':f'n-{i:02d}','cluster':f'negative-{i}','partition':'development' if i<6 else 'confirmation',
                      'kind':'unanswerable','query':f'请帮我查询一下当前团队已有资料里，编号 VOID-{9100+i} 的海底采样配额是多少？','grades':{},'facts':[]})
    # These deliberately require semantic understanding absent from lexical search.
    # Retain and disclose failures rather than adding benchmark-specific synonyms.
    for i,(direction,chinese) in enumerate(zip(('North','South','East','West'),('北方','南方','东方','西方'))):
        key=f'english-{i}';amount=130+i*10
        documents.append({'id':key,'title':f'{direction} unit on-call allowance schedule',
                          'body':f'{direction} unit: the on-call allowance is {amount} CNY per shift.'})
        cases.append({'id':f's-{i}','cluster':key,'partition':'development' if i<2 else 'confirmation','kind':'semantic_gap',
                      'query':f'{chinese}小组的值守补贴标准是什么？','grades':{key:2},'facts':[f'{amount} CNY per shift']})
    return documents,cases


def corpus(size,noise):
    documents,cases=dataset()
    if size<len(documents):raise ValueError('Corpus smaller than fixed source documents')
    for i in range(size-len(documents)):
        title=f'合成周记 {i:05d}'
        body=f'合成设备维护记录 {i:05d}，整理清洁与日常巡查信息。'
        if noise=='high':
            name=documents[(i%12)*4]['title'].removesuffix('执行细则')
            title=name+f'资料索引 {i:05d}'
            body=f'{name}资料目录与阅读说明。活动地点、报名截止时间、考勤要求、负责人等字段需另查执行细则；本页不提供正式安排。索引号 {i:05d}。'
        documents.append({'id':f'filler-{i:05d}','title':title,'body':body})
    return documents,cases


def fingerprint():
    value={'version':VERSION,'documents_and_cases':dataset(),'noise_samples':[corpus(100,n)[0][-1] for n in ('low','high')]}
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
