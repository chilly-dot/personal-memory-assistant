"""Synthetic in-process sync data/latency check; not a cloud or phone benchmark."""
import json,os,sys,tempfile,time,statistics
from pathlib import Path
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'build/mobile-workspace-metrics';OUT.mkdir(parents=True,exist_ok=True)

def percentile(values,p):return sorted(values)[max(0,__import__('math').ceil(len(values)*p)-1)]

def main():
    with tempfile.TemporaryDirectory(prefix='mobile-metrics-',dir=ROOT/'build') as folder:
        os.environ.update(PM_DATA_DIR=str(Path(folder)/'data'),PM_APP_HOME=folder,PM_SKILLS_DIR=str(Path(folder)/'skills'),PM_TEAM_PREWARM='off')
        from fastapi.testclient import TestClient
        from backend.main import app
        app.state.allow_legacy_test_access=False
        with TestClient(app) as pc,TestClient(app) as phone:
            assert pc.post('/api/auth/register',json={'username':'SyntheticSyncMetrics','password':'synthetic-password'}).status_code==200
            code=pc.post('/api/devices/workspace-invitations').json()['code']
            pair=phone.post('/api/mobile/claim',json={'code':code,'name':'SyntheticMetricsPhone'}).json()
            assert pc.post('/api/devices/'+pair['device_id']+'/approve',json={'verification':pair['verification']}).status_code==200
            phone.headers['Authorization']='Bearer '+pair['token']
            operations=[];responses=[];latencies=[]
            for i in range(100):
                op={'operation_id':uuid4().hex,'item_id':uuid4().hex,'kind':'memory','values':{'title':f'合成离线记录{i}','text':f'合成实验记录第{i}项，独立材料编号 SAMPLE-{i:04d}'}}
                start=time.perf_counter();r=phone.post('/api/mobile/workspace/operations',json=op);latencies.append((time.perf_counter()-start)*1000)
                assert r.status_code==200,r.text;operations.append(op);responses.append(r.json())
            for op,expected in zip(operations,responses):assert phone.post('/api/mobile/workspace/operations',json=op).json()==expected
            for op in operations[:10]:
                bad={**op,'values':{'text':'不能重用编号写入不同内容'}}
                assert phone.post('/api/mobile/workspace/operations',json=bad).status_code==409
            for op,original in zip(operations[:20],responses[:20]):
                edit={**op,'operation_id':uuid4().hex,'action':'update','version':original['item']['version'],'values':{'text':'PC保留的新版本'}}
                assert pc.post('/api/mobile-workspace/operations',json=edit).status_code==200
                stale={**edit,'operation_id':uuid4().hex,'values':{'text':'手机过期版本'}}
                assert phone.post('/api/mobile/workspace/operations',json=stale).status_code==409
            data=pc.get('/api/memory/entries').json()
            assert len(data)==100 and sum(r['text']=='PC保留的新版本' for r in data)==20
            report={'ok':True,'transport':'in_process_TestClient','synthetic_data_only':True,'created_records':100,'replayed_operations':100,
                'duplicate_records':0,'changed_payloads_rejected':10,'stale_writes_rejected':20,'pc_versions_preserved':20,
                'create_latency_ms':{'p50':round(percentile(latencies,.5),2),'p95':round(percentile(latencies,.95),2),'max':round(max(latencies),2)},
                'paid_model_calls':0,'actual_phone_or_cloud_test':False}
            (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))

if __name__=='__main__':main()
