"""Common task persistence and checkpoints for conversation and optional agents."""
from __future__ import annotations
import asyncio
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from contextlib import contextmanager
from .runtime_paths import DATA_DIR
from .todos import local_now

ACTIVE: dict[tuple[str, str], asyncio.Task] = {}


def stamp():
    return local_now().isoformat(timespec='seconds')


def prepare_restore(rows):
    """Validate an entire portable snapshot before any selected backup category is written."""
    if not isinstance(rows, list):
        raise ValueError('Agent 任务备份格式无效')
    prepared = []
    seen = set()
    for original in rows:
        row = json.loads(json.dumps(original))
        if not isinstance(row, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(row.get('id', ''))) or row['id'] in seen:
            raise ValueError('Agent 任务 ID 无效或重复')
        seen.add(row['id'])
        if row.get('kind') not in (None, 'interview', 'conversation', 'career'):
            raise ValueError('未知 Agent 类型')
        if row.get('kind') == 'career':
            from .career import restore as restore_career
            datetime.fromisoformat(row['created_at'])
            datetime.fromisoformat(row['updated_at'])
            prepared.append(restore_career(row))
            continue
        if row.get('kind') == 'conversation':
            from .conversation_agent import prepare_restore as restore_conversation
            row = restore_conversation(row)
        elif row.get('kind') == 'interview':
            from .interview_agent import InterviewInput, validate_turns, validate_practice
            row['input'] = InterviewInput.model_validate(row['input']).model_dump()
            validate_turns(row.get('turns'))
            if 'practice_only' in row and type(row['practice_only']) is not bool:
                raise ValueError('重答任务类型无效')
            validate_practice(row)
            if type(row.get('searches')) is not int or not 0 <= row['searches'] <= 3:
                raise ValueError('面试检索次数无效')
            row.update(report=None, end_requested=False)
        else:
            from .job_agent import AgentInput
            row['input'] = AgentInput.model_validate(row['input']).model_dump()
        datetime.fromisoformat(row['created_at'])
        datetime.fromisoformat(row['updated_at'])
        if not isinstance(row.get('events'), list) or not isinstance(row.get('sources'), dict):
            raise ValueError('Agent 任务记录无效')
        if len(row['sources']) > 100 or sum(len(s['text']) for s in row['sources'].values()) > 100000:
            raise ValueError('Agent 来源材料过大')
        for sid, source in row['sources'].items():
            categories=('info','project','work','skill','honor','other')
            if not isinstance(source, dict) or source.get('id') != sid or source.get('category') not in categories:
                raise ValueError('Agent 来源材料格式无效')
            for key in ('title','text','event_time'):
                if not isinstance(source.get(key), str):
                    raise ValueError('Agent 来源字段无效')
        for entry in row['events']:
            if not isinstance(entry, dict) or any(not isinstance(entry.get(key), str) for key in ('time','tool','message')):
                raise ValueError('Agent 执行记录格式无效')
            if 'reason' in entry and not isinstance(entry['reason'], str):
                raise ValueError('Agent 执行说明无效')
        if not isinstance(row.get('answers'), list) or any(not isinstance(a, dict) or
                not all(isinstance(a.get(k), str) for k in ('question','answer')) for a in row['answers']):
            raise ValueError('Agent 补充回答无效')
        if type(row.get('calls')) is not int or row['calls'] < 0:
            raise ValueError('Agent 规划次数无效')
        row.update(status='interrupted', error='任务来自备份；请检查材料后手动继续',
                   todo_ids=[], resume_id=None, materials=None, verification=None, question='', consecutive_errors=0)
        prepared.append(row)
    return prepared


class TaskStore:
    def __init__(self, path: Path | None = None):
        self.path = path or DATA_DIR / 'agents' / 'tasks.sqlite3'

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, task):
        task['updated_at'] = stamp()
        if task.get('kind') == 'conversation':
            from .conversation_history import upgrade_task
            upgrade_task(task)
        with self.connection() as db:
            db.execute('INSERT INTO tasks VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                       (task['id'], json.dumps(task, ensure_ascii=False)))
            if task.get('kind') == 'conversation':
                from .conversation_history import record_task
                record_task(db,task)
            from . import stream_journal
            stream_state=stream_journal.record_task(db,self,task)
        stream_journal.publish(self,task['id'],stream_state)

    def get(self, identity):
        with self.connection() as db:
            row = db.execute('SELECT body FROM tasks WHERE id=?', (identity,)).fetchone()
        if not row:return None
        value=json.loads(row[0])
        if value.get('kind')=='conversation':
            from .conversation_history import upgrade_task
            upgrade_task(value)
        return value

    def all(self):
        with self.connection() as db:
            rows = db.execute('SELECT body FROM tasks').fetchall()
        return sorted((json.loads(row[0]) for row in rows), key=lambda t: t['created_at'], reverse=True)

    def restore(self, rows, mode, *, preserve_career=False):
        # Validate every row before opening a write transaction. Never restore an active operation.
        prepared = prepare_restore(rows)
        added = 0
        with self.connection() as db:
            if mode == 'replace':
                if preserve_career:
                    db.execute("DELETE FROM tasks WHERE json_extract(body, '$.kind')='conversation'")
                else:
                    db.execute('DELETE FROM tasks')
                from .conversation_history import reset
                reset(db)
                from .stream_journal import forget
                forget(db)
            for row in prepared:
                exists = db.execute('SELECT 1 FROM tasks WHERE id=?', (row['id'],)).fetchone()
                if exists and (mode != 'replace' or preserve_career):
                    continue
                db.execute('INSERT INTO tasks VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET body=excluded.body',
                           (row['id'], json.dumps(row, ensure_ascii=False)))
                if row.get('kind') == 'conversation':
                    from .conversation_history import record_task
                    record_task(db,row)
                added += 1
        return added


def event(task, tool, message, **extra):
    from .diagnostics import record
    record('task.state',task_id=task.get('id',''),task_state=task.get('status',''),status='error' if task.get('status')=='failed' else 'ok')
    task['events'].append({'time': stamp(), 'tool': tool, 'message': message, **extra})
    task['events'] = task['events'][-150:]


def task_key(store, identity):
    return (str(store.path.resolve()), identity)


def recovered(store, task):
    if task and task['status']=='created':
        from .agent_start_requests import locks
        if locks.instance().locked():return task
    if task and task['status'] in ('running','created') and task_key(store, task['id']) not in ACTIVE:
        task['status'] = 'interrupted'
        task['phase'] = 'interrupted'
        task['error'] = '运行已中断；可手动继续，程序会复用已保存结果；执行结果不明的操作会要求先核对'
        event(task, 'checkpoint', task['error'])
        store.save(task)
    return task


