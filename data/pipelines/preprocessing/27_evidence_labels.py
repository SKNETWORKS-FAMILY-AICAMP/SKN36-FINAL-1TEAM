"""Neo4j용/evidence_neo4j.csv 생성 — evidence.csv에 읽은 판정과 쓰는 순서를 붙임

쓰는 순서(evidence_rank)는 evidence.csv에도 채운다. 성분 API(TL-03)가 DB에서 읽어 1·2만 쓴다.

입력: 전처리데이터/evidence.csv(12·26), _기록/evidence_읽고뺌.csv(12),
      _기록/evidence_문장정리.csv(26),
      evidence_reading.csv·evidence_row_labels.csv·evidence_note_owners.csv(이 폴더),
      원본데이터/논문/전체수집_2026-12-24/정리파일_추가분/evidence_neo4j_추가분.csv
출력: 전처리데이터/Neo4j용/evidence_neo4j.csv, 전처리데이터/evidence.csv(evidence_rank 칸)
evidence.csv에 못 넣는 행(DB 규칙에 맞지 않거나 성분 표에 없는 물질의 조합)은
in_evidence_csv=false로 남긴다.
"""

import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I에서도 _common을 찾게
import _evidence_reading as reading_rules
from _common import LOG, OUT, RAW, rd, require, table_cols, write
from _evidence_tidy import RowLabels
from fill_evidence_rank import RANK, with_rank

HERE = os.path.dirname(os.path.abspath(__file__))
COLLECTED = os.path.join(RAW, "논문", "전체수집_2026-12-24", "정리파일_추가분")
LABEL_COLS = [
    "finding_type",
    "result_direction",
    "test_subject",
    "test_route",
    "test_condition",
    "sentence_section",
    "label_method",
    "evidence_rank",
    "exclude_reason",
]
# 성분 표에 없는 물질의 조합: 지우지 않고 Neo4j용에만 표시해 남김
NAME_UNKNOWN = "이름 확인 필요"


def label_of(row, reading, read_key, labels, owners, inci_of):
    """읽은 판정 → 성분별로 고친 판정 → 다른 성분에 대한 조건 글 빼기"""
    label = labels.apply(reading_rules.reading_of(reading, row, read_key), row)
    incis = {inci_of[row[c]] for c in ("ingredient_id", "ingredient_b") if row[c]}
    return reading_rules.own_notes(label, incis, owners)


def labeled(row, label, inci_of, section, in_csv, why_out=""):
    inci = inci_of[row["ingredient_id"]]
    efficacy = row["evidence_type"] == "efficacy"
    if efficacy:
        reason = reading_rules.exclude_reason(label, inci, row["effect_code"])
    else:
        reason = reading_rules.unusable_combo(label) if row["evidence_type"] == "combo" else ""
    # evidence.csv에 없는 행("차이 없음"·"나쁨" 등)은 표시가 빌 수 있어 순서를 정할 때 다시 봄
    mark = row["relation"] or (
        reading_rules.relation_of(label, inci, row["effect_code"]) if efficacy else ""
    )
    return {
        **row,
        "evidence_key": reading_rules.evidence_key(row),
        "finding_type": label["finding_type"],
        "result_direction": label["result_direction"],
        "test_subject": label["test_subject"],
        "test_route": label["test_route"],
        "test_condition": reading_rules.condition_of(label),
        "sentence_section": section,
        "label_method": label["label_method"],
        "evidence_rank": reading_rules.rank_of(label, mark) if efficacy else "",
        "exclude_reason": why_out or reason or (mark if efficacy else ""),
        "in_evidence_csv": "true" if in_csv else "false",
    }


def main():
    # 순서는 여기서 매기므로 입력에서는 읽지 않는다
    cols = [c for c in table_cols("evidence") if c != RANK]
    ingredients = rd(os.path.join(OUT, "ingredients.csv"))
    inci_of = {r["ingredient_id"]: (r["inci_name"] or "").upper() for r in ingredients}
    reading = reading_rules.load_reading(rd(os.path.join(HERE, "evidence_reading.csv")))
    labels = RowLabels(rd(os.path.join(HERE, "evidence_row_labels.csv")), inci_of)
    owners = reading_rules.load_note_owners(rd(os.path.join(HERE, "evidence_note_owners.csv")))
    tidied = rd(os.path.join(LOG, "evidence_문장정리.csv"))
    read_keys = {r["evidence_key"]: r["read_sentence_key"] for r in tidied}
    evidence = rd(os.path.join(OUT, "evidence.csv"))
    extra = rd(os.path.join(COLLECTED, "evidence_neo4j_추가분.csv"))
    section_rows = rd(os.path.join(HERE, "evidence_sections.csv"))
    section_by_key = {(r["paper_id"], r["sentence_key"]): r["section"] for r in section_rows}

    neo_only = [{c: r[c] for c in cols} for r in extra if r["in_evidence_csv"] == "false"]
    why_out = {}
    for r in rd(os.path.join(LOG, "evidence_읽고뺌.csv")):
        if NAME_UNKNOWN in r["reason"]:
            out = {**{c: r[c] for c in cols}, "relation": NAME_UNKNOWN}
            neo_only.append(out)
            why_out[reading_rules.evidence_key(out)] = r["reason"]
    rows = []
    for source, in_csv in ((evidence, True), (neo_only, False)):
        for row in source:
            key = reading_rules.evidence_key(row)
            read_key = read_keys.get(key) or reading_rules.sentence_key(row["sentence"])
            label = label_of(row, reading, read_key, labels, owners, inci_of)
            section = section_by_key.get((row["paper_id"], read_key), "")
            rows.append(labeled(row, label, inci_of, section, in_csv, why_out.get(key, "")))
    labels.check_used()
    keys = Counter(r["evidence_key"] for r in rows)
    require(max(keys.values()) == 1, ("근거 번호가 겹침", keys.most_common(3)))

    os.makedirs(os.path.join(OUT, "Neo4j용"), exist_ok=True)
    out_cols = ["evidence_key", *cols, *LABEL_COLS, "in_evidence_csv"]
    write(os.path.join(OUT, "Neo4j용", "evidence_neo4j.csv"), rows, out_cols)
    write(os.path.join(OUT, "evidence.csv"), with_rank(evidence, rows), table_cols("evidence"))
    efficacy = [r for r in rows if r["evidence_type"] == "efficacy"]
    print(f"evidence_neo4j.csv {len(rows)}행 · evidence.csv에 없는 행 {len(neo_only)}")
    print("효능 근거 순서", sorted(Counter(r["evidence_rank"] for r in efficacy).items()))
    print("쓰지 않는 이유", Counter(r["exclude_reason"] for r in efficacy if r["exclude_reason"]))


if __name__ == "__main__":
    main()
