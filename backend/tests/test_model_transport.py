import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.llm import transport
from backend.llm.client import OpenAICompatClient
from backend.api import settings


class ModelTransportTests(unittest.IsolatedAsyncioTestCase):
    async def call(self):
        return await transport.post_model_json('https://model.example/v1/chat/completions',
                headers={'authorization':'Bearer synthetic-only'}, json={'messages':[{'role':'user','content':'ping'}]}, timeout=20)

    def factory(self, handler, modes):
        original = httpx.AsyncClient
        def make(**kwargs):
            modes.append(kwargs['trust_env'])
            return original(transport=httpx.MockTransport(lambda request:handler(request, kwargs['trust_env'])), **kwargs)
        return make

    async def test_failed_proxy_retries_direct_once_and_keeps_request(self):
        modes=[]; bodies=[]
        def handle(request, trust):
            bodies.append(request.content)
            if trust: raise httpx.ConnectError('proxy unavailable', request=request)
            return httpx.Response(200, json={'choices':[{'message':{'content':'ok'}}]})
        with patch.object(transport,'has_proxy',return_value=True), patch.object(transport.httpx,'AsyncClient',side_effect=self.factory(handle,modes)):
            response=await self.call()
        self.assertEqual(response.status_code,200)
        self.assertEqual(modes,[True,False])
        self.assertEqual(bodies[0],bodies[1])

    async def test_working_proxy_is_preserved(self):
        modes=[]
        with patch.object(transport.httpx,'AsyncClient',side_effect=self.factory(lambda req,trust:httpx.Response(200,json={}),modes)):
            await self.call()
        self.assertEqual(modes,[True])

    async def test_http_error_is_not_replayed(self):
        modes=[]
        with patch.object(transport.httpx,'AsyncClient',side_effect=self.factory(lambda req,trust:httpx.Response(401,json={}),modes)):
            response=await self.call()
        self.assertEqual(response.status_code,401)
        self.assertEqual(modes,[True])

    async def test_read_timeout_is_not_replayed(self):
        modes=[]
        def handle(req,trust): raise httpx.ReadTimeout('provider may have accepted request',request=req)
        with patch.object(transport,'has_proxy',return_value=True), patch.object(transport.httpx,'AsyncClient',side_effect=self.factory(handle,modes)):
            with self.assertRaises(httpx.ReadTimeout):await self.call()
        self.assertEqual(modes,[True])

    async def test_no_proxy_or_failed_direct_does_not_loop(self):
        def handle(req,trust): raise httpx.ConnectError('unavailable',request=req)
        for proxy, expected in [(False,[True]),(True,[True,False])]:
            modes=[]
            with patch.object(transport,'has_proxy',return_value=proxy), patch.object(transport.httpx,'AsyncClient',side_effect=self.factory(handle,modes)):
                with self.assertRaises(httpx.ConnectError):await self.call()
            self.assertEqual(modes,expected)

    async def test_chat_and_settings_share_proxy_fallback(self):
        cfg={'base_url':'https://model.example/v1','api_key':'synthetic-only','model':'synthetic'}
        modes=[]
        def handle(req,trust):
            if trust: raise httpx.ProxyError('tunnel failed',request=req)
            return httpx.Response(200,json={'choices':[{'message':{'content':'ok'}}]})
        with patch.object(transport,'has_proxy',return_value=True), \
                patch.object(transport.httpx,'AsyncClient',side_effect=self.factory(handle,modes)), \
                patch.object(OpenAICompatClient,'_llm_cfg',return_value=cfg), \
                patch.object(settings,'config',SimpleNamespace(settings={'llm':cfg})):
            answer=await OpenAICompatClient().chat([{'role':'user','content':'ping'}])
            ping=await settings.test_llm()
        self.assertEqual(answer,'ok');self.assertTrue(ping['ok'])
        self.assertEqual(modes,[True,False,True,False])
