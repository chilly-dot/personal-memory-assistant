"""Mobile account records are portable; device tokens and operation receipts are not."""
import json
from datetime import date
from .mobile_workspace import ReminderInput,NotificationInput

COLLECTIONS=('mobile_reminders','mobile_notifications','mobile_reminder_events')

def export(store):
    return json.dumps({'version':1,'collections':{k:store.read(k) for k in COLLECTIONS}},ensure_ascii=False).encode()

def validate(raw):
    data=json.loads(raw)
    if data.get('version')!=1 or set(data.get('collections',{}))!=set(COLLECTIONS):raise ValueError('移动资料备份格式无效')
    result=data['collections']
    for kind,rows in result.items():
        if not isinstance(rows,list) or len(rows)>20000:raise ValueError('移动资料数量无效')
        ids=set()
        for row in rows:
            if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not 1<=len(row['id'])<=80 or row['id'] in ids:raise ValueError('移动资料标识无效')
            ids.add(row['id'])
            if kind=='mobile_reminders':
                if len(rows)>100:raise ValueError('最多100项提醒')
                ReminderInput.model_validate({k:v for k,v in row.items() if k not in {'id','timezone'}})
                if any(d<0 or d>6 for d in row['weekdays']) or row.get('timezone')!='Asia/Shanghai':raise ValueError('提醒时间设置无效')
            elif kind=='mobile_notifications':
                NotificationInput.model_validate({k:v for k,v in row.items() if k not in {'id','state','source'}})
                if row.get('state')!='unreviewed' or row.get('source')!='android_notification':raise ValueError('通知来源状态无效')
            else:
                if set(row)!={'id','reminder_id','title','day','time','timezone'}:raise ValueError('提醒事件格式无效')
                date.fromisoformat(row['day'])
                ReminderInput.model_validate({'title':row['title'],'time':row['time']})
    return result

def restore(store,rows,mode,result=None):
    from .restore_merge import new_rows
    count=0
    for kind,incoming in rows.items():
        current=store.read(kind) if mode!='replace' else []
        fresh=new_rows(current,incoming,'mobile_workspace',result if result is not None else {})
        if kind=='mobile_reminders' and len(current)+len(fresh)>100:raise ValueError('合并后提醒超过100项')
        store.replace(kind,current+fresh);count+=len(fresh)
    return count
