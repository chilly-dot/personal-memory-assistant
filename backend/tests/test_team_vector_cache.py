import tempfile
from contextlib import closing
import sqlite3
from pathlib import Path
import unittest
from unittest.mock import patch
import numpy as np
from backend import team_semantic as semantic
from backend.team_vector_cache import Store


class NumericCacheTests(unittest.TestCase):
    def setUp(self):
        self.home=tempfile.TemporaryDirectory();self.root=Path(self.home.name)
        v=np.zeros((1,384),dtype=np.float32);v[0,0]=1
        self.item=([(0,5)],v)
    def tearDown(self):self.home.cleanup()

    def test_restart_roundtrip_and_corrupt_bytes_are_rejected(self):
        store=Store(self.root);store.put(('version',1),'doc',self.item);store.close()
        store=Store(self.root)
        np.testing.assert_array_equal(store.get(('version',1),5,np)[1],self.item[1])
        with store.db:store.db.execute("UPDATE vectors SET data=?",(b'corrupt',))
        self.assertIsNone(store.get(('version',1),5,np));store.close()

    def test_other_version_root_source_and_invalid_spans_do_not_reuse(self):
        store=Store(self.root);store.put(('source','version',1),'doc',self.item)
        self.assertIsNone(store.get(('source','version',2),5,np))
        self.assertIsNone(store.get(('source','version',1),2,np))
        store.put(('source','version',2),'doc',self.item)
        self.assertIsNone(store.get(('source','version',1),5,np))
        other=self.root/'other';other.mkdir();second=Store(other)
        self.assertIsNone(second.get(('source','version',2),5,np));second.close();store.close()

    def test_bounded_lru_and_unavailable_storage_are_optional(self):
        store=Store(self.root)
        with patch('backend.team_vector_cache.MAX_BYTES',1600):
            store.put(('a',),'a',self.item);store.put(('b',),'b',self.item)
        self.assertIsNone(store.get(('a',),5,np));self.assertIsNotNone(store.get(('b',),5,np));store.close()
        file=self.root/'file';file.write_text('not a directory')
        store=Store(file);self.assertIsNone(store.get(('a',),5,np));store.put(('a',),'a',self.item);store.close()

    def test_busy_cache_writer_does_not_discard_valid_vectors_or_retry_every_row(self):
        store=Store(self.root);store.put(('a',),'a',self.item);queries=[];store.db.set_trace_callback(queries.append)
        with closing(sqlite3.connect(self.root/'team-vector-cache.sqlite3')) as writer:
            writer.execute('BEGIN IMMEDIATE')
            try:
                self.assertIsNotNone(store.get(('a',),5,np));self.assertFalse(store.writable)
                self.assertIsNotNone(store.get(('a',),5,np))
                self.assertEqual(sum(q.startswith('UPDATE vectors') for q in queries),1)
            finally:writer.rollback();store.close()

    @unittest.skipUnless(semantic.available(),'Verified local model required')
    def test_new_encoder_reuses_disk_without_encoding_documents_and_invalidates_updates(self):
        doc={'id':'synthetic','space':'synthetic','version':1,'title':'Weekend access',
             'body':'Weekend visitors need approval three working days before arrival.',
             '_vector_cache_root':str(self.root)}
        first=semantic.Encoder(semantic.model_dir());expected,_=first.document(doc)
        second=semantic.Encoder(semantic.model_dir())
        with patch.object(second,'encode',side_effect=AssertionError('Document encoded again')):
            actual,cached=second.document(doc)
        self.assertTrue(cached);self.assertEqual(expected[0],actual[0]);np.testing.assert_array_equal(expected[1],actual[1])
        with patch.object(second,'encode',wraps=second.encode) as encode:
            second.document(dict(doc,version=2,body=doc['body']+' New requirement.'))
            self.assertTrue(encode.called)


if __name__=='__main__':unittest.main()
