"""전처리 결과(JSONL 행)를 통합 ERD v5 표의 행으로 바꾼다. DB 에는 접속하지 않는다.

`_`로 시작하는 열은 부모 표의 번호를 찾는 데만 쓰고 저장하지 않는다.
`source_id`는 datasets.py 가 source_file_id 로 바꾼다.
"""

import json

USABLE_REVIEW = "conditional_internal_analysis_candidate"
MONTH_BASIS = {
    "file_label": "labelled",
    "folder_label": "labelled",
    "same_monthly_sales_as_labelled_folder": "same_sales",
}
UNIT_STATUS = {
    "PUBLISHER_SCREEN_UNIT_AND_VALUES_MATCH": "screen_match",
    "PUBLISHER_LABEL_CONFLICTS_WITH_OWNER": "conflict",
}
# 내려받은 CSV 는 천 달러·톤, 공식 API 는 달러·kg 이다
TRADE_UNITS = {("thousand_USD", "tonne"): "thousand_usd_tonne", ("USD", "kg"): "usd_kg"}
EVENT_CATEGORY = {
    "공휴일": "public_holiday",
    "쇼핑 행사": "shopping",
    "선물 시즌": "gift_season",
    None: None,
}


def origin(row):
    return {"source_id": row["source_id"], "source_locator": str(row["source_row"])}


def trade(records):
    rows = []
    for r in records:
        unit = TRADE_UNITS.get((r["source_amount_unit"], r["source_weight_unit"]))
        if unit is None:
            raise ValueError(f"처음 보는 수출입 단위입니다: {r['country']} {r['month']}")
        rows.append(
            {
                "reporter_country_code": r["reporter_country"],
                "partner_country_code": r["country"],
                "hs_code": r["hs_code"],
                "trade_month": f"{r['month']}-01",
                "export_usd": r["export_amount_usd"],
                "export_kg": r["export_weight_kg"],
                "import_usd": r["import_amount_usd"],
                "import_kg": r["import_weight_kg"],
                "source_unit": unit,
                "is_provisional": r["provisional"],
                **origin(r),
            }
        )
    return rows


def skip_rounded(rows, exact):
    """API 로 받은 정확한 값(exact 에 있는 키)은 천 달러로 반올림된 CSV 값으로 덮어쓰지 않는다."""
    key = ("reporter_country_code", "partner_country_code", "hs_code", "trade_month")
    return [
        r for r in rows if r["source_unit"] == "usd_kg" or tuple(r[k] for k in key) not in exact
    ]


def market_source(row):
    """KHISS 통계표 4개 가운데 어느 것인지."""
    if row["market_scope"] == "all_cosmetics":
        return "khiss_country_total"
    return f"khiss_type_{row['country'].lower()}"


def market_sizes(records, unit_candidates):
    """단위가 확정되지 않았으므로 화면용 값(value_musd)은 비운다."""

    def place(row):
        return row["source_id"], row["source_row"], row["source_column"]

    units = {place(u): u for u in unit_candidates}
    rows = []
    for r in records:
        unit = units[place(r)]
        rows.append(
            {
                "_source_code": market_source(r),
                "country_code": r["country"],
                "stat_year": r["year"],
                "category_label": r["market_scope"],
                "value_native": r["value_native"],
                "published_unit": unit["source_label"],
                "unit_status": UNIT_STATUS[unit["verification_status"]],
                "value_musd": None,
                "value_basis": r["actual_or_estimate"],
                "source_id": r["source_id"],
                "source_locator": f"row {r['source_row']}, column {r['source_column']}",
            }
        )
    return rows


def products(records):
    return [
        {
            "platform": r["platform"],
            "external_product_id": r["product_id"],
            "country_code": r["country"],
            "product_type_code": r["product_type"],
            "type_status": "auto",
            "title": r["title"],
            "shop_external_id": r["shop_id"],
            "shop_name": r["shop_name"],
            "platform_category": r["platform_category"],
            "launch_date": r["launch_date"],
            "volume_value": r["volume_value"],
            "volume_unit": r["volume_unit"],
            **origin(r),
        }
        for r in records
    ]


def keep_verified_types(rows, verified):
    """사람이 확인한 제품 유형은 자동 분류로 덮어쓰지 않는다."""
    for row in rows:
        kind = verified.get((row["platform"], row["external_product_id"]))
        if kind:
            row["product_type_code"], row["type_status"] = kind, "human_verified"
    return rows


def product_months(records):
    """지난달 가격은 조회한 날의 값이라 비운다."""
    rows = []
    for r in records:
        priced = r["price_basis"] == "newest_response"
        rows.append(
            {
                "_product": r["product_id"],
                "observed_month": f"{r['snapshot_key']}-01",
                "month_basis": MONTH_BASIS[r["period_basis"]],
                "currency": r["currency"],
                "price_low": r["displayed_price_low"] if priced else None,
                "price_high": r["displayed_price_high"] if priced else None,
                "price_variant_count": r["price_variant_count"] if priced else None,
                "units_sold": r["period_units_sold"],
                "gmv_native": r["period_gmv_raw"],
                "gmv_status": "estimated",
                **origin(r),
            }
        )
    return rows


def keep_known_prices(rows, known):
    """같은 달을 나중에 다시 받아 가격이 비면 DB 에 있던 가격을 지킨다.

    known 은 (상품 번호, 월) -> (통화, 최저가, 최고가, 가격 수)다.
    """
    for row in rows:
        old = known.get((row["product_id"], row["observed_month"]))
        if row["price_low"] is None and old:
            row["currency"], row["price_low"], row["price_high"], row["price_variant_count"] = old
    return rows


def reviews(records, product_records):
    """조건부 사용 판정을 받은 리뷰만 넣는다. 본문은 입력에도 없다."""
    products_by_ref = {p["product_ref"]: p["product_id"] for p in product_records}
    return [
        {
            "review_key": r["review_key"],
            "_product": products_by_ref[r["product_ref"]],
            "rating": r["rating"],
            "review_date": r["review_date"],
            "collected_at": r["collected_at"],
            "language_candidate": r["language_candidate"],
            "text_length": r["text_length"],
            "is_low_rating_sample": r["low_rating_sample_only"],
            "source_id": r["source_id"],
            "source_locator": f"{r['json_path']} row {r['source_row']}",
        }
        for r in records
        if r["analysis_status"] == USABLE_REVIEW
    ]


def manufacturers(sites):
    """사업자 1곳당 1행. 등록마다 이름이 다르면 가장 최근에 허가받은 등록의 이름을 쓴다."""
    latest = {}
    for s in sorted(sites, key=lambda s: (s["permit_date"], s["source_row"])):
        latest[s["business_number"]] = s
    return [
        {
            "business_number": number,
            "company_name": s["company_name"],
            "country_code": s["country"],
            **origin(s),
        }
        for number, s in latest.items()
    ]


def manufacturer_sites(records):
    return [
        {
            "_business_number": r["business_number"],
            "registration_no": r["registration_id"],
            "permit_date": r["permit_date"],
            "address_sigungu": r["site_address"] or None,
            "last_listed_on": r["retrieved_at"],
            **origin(r),
        }
        for r in records
    ]


def certifications(records, links, sites):
    site_keys = {s["site_id"]: (s["registration_id"], s["site_address"] or None) for s in sites}
    linked = {link["certification_id"]: site_keys.get(link["site_id"]) for link in links}
    return [
        {
            "_site": linked[r["certification_id"]],
            "cert_type": r["raw_material_flag"],
            "business_number": r["business_number"],
            "listed_company_name": r["company_name"],
            "address_sigungu": r["site_address"] or None,
            "last_listed_on": r["retrieved_at"],
            **origin(r),
        }
        for r in records
    ]


def offers(evidence, reviewed):
    """12월 17일 조사와 12월 23일 담당자 확인을 한 표로 모은다."""
    rows = []
    for r in [*evidence, *reviewed]:
        moq = r["moq_native"]
        rows.append(
            {
                "listed_company_name": r["company_name"],
                "business_number": r["business_number"],
                "business_number_basis": r.get("business_number_basis"),
                "review_decision": r.get("review_decision"),
                "decision_reason": r.get("decision_reason"),
                "company_role": r.get("raw_company_role"),
                "moq_min": int(moq) if moq else None,
                "moq_condition": r["moq_conditions"],
                "product_type_codes": None,  # 가능 제형 원문을 사람이 정리한 뒤 채운다
                "supported_forms_text": r["supported_forms_claim"],
                "contact_url": r["official_contact_url"],
                "evidence_url": r.get("source_url"),
                "review_note": r.get("review_note"),
                "checked_on": r["checked_at"],
                "is_company_confirmed": r.get("manufacturer_confirmed"),
                **origin(r),
            }
        )
    return rows


def linkable(offer):
    """이름만 같은 사업자번호로는 등록된 회사와 잇지 않는다."""
    return offer["business_number_basis"] != "registry_name_only"


def marketing_events(records):
    return [
        {
            "event_key": r["event_key"],
            "event_name": r["event_name"],
            "country_code": r["country"],
            "platform": r["platform"],
            "event_year": r["year"],
            "occurrence_no": r["occurrence_no"],
            "category": EVENT_CATEGORY[r["event_category"]],
            "start_date": r["start"],
            "end_date": r["end"],
            "evidence_status": r["state"],
            "official_url": r["official_source_url"],
            "reference_urls": r["source_urls"] or None,
            "checked_on": r["checked_at"],
            "prep_hint": r["prep_hint"],
            **origin(r),
        }
        for r in records
    ]


def radar(markets, scenarios, weeks):
    """시연용 가상 데이터. mock 스키마에만 넣는다."""
    if not all(r["is_mock"] is True for r in [*markets, *scenarios, *weeks]):
        raise ValueError("목업 표시가 없는 행이 있습니다")
    by_ref = {m["market_ref"]: m for m in markets}
    keys, scenario_rows = {}, []
    for s in scenarios:
        market, summary = by_ref[s["market_ref"]], s["summary_original"]
        key = (market["country"], market["product_type"], s["scenario_id"])
        keys[s["scenario_ref"]] = key
        scenario_rows.append(
            {
                "country_code": key[0],
                "product_type_code": key[1],
                "scenario_code": key[2],
                "scenario_name": s["scenario_name"],
                "description": s["description"],
                "mock_product_name": market["product_name"],
                "channel_claim": market["channel_claim"],
                "initial_stock": s["initial_stock"],
                "initial_review_count": s["initial_review_count"],
                "lead_time_days": summary["lead_time_days"],
                "reorder_point": summary["reorder_point"],
                "events": json.dumps(s["events"], ensure_ascii=False),
                "radar_scores": json.dumps(summary["radar"], ensure_ascii=False),
                "source_id": s["source_id"],
            }
        )
    values = ("sales", "forecast_sales", "lost_sales", "stock", "inbound", "ordered", "on_order")
    week_rows = [
        {
            "_scenario": keys[w["scenario_ref"]],
            "week_no": w["week"],
            "week_start": w["week_start"],
            **{name: w[name] for name in values},
            "rating": w["rating"],
            "review_count": w["review_count"],
        }
        for w in weeks
    ]
    return scenario_rows, week_rows
