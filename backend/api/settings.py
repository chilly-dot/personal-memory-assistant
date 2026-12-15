"""/api/settings · LLM / Embedding 配置 + 连通性测试。"""
from __future__ import annotations

import logging
import json

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..config import config
from ..llm.transport import post_model_json
from ..ai_governance import AIControls, controls


log = logging.getLogger(__name__)
router = APIRouter()


def _hide_keys(d: dict) -> dict:
    """把 api_key 字段模糊化显示。"""
    d = dict(d) if isinstance(d, dict) else {}
    k = d.get("api_key", "")
    if k:
        if len(k) > 12:
            d["api_key"] = k[:6] + "..." + k[-4:]
        else:
            d["api_key"] = "*" * len(k)
    return d


@router.get("/settings")
async def get_settings():
    s = config.settings
    return {
        "llm": _hide_keys(s.get("llm", {})),
        "embedding": _hide_keys(s.get("embedding", {})),
        "image_gen": _hide_keys(s.get("image_gen", {})),
        "vision": _hide_keys(s.get('vision', {})),
        "memory": s.get("memory", {}),
        "agent": {"max_steps":200,"timeout_seconds":1800,**s.get('agent',{})},
        "ai_controls": controls(),
    }


@router.get('/settings/local-embedding')
async def local_embedding_preparation():
    """Read readiness only, independently of the selected/saved provider. No inference or downloads."""
    from ..local_embedding import status
    return status()


class AgentSafety(BaseModel):
    max_steps: int = Field(default=200,ge=1,le=5000)
    timeout_seconds: int = Field(default=1800,ge=10,le=86400)


class UpdateSettingsRequest(BaseModel):
    llm: dict | None = None
    embedding: dict | None = None
    image_gen: dict | None = None
    vision: dict | None = None
    memory: dict | None = None
    agent: AgentSafety | None = None
    ai_controls: AIControls | None = None


def _preserve_secret(incoming: dict) -> dict:
    """前端留空（空串或 null）api_key 表示『保持原密钥』，不要覆盖已保存的值。"""
    d = dict(incoming) if isinstance(incoming, dict) else {}
    k = d.get("api_key")
    if k is None or not str(k).strip():
        d.pop("api_key", None)
    return d


@router.post("/settings")
async def update_settings(req: UpdateSettingsRequest):
    patch: dict = {}
    if req.llm is not None:
        patch["llm"] = _preserve_secret(req.llm)
    if req.embedding is not None:
        if 'provider' in req.embedding and req.embedding['provider'] not in ('api', 'local-e5'):
            raise HTTPException(422, '不支持的Embedding运行方式')
        patch["embedding"] = _preserve_secret(req.embedding)
    if req.image_gen is not None:
        patch["image_gen"] = _preserve_secret(req.image_gen)
    if req.vision is not None:
        patch['vision']=_preserve_secret(req.vision)
    if req.memory is not None:
        if 'auto_semantic' in req.memory and not isinstance(req.memory['auto_semantic'],bool):
            raise HTTPException(422,'自动长期记忆开关必须为布尔值')
        patch["memory"] = req.memory
    if req.agent is not None:
        patch['agent']=req.agent.model_dump()
    if req.ai_controls is not None:
        patch['ai_controls']=req.ai_controls.model_dump()
    config.update(patch)
    return {"ok": True}


class TestConfigRequest(BaseModel):
    """测试连接时可选传入表单值（空字段回退到已保存配置）。"""
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    dimension: int | None = None
    use_llm_credentials: bool | None = None
    size: str | None = None
    provider: str | None = None


@router.post('/settings/test_image_gen')
async def test_image_gen(req: TestConfigRequest | None = None):
    """Test the configured generation path with one image; never save settings."""
    import tempfile
    from pathlib import Path
    from PIL import Image
    from ..pptgen.illustrations import generate_illustration
    from ..pptgen.image_config import normalize_image_config
    cfg = _merge_cfg(config.get_image_gen_cfg(), req, ['base_url', 'api_key', 'model', 'size'])
    cfg = {k: v.strip() if isinstance(v, str) else v for k, v in cfg.items()}
    if not all(cfg.get(k) for k in ('base_url', 'api_key', 'model')):
        raise HTTPException(400, '请填写生图 API 地址、密钥与模型；密钥留空时使用已保存的值。')
    try:
        cfg, adjustments = normalize_image_config(cfg)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    try:
        with tempfile.TemporaryDirectory(prefix='pm-image-test-') as folder:
            filename = await generate_illustration(Path(folder), 1,
                'One simple navy circle on a plain white background.', '联通测试', cfg=cfg)
            with Image.open(Path(folder) / 'assets' / filename) as image:
                width, height = image.size
        return {'ok': True, 'width': width, 'height': height,
                'effective_config': {k: cfg.get(k) for k in ('base_url', 'model', 'size')},
                'note': f'生图联通正常 · 已生成并校验 1 张测试图（{width}×{height}），测试图已清理；本次调用可能计费。'
                        + ((' 参数适配：' + '；'.join(adjustments) + '。') if adjustments else '')}
    except httpx.TimeoutException:
        raise HTTPException(502, '生图测试超时，请检查网络或稍后重试；服务商可能已受理本次请求，请先核对用量。')
    except httpx.HTTPStatusError:
        raise HTTPException(502, '图片生成接口已返回，但测试图下载失败，请检查图片链接或稍后重试。')
    except RuntimeError as error:
        raise HTTPException(502, str(error))
    except Exception:
        raise HTTPException(502, '生图连接失败，请检查 API 地址、网络以及模型是否支持 /images/generations。')


@router.post('/settings/test_vision')
async def test_vision(req: TestConfigRequest | None = None):
    """Send a tiny test image, verifying image input rather than text-only ping."""
    import base64, io
    from PIL import Image, ImageDraw
    from ..pptgen.vision import call_vision
    cfg = _merge_cfg(config.settings.get('vision', {}), req, ['base_url','api_key','model'])
    reuse = req.use_llm_credentials if req and req.use_llm_credentials is not None else cfg.get('use_llm_credentials')
    if reuse:
        llm=config.get_llm_cfg()
        cfg.update(base_url=llm.get('base_url',''),api_key=llm.get('api_key',''))
    if not all(cfg.get(k) for k in ('base_url','api_key','model')):
        raise HTTPException(400,'请填写图片理解型号、API 地址与密钥；复用文字模型时请先保存文字模型设置。')
    im=Image.new('RGB',(256,128),'white');ImageDraw.Draw(im).text((40,45),'TEST 42',fill='black')
    buf=io.BytesIO();im.save(buf,format='PNG')
    try:
        answer=await call_vision(cfg,'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode(),'Read the text in this image. Return only the text.')
        if '42' not in answer:raise RuntimeError('接口未识别测试图中的文字，请核对该型号的图片理解能力')
        return {'ok':True,'note':'图片输入测试通过；该测试会产生少量 API 用量。'}
    except Exception as e:
        detail=str(e) if isinstance(e,RuntimeError) else '图片理解连接失败，请检查地址、密钥和网络'
        raise HTTPException(502,detail)


def _merge_cfg(saved: dict, req: TestConfigRequest | None, keys: list[str]) -> dict:
    """将请求中非空字段覆盖到已保存配置上。"""
    cfg = dict(saved)
    if req is None:
        return cfg
    for k in keys:
        v = getattr(req, k, None)
        if v is not None and str(v).strip():
            cfg[k] = v
    return cfg


@router.post("/settings/test_llm")
async def test_llm(req: TestConfigRequest | None = None):
    s = _merge_cfg(config.settings.get("llm", {}), req, ["base_url", "api_key", "model"])
    base = s.get("base_url", "").rstrip("/")
    api_key = s.get("api_key", "")
    if not base or not api_key:
        raise HTTPException(400, "LLM 未配置：请填 base_url 与 api_key")
    url = f"{base}/chat/completions"
    headers = {"authorization": f"Bearer {api_key}", "content-type": "application/json"}
    body = {"model": s.get("model", "deepseek-chat"), "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5}
    try:
        r = await post_model_json(url, headers=headers, json=body, timeout=20)
        if r.status_code >= 400:
            raise HTTPException(502, f"HTTP {r.status_code}: {r.text[:200]}")
        return {"ok": True}
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(502, "连接超时（20s）· 请检查 base_url / api_key / model")
    except Exception as e:
        raise HTTPException(502, f"连接失败：{e}")


@router.post('/settings/test_tools')
async def test_tools(req: TestConfigRequest | None = None):
    """Probe native tool selection and arguments; never dispatch or save a todo."""
    from ..todos import TodoInput
    cfg = _merge_cfg(config.settings.get('llm', {}), req, ['base_url','api_key','model'])
    if not cfg.get('base_url') or not cfg.get('api_key'):
        raise HTTPException(400,'请先填写文字模型地址和密钥')
    schema = {'type':'object','properties':{'title':{'type':'string'},
        'due_at':{'type':'string'}},'required':['title','due_at'],'additionalProperties':False}
    body = {'model':cfg.get('model','deepseek-chat'),
            'messages':[{'role':'user','content':'这是工具协议测试。只调用 validate_todo，title 为 测试待办，due_at 为 2026-10-27T14:00。不会实际创建待办。'}],
            'tools':[{'type':'function','function':{'name':'validate_todo',
                'description':'仅返回测试参数，不执行写入','parameters':schema}}],
            'tool_choice':'required','parallel_tool_calls':False,'max_tokens':384,'temperature':0}
    try:
        response = await post_model_json(cfg['base_url'].rstrip('/')+'/chat/completions',
            headers={'authorization':'Bearer '+cfg['api_key'],'content-type':'application/json'},
            json=body,timeout=30)
        if response.status_code >= 400:
            raise HTTPException(502,f'工具调用测试被接口拒绝（HTTP {response.status_code}），请核对模型和接口能力')
        choices = response.json().get('choices') or []
        choice = choices[0] if choices else {}
        if choice.get('finish_reason') == 'length':
            raise HTTPException(502,'工具调用测试输出被截断，请核对模型输出配置')
        calls = (choice.get('message') or {}).get('tool_calls') or []
        if len(calls) != 1 or not calls[0].get('id') or calls[0]['function']['name'] != 'validate_todo':
            raise ValueError('invalid tool response')
        arguments = json.loads(calls[0]['function']['arguments'])
        item = TodoInput.model_validate(arguments)
        if set(arguments) != {'title','due_at'} or item.title != '测试待办' or item.due_at != '2026-10-27T14:00':
            raise ValueError('unexpected test arguments')
        return {'ok':True,'native_tools':True,'arguments_valid':True,
                'note':'工具选择和日期参数测试通过，未创建待办；该测试会产生少量 API 用量。'}
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(502,'工具调用测试超时（30s），请检查网络和模型设置') from None
    except httpx.RequestError:
        raise HTTPException(502,'无法连接模型服务，请检查地址和网络') from None
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):
        raise HTTPException(502,'接口已响应，但工具调用或参数测试未通过；普通联通成功不代表支持工具调用') from None


@router.post("/settings/test_embed")
async def test_embed(req: TestConfigRequest | None = None):
    from ..llm.client import validate_embedding
    selected = req.provider if req and req.provider is not None else config.get_embed_cfg().get('provider', 'api')
    if selected == 'local-e5':
        from ..local_embedding import embed, status
        if not status()['ready']:
            raise HTTPException(409, '本地模型或运行依赖尚未准备，请按本地模型说明完成准备')
        try:
            vector, dimension = await embed('本地语义检索检查', 'query')
            if validate_embedding(vector) != dimension: raise ValueError('Inconsistent local dimension')
            return {'ok': True, 'dimension': dimension, 'provider': selected,
                    'note': f'本地CPU推理通过 · 维度{dimension} · 未调用付费API'}
        except Exception:
            raise HTTPException(502, '本地模型加载或推理未成功，请检查模型文件完整性与运行依赖') from None
    if selected != 'api':
        raise HTTPException(422, '不支持的Embedding运行方式')
    s = _merge_cfg(config.settings.get("embedding", {}), req, ["base_url", "api_key", "model", "dimension"])
    base = s.get("base_url", "").rstrip("/")
    api_key = s.get("api_key", "")
    if not base or not api_key:
        return {"ok": True, "mock": True,
                "note": "未配置 embedding · 当前使用关键词匹配；可配置远程Embedding或准备本地模型，实际检索效果需验证"}
    if not s.get('model'):
        raise HTTPException(400, '请填写Embedding模型名称')
    url = f"{base}/embeddings"
    headers = {"authorization": f"Bearer {api_key}", "content-type": "application/json"}
    body = {"model": s.get("model", ""), "input": "ping"}
    try:
        r = await post_model_json(url, headers=headers, json=body, timeout=20)
        if r.status_code >= 400:
            raise HTTPException(502, f"Embedding接口返回HTTP {r.status_code}，请检查模型、密钥和配额")
        data = r.json()
        vec = data.get("data", [{}])[0].get("embedding", [])
        dim = validate_embedding(vec)
        note = f"Embedding 联通正常 · 维度 {dim}"
        cfg_dim = s.get("dimension")
        if cfg_dim and int(cfg_dim) != dim:
            note += f"（与配置维度 {cfg_dim} 不一致，请核对后保存；旧索引可在设置页分批补建）"
        return {"ok": True, "note": note, "dimension": dim}
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(502, "连接超时（20s）· 请检查 base_url 或网络")
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise HTTPException(502, '接口已响应，但没有返回有效的有限非零数值向量') from None
    except Exception:
        raise HTTPException(502, 'Embedding连接失败，请检查地址、网络和配置') from None
