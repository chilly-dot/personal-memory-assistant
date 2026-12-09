"""视觉模型 OCR：用视觉语言模型（VL）识别证书/文档图片。

与 PPT 图片理解使用相同的视觉配置，支持复用文字模型凭据。
仅未填写视觉地址/密钥且未选择复用时，兼容旧版 embedding 平台配置。
输出：结构化的记忆条目字段（title/category/text/event_time/tags）。
"""
from __future__ import annotations

import base64
import io
import json
import logging
import re

from PIL import Image

from .config import config
from .ai_governance import BudgetExceeded
from .llm.transport import post_model_json

log = logging.getLogger(__name__)

DEFAULT_VL_MODEL = "Qwen/Qwen2.5-VL-32B-Instruct"

OCR_PROMPT = """你是证书/文档识别助手。请识别这张图片的内容，提取为个人记忆条目字段。
仅返回 JSON 对象：
  {"title": "简短标题",
   "category": "honor|info|project|work|skill|preference|other",
   "text": "识别出的完整内容描述（机构/级别/时间等，看不清的不要编造）",
   "event_time": "图片中出现的日期，如 2024-06；没有则空串",
   "tags": ["标签1", "标签2"]}
判定：获奖证书/奖状=honor；成绩单/毕业证/学位证=info；技能等级证=skill；其他=other。
图片模糊或不是证书/文档类内容时，也要给出你能判断的最佳结果。
仅返回 JSON，不要其它内容。"""


def _vision_cfg() -> dict:
    """Resolve current settings first; never combine credentials from two providers."""
    vision = config.get_vision_cfg()
    if (not config.settings.get('vision', {}).get('use_llm_credentials')
            and not vision.get('base_url') and not vision.get('api_key')):
        emb = config.get_embed_cfg()
        if emb.get('provider') == 'local-e5':
            emb = {}
        vision = {**vision, 'base_url': emb.get('base_url', ''), 'api_key': emb.get('api_key', '')}
    return {
        "base_url": vision.get("base_url", ""),
        "api_key": vision.get("api_key", ""),
        "model": vision.get("model") or DEFAULT_VL_MODEL,
    }


def is_image(filename: str) -> bool:
    return filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"))


async def ocr_image(data: bytes) -> dict | None:
    """调用视觉模型识别图片，返回字段 dict；失败返回 None（调用方回退文件名启发式）。"""
    cfg = _vision_cfg()
    if not cfg["base_url"] or not cfg["api_key"]:
        log.info("视觉模型未配置，跳过 OCR")
        return None

    try:
        with Image.open(io.BytesIO(data)) as image:
            mime = Image.MIME.get(image.format)
            image.verify()
        if mime not in {'image/png', 'image/jpeg', 'image/webp', 'image/bmp', 'image/gif'}:
            return None
    except (OSError, ValueError):
        log.info('图片内容不可识别，跳过 OCR')
        return None
    data_url = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
    body = {
        "model": cfg["model"],
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": data_url}},
                {"type": "text", "text": OCR_PROMPT},
            ],
        }],
        "temperature": 0.1,
        "max_tokens": 500,
    }
    if cfg['model'].startswith('deepseek'):
        body['thinking'] = {'type': 'disabled'}
    elif cfg['model'].startswith('qwen'):
        body['enable_thinking'] = False
    try:
        r = await post_model_json(
            cfg["base_url"].rstrip("/") + "/chat/completions",
            headers={"authorization": f"Bearer {cfg['api_key']}"},
            json=body, timeout=90,
        )
        r.raise_for_status()
        raw = r.json()["choices"][0]["message"]["content"] or ""
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return None
        obj = json.loads(m.group(0))
        return {
            "title": str(obj.get("title", "")).strip(),
            "category": str(obj.get("category", "other")).strip(),
            "text": str(obj.get("text", "")).strip(),
            "event_time": str(obj.get("event_time", "")).strip(),
            "tags": [str(t) for t in (obj.get("tags") or [])][:6],
        }
    except BudgetExceeded:
        raise
    except Exception as e:
        log.warning("OCR 识别失败 (%s)，使用文件存档回退", type(e).__name__)
        return None
