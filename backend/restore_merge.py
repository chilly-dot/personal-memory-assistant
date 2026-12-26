"""Non-destructive merge shared by backups. Reports never include record contents."""


def _content(row, category):
    data = dict(row)
    data.pop('revision', None)
    if category == 'memory':
        data.pop('vector_id', None)
    if category == 'todos':
        data.setdefault('reference_memory_ids', [])
    return data


def new_rows(current, incoming, category, result):
    by_id = {row['id']: row for row in current}
    sources = {row['source_id'] for row in current if row.get('source_id') is not None} if category == 'todos' else set()
    fresh = []
    seen = set()
    for row in incoming:
        identity = row['id']
        if identity in seen:
            raise ValueError('备份内记录 ID 重复')
        seen.add(identity)
        previous = by_id.get(identity)
        source = row.get('source_id') if category == 'todos' else None
        if previous is None and source not in sources:
            fresh.append(row)
            if source is not None:
                sources.add(source)
            continue
        equal = previous is not None and _content(previous, category) == _content(row, category)
        counts = result.setdefault('duplicates' if equal else 'conflicts', {})
        counts[category] = counts.get(category, 0) + 1
    return fresh
