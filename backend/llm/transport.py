"""Model POSTs: retain working proxies, recover from proxy connection failures only."""
from __future__ import annotations

import logging
import asyncio
import time
from urllib.parse import urlsplit
from urllib.request import getproxies

import httpx

log = logging.getLogger(__name__)


def has_proxy(url: str) -> bool:
    proxies = getproxies()
    return bool(proxies.get(urlsplit(url).scheme) or proxies.get('all'))


async def post_model_json(url: str, *, headers: dict, json: dict, timeout: float) -> httpx.Response:
    from ..server_mode import model_url
    model_url(url)
    from .. import ai_governance as governance
    from ..diagnostics import span
    ticket = governance.reserve(json, endpoint=url)  # Durable reservation BEFORE any network write.
    start = time.monotonic()
    try:
        with span('model.request') as outcome:
            response = await _post_model_json(url,headers=headers,json=json,timeout=timeout)
            if response.is_error:
                outcome.update(status='error',error='UPSTREAM_HTTP_ERROR',http_status=response.status_code)
    except BaseException as exc:
        governance.settle(ticket, state='cancelled' if isinstance(exc, asyncio.CancelledError) else 'unknown',
                          duration_ms=(time.monotonic()-start)*1000)
        raise
    governance.settle(ticket, response, duration_ms=(time.monotonic()-start)*1000)
    return response


async def _post_model_json(url: str, *, headers: dict, json: dict, timeout: float) -> httpx.Response:
    """Retry direct only when connection/proxy setup fails before a response.

    Do not replay read/write timeouts, broken response streams or HTTP errors:
    the provider may already have accepted a billable request in those cases.
    """
    for trust_env in (True, False):
        try:
            async with httpx.AsyncClient(timeout=timeout, trust_env=trust_env) as client:
                return await client.post(url, headers=headers, json=json)
        except (httpx.ConnectError, httpx.ProxyError):
            if not trust_env or not has_proxy(url):
                raise
            log.warning('Model proxy connection failed; trying a direct connection once')
    raise RuntimeError('模型连接未完成')


async def stream_model_json(url,*,headers,json,timeout,on_delta):
    from ..server_mode import model_url
    from .. import ai_governance as governance
    from .streaming import Assembly
    import json as codec
    model_url(url);payload={**json,'stream':True,'stream_options':{'include_usage':True}}
    ticket=governance.reserve(payload,endpoint=url);started=time.monotonic();assembly=Assembly();finished=False
    try:
        for trust_env in (True,False):
            received=False
            try:
                async with httpx.AsyncClient(timeout=timeout,trust_env=trust_env) as client:
                    async with client.stream('POST',url,headers=headers,json=payload) as response:
                        response.raise_for_status()
                        data=[]
                        async for line in response.aiter_lines():
                            received=True
                            if line.startswith('data:'):data.append(line[5:].lstrip())
                            if line=='' and data:
                                raw='\n'.join(data);data=[]
                                if raw=='[DONE]':finished=True;break
                                chunk=codec.loads(raw)
                                if chunk.get('error'):raise RuntimeError('模型流返回错误，未执行本轮工具')
                                assembly.add(chunk);await on_delta({'reasoning':assembly.reasoning,'answer':assembly.preview()})
                        if not finished:raise RuntimeError('模型流意外中断，已保留收到的内容，未执行本轮工具')
                        result=httpx.Response(200,json=assembly.result(),request=httpx.Request('POST',url))
                        governance.settle(ticket,result,duration_ms=(time.monotonic()-started)*1000);return result
            except (httpx.ConnectError,httpx.ProxyError):
                if received or not trust_env or not has_proxy(url):raise
    except BaseException as exc:
        usage=httpx.Response(200,json={'usage':assembly.usage}) if assembly.usage else None
        governance.settle(ticket,usage,state='cancelled' if isinstance(exc,asyncio.CancelledError) else 'unknown',duration_ms=(time.monotonic()-started)*1000)
        raise
