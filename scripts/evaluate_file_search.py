"""Deterministic retrieval benchmark. Captions are fixtures, NOT model accuracy."""
import io,json,os,statistics,sys,tempfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'build/file-search-evaluation';OUT.mkdir(parents=True,exist_ok=True)

def main():
    with tempfile.TemporaryDirectory(prefix='file-search-metrics-',dir=ROOT/'build') as folder:
        os.environ.update(PM_DATA_DIR=folder,PM_APP_HOME=folder,PM_SKILLS_DIR=str(Path(folder)/'skills'))
        from PIL import Image
        from backend import file_resources as files,file_metadata as meta,file_search as search
        from backend.api.attachments import save_upload
        from backend.runtime_paths import account_scope
        records=[];cases=[];timings=[];tp=fp=fn=0;byte_checks=0
        with account_scope('synthetic-file-metrics'):
            topics=['海边合照','毕业典礼','实验设备','登山旅行','健身训练','家庭聚会','项目会议','校园风景']
            for topic in topics:
                for year in [2025,2026,None]:
                    for number in range(1 if year is None else 4):
                        stream=io.BytesIO();exif=Image.Exif()
                        if year:exif[36867]=f'{year}:06:08 10:20:30'
                        Image.new('RGB',(24,24),(number*20,100,100)).save(stream,'JPEG',exif=exif)
                        raw=stream.getvalue();watermark=number%2==1
                        saved=save_upload('IMG_12345.jpg','image/jpeg',raw)
                        row=files.get(saved['resource_id']);value=meta.index_local(row)
                        value.update(title=topic,visual_description=topic+('带有水印' if watermark else '清晰画面'),description_source='vision_model')
                        meta.write(row,value)
                        records.append({'id':row['id'],'topic':topic,'kind':'image','year':year,'watermark':watermark})
                        if files.resolve(row).read_bytes()==raw:byte_checks+=1
                for number in range(4):
                    saved=save_upload(f'document{number}.txt','text/plain',(topic+'\n合成资料').encode())
                    records.append({'id':saved['resource_id'],'topic':topic,'kind':'document','year':None,'watermark':False})
            for topic in topics:
                for query,predicate in [
                    ({'query':topic},lambda r:r['topic']==topic),
                    ({'query':topic,'file_type':'image','date_from':'2025-01-01','date_to':'2025-12-31'},lambda r:r['topic']==topic and r['kind']=='image' and r['year']==2025),
                    ({'query':topic,'file_type':'document'},lambda r:r['topic']==topic and r['kind']=='document'),
                    ({'query':topic,'file_type':'image','exclude_terms':['水印']},lambda r:r['topic']==topic and r['kind']=='image' and not r['watermark']),
                    ({'query':topic+' 不存在的限定主题'},lambda r:False),
                ]:
                    expected={r['id'] for r in records if predicate(r)}
                    started=time.perf_counter();result=search.search({**query,'limit':100});timings.append((time.perf_counter()-started)*1000)
                    actual={r['id'] for r in result['items']}
                    tp+=len(expected&actual);fp+=len(actual-expected);fn+=len(expected-actual)
                    cases.append({'query':query,'expected':len(expected),'returned':len(actual),'passed':actual==expected})
            result={'fixtures':len(records),'queries':len(cases),'passed':sum(c['passed'] for c in cases),
                    'precision':tp/(tp+fp) if tp+fp else 1,'recall':tp/(tp+fn) if tp+fn else 1,
                    'false_positives':fp,'false_negatives':fn,'original_photo_bytes_checks':byte_checks,
                    'latency_ms_p50':round(statistics.median(timings),2),'latency_ms_p95':round(sorted(timings)[int(len(timings)*.95)-1],2),
                    'paid_model_calls':0,'limitation':'合成内容标签上的筛选与排序测试，不代表真实视觉描述或自然语言检索准确率。', 'cases':cases}
            (OUT/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps({k:v for k,v in result.items() if k!='cases'},ensure_ascii=False))
            if not all(c['passed'] for c in cases):raise SystemExit(1)

if __name__=='__main__':main()
