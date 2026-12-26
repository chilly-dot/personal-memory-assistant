"""Account-local model accounting and durable, human-renewed task budgets.

No request/response text, endpoints, keys or user labels are stored here.
Reservations survive crashes; unknown outcomes keep their conservative estimate.
Prices are user supplied estimates, never provider invoices.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import BaseModel, Field, ConfigDict
from .config import config
from .runtime_paths import DATA_DIR

POLICY_VERSION = 'ai-controls-v1'
CURRENT = ContextVar('ai_task_budget', default=None)


class AIControls(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    max_requests: int = Field(default=80, ge=1, le=2000)
    max_tokens: int = Field(default=500000, ge=1000, le=20000000)
    max_cost: float = Field(default=0, ge=0, le=100000)
    input_price: float = Field(default=0, ge=0, le=100000)
    output_price: float = Field(default=0, ge=0, le=100000)
    embedding_price: float = Field(default=0, ge=0, le=100000)
    currency: str = Field(default='CNY', pattern=r'^(CNY|USD)$')


class BudgetExceeded(RuntimeError):
    pass


def controls():
    return AIControls.model_validate(config.settings.get('ai_controls', {})).model_dump()


@contextmanager
def database():
    path = DATA_DIR / 'ai-usage.sqlite3'
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('''CREATE TABLE IF NOT EXISTS requests (
            id TEXT PRIMARY KEY, task_id TEXT NOT NULL, budget_id TEXT NOT NULL,
            created_at TEXT NOT NULL, kind TEXT NOT NULL, model_hash TEXT NOT NULL,
            prompt_hash TEXT NOT NULL, schema_hash TEXT NOT NULL,
            reserved_tokens INTEGER NOT NULL, charged_tokens INTEGER NOT NULL,
            input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
            estimated_cost REAL, currency TEXT NOT NULL, state TEXT NOT NULL,
            basis TEXT NOT NULL, duration_ms REAL NOT NULL DEFAULT 0)''')
        db.execute('CREATE INDEX IF NOT EXISTS requests_budget ON requests(budget_id)')
        db.execute('CREATE INDEX IF NOT EXISTS requests_task ON requests(task_id)')
        db.execute('CREATE TABLE IF NOT EXISTS outcomes (task_id TEXT PRIMARY KEY, kind TEXT NOT NULL, state TEXT NOT NULL)')
        db.commit()
        yield db
    finally:
        db.close()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@contextmanager
def task_scope(task):
    # A retry/approval keeps the old budget. Only the explicit Continue API renews it.
    budget = task.setdefault('ai_budget', {'id': uuid4().hex, 'limits': controls(),
        'price_models': {'chat': digest(config.get_llm_cfg().get('model', '')),
                         'embedding': digest(config.get_embed_cfg().get('model', ''))},
        'price_endpoints': {'chat': digest(config.get_llm_cfg().get('base_url', '').rstrip('/') + '/chat/completions'),
                            'embedding': digest(config.get_embed_cfg().get('base_url', '').rstrip('/') + '/embeddings')}})
    token = CURRENT.set({'task_id': task['id'], 'budget': budget})
    try:
        yield
    finally:
        CURRENT.reset(token)


def bounded_vision_material(payload, endpoint, material):
    """Official DeepSeek Flash documents <=1024 input tokens per image.

    Restrict this estimate to verified inline-image blocks and the official
    HTTPS endpoint. Other models/providers retain the unknown-cost stop.
    Source checked 2026-12-18: api-docs.deepseek.com/guides/vision/.
    """
    try:
        address=urlsplit(endpoint or '')
        port=address.port
    except ValueError:return None
    if (address.scheme!='https' or address.hostname!='api.deepseek.com' or port not in (None,443)
            or address.username or address.password or address.path not in ('/chat/completions','/v1/chat/completions')
            or address.query or address.fragment or payload.get('tools')
            or payload.get('model') not in {'deepseek-flash','deepseek-v4-flash','deepseek-v4-flash-vision-exp'}):
        return None
    import copy
    text=copy.deepcopy(material)
    count=0
    for message in text.get('messages',[]):
        content=message.get('content')
        if not isinstance(content,list):continue
        for part in content:
            if not isinstance(part,dict):return None
            if part.get('type')=='image_url':
                image=part.get('image_url')
                if not isinstance(image,dict) or not isinstance(image.get('url'),str) or not image['url'].startswith(('data:image/jpeg;base64,','data:image/png;base64,','data:image/gif;base64,','data:image/webp;base64,')):
                    return None
                image['url']='[inline image]'
                count+=1
            elif part.get('type') not in ('text',):
                return None
    if not count:return None
    return len(json.dumps(text,ensure_ascii=False).encode())+256+1024*count


def reserve(payload, *, endpoint=None):
    ctx = CURRENT.get()
    limits = ctx['budget']['limits'] if ctx else controls()
    task_id = ctx['task_id'] if ctx else ''
    budget_id = ctx['budget']['id'] if ctx else uuid4().hex
    kind = 'chat' if 'messages' in payload else ('embedding' if 'input' in payload else 'image')
    # UTF-8 byte count is a conservative text estimate, NOT a model tokenizer.
    material = {k: payload[k] for k in ('messages', 'tools', 'input') if k in payload}
    input_count = len(json.dumps(material, ensure_ascii=False).encode()) + 256 if kind != 'image' else 0
    output_count = max(0, int(payload.get('max_tokens', 0))) if kind == 'chat' else 0
    # Vision image tokenization and implicit output limits cannot be bounded accurately.
    uncertain = kind == 'image' or (kind == 'chat' and (not output_count or 'image_url' in json.dumps(material)))
    bounded=bounded_vision_material(payload,endpoint,material) if kind=='chat' and output_count else None
    if bounded is not None:
        input_count=bounded
        uncertain=False
    in_price = limits['embedding_price'] if kind == 'embedding' else limits['input_price']
    out_price = limits['output_price']
    configured = config.get_embed_cfg() if kind == 'embedding' else config.get_llm_cfg()
    priced_model = ctx['budget'].get('price_models', {}).get(kind) if ctx else digest(configured.get('model', ''))
    expected_endpoint = configured.get('base_url', '').rstrip('/') + ('/embeddings' if kind == 'embedding' else '/chat/completions')
    priced_endpoint = ctx['budget'].get('price_endpoints', {}).get(kind) if ctx else digest(expected_endpoint)
    same_model = digest(payload.get('model', '')) == priced_model and digest(endpoint or expected_endpoint) == priced_endpoint
    priced = same_model and in_price > 0 and (kind == 'embedding' or out_price > 0) and not uncertain
    estimated_cost = (input_count * in_price + output_count * out_price) / 1000000 if priced else None
    identity = uuid4().hex
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        used = db.execute('SELECT COUNT(*), COALESCE(SUM(charged_tokens),0), COALESCE(SUM(estimated_cost),0) FROM requests WHERE budget_id=?', (budget_id,)).fetchone()
        if ctx and used[0] >= limits['max_requests']:
            raise BudgetExceeded('达到本次模型请求次数上限，进度已保存；检查用量后可手动继续')
        if ctx and used[1] + input_count + output_count > limits['max_tokens']:
            raise BudgetExceeded('本次预估模型用量将超过预算，尚未发送请求；可调整预算后手动继续')
        if ctx and limits['max_cost'] and (estimated_cost is None or used[2] + estimated_cost > limits['max_cost']):
            raise BudgetExceeded('本次预估费用超过预算或缺少可靠单价，尚未发送请求；请检查模型单价和预算')
        system = [m.get('content') for m in payload.get('messages', []) if isinstance(m, dict) and m.get('role') == 'system']
        db.execute('INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (
            identity, task_id, budget_id, datetime.now(timezone.utc).isoformat(), kind,
            digest({'model': payload.get('model', ''), 'endpoint': endpoint or expected_endpoint}), digest(system), digest(payload.get('tools', [])),
            input_count + output_count, input_count + output_count, input_count, output_count,
            estimated_cost, limits['currency'], 'pending', 'estimate', 0))
        db.commit()
    return {'id': identity, 'kind': kind, 'in_price': in_price, 'out_price': out_price,
            'priced': priced, 'uncertain': uncertain}


def settle(ticket, response=None, *, state='unknown', duration_ms=0):
    usage = None
    if response is not None:
        state = 'ok' if response.is_success else 'http_error'
        try:
            raw = response.json().get('usage', {})
            inp = raw.get('prompt_tokens', raw.get('input_tokens'))
            out = raw.get('completion_tokens', raw.get('output_tokens', 0))
            total = raw.get('total_tokens', (inp or 0) + (out or 0))
            if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (inp, out, total)):
                usage = (inp, out, max(total, inp + out))
        except (ValueError, AttributeError, TypeError):
            pass
    with database() as db:
        if usage:
            inp, out, total = usage
            cost = (inp * ticket['in_price'] + out * ticket['out_price']) / 1000000 if ticket['priced'] else None
            db.execute('UPDATE requests SET input_tokens=?,output_tokens=?,charged_tokens=?,estimated_cost=?,basis=?,state=?,duration_ms=? WHERE id=?',
                       (inp, out, total, cost, 'provider', state, duration_ms, ticket['id']))
        else:
            db.execute('UPDATE requests SET state=?,duration_ms=? WHERE id=?', (state, duration_ms, ticket['id']))
        db.commit()


def finish_task(task, kind='conversation'):
    with database() as db:
        db.execute('INSERT INTO outcomes VALUES (?,?,?) ON CONFLICT(task_id) DO UPDATE SET state=excluded.state',
                   (task['id'], kind, task.get('status', 'unknown')))
        db.commit()


def summary(task_id=None, budget_id=None):
    with database() as db:
        where, args = ('WHERE task_id=?', (task_id,)) if task_id else ('', ())
        if budget_id:
            where, args = 'WHERE budget_id=?', (budget_id,)
        # Aggregate in SQL: no unbounded export of individual calls.
        rows = db.execute(f'''SELECT kind,currency,COUNT(*) calls,SUM(charged_tokens) tokens,
            SUM(input_tokens) input_tokens,SUM(output_tokens) output_tokens,SUM(estimated_cost) estimated_cost,
            SUM(CASE WHEN estimated_cost IS NULL THEN 1 ELSE 0 END) unpriced,
            SUM(CASE WHEN basis='provider' THEN 1 ELSE 0 END) provider_usage,
            SUM(CASE WHEN state IN ('unknown','pending','cancelled') THEN 1 ELSE 0 END) uncertain,
            SUM(CASE WHEN state='ok' THEN 1 ELSE 0 END) successes
            FROM requests {where} GROUP BY kind,currency''', args).fetchall()
        versions = db.execute(f'SELECT DISTINCT model_hash,prompt_hash,schema_hash FROM requests {where} LIMIT 50', args).fetchall()
        # All task attempts (including failed ones) / successful tasks is more
        # useful than quoting only the cheap calls that happened to succeed.
        task_counts = db.execute('SELECT state,COUNT(*) count FROM outcomes GROUP BY state').fetchall() if not (task_id or budget_id) else []
        successes = sum(r['count'] for r in task_counts if r['state'] in ('completed', 'done'))
        cost_totals = db.execute('''SELECT r.currency,SUM(r.estimated_cost) known_cost,
            SUM(CASE WHEN r.estimated_cost IS NULL THEN 1 ELSE 0 END) unpriced
            FROM requests r JOIN outcomes o ON o.task_id=r.task_id GROUP BY r.currency''').fetchall() if not (task_id or budget_id) else []
    return {'policy_version': POLICY_VERSION, 'scope': 'current_account',
            'groups': [dict(row) for row in rows], 'versions': [dict(row) for row in versions],
            'requests': sum(r['calls'] for r in rows), 'tokens': sum(r['tokens'] for r in rows),
            'task_states': [dict(r) for r in task_counts], 'successful_tasks': successes,
            'cost_per_success': [{'currency': r['currency'], 'known_cost_per_success': r['known_cost']/successes if successes and r['known_cost'] is not None else None,
                                  'unpriced_requests': r['unpriced'], 'incomplete': bool(r['unpriced'])} for r in cost_totals],
            'note': '费用按手填单价估算；无usage或结果不明保留预估，非服务商账单；生图与图片输入用量可能不完整。'}
