"""Account-local transactional source of truth. Legacy files are migration inputs only."""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
from ..runtime_paths import DATA_DIR

LEGACY = {'semantic.long': 'memories.semantic.long.jsonl', 'episodic.mid': 'memories.episodic.mid.jsonl',
          'working.short': 'memories.working.short.jsonl', 'todos': 'todos.json', 'categories': 'memory-categories.json'}
_connections = ContextVar('core_transactions', default=None)

def atomic_bytes(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.pm-write-' + uuid4().hex + '.tmp')
    try:
        with tmp.open('wb') as handle:
            handle.write(data); handle.flush(); os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_json(path, value):
    atomic_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode('utf-8'))


class CoreStore:
    def __init__(self, root=None, *, todo_path=None):
        self.root = Path(root if root is not None else DATA_DIR).resolve()
        self.path = self.root / ('core.sqlite3' if todo_path is None else Path(todo_path).stem + '.sqlite3')
        self.todo_path = Path(todo_path) if todo_path is not None else None

    def _open(self):
        self.root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.execute('PRAGMA synchronous=FULL'); db.execute('PRAGMA foreign_keys=ON')
        try:
            db.execute('BEGIN IMMEDIATE')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 1: raise ValueError('数据版本高于当前程序，请使用较新版本打开')
            if version == 0: self._migrate(db)
            from ..todo_sync import bootstrap
            bootstrap(db)
            db.execute('COMMIT'); return db
        except BaseException:
            db.close(); raise

    def _migrate(self, db):
        db.execute('CREATE TABLE collections (name TEXT PRIMARY KEY)')
        db.execute('''CREATE TABLE records (collection TEXT NOT NULL REFERENCES collections(name), id TEXT NOT NULL,
            position INTEGER NOT NULL, body TEXT NOT NULL CHECK(json_valid(body)), category TEXT, status TEXT, source_id TEXT,
            PRIMARY KEY(collection,id), CHECK(collection != 'todos' OR status IN ('pending','completed')))''')
        db.execute("CREATE UNIQUE INDEX todo_source ON records(source_id) WHERE collection='todos' AND source_id IS NOT NULL")
        db.execute('CREATE INDEX records_category ON records(collection,category)')
        db.execute('CREATE INDEX records_status ON records(collection,status)')
        db.execute('CREATE TABLE artifacts (id TEXT PRIMARY KEY, data BLOB NOT NULL, metadata TEXT NOT NULL CHECK(json_valid(metadata)))')
        db.execute('CREATE TABLE migrations (version INTEGER PRIMARY KEY, manifest TEXT NOT NULL)')
        manifest = []
        for collection, filename in LEGACY.items():
            if self.todo_path is not None and collection != 'todos': continue
            source = self.todo_path if collection == 'todos' and self.todo_path is not None else self.root / filename
            if not source.exists(): continue
            raw = source.read_bytes()
            try:
                rows = ([json.loads(line) for line in raw.decode('utf-8-sig').splitlines() if line.strip()]
                        if filename.endswith('.jsonl') else json.loads(raw))
                rows = self._validate(collection, rows['categories'] if collection == 'categories' else rows)
            except Exception as exc:
                raise ValueError(f'旧数据 {filename} 校验失败，已停止迁移；原文件未修改') from exc
            backup = self.root / 'migration-backups' / 'v1' / source.name
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists(): atomic_bytes(backup, raw)
            if backup.read_bytes() != raw: raise ValueError('迁移备份与旧文件不一致，请先核对备份，未迁移数据')
            manifest.append({'file': source.name, 'sha256': hashlib.sha256(raw).hexdigest(), 'rows': len(rows)})
            self._replace(db, collection, rows)
        atomic_json(self.root / 'migration-backups' / 'v1' / 'manifest.json', {'version': 1, 'files': manifest})
        db.execute('INSERT INTO migrations VALUES (1,?)', (json.dumps(manifest),)); db.execute('PRAGMA user_version=1')

    @staticmethod
    def _validate(collection, rows):
        if not isinstance(rows, list): raise ValueError('数据必须为列表')
        if collection in ('semantic.long', 'episodic.mid', 'working.short'):
            from ..memory.schema import MemoryItem
            rows = [MemoryItem.model_validate(row).model_dump(mode='json') for row in rows]
        elif collection == 'todos':
            from ..todos import TodoItem
            rows = [TodoItem.model_validate(row).model_dump(mode='json') for row in rows]
        elif collection == 'categories':
            names = set()
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or not isinstance(row.get('name'), str) or not row['name'].strip(): raise ValueError('分类格式无效')
                if row['name'].casefold() in names: raise ValueError('分类重复')
                names.add(row['name'].casefold())
        ids = [row['id'] for row in rows]
        if len(ids) != len(set(ids)): raise ValueError('记录ID重复，未保存')
        return rows

    @contextmanager
    def transaction(self):
        key = str(self.path); existing = (_connections.get() or {}).get(key)
        if existing is not None:
            sp = 'sp_' + uuid4().hex; existing.execute('SAVEPOINT ' + sp)
            try:
                yield existing; existing.execute('RELEASE ' + sp)
            except BaseException:
                existing.execute('ROLLBACK TO ' + sp); existing.execute('RELEASE ' + sp); raise
            return
        db = self._open(); token = _connections.set({**(_connections.get() or {}), key: db})
        try:
            db.execute('BEGIN IMMEDIATE'); yield db; db.execute('COMMIT')
        except BaseException:
            if db.in_transaction: db.execute('ROLLBACK')
            raise
        finally:
            _connections.reset(token); db.close()

    def exists(self, collection):
        with self.transaction() as db: return db.execute('SELECT 1 FROM collections WHERE name=?', (collection,)).fetchone() is not None

    def read(self, collection):
        with self.transaction() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT body FROM records WHERE collection=? ORDER BY position', (collection,))]

    def read_ids(self, collection, identities):
        """Read a bounded source set through the primary key, without loading an entire memory library."""
        identities=list(set(identities))
        if not identities:return []
        if len(identities)>200:raise ValueError('一次最多读取200条指定记录')
        placeholders=','.join('?' for _ in identities)
        with self.transaction() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT body FROM records WHERE collection=? AND id IN ('+placeholders+') ORDER BY position',(collection,*identities))]

    @staticmethod
    def _replace(db, collection, rows):
        if collection == 'todos':
            db.execute('CREATE TABLE IF NOT EXISTS todo_revision_counters (id TEXT PRIMARY KEY, revision INTEGER NOT NULL)')
            counters=dict(db.execute('SELECT id,revision FROM todo_revision_counters'))
            old={r[0]:json.loads(r[1]) for r in db.execute("SELECT id,body FROM records WHERE collection='todos'")}
            # An upgraded database may be deleted from before any revision-aware write.
            # Preserve versions of removed rows as well as rows in the replacement.
            for identity,before in old.items():
                counters[identity]=max(counters.get(identity,0),before.get('revision',1))
            db.executemany('INSERT OR REPLACE INTO todo_revision_counters VALUES (?,?)',counters.items())
            rows=[dict(row) for row in rows]
            for row in rows:
                # An absent optional field must not invalidate unrelated legacy revisions.
                if not row.get('reference_memory_ids'):
                    row.pop('reference_memory_ids', None)
                before=old.get(row['id'])
                if before:
                    a={k:v for k,v in before.items() if k!='revision'}
                    b={k:v for k,v in row.items() if k!='revision'}
                    row['revision']=max(row.get('revision',1),max(before.get('revision',1),counters.get(row['id'],1))+int(a!=b))
                else:
                    row['revision']=max(row.get('revision',1),counters.get(row['id'],0)+1)
                db.execute('INSERT OR REPLACE INTO todo_revision_counters VALUES (?,?)',(row['id'],row['revision']))
            from ..todo_sync import journal
            journal(db, rows)
        db.execute('INSERT OR IGNORE INTO collections VALUES (?)', (collection,)); db.execute('DELETE FROM records WHERE collection=?', (collection,))
        db.executemany('INSERT INTO records VALUES (?,?,?,?,?,?,?)', [(collection, row['id'], i, json.dumps(row, ensure_ascii=False), row.get('category'), row.get('status'), row.get('source_id')) for i, row in enumerate(rows)])

    def replace(self, collection, rows):
        rows = self._validate(collection, rows)
        with self.transaction() as db: self._replace(db, collection, rows)

    def export_bytes(self, collection):
        rows = self.read(collection)
        if collection == 'categories': return json.dumps({'version': 1, 'categories': rows}, ensure_ascii=False).encode()
        if collection == 'todos': return json.dumps(rows, ensure_ascii=False).encode()
        return ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode()
