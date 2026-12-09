"""Real SQLite crash recovery, legacy migration and cross-store concurrency tests."""
from contextlib import closing
import concurrent.futures
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.persistence.core_store import CoreStore
from backend.todos import TodoInput, TodoStore
from backend.memory.schema import MemoryItem


class CoreTransactionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = CoreStore(self.root)

    def tearDown(self): self.temp.cleanup()

    def memory(self, text='合成测试记录'):
        return MemoryItem(memory_type='semantic', storage_tier='long', text=text).model_dump(mode='json')

    def test_migrate_preserves_original_and_hash_backup_and_only_imports_once(self):
        row = self.memory()
        path = self.root / 'memories.semantic.long.jsonl'
        original = (json.dumps(row, ensure_ascii=False) + '\n').encode()
        path.write_bytes(original)
        self.assertEqual(self.store.read('semantic.long')[0]['id'], row['id'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual((self.root/'migration-backups/v1'/path.name).read_bytes(), original)
        self.store.replace('semantic.long', [])
        self.assertEqual(CoreStore(self.root).read('semantic.long'), [])
        self.assertEqual(path.read_bytes(), original)

    def test_invalid_legacy_rows_abort_whole_migration_without_silent_loss(self):
        (self.root/'memories.semantic.long.jsonl').write_text(json.dumps(self.memory())+'\n{bad', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '校验失败'): self.store.read('semantic.long')
        with closing(sqlite3.connect(self.store.path, isolation_level=None)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE name='records'").fetchone()[0], 0)

    def test_backup_disk_failure_rolls_back_migration_and_retry_succeeds(self):
        original = json.dumps([{'id':'project','name':'研究项目'}]).encode()
        (self.root/'memory-categories.json').write_bytes(b'{"categories":'+original+b'}')
        with patch('backend.persistence.core_store.atomic_json', side_effect=OSError('synthetic full disk')):
            with self.assertRaises(OSError): self.store.read('categories')
        self.assertEqual(self.store.read('categories')[0]['name'], '研究项目')

    def test_failure_after_delete_restores_old_rows_and_all_collections(self):
        old = self.memory(); self.store.replace('semantic.long', [old])
        self.store.replace('categories', [{'id':'project','name':'研究项目'}])
        with self.assertRaises(OSError), self.store.transaction():
            self.store.replace('semantic.long', [])
            self.store.replace('categories', [])
            raise OSError('synthetic disk full')
        self.assertEqual(self.store.read('semantic.long'), [old])
        self.assertEqual(len(self.store.read('categories')), 1)

    def test_abrupt_exit_before_commit_keeps_original_and_integrity(self):
        old = self.memory(); self.store.replace('semantic.long', [old])
        code = """import os,sys
from backend.persistence.core_store import CoreStore
s=CoreStore(sys.argv[1])
with s.transaction():
    s.replace('semantic.long', [])
    os._exit(23)
"""
        result = subprocess.run([sys.executable, '-c', code, str(self.root)], timeout=20, capture_output=True)
        self.assertEqual(result.returncode, 23, result.stderr.decode(errors='replace'))
        self.assertEqual(CoreStore(self.root).read('semantic.long'), [old])
        with closing(sqlite3.connect(self.store.path, isolation_level=None)) as db: self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_abrupt_exit_during_schema_migration_can_retry(self):
        original = json.dumps(self.memory())+'\n'
        (self.root/'memories.semantic.long.jsonl').write_text(original, encoding='utf-8')
        code = """import os,sys
from backend.persistence.core_store import CoreStore
old=CoreStore._migrate
def crash(self,db):
    old(self,db)
    os._exit(24)
CoreStore._migrate=crash
CoreStore(sys.argv[1]).read('semantic.long')
"""
        result = subprocess.run([sys.executable, '-c', code, str(self.root)], timeout=20, capture_output=True)
        self.assertEqual(result.returncode, 24, result.stderr.decode(errors='replace'))
        self.assertEqual(len(self.store.read('semantic.long')), 1)

    def test_repeat_completion_is_once_under_concurrent_store_instances(self):
        path = self.root/'todos.json'
        first, second = TodoStore(path), TodoStore(path)
        item = first.create(TodoInput(title='合成每日事项', repeat='daily', due_at='2026-11-20'))
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: (first if i%2 else second).complete(item.id), range(16)))
        self.assertEqual(len(first.list('all')), 2)
        self.assertEqual(len({result[1].id for result in results}), 1)

    def test_same_source_is_once_across_concurrent_writers(self):
        path = self.root/'todos.json'
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(lambda i: TodoStore(path).create(TodoInput(title='合成幂等事项'), source_id='same-operation'), range(12)))
        self.assertEqual(len({row.id for row in rows}), 1)
        self.assertEqual(len(TodoStore(path).list('all')), 1)

    def test_future_database_version_is_rejected(self):
        self.store.read('todos')
        with closing(sqlite3.connect(self.store.path, isolation_level=None)) as db: db.execute('PRAGMA user_version=99')
        with self.assertRaisesRegex(ValueError, '较新版本'): self.store.read('todos')

    def test_unique_source_constraint_rolls_back_complete_batch(self):
        first = TodoStore(self.root/'todos.json').create(TodoInput(title='原事项'), source_id='original')
        bad = {**first.model_dump(), 'id':'second'}
        database = TodoStore(self.root/'todos.json').database
        with self.assertRaises(sqlite3.IntegrityError): database.replace('todos', [first.model_dump(), bad])
        self.assertEqual(len(database.read('todos')), 1)

    def test_interrupted_backup_replace_does_not_leave_partial_migration_copy(self):
        original = json.dumps(self.memory())+'\n'
        source = self.root/'memories.semantic.long.jsonl'
        source.write_text(original, encoding='utf-8')
        with patch('backend.persistence.core_store.os.replace', side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError): self.store.read('semantic.long')
        self.assertFalse((self.root/'migration-backups/v1'/source.name).exists())
        self.assertEqual(len(self.store.read('semantic.long')), 1)

    def test_attachment_copy_failure_keeps_existing_file_and_cleans_partial(self):
        from backend.api.backup import _write_import_file
        target=self.root/'original.txt';target.write_bytes(b'original-content')
        class BrokenArchive:
            def copy_to(self, key, path):
                path.write_bytes(b'half')
                raise OSError('synthetic interrupted copy')
        with self.assertRaises(OSError): _write_import_file(BrokenArchive(),'file',target)
        self.assertEqual(target.read_bytes(),b'original-content')
        self.assertEqual(list(self.root.glob('*.part')),[])

    def test_new_attachment_is_invisible_until_complete_copy(self):
        from backend.api.backup import _write_import_file
        from backend.api import attachments
        file_id='a'*16
        target=self.root/(file_id+'_new-file.txt')
        class Archive:
            def copy_to(inner, key, path):
                self.assertFalse(target.exists())
                path.write_bytes(b'complete-copy')
                self.assertFalse(target.exists())
                self.assertIsNone(attachments.find_file(file_id))
        with patch.object(attachments,'ATTACH_DIR',self.root):
            _write_import_file(Archive(),'file',target)
            self.assertEqual(attachments.find_file(file_id),target)
        self.assertEqual(target.read_bytes(),b'complete-copy')
