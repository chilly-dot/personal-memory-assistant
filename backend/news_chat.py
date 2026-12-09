"""Shared, read-only news tool for ordinary chat and the conversation Agent."""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import quote

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from typing import Literal

from . import aihot
from .todos import local_now
from .todo_chat import explicit_todo_request


class NewsQuery(BaseModel):
    mode: Literal['latest', 'hot', 'daily', 'search'] = Field(default='latest',
        description='latest最新，hot最热，daily日报，search按公司/产品/话题检索')
    window: Literal['24h', '7d'] = '24h'
    query: str = Field(default='', max_length=80, description='仅搜索时填写公司/产品/话题关键词，不传整段对话或个人资料')
    limit: int = Field(default=8, ge=1, le=20)

    @model_validator(mode='after')
    def search_keyword(self):
        self.query = self.query.strip()
        if self.mode == 'search' and len(self.query) < 2:
            raise ValueError('AI热点搜索至少需要两个字符的关键词')
        return self


def news_request(text: str) -> NewsQuery | None:
    if explicit_todo_request(text) or re.match(r'^\s*(记住|保存|记录)[：:]', text):
        return None
    ai = re.search(r'(?<![A-Za-z])AI(?![A-Za-z])|人工智能|大模型|智能体|OpenAI|DeepSeek|Claude|ChatGPT|Gemini|GPT|Qwen|通义|豆包', text, re.I)
    topic = re.search(r'热点|新闻|资讯|日报|动态|发布', text)
    request = re.search(r'查|搜|看看|有哪些|有什么|什么|今天|今日|最近|最新|给我|汇总|介绍', text)
    if not ai or not topic or (not request and not re.fullmatch(r'\s*(AI|人工智能|大模型)\s*(热点|新闻|资讯|日报)\s*[?？]?\s*',text,re.I)):
        return None
    if '日报' in text:
        return NewsQuery(mode='daily')
    if '最热' in text or '热门' in text:
        return NewsQuery(mode='hot')
    # Avoid sending the full chat as a public-service search query.
    keyword = re.search(r'(?:关于|搜索|搜一下|查询)\s*[“"「]?([A-Za-z][A-Za-z0-9._-]{1,40})', text, re.I)
    if keyword and keyword.group(1).lower() in ('ai','aihot','news'):
        keyword = None
    company = re.search(r'OpenAI|DeepSeek|Claude|ChatGPT|Gemini|GPT|Qwen|通义|豆包', text, re.I)
    if keyword or company:
        return NewsQuery(mode='search', query=(keyword or company).group(1 if keyword else 0))
    return NewsQuery(window='7d' if re.search(r'一周|近周|7天|七天|本周', text) else '24h')


async def query_news(request: NewsQuery) -> dict:
    path = {'latest': 'latest?window=7d' if request.window == '7d' else 'latest',
            'hot': 'hot', 'daily': 'daily', 'search': 'search?q=' + quote(request.query)}[request.mode]
    try:
        result = await aihot.fetch(path)
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from None
    items = []
    for item in result.get('items', [])[:request.limit]:
        items.append({key: str(item.get(key) or '')[:length] for key, length in
            [('title',300),('summary',1000),('reason',600),('source',120),('time',50),('category',80)]} |
            {key: aihot._safe_url(item.get(key), aihot_only=key=='url') for key in ['url','original','story']})
    return {'title': str(result.get('title') or 'AI热点'), 'items': items,
            'fetched_at': result.get('fetched_at'), 'queried_at': local_now().isoformat(timespec='seconds'),
            'mode':request.mode, 'window':'7d' if request.mode=='search' else request.window,
            'query':request.query if request.mode=='search' else '', 'view':'aihot'}


def news_answer(result: dict) -> str:
    fetched = result.get('fetched_at')
    stamp = datetime.fromtimestamp(fetched / 1000, tz=local_now().tzinfo).strftime('%Y-%m-%d %H:%M') if isinstance(fetched, (int,float)) else result['queried_at']
    text = f'{result["title"]}（数据获取时间：{stamp}，来源：AIHOT）'
    if not result['items']:
        return text + '\n\n本次查询没有匹配资讯，可换关键词或到「AI 热点」查看。'
    rows = []
    for index, item in enumerate(result['items'], 1):
        link = item['url'] or item['original'] or item['story']
        title = re.sub(r'[\[\]<>\\]', '', item['title'])
        heading = f'[{title}]({link})' if link else title
        details = ' · '.join(value for value in [item['source'], item['time']] if value)
        rows.append(f'{index}. {heading}' + (f'\n   {details}' if details else '') +
                    (f'\n   {item["summary"]}' if item['summary'] else ''))
    return text + '\n\n' + '\n\n'.join(rows) + '\n\n可在「AI 热点」查看完整列表；未提供的细节不作推断。'
