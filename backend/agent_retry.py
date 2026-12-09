"""Bound identical failed tool calls, including failures between successful reads."""
import hashlib,json

def observe(task,tool,args,result):
    if not isinstance(result,dict) or not result.get('error'):return
    value=json.dumps([tool,args,result.get('code'),result.get('error')],sort_keys=True,ensure_ascii=False,default=str)
    key=hashlib.sha256(value.encode()).hexdigest()
    failures=task.setdefault('retry_failures',{})
    failures[key]=failures.get(key,0)+1
    if len(failures)>100:failures.pop(next(iter(failures)))
    if failures[key]>=3 and task['status']=='running':
        task.update(status='paused',phase='paused',error='同一操作已三次得到相同错误，已暂停重复调用；请核对资料、参数或接口状态后继续。',retry_pause=True)
