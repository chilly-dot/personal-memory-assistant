"""Export or summarize human review of a frozen workflow report. No model calls."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.evaluation.semantic_review import template, summarize
from backend.evaluation.workflow_cases import dataset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--review', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding='utf-8'))
    value = (summarize(report, dataset(), json.loads(args.review.read_text(encoding='utf-8')))
             if args.review else template(report, dataset()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
    print('已写入 ' + str(args.output))


if __name__ == '__main__':
    main()
