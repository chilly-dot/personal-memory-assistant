"""Offline keyword regression for explicitly reviewed exported samples; no model calls."""
import argparse,json
from pathlib import Path

def check(sample,answer):
    if sample.get('schema')!='feedback-regression-v1' or sample.get('reviewed') is not True:raise ValueError('Only explicitly reviewed exported samples are accepted')
    terms=sample.get('expected_terms')
    if not isinstance(terms,list) or not 1<=len(terms)<=8 or any(not isinstance(t,str) or not t.strip() or len(t)>200 for t in terms):raise ValueError('Invalid gold terms')
    if not isinstance(answer,str):return {'passed':False,'reason':'answer_missing','matched':0,'required':len(terms)}
    matched=sum(t in answer for t in terms)
    return {'passed':matched==len(terms),'reason':'keyword_match_only','matched':matched,'required':len(terms)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--samples',type=Path,nargs='+',required=True);p.add_argument('--answers',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    answers=json.loads(args.answers.read_text(encoding='utf-8'));rows=[]
    for path in args.samples:
        sample=json.loads(path.read_text(encoding='utf-8'))
        rows.append({'sample':path.name,**check(sample,answers.get(path.name))})
    result={'paid_calls':0,'semantic_judge':False,'passed':sum(r['passed'] for r in rows),'total':len(rows),'rows':rows}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    if not all(r['passed'] for r in rows):raise SystemExit(1)

if __name__=='__main__':main()
