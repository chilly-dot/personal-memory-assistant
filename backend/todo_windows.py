"""Conservative, read-only compatibility for ranges in existing todo text.

Only an explicit range ending at the stored deadline belongs to this todo;
unrelated exam/registration dates in notes must never advance its reminder.
"""
import re
from datetime import datetime

DATE = (r'(?:(\d{4})[-/.年])?(\d{1,2})[-/.月](\d{1,2})日?'
        r'(?:[ T]*(\d{1,2})[:：](\d{2})(?:[:：](\d{2}))?)?')
RANGE = re.compile(r'(?<![\d年/月.])' + DATE + r'\s*(?:—+|–|～|~|至|到|－|-)\s*' + DATE + r'(?!\d)')


def todo_window(item):
    """Return (start, end) as minute ISO strings, or None if uncertain.

    Existing data stays untouched. Repeats remain governed by occurrence rules.
    Full dates in notes take precedence over abbreviated dates in a title.
    """
    if not item.due_at or item.repeat != 'none':
        return None
    due = datetime.fromisoformat(item.due_at)
    for text in (item.notes, item.title):
        text = re.sub(r'(?<=\d)[ \t]+(?=[年月日])|(?<=[年月日])[ \t]+(?=\d)', '', text)
        candidates = set()
        for match in RANGE.finditer(text):
            sy, sm, sd, sh, si, ss, ey, em, ed, eh, ei, es = match.groups()
            try:
                end = datetime(int(ey or due.year), int(em), int(ed), int(eh or 0), int(ei or 0), int(es or 0))
                if end.date() != due.date() or (eh and 'T' in item.due_at and end.replace(second=0) != due):
                    continue
                year = int(sy or end.year)
                if not sy and (int(sm), int(sd)) > (end.month, end.day):
                    year -= 1
                start = datetime(year, int(sm), int(sd), int(sh or 0), int(si or 0), int(ss or 0))
                if start > (due if 'T' in item.due_at else end.replace(hour=23, minute=59, second=59)):
                    continue
                candidates.add(start.isoformat(timespec='minutes'))
            except (ValueError, OverflowError):
                continue
        if candidates:
            return (next(iter(candidates)), item.due_at) if len(candidates) == 1 else None
    return None
