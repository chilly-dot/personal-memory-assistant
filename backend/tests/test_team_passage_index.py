"""Passage migration atomicity, synchronization, recovery and source integrity."""
from contextlib import closing,contextmanager
import json
import sqlite3
import unittest
from unittest.mock import patch

from backend import collaboration as teams,team_index
from backend.runtime_paths import account_scope
from backend.tests import test_teams as fixtures


class PassageIndexTests(unittest.TestCase):
    setUp=fixtures.TeamTests.setUp
    tearDown=fixtures.TeamTests.tearDown
    join=fixtures.TeamTests.join

    def test_v3_title_upgrade_is_atomic_and_readonly_health_still_works(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'离线检索标题','原始资料保持不变')
            with closing(sqlite3.connect(self.root/'teams.sqlite3')) as db:
                db.execute('DROP TABLE document_titles')
                db.execute('DROP TABLE space_revisions')
                for action in ('insert','update','delete'):db.execute('DROP TRIGGER documents_revision_'+action)
                db.execute('DROP TABLE document_search_terms')
                db.execute('PRAGMA user_version=3');db.commit()
                self.assertFalse(any(team_index.health(db).values()))
            with patch.object(team_index,'_backfill_titles',side_effect=RuntimeError('synthetic failure')):
                with self.assertRaises(RuntimeError):
                    with teams.transaction():pass
            with closing(sqlite3.connect(self.root/'teams.sqlite3')) as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],3)
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='document_titles'").fetchone())
            self.assertEqual(teams.search(self.space,'离线检索标题')[0]['id'],doc['id'])
            with teams.transaction() as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],4)
                self.assertFalse(any(team_index.health(db).values()))

    def test_title_health_and_phrase_query_are_not_hidden_by_lane_cache(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'alpha_beta 项目','alpha_beta 的最终地点是青谷港')
            self.assertEqual(teams.search(self.space,'alpha_beta')[0]['id'],doc['id'])
            self.assertEqual(teams.search(self.space,'完全不存在词'),[])
            with teams.transaction() as db:
                db.execute('DELETE FROM document_titles WHERE id=?',(doc['id'],))
                self.assertEqual(team_index.health(db)['missing_or_stale_titles'],1)

    def legacy_database(self):
        with closing(sqlite3.connect(self.root/'teams.sqlite3')) as db:
            db.execute('DROP TABLE document_titles')
            db.execute('DROP TABLE space_revisions')
            for action in ('insert','update','delete'):db.execute('DROP TRIGGER documents_revision_'+action)
            db.execute('DROP TABLE document_search_terms')
            db.execute('DROP TABLE document_passages')
            db.execute('DROP TABLE space_title_terms')
            db.execute('DROP TABLE document_retrieval')
            db.execute('PRAGMA user_version=2');db.commit()

    def test_existing_v2_documents_are_backfilled_without_changing_source(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'赤杉计划','截止2028-02-01。\n'+('背景说明。\n'*900)+'地点赤杉港。')
            self.legacy_database()
            found=teams.search(self.space,'赤杉计划的地点在哪里？')[0]
            self.assertEqual(found['id'],doc['id'])
            self.assertEqual(teams.read_document(doc['id'])['body'],doc['body'])
            with teams.transaction() as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],4)
                self.assertFalse(any(team_index.health(db).values()))
            for span in found['evidence_spans']:
                self.assertNotIn('text',span)
                self.assertEqual(doc['body'][span['start']:span['end']],
                                 found['text'][span['excerpt_start']:span['excerpt_end']])

    def test_failed_backfill_rolls_back_schema_and_can_retry(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'迁移测试','原始正文')
            self.legacy_database()
            with patch.object(team_index,'index_document',side_effect=RuntimeError('synthetic failure')):
                with self.assertRaises(RuntimeError):
                    with teams.transaction():pass
            with closing(sqlite3.connect(self.root/'teams.sqlite3')) as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],2)
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='document_retrieval'").fetchone())
                self.assertEqual(db.execute('SELECT body FROM documents WHERE id=?',(doc['id'],)).fetchone()[0],'原始正文')
            self.assertEqual(teams.search(self.space,'迁移测试')[0]['id'],doc['id'])

    def test_update_failure_preserves_old_version_and_every_index(self):
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'赤杉计划','地点赤杉港')
            with patch.object(team_index,'index_document',side_effect=RuntimeError('synthetic failure')):
                with self.assertRaises(RuntimeError):teams.save_document(self.space,'青谷计划','地点青谷港',doc['id'],1)
            self.assertEqual(teams.read_document(doc['id'])['version'],1)
            self.assertEqual(teams.search(self.space,'青谷港'),[])
            self.assertEqual(teams.search(self.space,'赤杉港')[0]['id'],doc['id'])
            with teams.transaction() as db:self.assertFalse(any(team_index.health(db).values()))
            teams.remove_document(doc['id'],1)
            with teams.transaction() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM document_passages').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT count(*) FROM space_title_terms').fetchone()[0],0)

    def test_successful_edit_replaces_cached_terms_hash_and_title_statistics(self):
        import hashlib
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'赤杉计划','旧址赤杉港')
            updated=teams.save_document(self.space,'青谷计划','新址青谷港🙂',doc['id'],1)
            row=teams.search(self.space,'青谷港')[0]
            self.assertEqual(row['version'],2)
            self.assertEqual(row['body_sha256'],hashlib.sha256(updated['body'].encode()).hexdigest())
            self.assertEqual(teams.search(self.space,'赤杉港'),[])
            with teams.transaction() as db:
                self.assertIsNone(db.execute('SELECT 1 FROM space_title_terms WHERE term=?',('赤杉',)).fetchone())
                self.assertFalse(any(team_index.health(db).values()))

    def test_rare_title_anchor_keeps_unrestricted_document_lane(self):
        with account_scope(self.ids[0]):
            contact=teams.save_document(self.space,'赤杉项目联系记录','负责人丁先生')
            overview=teams.save_document(self.space,'赤杉项目执行细则','项目执行说明和活动安排')
            for i in range(15):
                teams.save_document(self.space,f'赤杉项目索引{i}','项目资料阅读指引')
            diagnostics={}
            rows=teams.search(self.space,'赤杉项目由谁负责联系',20,diagnostics=diagnostics)
            self.assertTrue(diagnostics['anchor_terms'])
            self.assertTrue({contact['id'],overview['id']}<=set(diagnostics['candidate_ids']))
            self.assertTrue({contact['id'],overview['id']}<={r['id'] for r in rows})

    def test_restore_recreates_passages_and_source_offsets(self):
        doc=self.a.post(f'/api/teams/spaces/{self.space}/documents',json={'title':'赤杉计划','body':'地点赤杉港。'}).json()
        secret='synthetic-recovery-password'
        raw=self.a.post(f'/api/teams/organizations/{self.org}/backups/export',json={'password':secret}).content
        preview=self.a.post('/api/teams/backups/preview',files={'file':('backup.zip',raw)},data={'password':secret})
        self.assertEqual(preview.status_code,200)
        restored=self.a.post('/api/teams/backups/restore',json={'preview_id':preview.json()['preview_id'],
            'password':secret,'name':'Restored passage test','confirmed':True})
        self.assertEqual(restored.status_code,200,restored.text)
        space=restored.json()['space_ids'][0]
        with account_scope(self.ids[0]):
            row=teams.search(space,'赤杉港')[0]
            self.assertNotEqual(row['id'],doc['id'])
            self.assertIn('赤杉港',row['text'])
            with teams.transaction() as db:self.assertFalse(any(team_index.health(db).values()))

    def test_corrupt_cross_space_passage_cannot_publish_private_document(self):
        with account_scope(self.ids[0]):
            other=teams.create_org('Private space')
            doc=teams.save_document(other['space_id'],'暗潮密件','独有密件内容')
            with teams.transaction() as db:
                db.execute('INSERT INTO document_passages VALUES (?,?,?,?,?,?)',
                           (doc['id'],self.space,0,1,'暗潮 密件','独有 密件 内容'))
            self.assertEqual(teams.search(self.space,'独有密件内容'),[])

    def test_diagnostics_detect_missing_passages_and_bad_title_statistics(self):
        from scripts.team_doctor import inspect
        with account_scope(self.ids[0]):
            doc=teams.save_document(self.space,'赤杉计划','地点赤杉港')
            with teams.transaction() as db:
                db.execute('DELETE FROM document_passages WHERE id=?',(doc['id'],))
                db.execute('UPDATE space_title_terms SET frequency=frequency+1')
        result=self.a.get(f'/api/teams/organizations/{self.org}/diagnostics').json()['integrity']
        self.assertFalse(result['healthy'])
        self.assertEqual(result['missing_or_stale_passage_documents'],1)
        self.assertGreater(result['title_frequency_mismatches'],0)
        before=(self.root/'teams.sqlite3').read_bytes()
        self.assertFalse(inspect(self.root)['healthy'])
        self.assertEqual((self.root/'teams.sqlite3').read_bytes(),before)
