"""向量持久化：npy 文件 + 余弦相似度检索。

派生索引保存在账号事务数据库，旧 npy/index 文件仅用于迁移。
"""
from __future__ import annotations

import json
import io
import logging
import weakref
from pathlib import Path
from typing import Optional

import numpy as np

from ..runtime_paths import DATA_DIR


log = logging.getLogger(__name__)

from ..runtime_paths import AccountPath
VECTORS_PATH = AccountPath("vectors.npy")
from ..runtime_paths import AccountPath
INDEX_PATH = AccountPath("index.json")


def recover_cache(function):
    from functools import wraps
    @wraps(function)
    def wrapped(self, *args, **kwargs):
        before_matrix = self.vectors
        before_index = {**self.index, 'ids': list(self.index.get('ids', []))}
        try: return function(self, *args, **kwargs)
        except BaseException:
            self.vectors, self.index = before_matrix, before_index
            raise
    return wrapped


class VectorStore:
    """单例向量存储。

    - vectors.npy：shape=(N, D) float32
    - index.json ：{count, dimension, model, ids: list[str]}

    仅 `semantic` 与 `procedural`（长期档位）走 npy 索引。
    """

    def __init__(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.vectors: Optional[np.ndarray] = None
        self.index: dict = {"count": 0, "dimension": 0, "model": "", "ids": []}
        self._load()

    def _load(self) -> None:
        from .core_store import CoreStore
        with CoreStore(DATA_DIR).transaction() as db:
            cached = db.execute("SELECT data,metadata FROM artifacts WHERE id='vectors'").fetchone()
        if cached is not None:
            try:
                self.index = json.loads(cached[1])
                self.vectors = np.load(io.BytesIO(cached[0]), allow_pickle=False) if cached[0] else None
                if self.vectors is not None and (self.vectors.ndim != 2 or not np.isfinite(self.vectors).all() or len(self.index.get('ids', [])) != len(self.vectors) or self.index.get('dimension') != self.vectors.shape[1]):
                    raise ValueError('Invalid derived cache')
            except Exception:
                log.warning('Derived vector cache is unavailable; retaining lexical retrieval')
                self.vectors = None
                self.index = {'count': 0, 'dimension': 0, 'model': '', 'ids': []}
            return
        self.vectors = None
        self.index = {'count': 0, 'dimension': 0, 'model': '', 'ids': []}
        if VECTORS_PATH.exists():
            try:
                self.vectors = np.load(VECTORS_PATH)
                log.info("loaded vectors.npy shape=%s", self.vectors.shape)
            except Exception as e:
                log.warning("failed to load vectors.npy, will recreate: %s", e)
                self.vectors = None
        if INDEX_PATH.exists():
            try:
                with open(INDEX_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                # ids 列表必须和 vectors 行数一致
                if self.vectors is not None and len(loaded.get("ids", [])) == self.vectors.shape[0]:
                    self.index = loaded
                else:
                    log.warning("index size != vectors size, resetting index")
                    self._rebuild_index()
            except Exception as e:
                log.warning("failed to load index.json: %s", e)
                self._rebuild_index()

        if self.vectors is not None and len(self.index.get('ids', [])) != len(self.vectors):
            # A legacy matrix without its mapping is not a usable index.
            self.vectors = None
            self.index = {'count': 0, 'dimension': 0, 'model': '', 'ids': []}

    def _rebuild_index(self) -> None:
        """用现有 vectors 重建一个空 ids 列表。"""
        n = self.vectors.shape[0] if self.vectors is not None else 0
        self.index = {
            "count": n,
            "dimension": self.vectors.shape[1] if self.vectors is not None else 0,
            "model": "",
            "ids": [""] * n,
        }
        self._save_index()

    def export_cache(self):
        data = io.BytesIO()
        if self.vectors is not None: np.save(data, self.vectors, allow_pickle=False)
        return data.getvalue(), json.dumps(self.index, ensure_ascii=False).encode()

    def _save_index(self) -> None:
        self._save_vectors_atomic()

    def _save_vectors_atomic(self) -> None:
        from .core_store import CoreStore
        raw, meta = self.export_cache()
        with CoreStore(DATA_DIR).transaction() as db:
            db.execute("INSERT INTO artifacts VALUES ('vectors',?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data,metadata=excluded.metadata", (raw, meta.decode()))

    def compatible(self, space: str, dimension: int = 0) -> bool:
        return (self.vectors is not None and self.index.get('embedding_space') == space
                and (not dimension or self.vectors.shape[1] == dimension))

    @recover_cache
    def add(self, id: str, vector: list[float], *, model: str = "", dimension: int = 0,
            space: str = "") -> int:
        """添加一条向量，返回 vector_id（行索引）。"""
        raw = np.asarray(vector, dtype=np.float32)
        if (raw.ndim != 1 or not raw.size or not np.isfinite(raw).all()
                or not np.any(raw) or dimension and dimension != raw.size):
            raise ValueError('Invalid embedding vector or dimension')
        v = raw.reshape(1, -1)
        if space and self.vectors is not None and not self.compatible(space):
            # Equal dimensions do not imply the same coordinate system.
            self.vectors = None
            self.index = {'count': 0, 'dimension': 0, 'model': model, 'ids': []}
        if self.vectors is None or self.vectors.size == 0:
            self.vectors = v
        elif v.shape[1] != self.vectors.shape[1]:
            # 维度变化（如从 mock 32 维切到真实 embedding）→ 自动重建索引。
            # 旧向量与新模型不兼容，清空后从新向量重建（教学演示可接受，需重新 seed）。
            log.warning(
                "embedding dimension changed (%s -> %s), rebuilding vector index",
                self.vectors.shape[1], v.shape[1],
            )
            self.vectors = v
            self.index = {"count": 0, "dimension": v.shape[1], "model": model, "ids": []}
        else:
            self.vectors = np.vstack([self.vectors, v])
        self.index["ids"].append(id)
        self.index["count"] = len(self.index["ids"])
        self.index["dimension"] = dimension or self.vectors.shape[1]
        if model:
            self.index["model"] = model
        if space:
            self.index['embedding_space'] = space
        else:
            # An unlabelled caller cannot silently inherit another caller's stamp.
            self.index.pop('embedding_space', None)
        new_vid = len(self.index["ids"]) - 1
        self._save_vectors_atomic()
        return new_vid

    def search(self, query: list[float], top_k: int = 5, *, allowed_rows=None) -> list[tuple[str, float, int]]:
        """余弦相似度 top-k。返回 [(id, score, vector_id), ...]。"""
        if self.vectors is None or len(self.vectors) == 0 or top_k <= 0:
            return []
        q = np.asarray(query, dtype=np.float32).reshape(1, -1)
        if q.shape[1] != self.vectors.shape[1]:
            return []  # 维度不一致，跳过
        q_length = float(np.linalg.norm(q))
        if not np.isfinite(q_length) or q_length <= 1e-9:
            return []
        # All writes replace the matrix. Keep only N norms, rather than allocating
        # and normalizing another N x D matrix on every query.
        source = getattr(self, '_norm_source', None)
        if source is None or source() is not self.vectors:
            self._row_norms = np.maximum(np.linalg.norm(self.vectors, axis=1), 1e-9)
            self._norm_source = weakref.ref(self.vectors)
        sims = (self.vectors @ q.flatten()) / self._row_norms / q_length
        candidates = np.arange(len(sims)) if allowed_rows is None else np.array(
            sorted({int(i) for i in allowed_rows if 0 <= int(i) < len(sims)}), dtype=int)
        candidates = candidates[np.isfinite(sims[candidates])]
        idx = candidates[np.argsort(-sims[candidates])[:top_k]]
        ids = self.index["ids"]
        return [(ids[i], float(sims[i]), int(i)) for i in idx]

    @recover_cache
    def rebuild_with(self, kept: dict[int, list[float]], model: str | None = None) -> None:
        """用保留的 {vector_id: vector} 重建整个矩阵（删除记忆后消除孤儿行）。"""
        old_space = self.index.get('embedding_space')
        model = self.index.get('model', '') if model is None else model
        if kept:
            ids = sorted(kept.keys())
            old_ids = self.index.get('ids', [])
            mat = np.vstack([kept[i] for i in ids]).astype(np.float32)
            self.vectors = mat
            self.index = {"count": len(ids), "dimension": int(mat.shape[1]), "model": model,
                          "ids": [old_ids[i] if i < len(old_ids) else '' for i in ids]}
        else:
            self.vectors = None
            self.index = {"count": 0, "dimension": 0, "model": model, "ids": []}
        if old_space:
            self.index['embedding_space'] = old_space
        self._save_vectors_atomic()

    @recover_cache
    def clear(self) -> None:
        """清空所有向量（教学用）。"""
        self.vectors = None
        self.index = {"count": 0, "dimension": 0, "model": "", "ids": []}
        self._save_vectors_atomic()


# 单例
from ..runtime_paths import ScopedProxy
vector_store = ScopedProxy(VectorStore)
