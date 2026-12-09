"""Account-local durable alarm acknowledgement, catch-up and sound leases."""
import hashlib
import json
import sqlite3
from uuid import uuid4
from contextlib import contextmanager
from datetime import datetime,timedelta
from pathlib import Path

from .runtime_paths import DATA_DIR,ScopedProxy
from .todos import LOCAL_TZ,local_now,todo_store
from .todo_intelligence import LEVELS,category


def instant(value):
    point=datetime.fromisoformat(value).replace(tzinfo=LOCAL_TZ)
    return point if 'T' in value else point.replace(hour=9)

def identity(*parts):return hashlib.sha256(json.dumps(parts,ensure_ascii=False).encode()).hexdigest()

def points_for(item,now):
    points=[(p.label,p.at) for p in item.time_points]
    if item.due_at and not any(at==item.due_at for _,at in points):points.append(('截止/事项时间',item.due_at))
    grouped={}
    for label,at in points:grouped.setdefault(at,set()).add(label)
    points=[(' / '.join(sorted(labels)),at) for at,labels in sorted(grouped.items())]
    if item.repeat=='none' or not item.due_at:return list(dict.fromkeys(points))
    from .daily_reminders import occurs_on
    base=datetime.fromisoformat(item.due_at).date()
    result=[]
    for offset in range(-31,32):
        day=now.date()+timedelta(days=offset)
        if day<base or not occurs_on(item,day):continue
        delta=day-base
        for label,at in points:
            shifted=datetime.fromisoformat(at)+delta
            result.append((label,shifted.isoformat(timespec='minutes') if 'T' in at else shifted.date().isoformat()))
    return list(dict.fromkeys(result))

def scheduled(item,now):
    offsets=(7,3,1,0) if item.priority=='critical' else (1,0) if item.priority=='high' else (0,)
    for label,at in points_for(item,now):
        target=instant(at)
        point_key=identity(item.id,label,at)
        phases={target:'到点提醒' if 'T' in at else '日期提醒（未指定钟点，默认09:00）'}
        for days in offsets:
            if days==0 and item.priority not in ('high','critical'):continue
            try:stamp=(target-timedelta(days=days)).replace(hour=9,minute=0)
            except OverflowError:continue
            stamp=min(stamp,target)
            phases.setdefault(stamp,f'提前{days}天' if days else '当天提醒')
        if item.priority=='normal' and 'T' in at:
            try:phases.setdefault(target-timedelta(minutes=30),'提前30分钟')
            except OverflowError:pass
        due=[(stamp,name) for stamp,name in phases.items() if stamp<=now]
        if not due:continue
        stamp,name=max(due)
        yield {'id':identity(point_key,stamp.isoformat()),'point_key':point_key,'todo_id':item.id,
               'title':item.title,'label':label,'at':at,'scheduled_at':stamp.isoformat(),
               'phase':name,'priority':item.priority,'reason':item.priority_reason,
               'catch_up':now-stamp>timedelta(minutes=1),'date_only':'T' not in at}


class AlarmStore:
    def __init__(self,root=None,store=None):
        self.root=Path(root if root is not None else DATA_DIR)
        self.path=self.root/'todo-alarms.sqlite3'
        self.todos=store if store is not None else todo_store

    @contextmanager
    def db(self):
        self.root.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(self.path,timeout=10)
        try:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE IF NOT EXISTS acknowledgements (point_key TEXT PRIMARY KEY, through_at TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS delivery (point_key TEXT PRIMARY KEY, phase_at TEXT, last_ring REAL, snooze_until REAL DEFAULT 0)')
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()

    def _pending(self,now,db):
        acknowledgements=dict(db.execute('SELECT point_key,through_at FROM acknowledgements'))
        snoozes=dict(db.execute('SELECT point_key,snooze_until FROM delivery'))
        rows=[]
        for item in self.todos.list('pending'):
            if not item.alarm_enabled:continue
            events=list(scheduled(item,now))
            if item.repeat!='none':
                # Coalesce expired occurrences BEFORE applying acknowledgements;
                # otherwise acknowledging today would expose yesterday, then the day before.
                past={};future=[];counts={}
                for event in events:
                    if instant(event['at'])>now:future.append(event);continue
                    key=event['label'];counts[key]=counts.get(key,0)+1
                    if key not in past or instant(event['at'])>instant(past[key]['at']):past[key]=event
                for key,event in past.items():event['older_occurrences_coalesced']=counts[key]-1
                events=[*past.values(),*future]
            for event in events:
                if event['scheduled_at']<=acknowledgements.get(event['point_key'],''):continue
                if snoozes.get(event['point_key'],0)>now.timestamp() and item.priority!='critical':continue
                rows.append(event)
        rows.sort(key=lambda r:(-LEVELS[r['priority']],r['scheduled_at'],r['id']))
        return rows

    def poll(self,*,audible=False,now=None):
        now=now or local_now()
        # Take the core lock before the alarm DB everywhere, matching updates.
        with self.todos.lock,self.todos.database.transaction(),self.db() as db:
            all_rows=self._pending(now,db);rows=all_rows[:100];ring=[]
            if audible:
                for row in rows:
                    previous=db.execute('SELECT phase_at,last_ring FROM delivery WHERE point_key=?',(row['point_key'],)).fetchone()
                    interval=300 if row['priority']=='critical' else 900 if row['priority']=='high' else None
                    ready=not previous or previous[0]!=row['scheduled_at'] or previous[1] is None or now.timestamp()<previous[1] or interval is not None and now.timestamp()-previous[1]>=interval
                    if ready:
                        db.execute('INSERT INTO delivery(point_key,phase_at,last_ring,snooze_until) VALUES(?,?,?,0) ON CONFLICT(point_key) DO UPDATE SET phase_at=excluded.phase_at,last_ring=excluded.last_ring,snooze_until=0',(row['point_key'],row['scheduled_at'],now.timestamp()))
                        ring.append(row['id'])
            return {'items':rows,'total':len(all_rows),'has_more':len(all_rows)>len(rows),'should_ring':bool(ring),'ring_ids':ring,'critical_pending':any(r['priority']=='critical' for r in all_rows),'timezone':'Asia/Shanghai'}

    def acknowledge(self,event_ids,*,now=None):
        now=now or local_now()
        with self.todos.lock,self.todos.database.transaction(),self.db() as db:
            rows={r['id']:r for r in self._pending(now,db)}
            if not event_ids or any(key not in rows for key in event_ids):
                raise ValueError('待办或提醒阶段已变化，请重新查看当前提醒')
            for key in set(event_ids):
                row=rows[key]
                db.execute('INSERT INTO acknowledgements VALUES(?,?) ON CONFLICT(point_key) DO UPDATE SET through_at=MAX(through_at,excluded.through_at)',(row['point_key'],row['scheduled_at']))
        return {'acknowledged':len(set(event_ids)),'completed_todos':0}

    def snooze(self,event_ids,*,now=None):
        now=now or local_now()
        with self.todos.lock,self.todos.database.transaction(),self.db() as db:
            rows={r['id']:r for r in self._pending(now,db)}
            if not event_ids or any(key not in rows or rows[key]['priority']=='critical' for key in event_ids):raise ValueError('最高重要级提醒须手动确认，或提醒内容已变化')
            for key in set(event_ids):
                row=rows[key]
                db.execute('INSERT INTO delivery(point_key,snooze_until) VALUES(?,?) ON CONFLICT(point_key) DO UPDATE SET snooze_until=excluded.snooze_until',(row['point_key'],now.timestamp()+600))
        return {'snoozed_minutes':10}

    def remember_correction(self,before,after):
        sample={'id':uuid4().hex,'title':after.title[:180],'category':category(after.title,after.notes),'before':before.priority,'after':after.priority,'note':'用户仅手动修改该事项，类似情境供参考，不能扩大为所有同类事项的规则'}
        # The correction and todo share the caller's core transaction: both commit or neither does.
        with self.todos.lock,self.todos.database.transaction():
            rows=self.todos.database.read('todo.priority.examples')
            self.todos.database.replace('todo.priority.examples',(rows+[sample])[-50:])

    def preferences(self):
        if not self.todos.database.path.exists():return []
        return self.todos.database.read('todo.priority.examples')[-12:][::-1]

    def forget_preferences(self):
        with self.todos.lock:self.todos.database.replace('todo.priority.examples',[])


todo_alarms=ScopedProxy(AlarmStore)
