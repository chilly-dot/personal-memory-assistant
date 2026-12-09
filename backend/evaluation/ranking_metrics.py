"""Graded retrieval metrics, independent of production retrieval and qrel generation."""
from __future__ import annotations

import math
from collections import defaultdict


KS = (1, 3, 5, 10, 20, 50)


def unique(ids):
    return list(dict.fromkeys(ids))


def reciprocal_rank(ids, grades, threshold=1):
    return next((1 / (i + 1) for i, key in enumerate(unique(ids))
                 if grades.get(key, 0) >= threshold), 0.0)


def score(ids, grades, k, threshold=1):
    """Missing positions count against P@K. Empty gold is not a failed positive.

    NDCG uses exponential gain 2**grade-1; threshold=2 is a supplementary strict
    evaluation and sets partial grades to zero. Duplicate IDs never earn credit twice.
    """
    relevant = {key for key, grade in grades.items() if grade >= threshold}
    if not relevant:
        return None
    ranked = unique(ids)[:k]
    hits = sum(key in relevant for key in ranked)
    gains = [2 ** grade - 1 for grade in sorted(
        (g for g in grades.values() if g >= threshold), reverse=True)[:k]]
    ideal = sum(gain / math.log2(i + 2) for i, gain in enumerate(gains))
    actual = sum((2 ** grades.get(key, 0) - 1) / math.log2(i + 2)
                 for i, key in enumerate(ranked) if grades.get(key, 0) >= threshold)
    return {
        'precision': hits / k, 'recall': hits / len(relevant), 'hit': float(hits > 0),
        'mrr_at_k': reciprocal_rank(ranked, grades, threshold),
        'ndcg': actual / ideal if ideal else 0.0,
        'precision_ceiling': min(k, len(relevant)) / k,
        'precision_ceiling_attainment': hits / min(k, len(relevant)),
        'gold_count': len(relevant), 'hits': hits,
    }


def need_group(count):
    return '1' if count == 1 else '2-3' if count <= 3 else '4+'


def bootstrap(rows, fields, *, seed=20261025, samples=1000):
    """Percentile cluster bootstrap: keep paraphrases of an anchor together.

    Fixed synthetic anchors are not independent users; these intervals describe
    within-benchmark variation, not population/model-provider uncertainty.
    """
    import numpy as np
    groups = defaultdict(list)
    for row in rows:
        groups[row['cluster']].append(row)
    if not groups:
        return {}
    buckets = list(groups.values())
    sums = np.asarray([[sum(row[f] for row in part) for f in fields] for part in buckets])
    counts = np.asarray([len(part) for part in buckets])
    draws = np.random.default_rng(seed).integers(0, len(buckets), size=(samples, len(buckets)))
    values = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)[:, None]
    return {f: {'low': float(np.percentile(values[:, i], 2.5)),
                'high': float(np.percentile(values[:, i], 97.5)),
                'clusters': len(groups), 'resamples': samples} for i, f in enumerate(fields)}
