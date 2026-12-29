"""Korean reports for the delivered reviews, calendar, radar mock and owner answers.

Every number is computed from the run. Judgements about screens or models are not made here.
"""

from collections import Counter, defaultdict
from pathlib import Path

from .normalization import COUNTRIES, PRODUCT_NAMES
from .reporting import (
    REPORT_FOLDER,
    accounting_report,
    all_rows,
    dictionary_report,
    manifest_report,
    markdown_table,
    product_coverage_report,
    quality_text,
    reason_name,
    rejection_report,
    schema_report,
    share,
    write_csv,
)

STATE_NAMES = {
    "OFFICIAL_RANGE_PAST": "공식 확인·종료된 행사",
    "OFFICIAL_RANGE_UPCOMING": "공식 확인·예정 행사",
    "OFFICIAL_START_ONLY_END_UNVERIFIED": "시작일만 공식 확인",
    "PRESS_DATES_MENTIONED_NOT_OFFICIAL": "출처 글에 날짜는 있으나 공식 확정 아님",
    "SOURCE_UNVERIFIED": "출처로 날짜를 확인하지 못함",
    "THIRD_PARTY_HOLIDAY_UNVERIFIED": "공휴일(라이브러리 계산값)",
    "THIRD_PARTY_HOLIDAY_ESTIMATED": "공휴일(라이브러리가 예상으로 표시)",
    "RECURRING_RULE_NOT_OFFICIAL": "매년 반복 규칙으로 계산",
    "ESTIMATED_NOT_CONFIRMED": "예상 일정",
    "CONFLICT_UNRESOLVED": "두 파일 날짜 충돌",
    "NOT_ANNOUNCED": "미발표(날짜 없음)",
    "NO_SOURCE_DATA": "원본에 자료 없음",
    "NOT_PARTICIPATING_CLAIM": "그해 미참여로 기록됨",
}


def intake_report(run, data):
    extra = [r for r in run.inventory if Path(r["path"]) in run.extension_files]
    groups = defaultdict(list)
    for row in extra:
        groups[row["input_index"]].append(row)
    seen = Counter(r["sha256"] for r in extra)
    out = "# 신규 원본 데이터 검수 보고서\n\n"
    out += "파일을 직접 열어 해시·형식·행 수를 확인했다. 원본은 읽기만 했다.\n\n## 전달 파일\n\n"
    out += markdown_table(
        ["전달 항목", "파일 수", "용량(바이트)", "읽기 실패", "기존 원본과 같은 파일"],
        [
            [
                run.roots[i].name,
                len(rows),
                f"{sum(r['bytes'] for r in rows):,}",
                sum(r["read_status"] != "PASS" for r in rows),
                sum(bool(r.get("copy_of_original_root")) for r in rows),
            ]
            for i, rows in sorted(groups.items())
        ],
    )
    out += f"\n신규 파일끼리 내용이 같은 묶음: {sum(n > 1 for n in seen.values())}개. "
    out += "파일별 경로·해시·상태는 `inventory.csv`에 있다.\n\n"
    out += "## 폴더별 파일\n\n"
    folders = Counter((r["input_index"], str(Path(r["relative_path"]).parent)) for r in extra)
    out += markdown_table(
        ["전달 항목", "하위 폴더", "파일 수"],
        [[run.roots[i].name, "(바로 아래)" if f == "." else f, n] for (i, f), n in folders.items()],
    )
    single = [r for r in extra if len(groups[r["input_index"]]) == 1]
    if single:
        out += "\n## 단일 파일 해시\n\n" + markdown_table(
            ["파일", "행 수", "SHA-256"],
            [[r["relative_path"], r["rows"] or "JSON 객체", f"`{r['sha256']}`"] for r in single],
        )
    if "review_corpus" in run.evidence:
        e = run.evidence["review_corpus"]
        out += "\n## 리뷰 원본의 구조\n\n" + markdown_table(
            ["파일 모양", "파일 수"], sorted(e["file_shapes"].items())
        )
        out += "\n리뷰 한 건에 실제로 있는 항목: "
        out += ", ".join(f"`{k}`" for k in sorted(e["column_presence"])) + ".\n\n"
        out += "작성자, 언어, 상품 URL 항목은 원본에 없다. 국가와 상품 ID는 리뷰를 감싼 "
        out += "요청 정보에 있다.\n"
    out += "\n## 수집일·관측일\n\n"
    out += "- 리뷰: 작성일은 모든 행에 있다. 수집 시각은 요청 기록이 남은 파일에만 있다.\n"
    out += "- 캘린더: 데이터 확인일 열이 두 파일 모두 없다. 이번 확인 시각을 따로 기록했다.\n"
    out += "- 목업: 관측 자료가 아니다. 날짜는 시연용 시점이다.\n"
    return out


def link_report(run, data):
    links, products = data["consumer_review_product_links"], data["consumer_products_reference"]
    e = run.evidence["review_corpus"]
    counts = Counter(r["link_status"] for r in links)
    total = len(links)
    out = "# FastMoss 상품·리뷰 연결 검증 보고서\n\n"
    out += "연결 기준은 국가와 공식 상품 ID가 모두 같은 경우뿐이다. "
    out += "상품명이 비슷하다는 이유로 연결하지 않았다.\n\n"
    rows = [
        ["정확히 연결", counts["exact_country_product_id"]],
        ["상품 ID 없음", counts["missing_product_id"]],
        ["판매국 확인 불가", counts["country_unresolved_or_out_of_scope"]],
        ["로컬 상품 원본에 없음", counts["product_absent_in_local_raw_not_db_verdict"]],
        [
            "같은 리뷰 ID인데 내용·상품이 다름",
            e["link_status_counts"].get("review_identity_or_content_conflict", 0),
        ],
    ]
    out += markdown_table(
        ["구분", "리뷰 수", "비율"], [[a, f"{n:,}", share(n, total)] for a, n in rows]
    )
    out += f"\n리뷰가 있는 상품은 {len(products)}개이고, 로컬 상품 원본에서 찾은 상품은 "
    out += f"{sum(r['found_in_local_products'] for r in products)}개다. 기존 원본 폴더에도 있던 "
    out += f"상품의 리뷰는 {sum(r['exists_in_previous_raw'] for r in links):,}건이다.\n\n"
    target = e["target_list_crosscheck"]
    if "file" in target:
        out += "## 담당자가 알려준 `대상상품.csv`와 대조\n\n"
        out += f"- 리뷰 상품 {target['review_products']}개 중 "
        out += f"{target['review_products_in_target_list']}개가 목록에 있다.\n"
        out += f"- 자체 유형 후보가 정해진 {target['own_type_candidates_compared']}개 중 "
        out += f"{target['own_type_candidates_equal']}개가 목록의 유형과 같다.\n"
        out += "- 목록의 유형은 대조에만 쓰고 결과 값으로 가져오지 않았다.\n\n"
    out += "## 확인하지 못한 것\n\n"
    out += "- `reviews_clean.csv`는 전달받지 못했다. 원본 JSON의 상품 ID로 직접 연결했다.\n"
    return out + csv_check_lines(run)


def csv_check_lines(run):
    out = "\n## 기존 상품 자료와 대조\n\nFastMoss DB는 없고 팀이 받은 CSV로 확인했다.\n\n"
    for r in run.evidence.get("fastmoss_prices", {}).get("csv_check", []):
        out += f"- `{r['file']}`: CSV {r['csv_rows']:,}행, 원본 JSON {r['json_rows']:,}행, "
        out += f"상품 ID·가격·판매수량·판매금액이 모두 같은 행 {r['equal_rows']:,}개\n"
    return out


def review_report(run, data):
    e, stats = run.evidence["review_corpus"], run.accounting["review_corpus"]
    meta = data["consumer_review_metadata"]
    ready = [r for r in meta if r["analysis_status"].startswith("conditional")]
    out = "# FastMoss 리뷰 전처리 상세 보고서\n\n## 처리 결과\n\n"
    out += markdown_table(
        ["구분", "건수"],
        [
            ["원본에 나온 리뷰", f"{stats['input']:,}"],
            ["완전히 같은 중복", f"{stats['duplicates']:,}"],
            ["서비스 범위 밖(클렌저 등)", f"{stats['excluded']:,}"],
            ["사람 검토 필요", f"{stats['review']:,}"],
            ["조건부 내부 분석 가능", f"{stats['clean']:,}"],
        ],
    )
    out += "\n## 처리 방법과 이유\n\n"
    out += "- 리뷰 ID가 같고 내용도 같으면 하나만 남긴다. 내용이 다르면 모두 보류한다.\n"
    out += "- HTML 태그와 겹친 공백만 정리한다. 번역·맞춤법 수정·이모지 삭제는 하지 않는다.\n"
    out += "- 별점은 1~5 정수만, 날짜는 실제 날짜만 받는다. 없는 값은 채우지 않는다.\n"
    out += "- 플랫폼 카테고리와 상품 제목이 같은 유형을 가리킬 때만 유형 후보로 쓴다.\n"
    out += "- 이메일·전화·계정으로 보이는 값은 가리고, 그 리뷰는 보류한다.\n"
    out += "- 감성·주제는 검증 전이라 모두 비워 둔다.\n\n## 제품유형 판정 근거\n\n"
    basis_names = {"title_and_category_agree": "제목과 카테고리가 일치(분석 후보)"}
    out += markdown_table(
        ["판정 근거", "리뷰 수"],
        [
            [basis_names.get(k, reason_name(k)), f"{v:,}"]
            for k, v in Counter(e["product_type_basis_counts"]).most_common()
        ],
    )
    out += "\n## 별점 분포(분석 가능 리뷰)\n\n"
    stars = Counter(r["rating"] for r in ready)
    out += markdown_table(
        ["별점", "건수", "비율"],
        [[n, f"{stars[n]:,}", share(stars[n], len(ready))] for n in range(5, 0, -1)],
    )
    out += "\n## 언어 후보(분석 가능 리뷰)\n\n원본에 언어 항목이 없어 글자와 기능어로 추정한 "
    out += "후보다. 정답이 아니다.\n\n"
    languages = Counter(r["language_candidate"] or "판정 못 함" for r in ready)
    out += markdown_table(
        ["언어 후보", "건수"], [[k, f"{v:,}"] for k, v in languages.most_common()]
    )
    days = sorted(r["review_date"] for r in ready)
    if days:
        out += f"\n## 작성 기간\n\n{days[0]} ~ {days[-1]}. "
        out += f"2024년 이전 리뷰는 전체에서 {e['reviews_before_2024']}건이다.\n"
    out += "\n## 주의할 점\n\n"
    out += f"- 별점 낮은 순으로만 모은 리뷰 {e['low_rating_sample_only']}건은 별점 집계에서 뺐다.\n"
    out += "- 같은 상품에 같은 긴 글이 반복된 리뷰가 "
    out += f"{e['repeated_long_text_extra_rows']}건 있다. ID가 달라 지우지 않았다.\n"
    if "restricted_reviews" in run.evidence:
        out += "- 정제한 본문은 `restricted/`에만 있고 만든 계정만 열 수 있다. "
        out += "공유·커밋하지 않는다.\n"
    return out


def coverage_report(run, data):
    order = [c["iso2"] for c in COUNTRIES]
    rows = sorted(
        data["consumer_review_coverage"],
        key=lambda r: (
            order.index(r["country"]),
            list(PRODUCT_NAMES).index(r["product_type_candidate"]),
        ),
    )
    write_csv(run.output / REPORT_FOLDER / "05_리뷰확보현황.csv", rows)
    by_key = {(r["country"], r["product_type_candidate"]): r for r in rows}
    out = "# 국가 × 제품유형별 리뷰 확보 현황\n\n"
    out += "14개국 × 3개 유형, 42개 조합의 조건부 분석 가능 리뷰 수다. "
    out += "표본이 없거나 적은 것은 수요가 없다는 뜻이 아니다.\n\n"
    table = []
    for c in COUNTRIES:
        found = [by_key[c["iso2"], k]["conditional_analysis_count"] for k in PRODUCT_NAMES]
        table.append([c["iso2"], *found, sum(found)])
    table.append(["합계", *[sum(r[i] for r in table) for i in range(1, 5)]])
    out += markdown_table(["국가", *PRODUCT_NAMES.values(), "합계"], table)
    names = {
        "NO_SAMPLE_NOT_ZERO_DEMAND": "표본 없음",
        "small_or_concentrated_sample": "적거나 한 상품에 치우침",
        "observed_sample": "관측 표본 있음",
    }
    out += "\n## 표본 상태\n\n기준: 50건 미만, 상품 3개 미만, 또는 한 상품이 절반을 넘으면 "
    out += "'적거나 치우침'으로 둔다. 통계적 충분성을 뜻하지 않는다.\n\n"
    counts = Counter(r["sample_status"] for r in rows)
    out += markdown_table(["상태", "조합 수"], [[v, counts[k]] for k, v in names.items()])
    out += "\n## 조합별 상세\n\n" + markdown_table(
        ["국가", "유형", "분석 가능", "상품 수", "1위 상품 비중", "작성 기간", "편향 표본", "상태"],
        [
            [
                r["country"],
                PRODUCT_NAMES[r["product_type_candidate"]],
                r["conditional_analysis_count"],
                r["product_count"],
                f"{r['top_product_share_pct']}%" if r["product_count"] else "-",
                f"{r['first_review_date']} ~ {r['last_review_date']}"
                if r["product_count"]
                else "-",
                r["low_rating_sample_only_count"],
                names[r["sample_status"]],
            ]
            for r in rows
        ],
    )
    return out


def event_rows(rows):
    return [
        [
            ", ".join(r["countries"]),
            ", ".join(r["platforms"]) or "-",
            r["event_name"],
            r["start"] or "-",
            r["end"] or "-",
            r["official_source_url"] or ", ".join(r["source_urls"]) or "-",
        ]
        for r in sorted(rows, key=lambda r: (r["year"], r["start"] or "", r["countries"]))
    ]


EVENT_HEADERS = ["국가", "쇼핑몰", "행사", "시작", "종료", "출처"]


def calendar_source_report(run, data):
    e = run.evidence["marketing_calendar"]
    events, registry = data["marketing_calendar_events"], data["calendar_source_verification"]
    summary = Counter(e["comparison_summary"])
    names = list(e["input_headers"])
    out = "# 마케팅 캘린더 CSV 비교 및 출처 검증 보고서\n\n## 두 파일의 관계\n\n"
    out += "한 파일이 다른 파일의 새 버전인 관계가 아니다. 하나는 쇼핑몰별 행사 한 줄에 "
    out += "5개년을 옆으로 적은 표다. 다른 하나는 공휴일·시즌까지 나라와 날짜마다 "
    out += "한 줄로 펼친 표다.\n\n"
    out += markdown_table(
        ["파일", "행 수", "열"],
        [[n, e["input_csv_rows"][n], ", ".join(e["input_headers"][n])] for n in names],
    )
    out += "\n## 행사 단위 비교\n\n펼친 표의 한 행(국가 하나)을 기준으로 셌다.\n\n"
    out += markdown_table(
        ["비교", "건수"],
        [
            ["두 파일에 모두 있는 행사", summary["long_observations_matching_event_identity"]],
            ["그중 날짜가 같음", summary["date_equal"]],
            ["그중 날짜가 다름(충돌)", summary["date_changed"]],
            ["쇼핑몰별 표에는 날짜가 없음", summary["date_missing_in_wide"]],
            ["펼친 표에서 URL이 추가됨", summary["url_added_on_long"]],
            ["펼친 표에만 있음", summary["long_only_observations"]],
            ["쇼핑몰별 표에만 있음(행×연도)", summary["wide_only_scope_observations"]],
        ],
    )
    observed = data["calendar_source_observations"]
    out += "\n## 국가별 행 수\n\n"
    out += "쇼핑몰별 표의 한 줄에 여러 나라가 있으면 각 나라에 한 번씩 셌다.\n\n"
    by_country = Counter((r["source_version"], c) for r in observed for c in r["countries"])
    out += markdown_table(
        ["국가", "쇼핑몰별 표(행×연도)", "펼친 표"],
        [
            [c["iso2"], by_country["wide", c["iso2"]], by_country["long", c["iso2"]]]
            for c in COUNTRIES
        ],
    )
    out += "\n## 쇼핑몰별 행 수\n\n"
    shops = Counter(
        (r["source_version"], p) for r in observed for p in r["platforms"] or ["(특정 쇼핑몰 없음)"]
    )
    out += markdown_table(
        ["쇼핑몰", "쇼핑몰별 표(행×연도)", "펼친 표"],
        [[p, shops["wide", p], shops["long", p]] for p in sorted({k[1] for k in shops})],
    )
    out += "\n## 출처 URL 확인\n\n범위 안의 행이 쓰는 URL을 직접 열어 본문을 확인했다. "
    out += "주소가 있다는 이유만으로 확정하지 않았다.\n\n"
    out += markdown_table(
        ["발행처 성격", "확인 결과", "URL 수"],
        [
            [*k, n]
            for k, n in sorted(
                Counter((r["source_tier"], r["access_status"]) for r in registry).items()
            )
        ],
    )
    failed = [r for r in registry if r["access_status"].startswith(("ACCESS_FAILED", "REDIRECTED"))]
    out += "\n열리지 않거나 다른 페이지로 이동한 URL:\n\n"
    out += markdown_table(["URL", "결과"], [[r["url"], r["access_status"]] for r in failed])
    official = [r for r in events if r["display_as_confirmed"]]
    out += "\n## 시작일과 종료일이 모두 공식 문구로 확인된 행사\n\n"
    out += markdown_table(EVENT_HEADERS, event_rows(official))
    out += "\n## 시작일만 공식 확인된 행사\n\n종료일은 나라마다 달라 확정하지 않았다.\n\n"
    starts = [r for r in events if r["state"] == "OFFICIAL_START_ONLY_END_UNVERIFIED"]
    return out + markdown_table(EVENT_HEADERS, event_rows(starts))


def calendar_report(run, data):
    e, stats = run.evidence["marketing_calendar"], run.accounting["marketing_calendar"]
    events = data["marketing_calendar_events"]
    years = range(2023, 2028)
    out = "# 마케팅 캘린더 전처리 상세 보고서\n\n## 처리 결과\n\n"
    out += (
        f"쇼핑몰별 표는 한 행을 5개 연도로 풀어, 두 파일을 합쳐 {stats['input']:,}개 관측이 됐다. "
    )
    out += f"한국 {stats['excluded']}개를 제외하고 {stats['clean']:,}개를 정리해 "
    out += f"행사 {stats['aggregate']:,}건이 됐다.\n\n## 연도별 상태\n\n"
    by_state = Counter((r["state"], r["year"]) for r in events)
    out += markdown_table(
        ["상태", *[f"{y}년" for y in years], "합계"],
        [
            [label, *[by_state[s, y] for y in years], sum(by_state[s, y] for y in years)]
            for s, label in STATE_NAMES.items()
            if any(by_state[s, y] for y in years)
        ],
    )
    out += f"\n과거·예정은 확인 기준일 {e['as_of']}로 나눴다.\n\n## 처리 방법과 이유\n\n"
    out += "- 국가를 ISO2로 통일하고, 원본이 적은 나라에만 행사를 둔다.\n"
    out += "- 쇼핑몰 행사를 세럼·토너·크림으로 나누어 복제하지 않는다.\n"
    out += "- 공휴일과 이름이 같은 세일은 다른 행사로 다룬다(예: 영국 Boxing Day).\n"
    out += "- 종료일이 시작일보다 앞서면 다음 해로 넘어간 행사로 읽는다.\n"
    out += "- 시작일과 종료일이 공식 발행처 문구로 확인된 행사만 확정으로 표시할 수 있다.\n"
    out += "- 반복 규칙 날짜는 다시 계산해 맞는지 보되, 확정으로 올리지 않는다.\n\n"
    rules = e["date_rule_checks"]
    out += f"규칙 재계산: 일치 {rules.get('MATCH', 0)}건, 불일치 {rules.get('MISMATCH', 0)}건, "
    out += f"계산 규칙이 없어 확인 못 함 {rules.get('NOT_CHECKED', 0)}건.\n\n## 행사 범위\n\n"
    scope_names = {
        "national_public_holiday": "국가 공휴일",
        "global_platform_event": "글로벌 플랫폼 행사(Amazon)",
        "regional_platform_event": "지역 플랫폼 행사(Shopee·Lazada)",
        "single_country_platform_event": "한 나라 쇼핑몰 행사",
        "season_or_multi_shop_event": "시즌 또는 여러 쇼핑몰 행사",
    }
    scopes = Counter(r["scope_class"] for r in events)
    out += markdown_table(["범위", "건수"], [[v, scopes[k]] for k, v in scope_names.items()])
    out += "\n## 화면 상태값 후보\n\n"
    out += markdown_table(
        ["화면 상태값", "건수"], Counter(r["ui_status_candidate"] for r in events).most_common()
    )
    out += "\n`not_displayable_until_reviewed`는 사람이 확인하기 전에 화면에 올리지 않는다.\n"
    out += "\n## 2027년에 날짜가 있는 쇼핑 행사\n\n공휴일은 뺐다. 공식 확정은 "
    out += f"{sum(r['display_as_confirmed'] for r in events if r['year'] == 2027)}건이다.\n\n"
    future = [
        r
        for r in events
        if r["year"] == 2027 and r["start"] and r["scope_class"] != "national_public_holiday"
    ]
    grouped = Counter(
        (r["event_name"], STATE_NAMES[r["state"]], r["start"], r["end"]) for r in future
    )
    return out + markdown_table(
        ["행사", "상태", "시작", "종료", "국가 수"], [[*k, n] for k, n in sorted(grouped.items())]
    )


def radar_report(run, data):
    e, stats = run.evidence["radar_mock"], run.accounting["radar_mock"]
    out = "# 피치 레이더 목업 검증 및 전처리 보고서\n\n"
    out += "**실제 시장 자료가 아니라 시연용 목업이다.** 값은 만들거나 고치지 않았다.\n\n"
    out += "## 구조\n\n" + markdown_table(
        ["항목", "값"],
        [
            ["최상위 항목", ", ".join(e["top_keys"])],
            ["전달된 시장", f"{e['original_market_count']}개(국가 × 유형, 클렌저 포함)"],
            ["서비스 범위 시장", f"{e['retained_market_count']}개"],
            ["시나리오", f"{e['scenario_count']}개({', '.join(e['scenario_ids'])})"],
            ["주간 행", f"{stats['input']:,} → {stats['clean'] + stats['review']:,}"],
            ["제외한 클렌저 행", stats["excluded"]],
            ["기간(목업 시점)", " ~ ".join(map(str, e["week_range"]))],
            ["파일 SHA-256", e["delivered_file_sha256"]],
        ],
    )
    out += "\n## 단위\n\n" + markdown_table(["항목", "단위"], (e["original_units"] or {}).items())
    out += f"\n## 정합성\n\n문제가 있는 주간 행: {e['week_issue_count']}개. 다시 계산한 항목:\n\n"
    out += "- 주차가 1부터 빠짐없이 7일 간격인지\n"
    out += "- 재고 = 지난 재고 + 입고 - 판매, 미입고 = 지난 미입고 + 발주 - 입고\n"
    out += "- 재고 일수 = 재고 ÷ 예상 판매 × 7, 예상 대비 차이(%)\n"
    out += "- 품절 손실이 있는 주에 재고가 남아 있지 않은지, 누적 리뷰가 줄지 않는지\n"
    out += f"- 요약 값과 마지막 주 값이 다른 시나리오: {e['summary_mismatch_scenarios']}개\n\n"
    kinds = Counter(e["assumption_kinds"].values())
    out += "## 목업의 근거\n\n목업에 적힌 가정값의 성격은 "
    out += ", ".join(f"{k} {n}개" for k, n in kinds.most_common()) + "다. "
    out += "이 가운데 어느 것도 해당 상품의 실제 판매 기록이 아니다.\n\n"
    out += "목업 작성자가 스스로 밝힌 검증되지 않은 부분:\n\n"
    claims = e["existing_validation_claims_not_independently_proven"] or []
    out += "".join(f"- {c}\n" for c in claims)
    out += "\n## 저장 방식\n\n`mock_datasets/`에만 저장하고 모든 행에 `is_mock=true`를 남겼다. "
    return out + "실제 데이터 폴더 `datasets/`에는 목업 행이 없다.\n"


BASIS_NAMES = {
    "PUBLISHER_SCREEN_UNIT_AND_VALUES_MATCH": "공식 화면의 단위·값과 일치",
    "PUBLISHER_LABEL_CONFLICTS_WITH_OWNER": "값은 일치, 단위 표기는 답변과 충돌",
    "PUBLISHER_SCREEN_VALUES_DIFFER": "공식 화면과 값이 다름",
    "PUBLISHER_SCREEN_NOT_CHECKED": "공식 화면 미확인",
}


SCOPE_NAMES = {
    "amount": "관세청 금액",
    "weight": "관세청 중량",
    "all_cosmetics": "KHISS 주요국 표",
    "by_type_US": "KHISS 미국 유형별",
    "by_type_JP": "KHISS 일본 유형별",
    "by_type_FR": "KHISS 프랑스 유형별",
}


def owner_answer_report(run, data):
    e = run.evidence.get("unit_confirmations") or {}
    out = "# 담당자 답변 검증 보고서\n\n답변을 받은 것, 공식 자료로 확인한 것, "
    out += "서비스 사용 승인은 서로 다른 상태다.\n\n"
    target = run.evidence.get("review_corpus", {}).get("target_list_crosscheck", {})
    if "file" in target:
        t = target
        out += "## 1. 리뷰와 상품\n\n"
        received = "받음" if t["reviews_clean_csv_received"] else "받지 못함"
        out += f"- `reviews_clean.csv`: {received}\n- `대상상품.csv`: `{t['file']}`, "
        out += f"{t['rows']}행, SHA-256 `{t['sha256']}`\n"
        out += f"- 컬럼: {', '.join(t['columns'])}\n\n"
        out += markdown_table(
            ["확인", "건수"],
            [
                ["19자리 숫자가 아닌 상품 ID(빈 값 포함)", t["id_not_19_digits"]],
                ["실수로 읽으면 값이 바뀌는 상품 ID", t["id_changed_if_read_as_float"]],
                ["국가+상품 ID 중복", t["duplicate_country_product"]],
                ["여러 국가에 있는 같은 ID", t["same_id_in_several_countries"]],
                ["상품 조회 원본에도 있는 목록 상품", t["targets_in_raw_product_listings"]],
                ["리뷰를 요청한 목록 상품", t["targets_requested"]],
                ["요청했지만 받은 리뷰가 없는 상품", t["targets_requested_without_reviews"]],
                ["목록과 연결된 리뷰", f"{t['reviews_linked']:,}"],
                ["목록에 없는 상품의 리뷰", t["reviews_not_in_list"]],
                ["ID는 같은데 국가가 다른 리뷰", t["reviews_country_conflict"]],
            ],
        )
        missing = ", ".join(
            f"{reason_name(k)} {n}개" for k, n in sorted(t["products_not_in_list"].items())
        )
        out += f"\n목록에 없는 상품의 유형 판정: {missing or '없음'}. 이 리뷰도 원본 JSON의 "
        out += "국가+상품 ID로는 상품과 연결된다. 그래서 JSON 연결 결과를 목록 연결로 바꾸지 "
        out += "않았다. 목록은 리뷰를 받을 상품을 적은 수집 대상표다.\n\n"
    if "owner_reply" not in e:
        return out + "## 2. 단위\n\n답변 원문과 증거 파일이 없어 BLOCKED다.\n"
    out += "## 2. 단위 답변의 확인 수준\n\n"
    out += f"답변 받은 날: {e['owner_reply']['received_on']}. 받은 경로: "
    out += f"{e['owner_reply']['channel']}. 메신저 원본 파일은 없다.\n\n"
    out += markdown_table(
        ["대상", "담당자 답변", "화면 단위", "공식 화면 대조", "서비스 승인", "남은 확인"],
        [
            [
                SCOPE_NAMES[r["scope"]],
                r["owner_answer"],
                r["source_label"] or "-",
                BASIS_NAMES[r["official_basis_status"]],
                "확정 " + r["decided_on"] if r["decided_on"] else "대기",
                r["open_question"],
            ]
            for r in sorted(
                data["unit_confirmation_register"],
                key=lambda r: list(SCOPE_NAMES).index(r["scope"]),
            )
        ],
    )
    if e.get("previous_record"):
        old = e["previous_record"]
        out += f"\n이전 실행의 단위 기록 {old['rows']}건은 {old['reason']} 이번 기록으로 "
        out += f"대체했고, 이전 기록은 `{old['location']}`에 그대로 있다.\n"
    if e.get("customs_screen"):
        out += "\n## 3. 관세청 조회 화면과 CSV 대조\n\n"
        out += markdown_table(
            ["기간", "화면 단위", "대조한 행", "일치"],
            [
                [
                    s["period"],
                    s["unit_label"].replace("[단위] ", ""),
                    s["rows_compared"],
                    s["rows_equal"],
                ]
                for s in e["customs_screen"]
            ],
        )
        out += "\nkg 행은 kg 값을 1,000으로 나눠 CSV의 톤 값(소수 첫째 자리)과 비교했다. "
        out += "공식 API 문서의 단위는 달러와 kg이지만, API 원응답은 받지 못해 대조하지 못했다"
        out += "(BLOCKED).\n"
    if e.get("khiss_screen"):
        out += "\n## 4. KHISS 화면과 CSV 대조\n\n"
        out += markdown_table(
            ["통계표", "화면 단위", "자료갱신일", "대조한 값", "일치"],
            [
                [
                    f"[{s['title']}]({s['url']})",
                    s["unit_label"],
                    s["updated"],
                    s["cells_compared"],
                    s["cells_equal"],
                ]
                for s in e["khiss_screen"]
            ],
        )
        out += "\n세계 합계 비교(두 표 모두 화면 단위는 백만 달러):\n\n" + markdown_table(
            ["연도", "유형별 표 합계", "주요국 표 합계"],
            [[w["year"], w["type_table"], w["country_table"]] for w in e["world_totals"]],
        )
        out += "\n같은 단위인데 세계 합계가 약 1,000배 다르다. 주요국 표를 십억 달러로 읽는 "
        out += "해석을 강하게 뒷받침하지만, 발행기관의 정정이나 답변이 없으므로 공식 표기 "
        out += "오류로 확정하지 않는다.\n"
    out += "\n## 5. 값을 어디에 두었나\n\n"
    out += "- 관세청은 단위를 확정했다. `trade_monthly_staging`에 원본값, 단위, 달러·kg 값이 함께 "
    out += (
        "있다.\n- KHISS는 확정 전이다. 원본값과 NULL 단위는 `market_size_staging`에, 변환 후보는 "
    )
    out += "`market_size_unit_candidates`에만 있다.\n"
    out += "- 화면에서 읽은 값은 `unit_evidence_ledger.json`에 있다.\n"
    out += "- 담당자 DB(`market_indicators`)는 입력이나 정답으로 쓰지 않았다.\n"
    out += "- 베트남·인도네시아·말레이시아·필리핀·싱가포르 시장 규모는 여전히 없다.\n"
    return out


REPORTS = [
    ("01_원본파일_검수.md", intake_report, None),
    ("02_상품확보현황.md", product_coverage_report, "fastmoss_products"),
    ("03_상품리뷰_연결검증.md", link_report, "review_corpus"),
    ("04_리뷰전처리_상세.md", review_report, "review_corpus"),
    ("05_국가유형별_리뷰확보현황.md", coverage_report, "review_corpus"),
    ("06_캘린더_CSV비교_출처검증.md", calendar_source_report, "marketing_calendar"),
    ("07_캘린더_전처리상세.md", calendar_report, "marketing_calendar"),
    ("08_피치레이더_목업검증.md", radar_report, "radar_mock"),
    ("09_단위답변_검증.md", owner_answer_report, None),
    ("10_데이터사전.md", dictionary_report, None),
    ("11_DB스키마_관계초안.md", schema_report, None),
    ("12_품질검증결과.md", quality_text, None),
    ("13_전처리전후_행수비교.md", accounting_report, None),
    ("14_제외보류_사유.md", rejection_report, None),
    ("15_출처버전_manifest.md", manifest_report, None),
]


def write_reports(run):
    data, folder = all_rows(run), run.output / REPORT_FOLDER
    folder.mkdir()
    for filename, build, needs in REPORTS:
        if needs is None or needs in run.accounting:
            (folder / filename).write_text(build(run, data), encoding="utf-8")
