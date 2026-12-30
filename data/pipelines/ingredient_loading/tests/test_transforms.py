import datetime

import pytest

from data.pipelines.ingredient_loading import transforms


def master(ingredient_id, name_ko="가", name_en="A", **values):
    return {
        "ingredient_id": ingredient_id,
        "name_ko": name_ko,
        "name_en": name_en,
        "cas_no": "",
        "cas_source": "",
        "kcia_code": "",
        "mfds_regl_code": "",
        "origin_note": "",
        "match_status": "master",
        **values,
    }


def alias(text, lang="en", ingredient_id="FC-ING-000001"):
    return {"ingredient_id": ingredient_id, "alias": text, "lang": lang, "source_id": "KCIA_DICT"}


def test_alias_skips_main_name_and_duplicates_and_keeps_mixed_as_synonym():
    rows, aliases = transforms.ingredients(
        [master("FC-ING-000001", cas_no="1-11-1|2-22-2")],
        [alias("a"), alias("B c"), alias("bc"), alias("원문, 이명", "mixed")],
    )
    assert [a["alias_key"] for a in aliases] == ["bc"]
    assert rows[0]["synonym_text"] == "원문, 이명"
    assert rows[0]["cas_nos"] == ["1-11-1", "2-22-2"]
    assert rows[0]["name_en"] == "A"


def test_merge_requires_approved_match():
    registry = [{"key": "limit:가|a", "ingredient_id": "FC-ING-000002"}]
    match = {
        "ingredient_id": "FC-ING-000001",
        "name_ko": "가",
        "name_en": "A",
        "match_method": "cas_approved",
    }
    current = [master("FC-ING-000001")]
    assert transforms.merges(registry, current, [match])[0]["ingredient_id"] == "FC-ING-000001"
    with pytest.raises(ValueError):
        transforms.merges(registry, current, [])


def regulation(country, region="유럽", ingredient_id="FC-ING-000001", judgement="금지"):
    return {
        "country_code": country,
        "original_region": region,
        "ingredient_id": ingredient_id,
        "source_id": "COSING",
        "source_file": "x",
        "reference": "#1",
        "type": "banned",
        "judgement": judgement,
        "substance_name": "s",
        "cas_no": "",
        "max_concentration": "",
        "product_scope": "",
        "conditions": "",
        "as_of": "",
        "match_method": "name",
        "review_status": "auto",
    }


def test_regulation_is_stored_once_per_jurisdiction_and_drops_unlinked():
    rows = transforms.regulations(
        [regulation("FR"), regulation("DE"), regulation("FR", ingredient_id="")]
    )
    assert len(rows) == 1
    assert rows[0]["jurisdiction_code"] == "EU"
    assert rows[0]["needs_verification"] is False


def test_ad_rules_keep_only_approved_and_map_bloc():
    base = {
        "category": "c",
        "judgement": "주의",
        "summary_ko": "s",
        "quote_original": "q",
        "source_file": "f",
        "note": "",
        "quote_found": "이미지 29쪽",
        "country_codes": "FR|DE|IT|ES",
    }
    rows = transforms.ad_rules([{**base, "approve": "Y"}, {**base, "approve": "N"}])
    assert len(rows) == 1
    assert (rows[0]["jurisdiction_code"], rows[0]["source_page"]) == ("EU", 29)


def test_trend_local_keyword_type_follows_request_order():
    weekly = [
        {
            "request_id": "timeseries_JP_local",
            "country_code": "JP",
            "keyword": keyword,
            "language": "local",
            "week_start": "2023-01-01",
            "value": "1",
        }
        for keyword in ("美容液", "化粧水", "保湿クリーム")
    ]
    period = (datetime.date(2023, 1, 1), datetime.date(2026, 12, 26))
    rows = transforms.trends(weekly, [], period)
    assert [r["product_type_code"] for r in rows] == ["serum", "toner", None]
    assert rows[0]["period_end"] == datetime.date(2023, 1, 7)
