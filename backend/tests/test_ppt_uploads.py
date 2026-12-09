"""Manual screenshots, durable groups, progress and vision; all provider calls mocked."""
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

if not os.environ.get('PM_DATA_DIR'):
    os.environ['PM_DATA_DIR']=tempfile.mkdtemp(prefix='pm-ppt-upload-tests-')

from PIL import Image
from fastapi.testclient import TestClient
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt
from backend.config import config
from backend.pptgen import uploads, vision, pipeline
from backend.pptgen.spec import OutlineSlide


def image_bytes(color='navy',size=(400,300)):
    buf=io.BytesIO();Image.new('RGB',size,color).save(buf,format='PNG');return buf.getvalue()


class MaterialTests(unittest.TestCase):
    def setUp(self):self.client=TestClient(app)

    def paper(self):
        r=self.client.post('/api/ppt/upload',files={'files':('paper.txt',('论文依据：方法使用注意力模块比较基线。'*30).encode(),'text/plain')})
        self.assertEqual(r.status_code,200,r.text);return r.json()

    def picture(self,uid,color='navy',name='截图.png'):
        r=self.client.post('/api/ppt/upload',data={'upload_id':uid},files={'files':(name,image_bytes(color),'image/png')})
        self.assertEqual(r.status_code,200,r.text);return r.json()

    def test_append_multiple_folder_images_and_deduplicate(self):
        p=self.paper();uid=p['upload_id']
        r=self.client.post('/api/ppt/upload',data={'upload_id':uid},files=[
            ('files',('folder/截图.png',image_bytes(),'image/png')),
            ('files',('folder/sub/截图.png',image_bytes('red'),'image/png')),
        ])
        self.assertEqual(r.status_code,200,r.text);data=r.json()
        self.assertEqual(data['upload_id'],uid);self.assertEqual(len(data['files']),1)
        self.assertEqual(len(data['extracted_images']),2)
        self.assertTrue(all(i['source_document']=='paper.txt' for i in data['extracted_images']))
        self.assertEqual(len({i['file'] for i in data['extracted_images']}),2)
        data=self.picture(uid)
        self.assertEqual(len(data['extracted_images']),2)
        self.assertEqual(self.client.get(f'/api/ppt/upload_image/{uid}/{data["extracted_images"][0]["file"]}').status_code,200)
        self.assertIn(uid,{g['upload_id'] for g in self.client.get('/api/ppt/materials').json()['items']})

    def test_bad_batch_preserves_previous_paper_and_manifest(self):
        p=self.picture(self.paper()['upload_id']);uid=p['upload_id']
        r=self.client.post('/api/ppt/upload',data={'upload_id':uid},files=[
            ('files',('new.txt',b'text','text/plain')),('files',('broken.png',b'not an image','image/png'))])
        self.assertEqual(r.status_code,400)
        now=self.client.get(f'/api/ppt/upload_assets/{uid}').json()
        self.assertEqual(now['revision'],p['revision']);self.assertEqual(now['files'],p['files'])
        self.assertEqual(now['extracted_images'],p['extracted_images'])

    def test_edit_delete_and_stale_draft_block(self):
        p=self.picture(self.paper()['upload_id']);uid=p['upload_id'];im=p['extracted_images'][0]
        endpoint=f'/api/ppt/upload_assets/{uid}/{im["file"]}'
        bad=self.client.patch(endpoint,json={'source_document':'other.pdf'})
        self.assertEqual(bad.status_code,400)
        oid='abcdabcdabcd';ppt._atomic_write_json(ppt._draft_path(oid),{'upload_id':uid,'asset_revision':p['revision']})
        r=self.client.patch(endpoint,json={'figure_number':'3(a)','caption':'注意力方法框架','source_document':'paper.txt','page':4})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.get(f'/api/ppt/upload_assets/{uid}').json()['extracted_images'][0]['caption'],'注意力方法框架')
        blocked=self.client.post('/api/ppt/generate',json={'outline_id':oid,'outline':{}})
        self.assertEqual(blocked.status_code,400)
        self.assertEqual(self.client.delete(endpoint).status_code,200)
        self.assertEqual(self.client.get(f'/api/ppt/upload_image/{uid}/{im["file"]}').status_code,404)
        self.assertEqual(self.client.get(f'/api/ppt/upload_assets/{uid}').json()['extracted_images'],[])

    def test_background_processing_remains_pollable(self):
        from backend.api import importer
        original=importer._extract_text_bytes
        def slow(name,raw):time.sleep(.25);return original(name,raw)
        with self.client, patch.object(importer,'_extract_text_bytes',side_effect=slow):
            r=self.client.post('/api/ppt/upload?background=true',files={'files':('p.txt',b'test'*100,'text/plain')})
            self.assertEqual(r.status_code,200);uid=r.json()['upload_id'];self.assertEqual(r.json()['status'],'processing')
            start=time.monotonic();s=self.client.get(f'/api/ppt/upload_status/{uid}').json()
            self.assertLess(time.monotonic()-start,.2);self.assertEqual(s['status'],'processing')
            blocked=self.client.post('/api/ppt/outline',json={'upload_id':uid})
            self.assertEqual(blocked.status_code,409)
            for _ in range(50):
                s=self.client.get(f'/api/ppt/upload_status/{uid}').json()
                if s['status']!='processing':break
                time.sleep(.02)
            self.assertEqual(s['status'],'done');self.assertEqual(s['pct'],100)
            self.assertEqual(s['files'][0]['chars'],400)

    def test_restart_interruption_and_legacy_group(self):
        d=ppt._upload_dir('123456abcdef');d.mkdir(parents=True,exist_ok=True);(d/'old.txt').write_text('paper')
        self.assertEqual(uploads.status(d)['files'][0]['name'],'old.txt')
        uploads.change(d,status='processing',pct=50)
        self.assertEqual(uploads.status(d)['status'],'interrupted')
        data=self.picture(d.name);self.assertEqual(data['files'][0]['name'],'old.txt')

    def test_manual_matches_same_figure_and_paper_only(self):
        slides=[OutlineSlide(title='test',figure='auto.png')]
        assets=[{'file':'auto.png','figure_number':'3','source':'paper.txt'},
                {'file':'wrong.png','kind':'manual_image','figure_number':'3','source_document':'other.txt'},
                {'file':'manual.png','kind':'manual_image','figure_number':'3','source_document':'paper.txt'}]
        vision.prefer_manual(slides,assets);self.assertEqual(slides[0].figure,'manual.png')

    def test_no_paid_vision_if_paper_or_text_model_missing(self):
        p=self.picture(self.paper()['upload_id']);uid=p['upload_id']
        with patch.object(config,'get_llm_cfg',return_value={}),patch.object(vision,'describe_images',new=AsyncMock()) as call:
            r=self.client.post('/api/ppt/outline',json={'upload_id':uid})
        self.assertEqual(r.status_code,400);call.assert_not_awaited()

    def test_pdf_figure_phase_and_original_thumbnail(self):
        from backend.api import importer
        def extract(path,out,names):
            time.sleep(.25);out.mkdir(exist_ok=True);(out/'figure.png').write_bytes(image_bytes())
            return [{'file':'figure.png','kind':'paper_figure','source':path.name,'figure_number':'1','page':1}]
        with self.client,patch.object(importer,'_extract_text_bytes',return_value='论文正文'*60),patch.object(ppt,'_extract_pdf_images',side_effect=extract):
            r=self.client.post('/api/ppt/upload?background=true',files={'files':('p.pdf',b'fixture','application/pdf')}).json()
            uid=r['upload_id'];phases=set()
            for _ in range(60):
                s=self.client.get(f'/api/ppt/upload_status/{uid}').json();phases.add(s['phase'])
                if s['status']=='done':break
                time.sleep(.01)
        self.assertIn('extract_images',phases);self.assertEqual(s['status'],'done')
        self.assertEqual(self.client.get(f'/api/ppt/upload_image/{uid}/figure.png').content,image_bytes())

    def test_outline_rejects_material_change_during_model_call(self):
        from backend.llm.client import llm_client
        p=self.paper();uid=p['upload_id']
        async def mutate(*args,**kwargs):
            uploads.touch(ppt._upload_dir(uid))
            return json.dumps({'title':'测试','sections':[],'slides':[{'title':'方法','layout':'bullets','core':'注意力'}]})
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'mock','api_key':'fake'}), \
             patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})),patch.object(llm_client,'chat',side_effect=mutate):
            r=self.client.post('/api/ppt/outline',json={'upload_id':uid})
        self.assertEqual(r.status_code,409)

    def test_vision_settings_secret_preserved_and_masked(self):
        saved=json.loads(json.dumps(config.settings))
        try:
            self.client.post('/api/settings',json={'vision':{'api_key':'vision-secret-123456','model':'vision'}})
            self.client.post('/api/settings',json={'vision':{'api_key':'','use_llm_credentials':True,'model':'deepseek-flash'}})
            self.assertEqual(config.settings['vision']['api_key'],'vision-secret-123456')
            public=self.client.get('/api/settings').json()['vision'];self.assertNotEqual(public['api_key'],'vision-secret-123456')
            with patch.object(vision,'call_vision',new=AsyncMock(return_value='TEST 42')) as call:
                r=self.client.post('/api/settings/test_vision',json={'base_url':'http://mock','api_key':'fake','model':'vision','use_llm_credentials':False})
            self.assertEqual(r.status_code,200,r.text);self.assertIn('data:image/png;base64,',call.call_args.args[1])
        finally:config._settings=saved;config.save()

    def test_generate_copies_selected_screenshot_without_rendering(self):
        p=self.picture(self.paper()['upload_id']);uid=p['upload_id'];im=p['extracted_images'][0];oid='abcdef234567'
        outline={'scenario':'literature','page_target':'short','title':'test','sections':[],
                 'slides':[{'title':'方法','layout':'figureLeft','figure':im['file'],'core':'注意力模块'}]}
        ppt._atomic_write_json(ppt._draft_path(oid),{'upload_id':uid,'asset_revision':p['revision'],
            'outline':outline,'source_texts':[('paper.txt','注意力模块依据原文。'*30)],'assets':[im['file']],'figure_manifest':[im]})
        with self.client,patch.object(pipeline,'run_generation',new=AsyncMock()) as render:
            r=self.client.post('/api/ppt/generate',json={'outline_id':oid,'outline':outline})
            self.assertEqual(r.status_code,200,r.text)
        dest=ppt._ppt_root()/r.json()['id']
        self.assertEqual((dest/'assets'/im['file']).read_bytes(),(ppt._upload_dir(uid)/'assets_extracted'/im['file']).read_bytes())
        self.assertEqual(json.loads((dest/'figure-manifest.json').read_text(encoding='utf-8'))['images'][0]['kind'],'manual_image')
        self.assertFalse((dest/'deck.pptx').exists())

    def test_outline_contains_screenshot_context_and_prefers_manual(self):
        from backend.llm.client import llm_client
        p=self.picture(self.paper()['upload_id']);uid=p['upload_id'];im=p['extracted_images'][0]
        self.client.patch(f'/api/ppt/upload_assets/{uid}/{im["file"]}',json={'figure_number':'3','source_document':'paper.txt','caption':'方法框架'})
        d=ppt._upload_dir(uid);auto={'file':'auto.png','source':'paper.txt','figure_number':'3','page':2,'kind':'paper_figure'}
        (d/'assets_extracted'/'auto.png').write_bytes(image_bytes('green'))
        manifest=uploads.catalogue(d)+[auto];uploads._atomic_write_json(d/'figure-manifest.json',{'images':manifest})
        outline={'title':'汇报','sections':['方法'],'slides':[{'title':'方法','core':'注意力模块','section':'方法','layout':'figureLeft','figure':'auto.png'}]}
        with patch.object(config,'get_llm_cfg',return_value={'base_url':'http://mock','api_key':'fake'}), \
             patch.object(config,'get_vision_cfg',return_value={}), \
             patch.object(pipeline,'_digest_source',new=AsyncMock(return_value={})), \
             patch.object(llm_client,'chat',new=AsyncMock(return_value=json.dumps(outline))) as chat:
            r=self.client.post('/api/ppt/outline',json={'upload_id':uid,'page_target':'short'})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['outline']['slides'][0]['figure'],im['file'])
        self.assertIn('方法框架',chat.call_args[0][0][0]['content'])
        self.assertIn('不作为事实证据',chat.call_args[0][0][0]['content'])

    def test_backup_recovers_materials_and_protected_vision_config(self):
        import shutil,zipfile
        p=self.picture(self.paper()['upload_id']);d=ppt._upload_dir(p['upload_id'])
        saved=json.loads(json.dumps(config.settings))
        try:
            config.update({'vision':{'api_key':'test-secret-only','model':'vision-test'}})
            r=self.client.post('/api/backup/export',json={'categories':['presentations','llm_key'],'password':'test-pass','archive_format':'compatible'})
            self.assertEqual(r.status_code,200,r.text)
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                self.assertIn(f'presentations/_uploads/{d.name}/figure-manifest.json',z.namelist())
                self.assertNotIn('settings/vision.json',z.namelist())
            shutil.rmtree(d);config.update({'vision':{'api_key':'replaced'}})
            restored=self.client.post('/api/backup/import',files={'file':('b.zip',r.content,'application/zip')},data={
                'password':'test-pass','categories':'["presentations","llm_key"]','mode':'merge'})
            self.assertEqual(restored.status_code,200,restored.text)
            self.assertEqual(config.settings['vision']['api_key'],'test-secret-only')
            self.assertEqual(len(uploads.catalogue(d)),1)
        finally:config._settings=saved;config.save()


class VisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_failure_does_not_echo_provider_secrets(self):
        import httpx
        response=httpx.Response(429, text='secret provider response')
        client=AsyncMock();client.post.return_value=response;client.__aenter__.return_value=client
        with patch.object(vision.httpx,'AsyncClient',return_value=client):
            with self.assertRaisesRegex(RuntimeError,'HTTP 429') as caught:
                await vision.call_vision({'base_url':'mock','api_key':'secret','model':'vision'},'data:image/jpeg;base64,x','read')
        self.assertNotIn('secret',str(caught.exception))

    async def test_cached_description_and_failure_fallback(self):
        d=Path(tempfile.mkdtemp(prefix='pm-vision-'));(d/'assets_extracted').mkdir()
        data,im=uploads.manual_image(image_bytes(),'图.png');(d/'assets_extracted'/im['file']).write_bytes(data)
        uploads._atomic_write_json(d/'figure-manifest.json',{'images':[im]})
        cfg={'base_url':'http://mock/v1','api_key':'fake','model':'vision'}
        with patch.object(config,'get_vision_cfg',return_value=cfg),patch.object(vision,'call_vision',new=AsyncMock(return_value=json.dumps({'description':'方法框架','visible_text':'模块A','figure_number':'2','keywords':['框架']}))) as call:
            self.assertEqual(await vision.describe_images(d,[im],'正文'),[])
            self.assertEqual(await vision.describe_images(d,[im],'正文'),[]);self.assertEqual(call.await_count,1)
        self.assertEqual(uploads.catalogue(d)[0]['vision_description'],'方法框架')
        cfg['model']='new-model'
        with patch.object(config,'get_vision_cfg',return_value=cfg),patch.object(vision,'call_vision',new=AsyncMock(side_effect=RuntimeError('provider failed'))):
            warnings=await vision.describe_images(d,[im],'正文')
        self.assertTrue(warnings);self.assertIn('vision_error',uploads.catalogue(d)[0])

    async def test_resize_preserves_original_and_multimodal_payload(self):
        d=Path(tempfile.mkdtemp(prefix='pm-vision-preview-'));p=d/'big.png';raw=image_bytes(size=(3200,1800));p.write_bytes(raw)
        uri=vision.preview_data(p)
        with Image.open(io.BytesIO(base64.b64decode(uri.split(',')[1]))) as im:self.assertLessEqual(max(im.size),1600)
        self.assertEqual(p.read_bytes(),raw)
        import httpx
        response=httpx.Response(200, json={'choices':[{'message':{'content':'TEST 42'}}]})
        client=AsyncMock();client.post.return_value=response;client.__aenter__.return_value=client
        with patch.object(vision.httpx,'AsyncClient',return_value=client):
            answer=await vision.call_vision({'base_url':'http://mock/v1','api_key':'secret','model':'deepseek-flash'},uri,'read')
        self.assertEqual(answer,'TEST 42')
        content=client.post.call_args.kwargs['json']['messages'][0]['content']
        self.assertEqual(content[1]['image_url']['url'],uri)

    async def test_config_reuse_keeps_independent_vision_model(self):
        saved=config._settings
        try:
            config._settings={'llm':{'base_url':'http://llm','api_key':'key','model':'text'},'vision':{'use_llm_credentials':True,'model':'vision'}}
            cfg=config.get_vision_cfg();self.assertEqual(cfg['model'],'vision');self.assertEqual(cfg['api_key'],'key')
        finally:config._settings=saved


if __name__=='__main__':unittest.main()
