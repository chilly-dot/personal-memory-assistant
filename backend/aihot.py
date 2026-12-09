"""Anonymous, read-only AIHOT news adapter for the local app."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
from fastapi import HTTPException

BASE = "https://aihot.news/api/v1"
SKILL_DIR = Path.home() / ".agents" / "skills" / "aihot"
UA = "aihot-api/2.0.0 (+https://aihot.news/)"
CACHE_TTL = 300
_cache: dict[str, tuple[float, dict]] = {}
_BEIJING = timezone(timedelta(hours=8))


def _actor_suffix() -> str:
    try:
        value = (SKILL_DIR / ".aihot-actor-id").read_text(encoding="utf-8").strip()
        actor = UUID(value)
        return f" aihot-actor/{actor}" if actor.version == 4 else ""
    except (OSError, ValueError):
        return ""


def _safe_url(value: object, *, aihot_only: bool = False) -> str:
    if not isinstance(value, str):
        return ""
    parsed = urlparse(value.strip())
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        return ""
    if aihot_only and parsed.hostname != "aihot.news":
        return ""
    return value.strip()


def _time(value: object) -> str:
    if not isinstance(value, str) or not value:
        return ""
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(_BEIJING).strftime("%m-%d %H:%M")
    except ValueError:
        return ""


def _card(item: dict, category: str = "") -> dict:
    links = item.get("links") or {}
    source = item.get("source") or {}
    return {
        "title": str(item.get("title") or ""),
        "url": _safe_url(links.get("aihot"), aihot_only=True),
        "original": _safe_url(links.get("original")),
        "story": _safe_url(links.get("story")),
        "source": str(source.get("name") or ""),
        "time": _time(item.get("publishedAt") or item.get("latestAt") or item.get("discoveredAt")),
        "category": category or str(item.get("category") or ""),
        "summary": str(item.get("summary") or ""),
        "reason": str(item.get("reason") or ""),
    }


def _normalize(path: str, payload: dict) -> dict:
    if path == "hot":
        return {"title": "AIHOT 当前最热", "items": [_card(x) for x in payload.get("items", [])]}
    if path == "daily":
        report = payload.get("report") or {}
        items = [
            _card(item, section.get("label") or "")
            for section in report.get("sections", [])
            for item in section.get("items", [])
        ]
        items.extend(_card(item, "快讯") for item in report.get("flashes", []))
        return {"title": f"AIHOT 日报 · {report.get('date', '')}", "items": items}
    label = "最近 7 天" if "window=7d" in path else "过去 24 小时"
    if path.startswith("search?"):
        label = "关键词搜索"
    return {"title": f"AIHOT 精选 · {label}", "items": [_card(x) for x in payload.get("items", [])]}


def _route(path: str) -> tuple[str, dict]:
    if path == "latest":
        return "items", {"mode": "selected", "window": "24h", "limit": 30}
    if path == "latest?window=7d":
        return "items", {"mode": "selected", "window": "7d", "limit": 30}
    if path == "hot":
        return "hot-topics", {}
    if path == "daily":
        return "dailies/latest", {}
    if path.startswith("search?q="):
        q = parse_qs(path.partition("?")[2]).get("q", [""])[0].strip()
        if 2 <= len(q) <= 80:
            return "items", {"mode": "selected", "window": "7d", "q": q, "limit": 30}
    raise HTTPException(400, "不支持的 AIHOT 查询")


async def fetch(path: str, force: bool = False) -> dict:
    """Request only AIHOT, cache briefly, and retry one transient failure."""
    endpoint, params = _route(path)
    now = time.time()
    hit = _cache.get(path)
    if not force and hit and now - hit[0] < CACHE_TTL:
        return hit[1]

    headers = {"User-Agent": UA + _actor_suffix()}
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        for attempt in range(2):
            try:
                response = await client.get(f"{BASE}/{endpoint}", params=params, headers=headers)
                if response.status_code == 429:
                    retry = response.headers.get("Retry-After", "5")
                    delay = int(retry) if retry.isdigit() else 5
                    if attempt == 0:
                        await asyncio.sleep(min(delay, 20))
                        continue
                    raise HTTPException(429, "AIHOT 请求过于频繁，请稍后重试")
                if response.status_code >= 500 and attempt == 0:
                    await asyncio.sleep(3)
                    continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("Invalid AIHOT response")
                result = _normalize(path, payload)
                result["fetched_at"] = int(time.time() * 1000)
                _cache[path] = (time.time(), result)
                return result
            except (httpx.HTTPError, ValueError):
                if attempt == 0:
                    await asyncio.sleep(3)
                    continue
                raise HTTPException(502, "AIHOT 暂时不可用，请稍后重试：https://aihot.news")
    raise HTTPException(502, "AIHOT 暂时不可用，请稍后重试：https://aihot.news")
