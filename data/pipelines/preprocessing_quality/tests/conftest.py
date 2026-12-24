"""Tiny, invented packages: no project source rows or licensed articles are tracked."""

import csv
import hashlib
import json

import pytest

from data.pipelines.preprocessing_quality import QualityConfig
from data.pipelines.preprocessing_quality.schemas import (
    BASELINE_HEADERS,
    NEO_HEADERS,
    NEW_PAPER_HEADERS,
    SUPPLEMENT_HEADERS,
)


def table(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, restval="")
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def package(tmp_path):
    base, sup, out = (tmp_path / name for name in ("baseline", "supplement", "result"))
    rows = {name: [] for name in BASELINE_HEADERS}
    rows["ingredients"] = [
        {
            "ingredient_id": "I1",
            "name_ko": "성분가",
            "inci_name": "INGREDIENT A",
            "effect_codes": '{"보습"}',
            "effect_basis": json.dumps(
                {
                    "보습": {
                        "근거": ["합성 예시"],
                        "검수": "자동 매핑",
                        "등급": "B",
                        "사람 논문 수": 0,
                    }
                },
                ensure_ascii=False,
            ),
            "group_ids": '{"GROUP"}',
            "is_core": "true",
            "source_id": "1",
        },
        {
            "ingredient_id": "I2",
            "name_ko": "성분나",
            "inci_name": "INGREDIENT B",
            "is_core": "false",
            "source_id": "1",
        },
    ]
    rows["ingredient_aliases"] = [
        {"ingredient_id": "I2", "alias": "성분가"},
        {"ingredient_id": "I1", "alias": "공통별칭"},
        {"ingredient_id": "I2", "alias": "공통별칭"},
    ]
    rows["papers"] = [
        {
            "paper_id": "BASE",
            "title": "Invented baseline bibliography",
            "doi": "10.1234/baseline",
            "authors": "Example Author",
            "year": "2023",
            "license": "CC BY",
            "has_fulltext": "true",
        }
    ]
    rows["countries"] = [
        {"country_code": "USA", "is_market_target": "true"},
        {"country_code": "KOR", "is_market_target": "false"},
    ]
    rows["sources"] = [{"source_id": str(i)} for i in (1, 2, 14, 18, 19, 23)]
    rows["regulations"] = [
        {
            "reg_id": "R1",
            "ingredient_id": "I1",
            "raw_name": "INGREDIENT A",
            "status": "restricted",
            "max_conc_pct": "1.0",
            "leave_on_max_pct": "0.5",
            "rinse_off_max_pct": "1.0",
            "product_scope": "synthetic scope",
            "conc_basis": "active",
            "basis_factor": "0.5",
            "conditions": "invented condition",
            "source_id": "1",
        },
        {"reg_id": "R2", "raw_name": "INGREDIENT A", "source_id": "1"},
        {"reg_id": "R3", "raw_name": "Ingredient A and its salts", "source_id": "1"},
    ]
    rows["rules"] = [{"rule_id": "PH", "rule_type": "ph"}]
    rows["manufacturers"] = [
        {
            "name": "익명 업체",
            "vendor_type": "제조사",
            "mfds_registered": "false",
            "cgmp": "false",
            "official_inquiry_url": "비공개",
        }
    ]
    rows["market_indicators"] = [
        {
            "country_code": "USA",
            "metric": "market_size",
            "dimension": "화장품 전체",
            "period": "2023",
            "value": "99",
            "unit": "bn_usd",
            "source_id": "19",
        },
        {
            "country_code": "USA",
            "metric": "market_size",
            "dimension": "스킨케어",
            "period": "2023",
            "value": "20",
            "unit": "bn_usd",
            "source_id": "19",
        },
        {
            "country_code": "USA",
            "metric": "search_interest",
            "period": "2023-01-01",
            "value": "30",
            "unit": "index",
            "source_id": "1",
            "compare_group": "synthetic-group",
        },
        {"country_code": "USA", "metric": "category_share", "value": "50", "source_id": "2"},
    ]
    rows["market_export"] = [
        {
            "country_code": "USA",
            "metric": "export_value",
            "period": "2023-01",
            "value": "10",
            "source_id": "1",
        }
    ]
    rows["market_extra"] = [
        {"metric": "channel_share", "source_id": "2"},
        {"metric": "cleanser_export_usd", "source_id": "1"},
    ]
    for name, columns in BASELINE_HEADERS.items():
        table(base / "1_DB표" / f"{name}.csv", columns, rows[name])
    neo = [
        {
            "evidence_key": "E1",
            "ingredient_id": "I1",
            "paper_id": "BASE",
            "sentence": "Invented positive observation.",
            "evidence_type": "efficacy",
            "evidence_rank": "1",
            "review_status": "자동 추출",
        },
        {
            "evidence_key": "E2",
            "ingredient_id": "I1",
            "paper_id": "BASE",
            "sentence": "Invented opposing observation.",
            "evidence_type": "efficacy",
            "evidence_rank": "9",
            "exclude_reason": "효과 없음·나빠짐",
        },
        {
            "evidence_key": "E3",
            "ingredient_id": "I2",
            "paper_id": "BASE",
            "sentence": "Invented concentration reference.",
            "evidence_type": "concentration",
        },
    ]
    table(base / "2_Neo4j용/evidence_neo4j.csv", NEO_HEADERS, neo)
    train = [
        {
            "task": "ingredient_consult",
            "ingredient_id": "I1",
            "name": "성분가",
            "effects": ["보습"],
            "fold": 1,
            "service_deferred": deferred,
            "fact": {
                "fact_id": f"F{i}",
                "value": "Invented training candidate.",
                "source_ids": ["BASE"],
            },
        }
        for i, deferred in enumerate((False, True), 1)
    ]
    train_path = base / "4_sLLM학습후보/evidence_candidates.jsonl"
    train_path.parent.mkdir()
    train_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in train), encoding="utf8"
    )

    raw = sup / "raw"
    raw.mkdir(parents=True)
    repeated = "Invented laboratory statement for checking source offsets. " * 5
    jats = f"""<article><front><article-meta><abstract><p>Invented abstract.</p></abstract>
    </article-meta></front><body><sec><title>Results</title><p>{repeated}</p><p>{repeated}</p>
    <table-wrap id="t1"><label>Table 1</label><caption><p>Invented table caption.</p></caption>
    <table><tr><th>Quantity</th><th>Unit</th></tr><tr><td>2</td><td>example</td></tr></table>
    <table-wrap-foot><fn><p>Keep this invented scope footnote.</p></fn>
    </table-wrap-foot></table-wrap>
    <fig><caption><p>Figure text must not become a paragraph chunk.</p></caption></fig>
    </sec></body><back><ref-list><ref>Not a study result.</ref></ref-list></back></article>"""
    bioc = """<collection><document><passage><infon key="type">front</infon>
    <infon key="section_type">TITLE</infon><text>Not a body paragraph</text></passage>
    <passage><infon key="type">paragraph</infon><infon key="section_type">RESULTS</infon>
    <text>Invented body of a held paper.</text></passage>
    <passage><infon key="type">ref</infon><infon key="section_type">REF</infon>
    <text>References must not be retrieved as findings.</text></passage>
    <passage><infon key="type">table_caption</infon><infon key="id">t2</infon>
    <text>Keep the table caption.</text></passage>
    <passage><infon key="type">table</infon><infon key="id">t2</infon>
    <text>Header\tValue\nExample\t3</text></passage></document></collection>"""
    source_rows, new_rows = [], []
    for i, (filename, text, state) in enumerate(
        [("a.xml", jats, "검토 후보"), ("b.xml", bioc, "보류")], 1
    ):
        (raw / filename).write_bytes(text.encode("utf8"))
        pid = f"NEW{i}"
        url = f"https://example.invalid/{pid}"
        source_rows.append(
            {
                "file": f"raw/{filename}",
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "paper_id": pid,
                "url": url,
                "license": "cc by",
            }
        )
        new_rows.append(
            {
                "paper_id": pid,
                "doi": f"10.1234/new{i}",
                "title": f"Invented paper {i}",
                "authors": "Example Author",
                "year": "2025",
                "license": "cc by",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "fulltext_file": f"raw/{filename}",
                "study_scope": "합성 테스트 자료",
                "candidate_ingredient_ids": "I1",
                "disposition": state,
                "review_note": "Synthetic fixture; no actual efficacy claim.",
                "url": url,
            }
        )
    table(sup / "논문_신규2편_검토정리.csv", NEW_PAPER_HEADERS, new_rows)
    supplementary = {
        "원문출처_manifest.csv": source_rows,
        "제조사_CGMP_공식대조자료.csv": [
            {
                "registry_number": "10",
                "manufacturer_name": "합성회사",
                "site_address": "합성주소",
                "registry_status": "폐업",
                "as_of": "2025-03-01",
            },
            {
                "registry_number": "20",
                "manufacturer_name": "합성회사",
                "site_address": "합성주소",
                "registry_status": "원문상 취소·취하 표시 없음",
                "as_of": "2025-03-01",
            },
        ],
        "제조사_공개조건_보완후보.csv": [
            {
                "candidate_vendor_key": "PUBLIC-SYNTHETIC",
                "condition_type": "내용물 생산",
                "public_value": "1000",
                "unit": "개",
                "condition_note": "합성 조건",
            }
        ],
        "시장규모_공식보고서_확인값.csv": [
            {
                "country_code": "USA",
                "dimension": "화장품 전체",
                "period": "2023",
                "value": "101",
                "unit": "bn_usd",
                "report_vintage": "2024",
                "value_type": "E 표시 없음(보고서 기준)",
                "is_market_target": "true",
            },
            {
                "country_code": "KOR",
                "dimension": "화장품 전체",
                "period": "2024",
                "value": "4",
                "unit": "bn_usd",
                "report_vintage": "2024",
                "value_type": "전망(E)",
                "is_market_target": "false",
            },
        ],
        "공식자료_출처및중복대조.csv": [
            {"source_key": "jp_synthetic", "url": "https://example.invalid"}
        ],
    }
    for filename, columns in SUPPLEMENT_HEADERS.items():
        table(sup / filename, columns, supplementary[filename])
    return QualityConfig(base, sup, out, chunk_chars=80, overlap_chars=15)
