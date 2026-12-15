"""OpenAI 兼容协议 LLM/Embedding 客户端。

- LLM：DeepSeek（https://api.deepseek.com/v1，OpenAI 兼容）
- Embedding：任意 OpenAI 兼容服务（如硅基流动）；未配置或调用失败时返回 (None, 0)，
  由 semantic 记忆层退化为关键词检索，系统不依赖第二个 API 也能跑。

不缓存配置：每次调用通过 config 重新读取，settings.json 改动即时生效。
"""
from __future__ import annotations

import logging
import json
import re
import hashlib
import math

import httpx

from ..config import config
from .transport import post_model_json


log = logging.getLogger(__name__)


def embedding_space(settings=None):
    """Non-secret identity of an embedding coordinate system, independent of key rotation."""
    settings = config.get_embed_cfg() if settings is None else settings
    if settings.get('provider') == 'local-e5':
        from ..local_embedding import identity
        return identity()
    return hashlib.sha256(json.dumps([settings.get('base_url', '').rstrip('/'),
                                      settings.get('model', ''), settings.get('dimension') or 0]).encode()).hexdigest()


def validate_embedding(vector):
    if (not isinstance(vector, list) or not vector or len(vector) > 65536
            or any(isinstance(value, bool) or not isinstance(value, (int, float))
                   or not math.isfinite(value) for value in vector) or not any(vector)):
        raise ValueError('Invalid embedding payload')
    return len(vector)

_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)


def _strip_think(text: str) -> str:
    """去掉部分模型返回的 <think>...</think> 思考块（DeepSeek-R1 系列可能输出）。"""
    if not text:
        return text
    cleaned = _THINK_RE.sub("", text).strip()
    return cleaned or text


class ModelOutputError(ValueError):
    def __init__(self, code: str, hint: str):
        super().__init__(hint)
        self.code = code
        self.hint = hint


class OpenAICompatClient:
    """/v1/chat/completions 与 /v1/embeddings 的最小客户端。"""

    def _llm_cfg(self) -> dict:
        return config.get_llm_cfg()

    def _embed_cfg(self) -> dict:
        return config.get_embed_cfg()

    def embed_available(self) -> bool:
        cfg = self._embed_cfg()
        if cfg.get('provider') == 'local-e5':
            from ..local_embedding import status
            return status()['ready']
        return bool(cfg.get("base_url") and cfg.get("api_key") and cfg.get('model'))

    async def chat(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.3,
        max_tokens: int = 512,
        tools: list[dict] | None = None,
        thinking: bool | None = None,
        on_delta=None,
    ) -> str:
        """调用 /v1/chat/completions。"""
        s = self._llm_cfg()
        base = s.get("base_url", "").rstrip("/")
        api_key = s.get("api_key", "")
        model = s.get("model", "deepseek-chat")
        if not base or not api_key:
            raise RuntimeError("LLM 未配置：请在设置里填写 DeepSeek 的 base_url 与 api_key")

        url = f"{base}/chat/completions"
        headers = {
            "authorization": f"Bearer {api_key}",
            "content-type": "application/json",
        }
        body = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if thinking is not None:
            body['thinking']={'type':'enabled' if thinking else 'disabled'}
        if tools is not None:
            body.update(tools=tools, tool_choice='required', parallel_tool_calls=False)
        if on_delta is not None:
            from .transport import stream_model_json
            r=await stream_model_json(url,headers=headers,json=body,timeout=90,on_delta=on_delta)
        else:
            r = await post_model_json(url, headers=headers, json=body, timeout=90)
        if tools is not None and r.status_code in (400, 404, 422):
            raise RuntimeError('当前模型或接口拒绝工具调用请求，请在设置中选择支持 tools / function calling 的模型并检查接口地址')
        r.raise_for_status()
        data = r.json()
        choices = data.get('choices') or []
        if not choices or not isinstance(choices[0], dict):
            raise ModelOutputError('MODEL_EMPTY_RESPONSE', '模型返回空结果，请重新返回完整工具调用')
        choice = choices[0]
        if choice.get('finish_reason') == 'length':
            raise ModelOutputError('MODEL_OUTPUT_TRUNCATED', '模型输出达到上限而被截断；请缩短说明和参数，保留关键条件并返回完整结果')
        if choice.get('finish_reason') == 'content_filter':
            raise RuntimeError('模型服务过滤了本次输出，未取得可执行结果')
        message = choice.get('message')
        if not isinstance(message, dict):
            raise ModelOutputError('MODEL_EMPTY_RESPONSE', '模型未返回有效消息，请重新返回完整结果')
        usage = data.get('usage') or {}
        log.info('model response: finish_reason=%s prompt_tokens=%s completion_tokens=%s',
                 choice.get('finish_reason'), usage.get('prompt_tokens'), usage.get('completion_tokens'))
        if tools is not None:
            calls = message.get('tool_calls') or []
            if len(calls) > 1:
                raise ModelOutputError('MODEL_MULTIPLE_TOOL_CALLS',
                    '本轮返回多个工具调用，均未执行；请每轮只选择一个工具，收到观察结果后再调用下一个工具')
            if len(calls) != 1:
                raise RuntimeError('当前模型未返回单个有效工具调用，无法执行 ReAct；请在设置中检查模型的工具调用能力')
            call = calls[0]
            try:
                arguments = json.loads(call['function']['arguments'])
                reason = arguments.pop('action_summary', '')
                if not call.get('id') or not isinstance(arguments, dict):
                    raise ValueError('invalid tool call')
            except (KeyError, TypeError, ValueError, AttributeError):
                raise ValueError('模型工具参数不是有效 JSON 对象，请重新选择工具并修正参数') from None
            return json.dumps({'tool':call['function']['name'], 'reason':reason or '执行所选工具',
                'native_reasoning':message.get('reasoning_content',''),
                'message':arguments.pop('message', '') if call['function']['name'] in ('finish','request_input') else '',
                'arguments':arguments, 'native_call':call}, ensure_ascii=False)
        content = message.get('content')
        if not isinstance(content, str) or not content.strip():
            raise ModelOutputError('MODEL_EMPTY_RESPONSE', '模型未返回正文，请重新返回完整结果')
        return _strip_think(content)

    async def embed(self, text: str, *, purpose: str = 'passage') -> tuple[list[float] | None, int]:
        """调用 /v1/embeddings。

        返回 (vector, dimension)；未配置或失败返回 (None, 0)，
        调用方（semantic 记忆）据此退化到关键词检索。
        """
        s = self._embed_cfg()
        if s.get('provider') == 'local-e5':
            from ..local_embedding import embed
            try:
                return await embed(text, purpose)
            except Exception as error:
                log.warning('local embed failed (%s), fallback to keyword search', type(error).__name__)
                return None, 0
        base = s.get("base_url", "").rstrip("/")
        api_key = s.get("api_key", "")
        model = s.get("model", "")
        if not base or not api_key or not model:
            return None, 0

        url = f"{base}/embeddings"
        headers = {
            "authorization": f"Bearer {api_key}",
            "content-type": "application/json",
        }
        body = {"model": model, "input": text}
        try:
            r = await post_model_json(url, headers=headers, json=body, timeout=60)
            r.raise_for_status()
            data = r.json()
            vec = data["data"][0]["embedding"]
            return vec, validate_embedding(vec)
        except Exception as e:
            log.warning("embed failed (%s), fallback to keyword search", type(e).__name__)
            return None, 0


# 单例
llm_client = OpenAICompatClient()
