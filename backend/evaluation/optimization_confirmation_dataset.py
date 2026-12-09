"""Fresh confirmation set after round1 failed the old-regression acceptance gate.

New identities, values and additional query scaffolding; shares the controlled
world design, so this is a second synthetic confirmation, not external validity.
"""
import copy
import json
from .optimization_dataset import build,corpus


def confirmation():
    bench=copy.deepcopy(build('prospective'))
    mapping=dict(zip(('鹤鸣','橡果','榆湾','桔梗','栗原','栀子','鹿溪','竹影'),('赤榆','蓝楹','雪松','碧萝','木槿','夏槐','芦汀','栎林')))
    def transform(value):
        if isinstance(value,str):
            for old,new in mapping.items():value=value.replace(old,new)
            return value.replace('prospective','confirmation').replace('核验记录','验收条目').replace('回归验证','集成检查')
        if isinstance(value,list):return [transform(v) for v in value]
        if isinstance(value,dict):return {transform(k):transform(v) for k,v in value.items()}
        return value
    bench=transform(bench);bench['seed']=725019
    # Map quantities consistently in documents, fact table and qrel field checks.
    blob=json.dumps(bench,ensure_ascii=False)
    import re
    blob=re.sub(r'(\d+)(份验收条目|轮集成检查)',lambda m:str(int(m[1])+911)+m[2],blob)
    bench=json.loads(blob)
    for i,q in enumerate(bench['queries']):
        q['split']='confirmation';q['id']='confirmation-'+q['id'].split('-',1)[1]
        if q['kind']!='unanswerable' and i%3==0:q['query']='为核对履历真实性，请避免推测或把别人的成果放到我身上；只使用保存的证据。'+q['query']
        elif q['kind']!='unanswerable' and i%3==1:q['query']=q['query']+' 回答前请核对来源，不要依靠常识补全。'
    return bench


if __name__=='__main__':
    import hashlib
    from pathlib import Path
    base=Path('build/rag-optimization-v3');bench=confirmation()
    from .ranking_dataset import validate
    assert not validate(bench),validate(bench)
    manifest=json.loads((base/'dataset-frozen.json').read_text())
    for path,value in [(base/'confirmation.json',bench)]:
        path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');manifest[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    for memory in ('semantic','episodic'):
      for arm in ('low','high'):
        path=base/f'confirmation-{memory}-{arm}.jsonl'
        path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in corpus(bench,memory,10000,arm)),encoding='utf-8')
        manifest[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    manifest['confirmation_generator_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    (base/'dataset-frozen.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print('Fresh confirmation360 frozen before any confirmation ranking')
