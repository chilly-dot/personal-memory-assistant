"""Bounded best-effort prewarming after authorized document commits."""
from collections import OrderedDict
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from threading import Condition,Thread

_workers={}
_registry=Condition()


class Worker:
    def __init__(self,root,prepare=None):
        self.root=Path(root);self.pending=OrderedDict();self.condition=Condition();self.stopped=False
        self.prepare=prepare or self._prepare
        self.completed=0;self.failed=0;self.dropped=0
        self.thread=Thread(target=self.run,name='team-vector-warmup',daemon=True);self.thread.start()

    def enqueue(self,doc,account):
        with self.condition:
            if self.stopped:return
            self.pending.pop(doc['id'],None)
            self.pending[doc['id']]=(doc['id'],doc['space'],doc['version'],account)
            while len(self.pending)>128:self.pending.popitem(last=False);self.dropped+=1
            self.condition.notify()

    def _prepare(self,job):
        from . import team_semantic as semantic
        if not semantic.available():return
        # Read only the committed version and verify the requesting member still
        # belongs to its organization. No account context or source text queued.
        path=self.root/'teams.sqlite3'
        if not path.is_file():return
        uri=path.resolve().as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri,uri=True,timeout=.25)) as db:
            db.row_factory=sqlite3.Row
            row=db.execute('SELECT d.id,d.space,d.version,d.title,d.body FROM documents d '
                           'JOIN spaces s ON s.id=d.space JOIN members m ON m.org=s.org '
                           'WHERE d.id=? AND d.space=? AND d.version=? AND m.account=?',job).fetchone()
        if row is None or len(row['body'])>16000:return
        semantic.encoder().document(dict(row,_vector_cache_root=str(self.root.resolve())))

    def run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda:self.stopped or bool(self.pending))
                if self.stopped:return
                _,job=self.pending.popitem(last=False)
            try:self.prepare(job);self.completed+=1
            except Exception:self.failed+=1  # Best-effort cache; never alter a committed save.

    def stop(self):
        with self.condition:self.stopped=True;self.pending.clear();self.condition.notify_all()
        self.thread.join(timeout=2)


def start(root):
    if os.environ.get('PM_TEAM_PREWARM','on')=='off':return
    key=str(Path(root).resolve())
    with _registry:
        if key not in _workers:_workers[key]=Worker(key)


def stop(root):
    with _registry:worker=_workers.pop(str(Path(root).resolve()),None)
    if worker:worker.stop()


def enqueue(root,document,account):
    with _registry:worker=_workers.get(str(Path(root).resolve()))
    if worker:worker.enqueue(document,account)
