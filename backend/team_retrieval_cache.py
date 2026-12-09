"""Bounded process-local result cache. Live authorization is never cached."""
from collections import OrderedDict
from copy import deepcopy
import hashlib
import json
from threading import RLock
import time

_entries=OrderedDict()
_bytes=0
_lock=RLock()
MAX_BYTES=16*1024*1024
MAX_ENTRIES=256
TTL=120


def key(db,space,query,policy):
    path=db.execute('PRAGMA database_list').fetchone()[2]
    row=db.execute('SELECT revision FROM space_revisions WHERE space=?',(space,)).fetchone()
    return path,space,row[0] if row else 0,policy,hashlib.sha256(query.encode()).hexdigest()


def get(identity):
    global _bytes
    with _lock:
        item=_entries.pop(identity,None)
        if item is None:return None
        if time.monotonic()-item[0]>TTL:
            _bytes-=item[1];return None
        _entries[identity]=item
        return deepcopy(item[2])


def put(identity,results,diagnostics):
    global _bytes
    payload=(results,diagnostics)
    size=len(json.dumps(payload,ensure_ascii=False).encode())
    if size>MAX_BYTES:return
    with _lock:
        old=_entries.pop(identity,None)
        if old:_bytes-=old[1]
        while _entries and (_bytes+size>MAX_BYTES or len(_entries)>=MAX_ENTRIES):
            _,old=_entries.popitem(last=False);_bytes-=old[1]
        _entries[identity]=(time.monotonic(),size,deepcopy(payload));_bytes+=size
