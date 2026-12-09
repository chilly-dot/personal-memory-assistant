"""Optional per-report concept art. Never replaces original scientific evidence."""
from __future__ import annotations
import base64
import io
from pathlib import Path
import httpx
from PIL import Image
from ..config import config
from .image_config import normalize_image_config


async def generate_illustration(pdir: Path, number: int, prompt: str, title: str, *, cfg: dict | None = None) -> str:
    cfg = config.get_image_gen_cfg() if cfg is None else dict(cfg)
    if not all(cfg.get(k) for k in ('base_url', 'api_key', 'model')):
        raise RuntimeError('生图 API 未配置，请关闭概念配图或在设置中填写接口。')
    try:
        cfg, _ = normalize_image_config(cfg)
    except ValueError as error:
        raise RuntimeError(str(error)) from None
    instruction = ('Create a refined scientific CONCEPT illustration for an academic slide. '
                   'Warm white background, restrained navy and burgundy. No text, numerals, charts, '
                   'experimental measurements, fabricated evidence, logos, or watermarks. '
                   'Communicate this conceptual relationship: ' + prompt[:1200])
    body = {'model': cfg['model'], 'prompt': instruction, 'n': 1,
            'size': cfg.get('size') or '1536x1024', 'response_format': 'b64_json'}
    async with httpx.AsyncClient(timeout=180) as client:
        from ..llm.transport import post_model_json
        response = await post_model_json(cfg['base_url'].rstrip('/') + '/images/generations',
            headers={'Authorization': 'Bearer ' + cfg['api_key']}, json=body, timeout=180)
        if response.status_code >= 400:
            reason = {400:'请核对模型、图片尺寸和 response_format 是否受支持',
                      401:'API Key 无效或已失效', 403:'API Key 没有该模型的调用权限',
                      404:'请核对 API 地址与模型名称', 422:'请核对图片尺寸和接口参数',
                      429:'请检查服务商余额、配额或调用频率'}.get(response.status_code, '服务商暂时无法完成请求，请稍后重试')
            raise RuntimeError(f'生图失败（HTTP {response.status_code}）：{reason}。')
        try:
            payload = response.json()
        except ValueError:
            raise RuntimeError('生图 API 返回的不是有效 JSON，请核对接口地址。')
        data = payload.get('data') if isinstance(payload, dict) else None
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise RuntimeError('生图 API 没有返回图片。')
        if data[0].get('b64_json'):
            try:
                raw = base64.b64decode(data[0]['b64_json'], validate=True)
            except ValueError:
                raise RuntimeError('生图 API 返回的图片编码不合法。')
        else:
            url = str(data[0].get('url') or '')
            from ..server_mode import enabled
            if enabled():
                raise RuntimeError('共享服务器要求生图服务返回 b64_json 图片数据，不跟随图片地址。')
            if not url.startswith(('https://', 'http://')):
                raise RuntimeError('生图 API 没有返回可用的图片数据或链接。')
            fetched = await client.get(url)
            fetched.raise_for_status()
            raw = fetched.content
    if len(raw) > 30 * 1024 * 1024:
        raise RuntimeError('生图 API 返回的图片过大。')
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            if min(im.size) < 256:
                raise RuntimeError('概念图分辨率过低。')
            filename = f'concept-{number:02d}.png'
            target = pdir / 'assets' / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            im.convert('RGB').save(target)
    except (OSError, ValueError):
        raise RuntimeError('生图 API 返回内容不是可读取的图片。')
    return filename
