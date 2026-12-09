"""Verify the exported, paired evidence without querying any model."""
import csv
import json
import math
import re
from pathlib import Path

from .optimization_benchmark import BASE, ROOT, OLD, load, save, sha
from .ranking_benchmark import source_hashes


def main():
    dest=ROOT/'docs/evaluation/rag-optimization-v3'
    data=load(dest/'comparison.json');policy=data['policy']
    assert source_hashes()==policy['source_sha256']
    before={k.replace('\\','/'):v for k,v in load(BASE/'baseline-source-sha256.json').items()}
    assert before==policy['baseline_source_sha256']
    assert all(sha((BASE/'baseline-source'/k).read_bytes())==v for k,v in before.items())
    frozen=load(BASE/'dataset-frozen.json')
    for k,v in frozen.items():
        if 'generator' in k:continue
        path=BASE/(k if '.' in k else k+'.json')
        assert sha(path.read_bytes())==v,path
    raw_cells=0
    for split in ('original','prospective','confirmation'):
        folder=BASE/'optimized-release'/split
        manifest=load(folder/'frozen.json')
        # The runner freezes the backend it imports; the release policy also
        # freezes frontend files, checked independently above.
        assert {k.replace('\\','/'):v for k,v in manifest['source'].items()}=={k:v for k,v in policy['source_sha256'].items() if k.startswith('backend/')}
        assert manifest['sample']==0 and not manifest['timing_only']
        files=list(folder.glob('*.jsonl'));assert len(files)==(8 if split=='confirmation' else 16)
        for p in files:
            marker=load(p.with_suffix('.done.json'));assert marker['sha256']==sha(p.read_bytes())
            rows=[json.loads(line) for line in p.read_text(encoding='utf-8').splitlines()]
            for row in rows:
                assert len(row['ids'])==len(set(row['ids']))
                if row['k']:assert len(row['ids'])<=row['k']
                for label in ('metrics','strict_metrics'):
                    for key,value in (row.get(label) or {}).items():
                        if key not in ('gold_count','hits'):assert math.isfinite(value) and 0<=value<=1.000000001
            assert len({r['query_id'] for r in rows})==marker['queries'];raw_cells+=1
    count=0
    with (dest/'query-metrics.csv').open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            count+=1
            if row['gold_count']=='0':assert not row['precision'] and row['negative_nonempty'] in ('True','False')
    assert count==data['counts']['metric_rows']==364800
    with (dest/'query-context-review.csv').open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==data['counts']['context_rows']==30400
    assert all(not r['human_context_sufficient'] and not r['human_label_review'] for r in rows)
    html=(dest/'dashboard.html').read_text(encoding='utf-8')
    embedded=json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>',html,re.S)[1].replace('<\\/','</'))
    assert all(embedded[k]==data[k] for k in embedded)
    for href in re.findall(r'href="([^"]+)"',html):assert (dest/href).exists(),href
    for p in dest.glob('*.csv'):
        if p.name in ('query-metrics.csv','query-context-review.csv'):continue
        assert p.stat().st_size>0,p
    save(dest/'integrity-audit.json',dict(passed=True,production_files=len(policy['source_sha256']),baseline_files=len(before),final_cells=raw_cells,metric_rows=count,context_rows=len(rows),dashboard_matches_json=True,local_links_exist=True))
    print('Integrity audit passed:40 cells,364800 metric rows,30400 context rows.')


if __name__=='__main__':main()
