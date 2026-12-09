"""Disposable numeric cache; never a source of documents or permissions."""
import hashlib
import json
from pathlib import Path
import sqlite3
import time

MAX_BYTES=64*1024*1024
MAX_ITEM_BYTES=8*1024*1024
MAX_AGE=7*86400


class Store:
    def __init__(self,root):
        self.db=None;self.writable=True
        try:
            path=Path(root)/'team-vector-cache.sqlite3'
            self.db=sqlite3.connect(path,timeout=.25)
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=NORMAL')
            self.db.execute('PRAGMA max_page_count=32768')
            self.db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, document TEXT, ranges TEXT, data BLOB, checksum TEXT, size INTEGER, touched REAL)')
            self.db.execute('CREATE INDEX IF NOT EXISTS vector_age ON vectors(touched)')
            self.db.commit()
        except (OSError,sqlite3.Error):self.close()

    @staticmethod
    def identity(key):
        return hashlib.sha256(json.dumps(key,separators=(',',':')).encode()).hexdigest()

    def get(self,key,body_length,np):
        if self.db is None:return None
        try:
            identity=self.identity(key)
            row=self.db.execute('SELECT ranges,data,checksum FROM vectors WHERE key=? AND touched>?',
                                (identity,time.time()-MAX_AGE)).fetchone()
            if row is None:return None
            ranges,raw,checksum=row
            if len(raw)>MAX_ITEM_BYTES or hashlib.sha256(ranges.encode()+raw).hexdigest()!=checksum:return None
            spans=json.loads(ranges)
            if not spans or any(not isinstance(p,list) or len(p)!=2 or any(type(v)!=int for v in p) or not 0<=p[0]<=p[1]<=body_length for p in spans):return None
            if len(raw)!=len(spans)*384*4:return None
            vectors=np.frombuffer(raw,dtype='<f4').reshape(len(spans),384).copy()
            if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1.,atol=1e-4):return None
            if self.writable:
                try:
                    with self.db:self.db.execute('UPDATE vectors SET touched=? WHERE key=?',(time.time(),identity))
                except sqlite3.Error:self.writable=False
            return [tuple(p) for p in spans],vectors
        except (OSError,sqlite3.Error,ValueError,TypeError):return None

    def put(self,key,document,item):
        if self.db is None or not self.writable:return
        spans,vectors=item;raw=vectors.astype('<f4',copy=False).tobytes()
        if len(raw)>MAX_ITEM_BYTES:return
        ranges=json.dumps(spans,separators=(',',':'));size=len(raw)+len(ranges)
        try:
            with self.db:
                self.db.execute('DELETE FROM vectors WHERE document=? AND key<>?',(document,self.identity(key)))
                self.db.execute('INSERT OR REPLACE INTO vectors VALUES (?,?,?,?,?,?,?)',
                                (self.identity(key),document,ranges,raw,hashlib.sha256(ranges.encode()+raw).hexdigest(),size,time.time()))
                self.db.execute('DELETE FROM vectors WHERE touched<?',(time.time()-MAX_AGE,))
                total=self.db.execute('SELECT coalesce(sum(size),0) FROM vectors').fetchone()[0]
                if total>MAX_BYTES:
                    for ident,cost in self.db.execute('SELECT key,size FROM vectors ORDER BY touched').fetchall():
                        self.db.execute('DELETE FROM vectors WHERE key=?',(ident,));total-=cost
                        if total<=MAX_BYTES:break
        except (OSError,sqlite3.Error):self.writable=False

    def close(self):
        if self.db is not None:
            try:self.db.close()
            except sqlite3.Error:pass
            self.db=None
