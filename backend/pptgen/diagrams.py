"""Source-grounded diagram descriptions; geometry is owned by the renderer."""
from __future__ import annotations
from collections import defaultdict, deque
import re


def _ranks(nodes, edges):
    incoming = {n['id']: 0 for n in nodes}
    children = defaultdict(list)
    ranks = dict.fromkeys(incoming, 0)
    for e in edges:
        incoming[e['to']] += 1
        children[e['from']].append(e['to'])
    queue = deque(k for k, v in incoming.items() if v == 0)
    visited = 0
    while queue:
        a = queue.popleft()
        visited += 1
        for b in children[a]:
            ranks[b] = max(ranks[b], ranks[a] + 1)
            incoming[b] -= 1
            if incoming[b] == 0:
                queue.append(b)
    if visited != len(nodes):
        raise ValueError('结构图包含循环，请拆分为流程或层级')
    return ranks


def validate_diagram(value):
    if not isinstance(value, dict):
        raise ValueError('结构图缺少节点与连接')
    nodes, edges = value.get('nodes'), value.get('edges')
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= 10:
        raise ValueError('结构图须包含2~10个节点')
    ids, cleaned = set(), []
    for n in nodes:
        if not isinstance(n, dict):
            raise ValueError('结构图节点不合法')
        ident, label = str(n.get('id', '')), str(n.get('label', '')).strip()
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,23}', ident) or ident in ids:
            raise ValueError('结构图节点编号必须唯一')
        if not label or len(label) > 20:
            raise ValueError('结构图节点文字须为1~20字')
        ids.add(ident)
        cleaned.append({'id': ident, 'label': label, 'tone': 'accent' if n.get('tone') == 'accent' else 'normal'})
    if not isinstance(edges, list) or not 1 <= len(edges) <= 14:
        raise ValueError('结构图须包含1~14条有效连接')
    links, seen = [], set()
    for e in edges:
        if not isinstance(e, dict) or e.get('from') not in ids or e.get('to') not in ids:
            raise ValueError('结构图连接引用不存在的节点')
        a, b = e['from'], e['to']
        if a == b:
            raise ValueError('结构图不允许自循环')
        if (a, b) not in seen:
            links.append({'from': a, 'to': b})
            seen.add((a, b))
    ranks = _ranks(cleaned, links)
    if max(ranks.values()) > 3 or max(sum(v == r for v in ranks.values()) for r in ranks.values()) > 4:
        raise ValueError('结构图过于复杂，请分成多页（至多4层，每层4个节点）')
    if any(not any(n['id'] in (e['from'], e['to']) for e in links) for n in cleaned):
        raise ValueError('结构图存在孤立节点，请补充关系或移除')
    return {'kind': 'hierarchy' if value.get('kind') == 'hierarchy' else 'flow', 'nodes': cleaned, 'edges': links}


def layout_diagram(value):
    data = validate_diagram(value)
    ranks = _ranks(data['nodes'], data['edges'])
    groups = defaultdict(list)
    for n in data['nodes']:
        groups[ranks[n['id']]].append(n)
    levels = len(groups)
    nodes = []
    for rank, group in groups.items():
        if data['kind'] == 'hierarchy':
            w = min(2.7, (11.6 - .38 * (len(group) - 1)) / len(group))
            h, step = (.76, .93) if levels == 4 else (.86, 1.20 if levels == 3 else 1.30)
            top = 2.45 + (3.55 - h - (levels - 1) * step) / 2
            left = (13.333 - (len(group) * w + (len(group) - 1) * .38)) / 2
            for i, n in enumerate(group):
                nodes.append({**n, 'x': left + i * (w + .38), 'y': top + rank * step, 'w': w, 'h': h})
        else:
            w = (11.6 - .45 * (levels - 1)) / levels
            gap = .17 if len(group) == 4 else .30
            h = min(1.04, (3.55 - gap * (len(group) - 1)) / len(group))
            top = 2.5 + (3.55 - (len(group) * h + (len(group) - 1) * gap)) / 2
            for i, n in enumerate(group):
                nodes.append({**n, 'x': .86 + rank * (w + .45), 'y': top + i * (h + gap), 'w': w, 'h': h})
    return {'nodes': nodes, 'edges': [{**e, 'direction': 'down' if data['kind'] == 'hierarchy' else 'right'} for e in data['edges']], 'rows': []}
