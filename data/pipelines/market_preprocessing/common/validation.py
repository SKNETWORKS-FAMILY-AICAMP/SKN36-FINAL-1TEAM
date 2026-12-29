from collections import defaultdict
from datetime import date
from decimal import Decimal


def deduplicate(rows: list[dict], keys: list[str], ignored=()):
    """Quarantine all conflicting variants; never select a first/last winner."""
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row.get(key) for key in keys)].append(row)
    kept, conflicts, duplicates = [], [], 0
    for group in groups.values():
        payloads = {
            tuple((k, str(v)) for k, v in sorted(row.items()) if k not in ignored) for row in group
        }
        if len(payloads) > 1:
            conflicts.extend(group)
        else:
            kept.append(group[0])
            duplicates += len(group) - 1
    return kept, conflicts, duplicates


def months_between(start: str, end: str) -> list[str]:
    first, last = date.fromisoformat(start + "-01"), date.fromisoformat(end + "-01")
    result = []
    while first <= last:
        result.append(first.strftime("%Y-%m"))
        first = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return result


def quantile(values: list[Decimal], p: Decimal) -> Decimal:
    ordered = sorted(values)
    index = (len(ordered) - 1) * p
    lo = int(index)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (index - lo)


def assert_accounting(stats: dict):
    assert stats["input"] == sum(stats[k] for k in ["duplicates", "excluded", "review", "clean"])
