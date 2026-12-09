"""Public web research for missing job requirements, with attributable excerpts."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import httpx


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(); self.skip = 0; self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript') and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


async def public_url(url):
    parsed = urlparse(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('调查链接不是公开HTTPS地址')
    addresses = await asyncio.to_thread(socket.getaddrinfo, parsed.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        raise ValueError('调查链接不能访问本机或内网')


def relevant_result(title, item):
    """Discard broad dictionary/encyclopedia matches before analysing a role."""
    text = (item['title'] + '\n' + item['excerpt']).lower()
    if '实验室' in title:
        if not any(word in text for word in ('实验室', 'laboratory', 'lab assistant')):
            return False
    anchors = [word for word in ('助管', '助理', '辅导员', '教师', '后端', '前端', '算法', '开发', '行政', '实习') if word in title]
    if anchors:
        return any(word in text for word in anchors) or ('助管' in anchors and any(word in text for word in ('assistant', '招聘', '值班', '管理岗位')))
    return any(word in text for word in ('职责', '任职', '岗位', '招聘', 'job', 'recruitment'))


async def search_role(title, *, short_query=False):
    # Only the supplied job name goes to search; no resume/memory/config data.
    async with httpx.AsyncClient(timeout=18, follow_redirects=False, trust_env=False) as client:
        anchors = [word for word in ('助管', '辅导员', '助理', '教师', '后端', '前端', '算法', '行政') if word in title]
        query = anchors[0] if short_query and anchors else title + ' 招聘 岗位职责'
        response = await client.get('https://cn.bing.com/search', params={'q': query, 'format': 'rss'},
                                    headers={'User-Agent': 'PersonalMemory/1.0 job-research'})
        response.raise_for_status()
        if len(response.content) > 1024 * 1024 or b'<!DOCTYPE' in response.content.upper():
            raise ValueError('搜索响应格式无效')
        root = ET.fromstring(response.content)
        results = []
        for item in root.findall('./channel/item')[:6]:
            link = item.findtext('link') or ''
            if urlparse(link).scheme != 'https':
                continue
            results.append({'title': (item.findtext('title') or '')[:300], 'url': link,
                            'excerpt': (item.findtext('description') or '')[:1200],
                            'published_at': item.findtext('pubDate') or '', 'page_fetched': False})
        async def enrich(item):
            try:
                await public_url(item['url'])
                async with client.stream('GET', item['url']) as page:
                    page.raise_for_status()
                    if 'text/html' not in page.headers.get('content-type', ''):
                        return
                    content = bytearray()
                    async for chunk in page.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > 512 * 1024:
                            return
                parser = PageText(); parser.feed(content.decode(page.encoding or 'utf-8', errors='replace'))
                text = '\n'.join(parser.parts)
                words = [word for word in re.findall(r'[\u4e00-\u9fff]{2,}|[A-Za-z]{2,}', title)]
                # Locate the job announcement area rather than sending entire site navigation.
                position = next((text.find(word) for word in words if text.find(word) >= 0), 0)
                item['excerpt'] = text[max(0, position - 300):position + 5700]
                item['page_fetched'] = True
            except (ValueError, OSError, httpx.HTTPError):
                pass  # Search snippet remains explicitly labelled; never pretend the page was read.
        await asyncio.gather(*(enrich(item) for item in results))
    relevant = [item for item in results if relevant_result(title, item)]
    if not relevant and not short_query and anchors:
        # Some public search responses over-broaden long Chinese queries. Retry
        # the role term; the page still needs to contain role-relevant evidence.
        return await search_role(title, short_query=True)
    relevant.sort(key=lambda item: not urlparse(item['url']).hostname.endswith('.edu.cn'))
    return relevant


async def research_role(title):
    try:
        results = await search_role(title)
    except (httpx.HTTPError, ValueError, ET.ParseError, OSError):
        raise ValueError('岗位调查未完成，请补充岗位通知，或稍后重试调查') from None
    if not results:
        raise ValueError('没有找到可引用的岗位资料，请补充通知或更具体的单位与岗位名称')
    now = datetime.now().astimezone().isoformat(timespec='seconds')
    for item in results:
        item['fetched_at'] = now
    jd = '以下为网络调查资料，可能是类似岗位或过往招聘，尚未确认属于本次招聘；必须由用户核对，不可冒充官方JD。\n' + '\n\n'.join(
        f'来源：{item["title"]}\n链接：{item["url"]}\n类型：{"网页正文摘录" if item["page_fetched"] else "搜索摘要，未读取正文"}\n摘录：{item["excerpt"]}'
        for item in results)
    return jd[:16000], results
