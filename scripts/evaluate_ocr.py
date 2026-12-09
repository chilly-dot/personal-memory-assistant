"""One synthetic JPEG -> archive draft using production OCR; paid calls require --live."""
import argparse
import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def evaluate(args):
    from PIL import Image, ImageDraw, ImageFont
    from fastapi import UploadFile
    from backend import accounts, ocr, ai_governance
    from backend.api import importer
    from backend.config import config
    from backend.runtime_paths import account_scope
    from backend.llm import client, transport
    from backend.evaluation.model_budget import Ledger
    from evaluate_team_answers import credentials

    report = {'synthetic_only': True, 'live': args.live, 'model': 'deepseek-flash',
              'expected_field_match': None, 'status': 'planned_only',
              'limits': 'Single synthetic image; field matching is not a general OCR or semantic accuracy score.'}
    if not args.live:
        return report
    cfg = credentials(args.settings_file)
    ledger = Ledger(args.ledger, args.budget_cny)
    before = ledger.summary()
    original = transport.post_model_json

    async def protected(url, *, headers, json, timeout):
        if ledger.summary()['uncertain_requests']:
            raise RuntimeError('Uncertain usage; no more calls allowed')
        if url != 'https://api.deepseek.com/v1/chat/completions':
            raise ValueError('Unexpected model endpoint')
        # Validate the production request without rewriting away integration bugs.
        payload = json
        if not isinstance(payload.get('max_tokens'), int) or not 1 <= payload['max_tokens'] <= 500:
            raise ValueError('OCR evaluation requires a bounded production request')
        ticket = ledger.reserve(payload)
        response = None
        try:
            response = await original(url, headers=headers, json=payload, timeout=min(timeout, 60))
            return response
        finally:
            usage = None
            if response is not None:
                try: usage = response.json().get('usage')
                except (ValueError, AttributeError): pass
            ledger.settle(ticket, usage)

    image = Image.new('RGB', (720, 320), 'white')
    draw = ImageDraw.Draw(image)
    font_path = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/arial.ttf'
    font = ImageFont.truetype(str(font_path), 28) if font_path.is_file() else ImageFont.load_default(size=28)
    draw.multiline_text((24, 24), 'SYNTHETIC CERTIFICATE\nProject: Atlas\nReimbursement cap: 480 CNY\nDeadline: 2026-12-10 18:00', fill='black', font=font, spacing=18)
    stream = io.BytesIO()
    image.save(stream, format='JPEG')
    fixture_path = args.output.with_suffix('.jpg')
    with fixture_path.open('xb') as fixture:
        fixture.write(stream.getvalue())
    report['fixture_file'] = fixture_path.name
    report['production_request_unchanged'] = True
    report['fixture_sha256'] = hashlib.sha256(stream.getvalue()).hexdigest()
    report['source_sha256'] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                               for name in ('backend/ocr.py', 'backend/api/importer.py', 'backend/llm/transport.py')}
    record = accounts.register('Synthetic OCR evaluation', 'synthetic-ocr-password')
    try:
        with account_scope(record['id']):
            instance = config.instance()
            instance.maybe_reload()
            instance._settings.update(llm=cfg, embedding={},
                vision={'use_llm_credentials': True, 'model': 'deepseek-flash'},
                ai_controls={**ai_governance.AIControls().model_dump(), 'max_requests': 2})
            with patch.object(ocr, 'post_model_json', protected), patch.object(client, 'post_model_json', protected):
                result = await importer.import_files([UploadFile(filename='synthetic-certificate.jpg', file=io.BytesIO(stream.getvalue()))])
            draft = result['drafts'][0] if result['drafts'] else {}
            text = json.dumps({key: draft.get(key) for key in ('title', 'text', 'event_time')}, ensure_ascii=False)
            report.update(status='executed', expected_field_match=all(value in text for value in ('Atlas', '480', '2026', '12', '10', '18:00')),
                          draft={key: draft.get(key) for key in ('title', 'text', 'event_time', 'category')},
                          warnings=result.get('warnings', []), original_preserved=bool(draft.get('attachments')))
    except Exception as error:
        report.update(status='failed', error_type=type(error).__name__)
    report['budget'] = ledger.summary()
    report['run_usage'] = {key: report['budget'][key] - before[key]
                           for key in ('requests', 'conservative_cost_cny', 'prompt_tokens', 'completion_tokens')}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--settings-file', type=Path)
    parser.add_argument('--ledger', type=Path, default=ROOT / 'build/ocr-evaluation-budget.sqlite3')
    parser.add_argument('--budget-cny', type=float, default=1)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not 0 < args.budget_cny <= 8: parser.error('Budget must be within 8 CNY')
    if args.live and not args.settings_file: parser.error('--settings-file is required with --live')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the output path before spending; never overwrite earlier evidence.
    with args.output.open('x', encoding='utf-8') as output:
        try:
            with tempfile.TemporaryDirectory(prefix='ocr-eval-', dir=ROOT / 'build') as folder:
                os.environ.update(PM_DATA_DIR=str(Path(folder) / 'data'), PM_SKILLS_DIR=str(Path(folder) / 'skills'),
                                  PM_APP_HOME=folder, PM_TEAM_PREWARM='off')
                report = asyncio.run(evaluate(args))
        except Exception as error:
            report = {'status': 'failed', 'error_type': type(error).__name__, 'live': args.live}
        json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps({key: report.get(key) for key in ('status', 'expected_field_match', 'run_usage')}, ensure_ascii=False))
    if args.live and report.get('expected_field_match') is not True: raise SystemExit(1)


if __name__ == '__main__': main()
