"""Account-scoped sync telemetry and verified, reversible record checkpoints."""
import hashlib
import json
import os
import re
import time
import zlib
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from . import server_mode, secret_protection
from .persistence.core_store import CoreStore, atomic_bytes
from .runtime_paths import DATA_DIR, account_id
from .todo_sync import canonical

GROUPS = {'memory': ('semantic.long','categories'), 'todos': ('todos',),
          'reminders': ('mobile_reminders',), 'messages': ('mobile_notifications','mobile_reminder_events')}
KEYS = tuple(k for group in GROUPS.values() for k in group)
LIMIT = 32 * 1024 * 1024
KEEP = 7
NAME = re.compile(r'([0-9]{19})-([0-9a-f]{32})-(manual|daily|guard)\.pmrestore')


def owner():
    identity = account_id.get()
    if not identity:
        raise HTTPException(401,'请先登录账号')
    return identity


def _root():
    owner()
    root = DATA_DIR/'record-recovery'
    if root.is_symlink():
        raise HTTPException(409,'恢复目录异常')
    return root


def _codec():
    if server_mode.enabled():
        if not os.getenv('PM_SECRET_KEY_FILE'):
            raise HTTPException(503,'共享服务未配置恢复点加密密钥')
        return secret_protection._cloud_crypt
    if os.name == 'nt':
        return secret_protection._crypt
    raise HTTPException(503,'当前系统没有可用的本机加密服务')


def points():
    return sorted((p for p in _root().glob('*.pmrestore') if NAME.fullmatch(p.name)
                   and not p.is_symlink() and p.is_file()),reverse=True)


def describe(path):
    stamp,identity,reason=NAME.fullmatch(path.name).groups()
    return dict(id=identity,created=int(stamp)//10**9,reason=reason,bytes=path.stat().st_size)


def _read(path):
    codec=_codec()
    try:
        if path.stat().st_size>LIMIT+65536:
            raise ValueError()
        payload=json.loads(zlib.decompress(codec(path.read_bytes(),True)))
        if (payload['format']!=1 or payload['owner']!=owner() or payload['name']!=path.name
                or set(payload['records'])!=set(KEYS)):
            raise ValueError()
        return payload['records']
    except (OSError,ValueError,TypeError,RuntimeError,KeyError,zlib.error):
        raise HTTPException(409,'恢复点校验失败，请核对账号、密钥或选择另一份恢复点') from None


def _current(store):
    return {key:store.read(key) for key in KEYS}


def _save(records,reason,protect=None):
    codec=_codec()
    path=_root()/f'{time.time_ns()}-{uuid4().hex}-{reason}.pmrestore'
    raw=canonical(dict(format=1,owner=owner(),name=path.name,records=records)).encode()
    if len(raw)>LIMIT:
        raise HTTPException(413,'共享记录超过 32 MB，请先通过备份页进行完整备份')
    try:
        atomic_bytes(path,codec(zlib.compress(raw,3)))
        if _read(path)!=records:
            raise HTTPException(409,'恢复点回读验证失败')
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(503,'无法创建有效的加密恢复点，未执行覆盖') from exc
    copies=points()
    excess=len(copies)-KEEP
    for previous in reversed(copies):
        if excess<=0:
            break
        if previous!=protect and previous!=path:
            previous.unlink(missing_ok=True)
            excess-=1
    return describe(path)


def checkpoint(reason='manual'):
    owner()
    store=CoreStore()
    with store.transaction():
        if reason=='daily':
            if not (_root()/'daily.enabled').is_file():
                return
            if any(time.time()-describe(p)['created']<86400 for p in points()):
                return
        return _save(_current(store),reason)


def daily_if_enabled():
    if not account_id.get():
        return
    try:
        if not (_root()/'daily.enabled').is_file():
            return
        if any(time.time()-describe(p)['created']<86400 for p in points()):
            return
        checkpoint('daily')
    except Exception:
        # Foreground sync must still work if backup storage is unavailable.
        import logging
        logging.getLogger(__name__).warning('Automatic account recovery checkpoint failed')
        return False
    return True


def automatic(enabled):
    path=_root()/'daily.enabled'
    if enabled:
        checkpoint()
        atomic_bytes(path,b'1')
    else:
        path.unlink(missing_ok=True)


def _plan(identity,current,prior):
    changes={}
    for group,keys in GROUPS.items():
        add=update=remove=0
        for key in keys:
            a={r['id']:r for r in current[key]}
            b={r['id']:r for r in prior[key]}
            add+=len(b.keys()-a.keys())
            remove+=len(a.keys()-b.keys())
            update+=sum(a[i]!=b[i] for i in a.keys() & b.keys())
        changes[group]=dict(add=add,update=update,remove=remove)
    version=hashlib.sha256(canonical([owner(),identity,current,prior]).encode()).hexdigest()
    return dict(changes=changes,version=version)


def recover(identity,version=None,groups=()):
    from .todos import todo_store
    owner()
    store=CoreStore()
    with todo_store.lock, store.transaction() as db:
        path=next((p for p in points() if describe(p)['id']==identity),None)
        if not path:
            raise HTTPException(404,'恢复点不存在或已经过期')
        prior=_read(path)
        current=_current(store)
        plan=_plan(identity,current,prior)
        if version is None:
            return plan
        if not groups or not set(groups)<=GROUPS.keys() or plan['version']!=version:
            raise HTTPException(409,'当前资料已变化，请重新预览差异')
        guard=_save(current,'guard',protect=path)
        for group in set(groups):
            for key in GROUPS[group]:
                if key=='semantic.long':
                    for row in prior[key]:
                        row['vector_id']=None
                store.replace(key,prior[key])
        if 'memory' in groups:
            db.execute("INSERT OR REPLACE INTO artifacts VALUES ('vectors',?,?)",
                       (b'',json.dumps(dict(count=0,dimension=0,model='',ids=[]))))
    if 'memory' in groups:
        from .memory import semantic_memory
        from .memory.retrieval_index import invalidate
        from .persistence.vector_store import vector_store
        vector_store._load()
        semantic_memory._load()
        invalidate(semantic_memory)
    return {'ok':True,'guard':guard}


def _reports(db):
    db.execute('''CREATE TABLE IF NOT EXISTS sync_reports(device TEXT, scope TEXT,
               synced INTEGER, pending INTEGER, conflicts INTEGER, PRIMARY KEY(device,scope))''')


def report(device,scope,pending,conflicts):
    owner()
    if scope=='workspace' and not device.get('workspace'):
        raise HTTPException(403,'未授权资料共享')
    if conflicts>pending:
        raise HTTPException(422,'冲突数量不能超过待处理数量')
    with CoreStore().transaction() as db:
        _reports(db)
        db.execute('INSERT OR REPLACE INTO sync_reports VALUES (?,?,?,?,?)',
                   (device['id'],scope,int(time.time()),pending,conflicts))
    return {'ok':True}


def overview():
    from . import accounts,devices
    account=accounts.get_account(owner())
    devices_active={d['id']:d for d in devices.list_devices()
                    if d['state']=='approved' and d['expires']>time.time()}
    with CoreStore().transaction() as db:
        _reports(db)
        reports=[dict(name=devices_active[d]['name'],scope=s,synced=t,pending=p,conflicts=c)
                 for d,s,t,p,c in db.execute('SELECT * FROM sync_reports ORDER BY synced DESC')
                 if d in devices_active and (s=='todos' or devices_active[d].get('workspace'))]
        counts={group:db.execute('SELECT count(*) FROM records WHERE collection=?',(keys[0],)).fetchone()[0]
                for group,keys in GROUPS.items()}
    return dict(account=account['username'],server=server_mode.enabled(),counts=counts,
                devices=len(devices_active),reports=reports,automatic=(_root()/'daily.enabled').is_file(),
                points=[describe(p) for p in points()])
