"""관세청 적재로 무엇이 달라졌는지 센다. ML 담당이 다시 예측할지 판단할 때 본다.

예측을 실행하지 않고 input_sha256 도 만들지 않는다. 둘 다 ML 모듈의 일이다.
규칙은 docs/architecture/integrated-erd/23-export-forecast-contract.md 에 있다.
"""

from data.pipelines.market_preprocessing.common.normalization import COUNTRIES, POLICY

from .collectors.customs import shift

ML_MONTHS = 3  # MA3 가 실제로 쓰는 달. 계약 문서의 "읽기"와 같다
MARKETS = {c["iso2"] for c in COUNTRIES}
ROUNDED = "thousand_usd_tonne"
# 천 달러·톤(소수 1자리)으로 반올림된 CSV 값이 참값과 다를 수 있는 폭
USD_ROUNDING, KG_ROUNDING = 500, 50


def snapshot(conn):
    """{(국가, 월): (수출 달러, 수출 kg, 수입 달러, 수입 kg, 단위, 적재 실행)}"""
    rows = conn.execute(
        "SELECT partner_country_code, to_char(trade_month, 'YYYY-MM'), export_usd, export_kg, "
        "import_usd, import_kg, source_unit, load_run_id FROM trade_monthly "
        "WHERE reporter_country_code = 'KR' AND hs_code = %s",
        (POLICY["customs_hs"],),
    ).fetchall()
    return {row[:2]: row[2:] for row in rows}


def only_precision(old, new):
    """반올림된 CSV 값이 같은 실적의 정확한 API 값으로 바뀐 것인지. 관세청의 정정이 아니다."""
    limits = (USD_ROUNDING, KG_ROUNDING, USD_ROUNDING, KG_ROUNDING)
    return old[4] == ROUNDED != new[4] and all(
        abs(a - b) <= limit for a, b, limit in zip(old[:4], new[:4], limits, strict=True)
    )


def window(values):
    """기준월(가장 최근 달)을 포함한 최근 3개월."""
    base = max((month for _, month in values), default=None)
    return [shift(base, n) for n in range(1 - ML_MONTHS, 1)] if base else []


def ml_input(values):
    """지금 DB 에 있는 ML 입력의 상태."""
    months = window(values)
    rows = [values[key] for c in MARKETS for m in months if (key := (c, m)) in values]
    expected = len(MARKETS) * ML_MONTHS
    return {
        "base_month": months[-1] if months else None,
        "months": months,
        "rows": len(rows),
        "ready": len(rows) == expected and all(row[0] > 0 for row in rows),
        "row_load_run_ids": sorted({row[5] for row in rows}),
    }


def summarize(before, after, read):
    """적재 전후를 비교한다. read 는 이번에 읽은 실적 행 수다."""
    new = {key for key in after if key not in before}
    changed = {key for key in before if key in after and before[key][:5] != after[key][:5]}
    precision = {key for key in changed if only_precision(before[key], after[key])}
    revised = changed - precision
    months = set(window(after))

    def affects(keys):
        """ML 입력 기간의 수출 금액이 달라졌는지. 수입이나 중량만 바뀌면 입력은 그대로다."""
        return any(k[1] in months and (k in new or before[k][0] != after[k][0]) for k in keys)

    kinds = {"new_month": new, "correction": revised, "precision": precision}
    events = [kind for kind, keys in kinds.items() if affects(keys)]
    return {
        "new": len(new),
        "revised": len(revised),
        "precision": len(precision),
        "unchanged": read - len(new) - len(changed),
        "revised_rows": [f"{country} {month}" for country, month in sorted(revised)],
        "previous_base_month": max((month for _, month in before), default=None),
        "ml_input": ml_input(after) | {"changed": bool(events), "events": events},
    }


def tracked(load, found):
    """적재와 같은 트랜잭션에서 비교해 found 에 담는다."""

    def wrapped(context, cur, run_id):
        before = snapshot(cur)
        read, changes = load(context, cur, run_id)
        found.clear()
        found.update(summarize(before, snapshot(cur), read))
        return read, changes

    return wrapped


def input_load_run_id(conn):
    """계약의 input_load_run_id: 가장 최근에 성공한 관세청 적재."""
    return conn.execute(
        "SELECT max(pipeline_run_id) FROM pipeline_run "
        "WHERE dataset_code = 'customs' AND stage = 'load' AND status = 'success'"
    ).fetchone()[0]
