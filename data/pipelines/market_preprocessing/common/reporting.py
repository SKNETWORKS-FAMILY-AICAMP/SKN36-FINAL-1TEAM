"""Korean reports common to every run. Every number is computed from the run.

Judgements about screens, models or permissions are not made here.
"""

import csv
from collections import Counter
from pathlib import Path

from .manifest import json_write
from .normalization import COUNTRIES, PRODUCT_NAMES
from .quality import load_rows
from .readers import json_data

PACKAGE = Path(__file__).resolve().parents[1]
REPORT_FOLDER = "자동보고서"
CHANGE_FIELDS = ["rows_before", "rows_after", "added", "removed", "edited"]
REASON_NAMES = {
    "out_of_scope_cleanser": "클렌저라 서비스 범위 밖",
    "category_not_in_service_types": "세럼·토너·크림이 아닌 카테고리",
    "empty_text": "본문이 비어 있음",
    "short_text_review": "본문이 3자 미만",
    "pii_review": "개인정보로 의심되는 값 포함",
    "moisturizer_subtype_unresolved": "크림인지 로션·젤인지 제목으로 알 수 없음",
    "other_product_form": "마스크·미스트·선크림 등 다른 제형",
    "body_product": "몸 전용(바디·겨드랑이·두피 등) 제품",
    "category_only": "카테고리만 맞고 제목에 유형이 없음",
    "category_title_conflict": "카테고리와 제목이 다름",
    "multiple_type_words": "제목에 유형이 둘 이상",
    "multi_item_listing": "세트·샘플 상품",
    "type_differs_across_snapshots": "수집 시점마다 유형 판정이 다름",
    "country_out_of_scope": "서비스 대상 14개국이 아님(한국)",
    "market_type_scope_excluded": "목업의 클렌저 시장",
    "scope_or_total_row": "대상국이 아니거나 합계 행",
    "ambiguous_product_type": "제품유형을 정할 수 없음",
    "mixed_set_sample_or_other": "세트·샘플 등 섞인 상품",
    "title_category_conflict": "카테고리와 제목이 다름",
    "unresolved_product_link": "상품과 연결되지 않은 시험 리뷰",
    "invalid_required_value": "필수 값 오류",
    "manufacturer_review_conflict": "같은 업체·같은 확인일인데 확인 내용이 다름",
    "not_manufacturing_registration": "제조업 등록이 아님",
    "official_id_conflict": "같은 공식 번호에 값이 다름",
    "country_out_of_scope_or_global_total": "대상국이 아니거나 세계 합계",
    "invalid_price": "가격 표시를 해석할 수 없음",
    "price_range_listing": "옵션에 따라 가격이 범위로 표시됨",
    "snapshot_conflict": "같은 상품·같은 달인데 판매수량·유형·통화가 다름",
    "invalid_number": "숫자 형식 오류",
    "month_unknown": "관측 월을 알 수 없는 상품 파일",
    "invalid_product_id": "상품 ID 형식 오류",
}


def markdown_table(headers, rows):
    lines = [headers, ["---"] * len(headers), *rows]
    clean = [[str(v).replace("|", "/").replace("\n", " ") for v in line] for line in lines]
    return "".join("| " + " | ".join(line) + " |\n" for line in clean)


def catalog():
    return json_data(PACKAGE / "config" / "table_catalog.json")


def all_rows(run):
    return {name: load_rows(run.output, name) for name in run.tables}


def share(part, whole):
    return f"{100 * part / whole:.1f}%" if whole else "-"


def reason_name(reason):
    return REASON_NAMES.get(reason, reason)


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def product_coverage_report(run, data):
    """All 42 groups. An empty group means no sample, not an absent market."""
    products, prices = (
        Counter((r["country"], r["product_type"]) for r in data.get(name, []))
        for name in ("fastmoss_products_staging", "price_observations_staging")
    )
    rows = [
        {
            "country": c["iso2"],
            "product_type_candidate": kind,
            "product_months": products[c["iso2"], kind],
            "single_price_listings": prices[c["iso2"], kind],
        }
        for c in COUNTRIES
        for kind in PRODUCT_NAMES
    ]
    write_csv(run.output / REPORT_FOLDER / "02_상품확보현황.csv", rows)
    out = "# 국가 × 제품유형별 상품 확보 현황\n\n"
    out += "제목과 카테고리가 같은 유형을 가리킨 상품만 센다. 유형은 사람이 확인하지 않은 후보다. "
    out += "0은 표본이 없다는 뜻이고 수요가 없다는 뜻이 아니다.\n\n"
    return out + markdown_table(
        ["국가", "유형", "상품(월 단위)", "단일 가격 상품"],
        [
            [r["country"], PRODUCT_NAMES[r["product_type_candidate"]], *list(r.values())[2:]]
            for r in rows
        ],
    )


def dictionary_report(run, data):
    e, info = run.evidence, catalog()
    out = "# 데이터 사전\n\n확정된 ERD가 아니라 합의용 초안이다.\n\n"
    out += f"- 데이터 버전: `{e.get('data_version')}` (입력·코드·확인 근거의 해시)\n"
    out += f"- 전처리 실행 ID: `{run.output.name}` (적재할 때 모든 행에 `run_id`로 붙인다)\n"
    out += "- 원본 파일은 `source_id`로 `inventory.csv`에서 찾는다.\n"
    out += "- 모르는 값은 NULL이며 0으로 채우지 않는다. 숫자 문자열은 NUMERIC으로 적재한다.\n"
    out += "- 필수와 NULL 금지는 PK에만 표시했다. 나머지는 DB 담당자와 정한다.\n\n"
    out += "## 표 목록\n\n" + markdown_table(
        ["테이블명 후보", "내용", "행 수", "스키마", "상태"],
        [
            [f"`{n}`", info[n]["label"], f"{m['rows']:,}", info[n]["schema"], info[n]["status"]]
            for n, m in run.tables.items()
        ],
    )
    for name, meta in run.tables.items():
        spec, rows = info[name], data[name]
        out += f"\n## {name}\n\n{spec['label']}\n\n"
        key = ", ".join(meta["primary_key_candidate"])
        foreign = {**meta["foreign_key_candidates"], **spec["foreign_keys"]}
        out += markdown_table(
            ["항목", "내용"],
            [
                ["PK 후보 / UNIQUE", key],
                ["FK 후보", "; ".join(f"{k} → {v}" for k, v in foreign.items()) or "없음"],
                ["원본 출처", spec["source"]],
                ["관측 기준일", spec["observed_basis"]],
                ["수집일", spec["collected"]],
                ["화면 활용처", spec["screen"]],
                ["ML/RAG/에이전트", spec["ai_use"]],
                ["적재 가능 여부", f"{spec['status']} — {spec['load']}"],
                ["미해결 사항", spec["open_items"]],
            ],
        )
        out += "\n" + markdown_table(
            ["컬럼", "설명", "타입", "필수", "NULL 허용", "현재 NULL 수", "단위"],
            [
                [
                    f"`{c['column']}`",
                    c["description"],
                    c["type"],
                    "필수" if c["required"] else "선택",
                    "예" if c["nullable"] else "아니오",
                    sum(r.get(c["column"]) is None for r in rows),
                    c["unit"],
                ]
                for c in meta["columns"]
            ],
        )
    return out


def schema_report(run, data):
    info = catalog()
    relations = [
        {"from": f"{name}.{column}", "to": target}
        for name in run.tables
        for column, target in info[name]["foreign_keys"].items()
    ]
    json_write(
        run.output / REPORT_FOLDER / "11_스키마_관계초안.json",
        {
            "status": "DRAFT; not DDL, not a migration, not an approved ERD",
            "schemas": {n: info[n]["schema"] for n in run.tables},
            "tables": run.tables,
            "relations": relations,
        },
    )
    out = "# DB 스키마 및 관계 초안\n\n마이그레이션을 만들거나 실행하지 않았다. "
    out += "합의 전에는 확정 스키마가 아니다.\n\n## 스키마 분리안\n\n"
    out += "- `staging`: 실제 관측 자료. 승인된 행만 서비스 표로 옮긴다.\n"
    out += "- `mock`: 목업 전용. 서비스 분석 계정에는 읽기 권한을 주지 않는다.\n"
    out += "- `audit`: 원본 추적·비교·확인 기록.\n"
    out += "- 목업 표는 `CHECK (is_mock)`로 막고, 두 스키마를 합치는 VIEW를 만들지 않는다.\n\n"
    out += "## 관계\n\n```mermaid\nerDiagram\n"
    out += "  consumer_products_reference ||--o{ consumer_review_product_links : product_ref\n"
    out += "  consumer_review_metadata ||--|| consumer_review_product_links : review_key\n"
    out += "  country ||--o{ event_country : country_code\n"
    out += "  platform ||--o{ event_platform : platform_code\n"
    out += "  marketing_calendar_events ||--o{ event_country : event_id\n"
    out += "  marketing_calendar_events ||--o{ event_platform : event_id\n"
    out += "  calendar_source_observations ||--o{ marketing_calendar_events : observation_id\n"
    out += "  radar_mock_markets ||--o{ radar_mock_scenarios : market_ref\n"
    out += "  radar_mock_scenarios ||--o{ radar_mock_weeks : scenario_ref\n```\n\n"
    out += (
        "`country`, `platform`, `event_country`, `event_platform`은 제안이며 아직 만들지 않았다. "
    )
    out += "지금은 `countries`, `platforms`가 JSON 목록이다.\n\n## FK 후보\n\n"
    out += markdown_table(["컬럼", "참조 표"], [[r["from"], r["to"]] for r in relations])
    out += "\n## PK 후보\n\n"
    return out + markdown_table(
        ["표", "스키마", "PK 후보"],
        [
            [n, info[n]["schema"], ", ".join(m["primary_key_candidate"])]
            for n, m in run.tables.items()
        ],
    )


def quality_text(run, data):
    base, extra = run.evidence["quality"], run.evidence["extended_quality"]
    integrity = run.evidence["source_integrity"]
    out = "# 데이터 품질 검증 결과\n\n" + markdown_table(
        ["검사", "통과", "전체"],
        [
            ["표 구조·키·타입·개인정보 필드", base["passed"], base["total"]],
            ["표 사이 규칙·이전 결과와 비교", extra["passed"], extra["total"]],
            [
                "원본 파일 실행 전후 해시",
                integrity["checked"] - len(integrity["changed"]),
                integrity["checked"],
            ],
        ],
    )
    failed = [c["check"] for c in base["checks"] + extra["checks"] if not c["pass"]]
    out += f"\n실패한 검사: {', '.join(failed) or '없음'}\n\n## 표 사이 규칙\n\n"
    out += markdown_table(
        ["검사", "결과"],
        [[c["check"], "PASS" if c["pass"] else "FAIL"] for c in extra["checks"]],
    )
    if extra["previous_dataset_regression"]:
        out += "\n## 이전 결과와 비교\n\n"
        out += markdown_table(
            [
                "데이터셋",
                "파일 바이트",
                "변경 예고",
                "이전 행",
                "현재 행",
                "추가",
                "삭제",
                "값 변경",
            ],
            [
                [
                    r["dataset"],
                    "동일" if r["equal"] else "다름",
                    "예" if r["change_expected"] else "아니오",
                    *[r.get(k, "-") for k in CHANGE_FIELDS],
                ]
                for r in extra["previous_dataset_regression"]
            ],
        )
    checks = run.evidence.get("unit_confirmations") or {}
    if checks.get("type_total_vs_country_table"):
        out += "\n## 시장규모 단위 대조\n\n유형별 합계를 주요국 표의 값으로 나눈 배율이다. "
        out += "1,000 안팎이면 두 표의 단위가 1,000배 다르다는 뜻이다.\n\n"
        out += markdown_table(
            ["국가", "연도", "배율", "반올림 후 일치"],
            [
                [
                    r["country"],
                    r["year"],
                    r["ratio"],
                    "예" if r["equal_after_rounding"] else "아니오",
                ]
                for r in checks["type_total_vs_country_table"]
            ],
        )
        out += "\n모든 연도 값이 똑같은 항목(원본 확인 필요):\n\n" + markdown_table(
            ["국가", "항목", "값"],
            [
                [r["country"], " = ".join(r["scopes"]), ", ".join(r["values"])]
                for r in checks["identical_series"]
            ],
        )
    return out


def accounting_report(run, data):
    out = "# 전처리 전후 행 수 비교\n\n입력 = 중복 + 범위 제외 + 검토 필요 + 정제. "
    out += "어긋나면 실행이 실패한다.\n\n"
    fields = ["input", "duplicates", "excluded", "review", "clean", "aggregate"]
    out += markdown_table(
        ["데이터", "입력", "중복", "범위 제외", "검토 필요", "정제", "집계·파생"],
        [[n, *[f"{s[f]:,}" for f in fields]] for n, s in run.accounting.items()],
    )
    out += "\n- 캘린더 입력은 CSV 행 수가 아니라 쇼핑몰별 표의 행×5개년과 펼친 표 행의 합이다.\n"
    return out + "- 정제는 구조 검사를 통과했다는 뜻이고, 서비스 사용 승인은 아니다.\n"


def rejection_report(run, data):
    counts = Counter((r["dataset"], r["reason"]) for r in run.quarantine)
    out = "# 제외 및 보류 데이터 사유\n\n원본은 지우지 않았다. 위치는 `quarantine.json`의 "
    out += "파일 ID와 행 번호로 찾는다. 리뷰 본문이나 개인정보는 적지 않는다.\n\n"
    return out + markdown_table(
        ["데이터", "사유", "코드", "건수"],
        [[d, reason_name(r), f"`{r}`", f"{n:,}"] for (d, r), n in sorted(counts.items())],
    )


def manifest_report(run, data):
    out = "# 데이터 출처 및 버전 manifest\n\n"
    out += f"- 실행 ID: `{run.output.name}`\n- 데이터 버전: `{run.evidence.get('data_version')}`\n"
    out += (
        f"- 처리 시각(UTC): {run.started}\n- 확인한 파일: {len(run.inventory):,}개\n\n## 입력\n\n"
    )
    out += markdown_table(
        ["순서", "입력", "파일 수"],
        [
            [i, root.name, sum(r["input_index"] == i for r in run.inventory)]
            for i, root in enumerate(run.roots)
        ],
    )
    out += "\n## 결과 파일\n\n"
    return out + markdown_table(
        ["표", "행 수", "SHA-256"],
        [[n, f"{m['rows']:,}", f"`{m['sha256']}`"] for n, m in run.tables.items()],
    )
