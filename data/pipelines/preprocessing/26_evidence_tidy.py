"""evidence.csv 다듬기 — 읽고 고칠 행을 고치고, 문장을 정리하고, 같은 문장은 한 행만 남김

12_evidence.py와 apply_ingredient_additions.py 다음, 27_evidence_labels.py 앞에 돌린다.
고친 표에는 원래 문장이 없으므로 다시 돌리려면 12부터 돌린다.

입력: 전처리데이터/evidence.csv, evidence_reading.csv·evidence_row_fixes.csv·evidence_row_labels.csv
출력: 전처리데이터/evidence.csv
      _기록/evidence_문장정리.csv (바뀐 행의 전·후 근거 번호와 읽었을 때의 문장 번호. 27이 읽음)
      _기록/evidence_정리뺌.csv (뺀 행과 이유)
"""

import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I에서도 _common을 찾게
import _evidence_reading as reading_rules
from _common import LOG, OUT, check_len, rd, require, table_cols, write
from _evidence_tidy import RowLabels, drop_repeats, tidy, unify_spelling

HERE = os.path.dirname(os.path.abspath(__file__))
OLD_KEY, READ_KEY = "old_evidence_key", "read_sentence_key"
REPEATED = "같은 논문의 같은 문장(빈칸·문장 부호만 다름)"


def relabel(row, reading, labels, inci_of):
    """성분별 판정을 덮어쓴 뒤 효능 행의 표시를 다시 정한다"""
    label = reading_rules.reading_of(reading, row, row[READ_KEY])
    new = labels.apply(label, row)
    if row["evidence_type"] != "efficacy" or new == label:
        return row
    args = inci_of[row["ingredient_id"]], row["effect_code"]
    # 이름을 확인하다 붙은 표시(_evidence_names)는 판정에서 나온 것이 아니므로 그대로 둔다
    if row["relation"] != reading_rules.relation_of(label, *args):
        return row
    return {**row, "relation": reading_rules.relation_of(new, *args)}


def main():
    path, cols = os.path.join(OUT, "evidence.csv"), table_cols("evidence")
    ingredients = rd(os.path.join(OUT, "ingredients.csv"))
    inci_of = {r["ingredient_id"]: r["inci_name"].upper() for r in ingredients}
    reading = reading_rules.load_reading(rd(os.path.join(HERE, "evidence_reading.csv")))
    labels = RowLabels(rd(os.path.join(HERE, "evidence_row_labels.csv")), inci_of)
    before = [
        {
            **r,
            OLD_KEY: reading_rules.evidence_key(r),
            READ_KEY: reading_rules.sentence_key(r["sentence"]),
        }
        for r in rd(path)
    ]
    fixes = rd(os.path.join(HERE, "evidence_row_fixes.csv"))
    fixed, removed = reading_rules.apply_fixes(before, fixes, inci_of)
    fixed = [{**r, "sentence": tidy(r["sentence"])} for r in fixed]
    kept, repeated = drop_repeats(fixed)
    kept = [relabel(r, reading, labels, inci_of) for r in unify_spelling(kept)]
    labels.check_used()

    keys = [reading_rules.evidence_key(r) for r in kept]
    require(len(set(keys)) == len(keys), ("근거 번호가 겹침", Counter(keys).most_common(3)))
    for row in kept:
        check_len("evidence", row)
    changed = [
        {**r, "evidence_key": key} for r, key in zip(kept, keys, strict=True) if key != r[OLD_KEY]
    ]
    removed += [{**r, "reason": REPEATED} for r in repeated]
    # 쓰는 순서(evidence_rank)는 다음 단계 27이 다시 매기므로 비운다
    write(path, [{c: r[c] for c in cols} | {"evidence_rank": ""} for r in kept], cols)
    record = [OLD_KEY, "evidence_key", READ_KEY, *cols]
    write(os.path.join(LOG, "evidence_문장정리.csv"), changed, record, bom=True)
    record = [OLD_KEY, *cols, "reason"]
    write(
        os.path.join(LOG, "evidence_정리뺌.csv"), removed, record, bom=True, extrasaction="ignore"
    )
    print(f"evidence.csv {len(before)} → {len(kept)}행 · 근거 번호 바뀜 {len(changed)}")
    print(f"뺀 행 {len(removed)} (같은 문장 {len(repeated)})")


if __name__ == "__main__":
    main()
