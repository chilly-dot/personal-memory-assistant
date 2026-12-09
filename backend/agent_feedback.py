"""Account-local opt-in feedback; never copies conversation text automatically."""
import json,re,sqlite3,time
from uuid import uuid4
from contextlib import contextmanager
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from .runtime_paths import DATA_DIR

class FeedbackInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    category: Literal['wrong_answer','wrong_citation','missing_step','other']
    note: str=Field(default='',max_length=1000)

class SampleInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    query: str=Field(min_length=2,max_length=2000)
    expected_terms: list[str]=Field(min_length=1,max_length=8)
    reviewed: bool=False

@contextmanager
def connection():
    path=DATA_DIR/'quality/feedback.sqlite3';path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=15);db.execute('PRAGMA synchronous=FULL')
    db.execute('CREATE TABLE IF NOT EXISTS feedback (id TEXT PRIMARY KEY,task_id TEXT NOT NULL,body TEXT NOT NULL)')
    try:
        with db:yield db
    finally:db.close()

def create(task_id,payload):
    value=FeedbackInput.model_validate(payload)
    row={'id':uuid4().hex,'task_id':task_id,'category':value.category,'note':value.note,'created_at':int(time.time()*1000),'sample':None}
    with connection() as db:db.execute('INSERT INTO feedback VALUES (?,?,?)',(row['id'],task_id,json.dumps(row,ensure_ascii=False)))
    return row

def get(identity,task_id):
    with connection() as db:row=db.execute('SELECT body FROM feedback WHERE id=? AND task_id=?',(identity,task_id)).fetchone()
    if not row:raise ValueError('反馈不存在或不属于当前任务')
    return json.loads(row[0])

def review(identity,task_id,payload):
    value=SampleInput.model_validate(payload)
    if not value.reviewed:raise ValueError('请先手动确认问题和预期内容已脱敏')
    if any(not t.strip() or len(t)>200 for t in value.expected_terms):raise ValueError('每条预期内容须为1至200个字符')
    text=value.query+'\n'+'\n'.join(value.expected_terms)
    if re.search(r'[A-Za-z]:[\\/]|/Users/|/home/|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|(?:api.?key|password|token|secret|密钥|密码)\s*[=:：]\s*\S+|\bsk-[A-Za-z0-9_-]{12,}',text,re.I):
        raise ValueError('样例仍含常见敏感信息，请手动移除后再保存；程序不能保证完整脱敏')
    row=get(identity,task_id)
    row['sample']={'schema':'feedback-regression-v1','query':value.query,'expected_terms':value.expected_terms,'reviewed':True,'category':row['category']}
    with connection() as db:db.execute('UPDATE feedback SET body=? WHERE id=? AND task_id=?',(json.dumps(row,ensure_ascii=False),identity,task_id))
    return row['sample']
