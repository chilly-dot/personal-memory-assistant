"""Semantic diagrams, explicit art budget, and compatible image response handling."""
import asyncio
import base64
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('PM_DATA_DIR', tempfile.mkdtemp(prefix='pm-ppt-diagrams-'))

import httpx
from PIL import Image
from fastapi.testclient import TestClient
from backend.main import app
app.state.allow_legacy_test_access = True
from backend.api import ppt as api
from backend.config import config
from backend.pptgen.diagrams import validate_diagram, layout_diagram
from backend.pptgen.evidence import check_slide
from backend.pptgen.spec import Outline, OutlineSlide, DeckSlide
from backend.pptgen.pipeline import _build_spec
from backend.pptgen.illustrations import generate_illustration


def graph(kind='hierarchy'):
    return {'kind': kind, 'nodes': [{'id': 'a', 'label': '检测方法'},
            {'id': 'b', 'label': '传统方法'}, {'id': 'c', 'label': '深度学习'}],
            'edges': [{'from': 'a', 'to': 'b'}, {'from': 'a', 'to': 'c'}]}


class DiagramTests(unittest.TestCase):
    def test_geometry_ignores_model_coordinates_and_code(self):
        g = graph(); g['nodes'][0].update(x=-99, w=99, html='<script>')
        cleaned = validate_diagram(g)
        self.assertNotIn('x', cleaned['nodes'][0])
        for kind in ('hierarchy', 'flow'):
            for n in layout_diagram(graph(kind))['nodes']:
                self.assertGreaterEqual(n['x'], .7)
                self.assertLessEqual(n['x'] + n['w'], 12.6)
                self.assertGreaterEqual(n['y'], 2.45)
                self.assertLessEqual(n['y'] + n['h'], 6.08)

    def test_cycle_missing_target_and_isolated_node_rejected(self):
        for edge in ({'from':'b','to':'a'}, {'from':'a','to':'missing'}):
            g=graph(); g['edges'].append(edge)
            with self.assertRaises(ValueError): validate_diagram(g)
        g=graph(); g['nodes'].append({'id':'z','label':'孤立'})
        with self.assertRaises(ValueError): validate_diagram(g)

    def test_four_levels_fit_above_emphasis(self):
        g={'kind':'hierarchy','nodes':[{'id':f'n{i}','label':'节点'} for i in range(4)],
           'edges':[{'from':f'n{i}','to':f'n{i+1}'} for i in range(3)]}
        self.assertLessEqual(max(n['y']+n['h'] for n in layout_diagram(g)['nodes']),6.08)

    def test_four_parallel_flow_nodes_allow_two_lines(self):
        ids=['root']+[f'a{i}' for i in range(4)]+[f'b{i}' for i in range(4)]+['end']
        g={'kind':'flow','nodes':[{'id':i,'label':'较长的科研流程节点名称'} for i in ids],
           'edges':[{'from':'root','to':f'a{i}'} for i in range(4)]+
                   [{'from':f'a{i}','to':f'b{i}'} for i in range(4)]+
                   [{'from':f'b{i}','to':'end'} for i in range(4)]}
        placed=layout_diagram(g)['nodes']
        self.assertGreaterEqual(min(n['h'] for n in placed),.76)
        self.assertLessEqual(max(n['y']+n['h'] for n in placed),6.08)

    def test_numeric_node_claim_requires_quoted_source(self):
        g=graph(); g['nodes'][1]['label']='精度99%'
        s=DeckSlide(layout='diagram', title='方法分类', diagram=g,
                    evidence=['Detection uses traditional and learned methods.'])
        self.assertTrue(any('99' in e for e in check_slide(s, s.evidence[0])))

    def test_medium_report_does_not_add_divider_pages(self):
        o=Outline(scenario='literature',page_target='medium',sections=['A','B','C'],
                  slides=[OutlineSlide(title='Page',section='ABC'[i//6],core='Evidence') for i in range(18)])
        spec=_build_spec(o,'group-meeting')
        self.assertEqual(spec.design_style,'editorial')
        self.assertFalse(any(s.layout=='section' for s in spec.slides))

    def test_client_cannot_raise_saved_art_budget(self):
        oid='d1d1d1d1d1d1'
        api._atomic_write_json(api._draft_path(oid), {'outline':{'illustration_limit':0},
          'source_texts':[('paper.md','Source. '*100)]})
        r=TestClient(app).post('/api/ppt/generate',json={'outline_id':oid,'outline':{
          'scenario':'literature','illustration_limit':3,'slides':[{'layout':'illustration','art_prompt':'concept'}]}})
        self.assertEqual(r.status_code,400)
        self.assertIn('限制',r.json()['detail'])

    def test_art_requires_configuration_before_task_starts(self):
        oid='d2d2d2d2d2d2'
        api._atomic_write_json(api._draft_path(oid), {'outline':{'illustration_limit':1},
          'source_texts':[('paper.md','Source. '*100)]})
        with patch.object(config,'get_image_gen_cfg',return_value={}):
            r=TestClient(app).post('/api/ppt/generate',json={'outline_id':oid,'outline':{
              'scenario':'literature','slides':[{'layout':'illustration','art_prompt':'concept'}]}})
        self.assertEqual(r.status_code,400)
        self.assertIn('配置',r.json()['detail'])

    def test_generated_image_is_validated_and_normalized(self):
        stream=io.BytesIO(); Image.new('RGB',(512,320),'white').save(stream,format='PNG')
        requests=[]
        def handle(req):
            requests.append(req)
            return httpx.Response(200,json={'data':[{'b64_json':base64.b64encode(stream.getvalue()).decode()}]})
        original=httpx.AsyncClient
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(config,'get_image_gen_cfg',return_value={'base_url':'https://mock/v1','api_key':'mock','model':'art'}), \
             patch('backend.pptgen.illustrations.httpx.AsyncClient',side_effect=lambda **kw:original(transport=httpx.MockTransport(handle),**kw)):
            name=asyncio.run(generate_illustration(Path(temp),1,'concept','Title'))
            self.assertEqual(Image.open(Path(temp)/'assets'/name).size,(512,320))
            self.assertTrue(str(requests[0].url).endswith('/images/generations'))

    def test_bad_image_response_is_not_saved(self):
        original=httpx.AsyncClient
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(config,'get_image_gen_cfg',return_value={'base_url':'https://mock','api_key':'mock','model':'art'}), \
             patch('backend.pptgen.illustrations.httpx.AsyncClient',side_effect=lambda **kw:original(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'data':[{'b64_json':'!!!'}]})),**kw)):
            with self.assertRaisesRegex(RuntimeError,'编码'):
                asyncio.run(generate_illustration(Path(temp),1,'concept','Title'))
            self.assertFalse((Path(temp)/'assets').exists())


if __name__=='__main__': unittest.main()
