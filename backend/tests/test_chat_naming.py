"""Synthetic chat batches, approval fallbacks and shared billing controls."""
import io
import json
import unittest
import zipfile
from unittest.mock import AsyncMock, Mock, patch

from backend import ai_governance as gov, chat_naming as naming, conversation_agent as agent
from backend import file_metadata as metadata, file_resources as resources, file_vision, job_agent
from backend.api.attachments import save_upload, find_file, download_name
from backend.config import config
from backend.memory import semantic_memory
from backend.tests import test_general_tools as fixtures
from backend.tests.test_file_search import image_bytes
from backend.tests.test_conversation_agent import decision


class NamingTests(unittest.IsolatedAsyncioTestCase):
    setUp=fixtures.GeneralToolsTests.setUp
    tearDown=fixtures.GeneralToolsTests.tearDown

    def configure(self):
        config.update({'llm':{'base_url':'https://api.deepseek.com/v1','api_key':'synthetic','model':'deepseek-flash'}})

    async def batch(self,items,text='保存到记忆库'):
        self.row['input'].update(attachments=items,text=text)
        self.row['messages']=[{'role':'user','content':'做毕业设计项目'},{'role':'user','content':text}]
        with gov.task_scope(self.row):
            await naming.prepare(Mock(),self.row)
        return self.row.get('file_naming',{})

    def cached(self,name):
        saved=save_upload(name,'image/jpeg',image_bytes())
        row=resources.get(saved['resource_id'])
        info=metadata.index_local(row)
        info.update(title='答辩现场',visual_description='投影屏幕和讲台，学生进行答辩',visible_text='答辩',
                    content_sha256=row['sha256'])
        metadata.write(row,info)
        return saved

    async def test_meaningful_names_and_explicit_opt_out_never_need_models(self):
        items=[save_upload(name,'image/jpeg',image_bytes()) for name in ['毕业设计现场.jpg','海边全家福.jpg']]
        with patch.object(file_vision,'analyze',AsyncMock()) as vision, patch.object(naming.llm_client,'chat',AsyncMock()) as model:
            result=await self.batch(items,'这是我昨天的照片')
            self.assertEqual(result['entries'],[])
            self.row.pop('file_naming')
            self.assertFalse(await self.batch([self.cached('IMG_123.jpg')],'只保存原图'))
            self.assertFalse(await self.batch([self.cached('IMG_124.jpg')],'保留原名'))
            vision.assert_not_called()
            model.assert_not_called()

    async def test_batch_context_conflict_and_restore(self):
        self.configure()
        items=[self.cached(f'IMG_{i}.jpg') for i in range(3)]
        outputs=[{'i':i,'status':'ok' if i<2 else 'conflict','name':'毕业设计答辩现场'} for i in range(3)]
        with patch.object(naming.llm_client,'chat',AsyncMock(return_value=json.dumps(outputs))) as model:
            result=await self.batch(items,'刚才那个项目的现场照片')
            await naming.prepare(Mock(),self.row)
        self.assertEqual(model.await_count,1)
        self.assertIn('毕业设计项目',model.call_args.args[0][1]['content'])
        self.assertEqual([x['filename'] for x in items],['毕业设计答辩现场_01.jpg','毕业设计答辩现场_02.jpg','IMG_2.jpg'])
        self.assertEqual(result['review'],1)
        first=items[0]
        row=resources.get(first['resource_id'])
        restored=metadata.rename(row['id'],'IMG_0.jpg',row['version'])
        self.assertEqual(restored['filename'],'IMG_0.jpg')
        self.assertEqual(find_file(first['file_id']).read_bytes(),image_bytes())
        self.assertFalse(restored['naming']['needs_review'])

    async def test_malformed_or_ungrounded_name_cannot_change_suffix(self):
        self.configure()
        items=[self.cached(f'IMG_{i}.jpg') for i in range(3)]
        outputs=[{'i':i,'status':'ok','name':name} for i,name in enumerate(['../../答辩','海边风景','答辩截图.exe'])]
        with patch.object(naming.llm_client,'chat',AsyncMock(return_value=json.dumps(outputs))):
            result=await self.batch(items,'这是我昨天参加的活动')
        self.assertEqual(result['review'],3)
        self.assertTrue(all(resources.get(a['resource_id'])['version']==1 for a in items))

    async def test_ppt_title_and_numbering_across_batches_without_network(self):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as z:
            z.writestr('ppt/slides/slide1.xml','<s xmlns:a="drawing"><a:t>图像分类组会报告</a:t></s>')
        slides=save_upload('演示文稿1.pptx','application/octet-stream',stream.getvalue())
        items=[save_upload(f'未命名{i}.txt','text/plain','春季会议日程\n详细安排'.encode()) for i in range(13)]
        with patch.object(naming.llm_client,'chat',AsyncMock()) as model:
            result=await self.batch([*items,slides])
            model.assert_not_called()
        self.assertEqual(result['renamed'],14)
        self.assertEqual(items[-1]['filename'],'春季会议日程_13.txt')
        self.assertEqual(slides['filename'],'图像分类组会报告.pptx')
        self.assertEqual(download_name(slides['file_id'],find_file(slides['file_id'])),slides['filename'])

    async def test_cost_gate_pauses_before_first_image_and_keeps_all_originals(self):
        self.configure()
        items=[save_upload(f'IMG_{i}.jpg','image/jpeg',image_bytes(color=c)) for i,c in enumerate(['orange','green'])]
        with gov.task_scope(self.row):
            self.row['ai_budget']['limits']['max_cost']=.04
            with patch.object(file_vision,'analyze',AsyncMock()) as vision:
                with self.assertRaisesRegex(gov.BudgetExceeded,'全部 2 个原件已保留'):
                    await self.batch(items,'这是我拍的照片')
                vision.assert_not_called()
        self.assertTrue(all(find_file(x['file_id']).is_file() for x in items))
        self.assertEqual(gov.summary()['requests'],0)

    async def test_full_chat_41_attachments_retain_order_and_all_memory_links(self):
        items=[save_upload(f'课堂讲义第{i}课.txt','text/plain',b'demo') for i in range(41)]
        store=job_agent.TaskStore()
        with patch.object(agent.llm_client,'chat',AsyncMock(side_effect=[
                decision('write_memory',{'title':'课堂讲义','text':'完整的课堂讲义','attach_current_files':True}),
                decision('finish',message='课堂讲义已保存')])) as planner:
            task=await agent.create({'text':'请记住全部讲义','attachments':items})
            await job_agent.ACTIVE[job_agent.task_key(store,task['id'])]
            row=store.get(task['id'])
        self.assertEqual(row['status'],'completed',row['error'])
        context=json.loads(planner.call_args.args[0][1]['content'])
        self.assertEqual(context['attachment_count'],41)
        self.assertEqual(len(context['attachments']),40)
        self.assertEqual(agent.attachment_page(row,40)['items'][0]['file_id'],items[-1]['file_id'])
        memory=(await semantic_memory.list_all())[0]
        self.assertEqual([a.file_id for a in memory.attachments],[x['file_id'] for x in items])

    async def test_existing_large_chat_todo_stays_editable(self):
        from backend.todos import TodoPatch
        from backend.api import todos
        items=[save_upload(f'工作附件{i}.txt','text/plain',b'chat') for i in range(11)]
        self.row['input']['attachments']=items
        args=agent.TOOLS.validate('create_todo',{'title':'核对文件','attach_current_files':True})
        result=await agent.execute(self.row,'create_todo',args)
        row=agent.todo_store.get(result['todo_id'])
        self.assertEqual(len(row.attachments),11)
        updated=await todos.apply_todo_update(row.id,TodoPatch(title='已核对文件',attachments=row.attachments),origin='manual')
        self.assertEqual(len(updated['attachments']),11)
