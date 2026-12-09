"""Behavioral regressions for hybrid evidence selection, lifecycle and context."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend.memory.schema import MemoryItem
from backend.memory.retrieval_index import LexicalIndex, eligible, index_for, context_excerpt


def item(text,**kwargs):
    return MemoryItem(memory_type='semantic',storage_tier='long',text=text,**kwargs)


class EvidenceSelectionTests(unittest.TestCase):
    def test_other_person_excluded_only_for_personal_query(self):
        other=item('朋友的火车站测绘成果属于朋友，不能算作我完成的工作。',metadata={'owner':'other_person'})
        self.assertFalse(eligible(other,'我的火车站测绘成果是什么？'))
        self.assertTrue(eligible(other,'朋友的火车站测绘成果是什么？'))

    def test_cancelled_plan_retained_when_asked_about_it(self):
        cancelled=item('灯塔整修计划已取消，尚未实施。')
        self.assertFalse(eligible(cancelled,'我的灯塔整修成果是多少？'))
        self.assertTrue(eligible(cancelled,'我的灯塔整修计划是什么，为什么尚未实施？'))

    def test_real_experience_with_negation_in_different_clause_not_erased(self):
        mixed=item('同事的部分不是我的经历；我负责税务接口，完成申报校验。')
        self.assertTrue(eligible(mixed,'我在税务接口里负责什么？'))

    def test_negated_self_phrase_is_not_positive_participation(self):
        saved=item('朋友的港口报表属于朋友，不能算作我完成的工作。')
        self.assertFalse(eligible(saved,'港口报表的完成数量？'))

    def test_current_old_and_transition_intents(self):
        old=item('2020年偏好纸质通知。',event_time='2020-06-01',metadata={'valid_to':'2024-01-01'})
        new=item('2024年改用应用通知。',event_time='2024-01-01',metadata={'valid_from':'2024-01-01'})
        self.assertFalse(eligible(old,'我现在的通知偏好？'))
        self.assertTrue(eligible(old,'2021年以前我如何接收通知？'))
        self.assertFalse(eligible(new,'2021年以前我如何接收通知？'))
        self.assertTrue(eligible(new,'2025年我的通知偏好？'))
        self.assertTrue(eligible(old,'梳理2020到2025年我通知偏好的变化过程。'))
        self.assertTrue(eligible(old,'截至2022年我当时的通知偏好？'))
        self.assertFalse(eligible(new,'截至2022年我当时的通知偏好？'))
        boundary=item('2023年选择纸质通知。',event_time='2023-06-01',metadata={'valid_to':'2025-02-01'})
        self.assertTrue(eligible(boundary,'截至2025年1月我的通知偏好？'))
        self.assertFalse(eligible(boundary,'截至2025年3月我的通知偏好？'))

    def test_unknown_dates_and_owners_are_not_discarded(self):
        self.assertTrue(eligible(item('参与税务接口设计。'),'2024年我的税务接口职责？'))

    def test_benchmark_labels_and_family_have_no_effect(self):
        first=item('海事平台完成潮汐校验。',id='first',metadata={'synthetic':True,'family':'gold','difficulty':'core'})
        second=item(first.text,id='second',metadata={'synthetic':False,'family':'noise','difficulty':'constructed_hard'})
        index=LexicalIndex([first,second]);out=index.rank('海事平台潮汐校验')
        self.assertEqual({r.id for r in out},{'first','second'})
        self.assertEqual(eligible(first,'海事平台'),eligible(second,'海事平台'))

    def test_no_answer_rejects_generic_overlap(self):
        index=LexicalIndex([item('我在海事平台完成潮汐校验。')])
        self.assertEqual(index.rank('请查找我的签证编号是什么？'),[])

    def test_unseen_instruction_scaffolding_does_not_erase_topic_evidence(self):
        evidence=item('离岸风电控制台采用双路光纤容灾。',id='wind')
        long='为了核对材料真实性，请严谨客观地寻找已保存的直接证据；避免推测、编造与联想。请解释离岸风电控制台的双路光纤容灾。'
        self.assertEqual([r.id for r in LexicalIndex([evidence]).rank(long)],['wind'])

    def test_plain_category_query_does_not_require_lexical_category_in_text(self):
        index=LexicalIndex([item('采用双路光纤容灾。',id='wind',category='project')])
        self.assertEqual([r.id for r in index.rank('列出我的全部项目及职责和成果')],['wind'])
        self.assertEqual(index.rank('列出我的全部火星项目'),[])

    def test_lexical_route_can_recover_document_missing_from_vectors(self):
        good=item('海事平台完成潮汐校验。',id='good')
        bad=item('今晚准备购买果汁。',id='bad')
        self.assertEqual(LexicalIndex([good,bad]).rank('海事平台潮汐校验',[('bad',.4)])[0].id,'good')

    def test_eligibility_is_applied_before_candidate_cap(self):
        good=item('港口吞吐核验采用日志审计。',id='good')
        others=[item('港口吞吐核验采用日志审计。',id=f'other{i}',metadata={'owner':'other_person'}) for i in range(180)]
        found=LexicalIndex([*others,good]).rank('我的港口吞吐核验采用什么？')
        self.assertEqual([r.id for r in found],['good'])

    def test_excerpt_keeps_tail_evidence_and_stays_within_budget(self):
        text='财税接口实习。'+'记录操作过程。'*1200+'结项数据：完成317次回归验证。'
        result=context_excerpt(text,'财税接口完成几次回归验证？',6000)
        self.assertIn('完成317次回归验证',result);self.assertIn('省略',result)
        self.assertTrue(result.startswith('财税接口实习'));self.assertLessEqual(len(result),6000)
        self.assertEqual(context_excerpt('完整短文','短文',6000),'完整短文')


class RetrievalLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.paths=patch('backend.runtime_paths.ROOT_DATA_DIR',self.root);self.paths.start()
        from backend.runtime_paths import account_scope
        self.scope=account_scope('retrieval-new');self.scope.__enter__()
        self.embedding=patch('backend.memory.semantic.llm_client.embed',AsyncMock(return_value=(None,0)));self.embedding.start()

    def tearDown(self):
        self.embedding.stop();self.scope.__exit__(None,None,None);self.paths.stop();self.temp.cleanup()

    async def test_write_delete_clear_and_reload_invalidate_index(self):
        from backend.memory.episodic import EpisodicMemory
        memory=EpisodicMemory()
        await memory.write(item('电力平台校验瞬时电压。',id='one'))
        self.assertEqual(len(await memory.read('瞬时电压')),1)
        old=index_for(memory)
        await memory.write(item('电力平台校验稳态频率。',id='two'))
        self.assertEqual(len(await memory.read('稳态频率')),1);self.assertIsNot(old,index_for(memory))
        loaded=EpisodicMemory();self.assertEqual(len(await loaded.read('稳态频率')),1)
        await memory.delete('two');self.assertEqual(await memory.read('稳态频率'),[])
        await memory.clear();self.assertEqual(await memory.read('瞬时电压'),[])

    async def test_archive_replacement_and_text_update_invalidate_cache(self):
        from backend.memory.semantic import SemanticMemory
        memory=SemanticMemory();one=await memory.write(item('海事校验使用潮汐模型。',id='one'))
        self.assertTrue(await memory.read('潮汐模型'))
        await memory.update(one.id,{'text':'海事校验改用风速模型。'})
        self.assertEqual(await memory.read('潮汐模型'),[]);self.assertTrue(await memory.read('风速模型'))
        memory._items=[memory._items[0].model_copy(update={'metadata':{'merged_into':'elsewhere'}})]
        self.assertEqual(await memory.read('风速模型'),[])

    async def test_lexical_index_reused_without_retokenizing_documents(self):
        from backend.memory.episodic import EpisodicMemory
        memory=EpisodicMemory();await memory.write(item('海事平台采用潮汐模型。'))
        await memory.read('潮汐模型');index=index_for(memory)
        with patch('backend.memory.retrieval_index.document_profile',side_effect=AssertionError('unexpected rebuild')):
            self.assertTrue(await memory.read('海事平台'))
        self.assertIs(index,index_for(memory))

    async def test_account_indexes_do_not_cross(self):
        from backend.memory.semantic import semantic_memory
        from backend.runtime_paths import account_scope
        with account_scope('private-a'):
            await semantic_memory.write(item('独有港湾协议使用光纤。'));self.assertTrue(await semantic_memory.read('港湾协议'))
        with account_scope('private-b'):
            self.assertEqual(await semantic_memory.read('港湾协议'),[])


if __name__=='__main__':unittest.main()
