"""Fixed personal-memory retrieval comparison using actual verified local E5 inference."""
import argparse
import asyncio
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def benchmark():
    from backend.evaluation.fixtures import dataset
    data = dataset()
    data['queries'] += [
        {'id': 'en-education', 'kind': 'cross_language', 'query': 'Which university did I attend for my undergraduate degree?', 'relevant': ['edu']},
        {'id': 'en-intern', 'kind': 'cross_language', 'query': 'Where did I reduce backend response latency during an internship?', 'relevant': ['intern']},
        {'id': 'en-ocr', 'kind': 'cross_language', 'query': 'Have I worked on converting invoice photographs into structured text?', 'relevant': ['ocr']},
        {'id': 'en-food', 'kind': 'cross_language', 'query': 'What food and drink do I prefer?', 'relevant': ['food']},
        {'id': 'en-passport', 'kind': 'unanswerable', 'query': 'What is my passport number?', 'relevant': []},
        {'id': 'en-bank', 'kind': 'unanswerable', 'query': 'What is my bank account balance?', 'relevant': []},
    ]
    return data


async def evaluate(output, settings_file=None, ledger_path=None, live_case_ids=None):
    from backend import accounts
    from backend.config import config
    from backend.runtime_paths import account_scope
    from backend.memory import semantic_memory
    from backend.memory.schema import MemoryItem
    from backend.memory.retriever import recall_semantic
    from backend.evaluation.rag import aggregate
    from backend.local_embedding import status, identity

    data = benchmark()
    if not status()['ready']:
        raise RuntimeError('Prepare the verified local model and optional dependencies first')
    report = {'status': 'running', 'dataset_sha256': hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
              'synthetic_only': True, 'paid_calls': 0, 'model_identity': identity(),
              'documents': len(data['documents']), 'queries': len(data['queries']), 'modes': {},
              'limits': ['Frozen synthetic labels, not a blind or independent user study.',
                         'Real personal-memory storage/reindex/query path and actual local E5 inference.',
                         'Retrieval metrics do not establish answer faithfulness or autonomous planning quality.']}
    report['limits'].append('negative_rejection means empty candidate results, not correct final refusal; a related source can omit the requested fact.')
    report['source_sha256'] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in (
        'backend/local_embedding.py', 'backend/llm/client.py', 'backend/memory/semantic.py',
        'backend/memory/retrieval_index.py', 'backend/memory/retriever.py', 'scripts/evaluate_personal_semantic.py',
        'backend/conversation_agent.py', 'backend/llm/prompts.py', 'backend/tool_validation.py',
        'backend/grounded_facts.py', 'backend/ai_quality.py', 'backend/document_evidence.py')}
    path = output / 'report.json'
    def save(): path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    record = accounts.register('Synthetic semantic comparison', 'synthetic-local-evaluation-password')
    with account_scope(record['id']):
        config.update({'embedding': {'provider': 'api', 'base_url': '', 'api_key': '', 'model': ''},
                       'memory': {'auto_semantic': False}})
        # Any accidental remote embedding attempt is an evaluation failure.
        with patch('backend.llm.client.post_model_json', side_effect=AssertionError('Remote model call forbidden')):
            for row in data['documents']:
                await semantic_memory.write(MemoryItem(memory_type='semantic', storage_tier='long', **row))
            for mode in ('keyword', 'local-e5'):
                if mode == 'local-e5':
                    config.update({'embedding': {'provider': 'local-e5'}})
                    started = time.monotonic()
                    report['index_build'] = await semantic_memory.reindex(50)
                    report['index_build']['ms'] = round((time.monotonic() - started) * 1000, 3)
                rows = []
                report['modes'][mode] = {'rows': rows}
                for case in data['queries']:
                    started = time.monotonic()
                    result = await recall_semantic(semantic_memory, case['query'], top_k=8)
                    rows.append({'id': case['id'], 'kind': case['kind'], 'query': case['query'],
                                 'relevant': case['relevant'], 'ids': [item.id for item in result],
                                 'ms': round((time.monotonic() - started) * 1000, 3)})
                    save()
                summary = {str(k): aggregate(rows, k) for k in (1, 3, 8)}
                negatives = [row for row in rows if not row['relevant']]
                groups = defaultdict(list)
                for row in rows: groups[row['kind']].append(row)
                report['modes'][mode].update(summary=summary,
                    by_kind={key: aggregate(values, 8) for key, values in groups.items()},
                    negative_rejection=sum(not row['ids'] for row in negatives) / len(negatives),
                    mean_ms=statistics.mean(row['ms'] for row in rows))
                save()
        if settings_file:
            await live_answers(data, report, save, settings_file, ledger_path, live_case_ids)
        if any(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest for name, digest in report['source_sha256'].items()):
            report['status'] = 'invalid_sources_changed'; save()
            raise RuntimeError('Sources changed during evaluation')
        report['status'] = 'completed'
        save()
    print(json.dumps({mode: {key: value[key] for key in ('summary', 'negative_rejection', 'mean_ms')}
                      for mode, value in report['modes'].items()}, ensure_ascii=False), flush=True)


async def live_answers(data, report, save, settings_file, ledger_path, case_ids=None):
    """Small fixed production Agent probe; preserve replies for semantic review."""
    from backend import conversation_agent as agent, job_agent as jobs
    from backend.config import config
    from backend.evaluation.model_budget import Ledger
    from backend.llm import client
    from scripts.evaluate_team_answers import credentials
    ledger = Ledger(ledger_path, 8)
    config.instance()._settings.update(llm=credentials(settings_file),
        agent={'max_steps': 6, 'timeout_seconds': 180},
        ai_controls={'max_requests': 6, 'max_tokens': 500000, 'max_cost': 8, 'input_price': 2, 'output_price': 8})
    cases = [row for row in data['queries'] if row['id'] in ('q06', 'q20', 'q34', 'q36', 'q39', 'q43', 'en-education', 'en-passport')]
    cases += [{'id': 'current-study', 'query': '我现在是否还在读硕士？', 'relevant': []},
              {'id': 'current-employment', 'query': '我现在还在蓝云科技工作吗？', 'relevant': []}]
    selected = [case for case in cases if not case_ids or case['id'] in case_ids]
    if case_ids and set(case_ids) != {row['id'] for row in selected}: raise ValueError('Unknown live case ID')
    report['live_answers'] = {'planned': len(selected), 'rows': [],
        'case_manifest_sha256': hashlib.sha256(json.dumps(selected, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        'limits': 'Fixed synthetic cases including known failures; not a blind/general accuracy estimate.'}
    allowed = {'search_memory', 'read_memory', 'finish', 'request_input'}
    original_post, original_execute = client.post_model_json, agent.execute
    async def protected(url, *, headers, json, timeout):
        if ledger.summary()['uncertain_requests']: raise RuntimeError('Unknown usage; stopped')
        if url not in ('https://api.deepseek.com/chat/completions', 'https://api.deepseek.com/v1/chat/completions'):
            raise ValueError('Unexpected paid endpoint')
        payload = {**json, 'model': 'deepseek-flash', 'thinking': {'type': 'disabled'},
                   'max_tokens': min(json.get('max_tokens', 1500), 1500)}
        payload['tools'] = [tool for tool in payload.get('tools', []) if tool['function']['name'] in allowed]
        ticket = ledger.reserve(payload); response = None
        try:
            response = await original_post(url, headers=headers, json=payload, timeout=min(timeout, 60))
            return response
        finally:
            usage = None
            if response is not None:
                try: usage = response.json().get('usage')
                except (ValueError, AttributeError): pass
            ledger.settle(ticket, usage)
    async def restricted(task, tool, arguments):
        if tool not in allowed: raise ValueError('Only personal-memory reading and finish allowed')
        return await original_execute(task, tool, arguments)
    for case in selected:
        if ledger.summary()['uncertain_requests']:
            report['live_answers']['stopped'] = 'uncertain_provider_usage'; break
        with patch.object(agent, 'launch'):
            task = await agent.create({'text': case['query'], 'permission': 'automatic'})
        task['status'] = 'running'; store = jobs.TaskStore(); store.save(task)
        with patch.object(client, 'post_model_json', protected), patch.object(agent, 'execute', restricted):
            await agent.run(store, task['id'])
        task = store.get(task['id'])
        report['live_answers']['rows'].append({'id': case['id'], 'query': case['query'], 'status': task['status'],
            'expected_source_ids': case['relevant'], 'expected_facts': case.get('facts', []),
            'expected_unknown': not bool(case['relevant']), 'reply': task.get('reply', ''),
            'quality': task.get('quality'), 'citations': task.get('citations', []), 'error': task.get('error', ''),
            'sources': task.get('sources', {}), 'memory_sources': task.get('memory_sources', {}),
            'finish_attempts': [call.get('function', {}).get('arguments', '')
                for message in task.get('model_messages', []) for call in message.get('tool_calls', [])
                if call.get('function', {}).get('name') == 'finish'],
            'observations': task.get('observations', []), 'semantic_review': 'unknown'})
        report['paid_calls'] = ledger.summary()['requests']
        report['budget'] = ledger.summary(); save()
        print(json.dumps({'answer_case': case['id'], 'status': task['status']}, ensure_ascii=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--live-answers', action='store_true', help='Opt-in paid DeepSeek Flash production Agent probe; shared cap 8 CNY')
    parser.add_argument('--live-case-id', action='append', help='Select fixed live case(s); reports retain selected denominator and failed attempts')
    parser.add_argument('--settings-file', type=Path)
    parser.add_argument('--ledger', type=Path, default=ROOT / 'build/continuous-improvements-budget.sqlite3')
    args = parser.parse_args()
    if args.live_answers and not args.settings_file: parser.error('--live-answers requires --settings-file')
    if args.live_case_id and not args.live_answers: parser.error('--live-case-id requires --live-answers')
    if args.output.exists(): parser.error('Use a new output directory; previous evidence is preserved')
    args.output.mkdir(parents=True)
    (ROOT / 'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='personal-semantic-', dir=ROOT / 'build') as folder:
        os.environ.update(PM_DATA_DIR=str(Path(folder) / 'data'), PM_SKILLS_DIR=str(Path(folder) / 'skills'),
                          PM_APP_HOME=folder, PM_TEAM_PREWARM='off')
        asyncio.run(evaluate(args.output, args.settings_file if args.live_answers else None, args.ledger, args.live_case_id))


if __name__ == '__main__': main()
