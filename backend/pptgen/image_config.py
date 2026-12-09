"""Normalize image API configuration without changing saved settings."""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit


SEEDREAM_LITE_MODEL = 'doubao-seedream-5-0-260128'
SEEDREAM_LITE_ALIASES = {'doubao-seedream-5.0-lite', 'doubao-seedream-5-0-lite'}
SEEDREAM_LITE_IDS = {SEEDREAM_LITE_MODEL, 'doubao-seedream-5-0-lite-260128'}
SEEDREAM_SIZE_ERROR = ('Seedream 5.0 lite 尺寸不受支持：请选择 2K、3K、4K，'
                      '或填写总像素在 3686400–16777216、宽高比在 1:16–16:1 的宽x高（如 2048x2048）。')


def normalize_image_config(value: dict) -> tuple[dict, list[str]]:
    cfg = {k: v.strip() if isinstance(v, str) else v for k, v in value.items()}
    notes = []
    try:
        address = urlsplit(cfg.get('base_url') or '')
        if address.scheme not in ('http', 'https') or not address.hostname:
            raise ValueError()
    except ValueError:
        raise ValueError('生图 API 地址格式不正确，请填写完整的 http:// 或 https:// 地址。') from None
    path = address.path.rstrip('/')
    if path.endswith('/images/generations'):
        path = path[:-len('/images/generations')]
        notes.append('已将完整生图接口地址转换为 Base URL')
    cfg['base_url'] = urlunsplit((address.scheme, address.netloc, path, address.query, address.fragment))
    is_ark = address.hostname.startswith('ark.') and address.hostname.endswith('.volces.com')
    model = str(cfg.get('model') or '')
    if is_ark and model.lower() in SEEDREAM_LITE_ALIASES:
        cfg['model'] = SEEDREAM_LITE_MODEL
        notes.append('已将 Seedream 展示名转换为实际模型 ID')
    elif is_ark and model.lower() in SEEDREAM_LITE_IDS:
        cfg['model'] = model.lower()
    if is_ark and cfg.get('model') in SEEDREAM_LITE_IDS:
        size = str(cfg.get('size') or '')
        if not size or size.lower() == '1536x1024':
            cfg['size'] = '2K'
            notes.append('已将旧默认尺寸适配为 Seedream 支持的 2K')
        elif size.upper() in ('2K', '3K', '4K'):
            cfg['size'] = size.upper()
        else:
            match = re.fullmatch(r'([0-9]{1,6})[xX]([0-9]{1,6})', size)
            if not match:
                raise ValueError(SEEDREAM_SIZE_ERROR)
            width, height = map(int, match.groups())
            if not (3686400 <= width * height <= 16777216 and height / 16 <= width <= height * 16):
                raise ValueError(SEEDREAM_SIZE_ERROR)
            cfg['size'] = f'{width}x{height}'
    return cfg, notes
