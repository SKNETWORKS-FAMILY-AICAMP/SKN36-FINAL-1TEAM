"""ingredients.csv의 효능에 논문 근거 등급(A~D)을 붙이고 A·B·C 효능을 더함 (2026-12-24 사용자 결정)

입력: 전처리데이터/ingredients.csv(03), regulations.csv(05), evidence.csv(12),
      Neo4j용/evidence_neo4j.csv(27), effects_extra.csv(이 폴더)
출력: ingredients.csv(effect_codes·effect_basis만 고침), _기록/ingredients_검수_논문효능.csv
12 → 26 → 27 → 13 순서로 돌린다. 03을 다시 돌리면 13도 다시 돌린다.

등급(쓸 수 있는 논문 = evidence_rank가 9가 아닌 문장의 논문)
  A: 사람에게 바른 직접 결과 논문 2편 이상이고 효과 없음·나쁨 논문보다 많음
  B: 사람 직접 결과 1편 이상, 또는 직접 결과 2편 이상
  C: 직접 결과는 모자라지만 쓸 수 있는 논문 3편 이상
  D: 쓸 수 있는 논문 1~2편
규칙
  - 한 논문은 한쪽에만 셈: 좋은 직접 결과가 있으면 효과 있음,
    직접 결과가 나쁘고 좋은 말은 인용뿐이면 효과 없음
  - '해치지 않았다'거나 다른 물질과 견주기만 한 문장은 효과 없음으로 세지 않음
    (evidence_row_labels.csv에서 '효능 근거 아님'으로 표시)
  - A·B·C는 effect_codes에 넣고, D는 effect_basis의 '_참고'에만 적음
    (백엔드 추천은 등급을 보지 않아, D를 넣으면 논문 1편뿐인 성분이 앞에 나올 수 있음)
  - 공식 자료(CosIng·식약처 고시)로 정한 효능은 지우지 않고 등급만 붙임.
    쓸 수 있는 논문이 없으면 등급 없이 공식 출처만 남김
  - 한국 금지 성분은 등급과 상관없이 '_참고'에만 적음
  - 자외선은 식약처 고시로만 넣고 논문으로는 넣지 않음
  - 읽고 뺀 논문(READ_OUT)은 세지 않음
논문 수는 그 효능을 말한 논문의 수이며 효과가 증명된 수가 아니다. 모두 사람 검수 전이다.
여러 번 돌려도 결과가 같다(전에 13이 넣은 것은 지우고 다시 계산).
"""

import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I에서도 _common을 찾게
from _common import FEW_PAPERS, LOG, OUT, PAPER_BASIS, REFER, rd, require, table_cols, write

HERE = os.path.dirname(os.path.abspath(__file__))
REVIEW = "자동 추출·검수 전"
FEW_READ = f"{FEW_PAPERS}(읽고 정함)"
REFER_ONLY = "참고"
# 자료를 확인할 때 보는 짧은 설명(성분 조회 API는 넘기지 않음)
LABELS = {"A": "", "B": "근거가 적음", "C": "주로 인용 근거", "D": "근거 부족"}
SHOWN = ("A", "B", "C")
SUN = "자외선"
BANNED_NOTE = "한국 금지 성분 · 추천에 쓰지 않음"
SUN_NOTE = "자외선은 식약처 고시 성분만 표시"
RANK_HUMAN, RANK_LAB, RANK_UNUSED = "1", "2", "9"
NO_EFFECT = "효과 없음·나빠짐"
RESULT_TYPES = ("직접 결과", "함께 시험한 결과")
NOT_APPLIED = ("먹음", "주사·미세바늘")
# 13이 공식 효능에 덧붙이는 칸(다시 돌릴 때 지움)
GRADE_FIELDS = ("등급", "표시", "사람 논문 수", "직접 논문 수", "효과 없음 논문 수")
LOG_COLS = ["ingredient_id", "name_ko", "is_core", "effect_code", "등급", "사람 논문 수"]
LOG_COLS += ["직접 논문 수", "효과 없음 논문 수", "논문 수", "공식 자료", "넣은 곳", "이유"]
# 2026-12-23 PR #47 검토에서 읽고 뺀 것(사용자 승인): (논문, 표준 INCI, 효능) → 이유
READ_OUT = {
    ("PMC12417306", "SODIUM DNA", "보습"): "히알루론산과 섞는 주사의 앞으로의 연구 제안",
    ("PMC13207747", "SODIUM DNA", "보습"): "보습은 함께 쓴 히알루론산의 역할",
    ("PMC13256218", "SODIUM DNA", "보습"): "보습은 함께 쓴 히알루론산의 역할",
    ("PMC13353946", "SODIUM DNA", "보습"): "보습만으로는 결과를 설명할 수 없다는 문장",
    ("PMC13830184", "CAFFEINE", "주름"): "쥐에게 먹인 시험",
    ("PMC13530080", "CAFFEINE", "주름"): "mg/kg으로 투여한 동물 상처 시험",
    ("PMC13264829", "SODIUM DNA", "장벽"): "시술 뒤 장벽이 없을 때 투과가 늘어난다는 문장",
    (
        "PMC13801838",
        "SODIUM DNA",
        "장벽",
    ): "PDRN은 비교 대상이고 장벽 개선을 직접 보여 주지 않는다고 적음",
    ("PMC10608815", "GLUCONOLACTONE", "각질"): "화학 구조 그림의 설명 글자",
    ("PMC13685726", "CERAMIDE NP", "보습"): "시판 보습제의 성분 나열",
    ("PMC12844149", "BUTYROSPERMUM PARKII (SHEA) BUTTER", "보습"): "크림 재료를 나열한 문장",
    ("PMC11900206", "BUTYROSPERMUM PARKII (SHEA) BUTTER", "보습"): "함께 쓴 크림의 성분 나열",
    (
        "PMC10220966",
        "BUTYROSPERMUM PARKII (SHEA) BUTTER",
        "항산화",
    ): "항산화는 함께 쓴 감마오리자놀의 역할",
    ("PMC12844149", "BUTYROSPERMUM PARKII (SHEA) BUTTER", "항산화"): "여러 재료를 묶어 말한 문장",
    ("PMC10422440", "GLABRIDIN", "항산화"): "항산화는 함께 쓴 3-O-에틸아스코빅애씨드의 역할",
    (
        "PMC13516491",
        "GLABRIDIN",
        "항산화",
    ): "활성산소에 반응하는 전달체가 글라브리딘을 내보냈다는 문장",
    ("PMC12692092", "GLABRIDIN", "항산화"): "감초 성분이 조건에 따라 산화를 돕기도 한다는 문장",
    ("PMC13604101", "ECTOIN", "미백"): "멜라닌 지수에 차이가 없었다는 결과",
    ("PMC13799861", "ECTOIN", "미백"): "색소에 대한 효과의 근거가 약하다고 적음",
}


def grade_of(count):
    """논문 수 묶음 → 등급. 쓸 수 있는 논문이 없으면 ''"""
    human, direct, against, total = (len(count[k]) for k in ("human", "direct", "against", "all"))
    if human >= 2 and human > against:
        return "A"
    if human >= 1 or direct >= 2:
        return "B"
    if total >= 3:
        return "C"
    return "D" if total else ""


def count_papers(rows, inci_of):
    """{성분: {효능: {human·direct·against·all: 논문 묶음}}}과 실제로 쓰인 READ_OUT"""
    counts = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    used = set()
    for r in rows:
        if r["evidence_type"] != "efficacy" or r["review_status"] == "오탐 제외":
            continue
        key = (r["paper_id"], inci_of[r["ingredient_id"]], r["effect_code"])
        if key in READ_OUT:
            used.add(key)
            continue
        count = counts[r["ingredient_id"]][r["effect_code"]]
        rank, paper = r["evidence_rank"], r["paper_id"]
        if (
            r["exclude_reason"] == NO_EFFECT
            and r["finding_type"] in RESULT_TYPES
            and r["test_route"] not in NOT_APPLIED
        ):
            count["against"].add(paper)
        if rank == RANK_UNUSED:
            continue
        count["all"].add(paper)
        if rank in (RANK_HUMAN, RANK_LAB):
            count["direct"].add(paper)
        if rank == RANK_HUMAN:
            count["human"].add(paper)
    for effects in counts.values():
        for count in effects.values():
            one_side_only(count)
    return counts, used


def one_side_only(count):
    """한 논문이 효과 있음과 없음에 함께 들어가지 않게 한쪽만 남김"""
    count["against"] -= count["direct"]
    count["all"] -= count["against"]


def official_only(row):
    """전에 13이 넣은 것을 지우고 공식 자료로 정한 효능만 남김"""
    basis = json.loads(row["effect_basis"]) if row["effect_basis"] else {}
    out = {}
    for effect, item in basis.items():
        if effect.startswith("_") or PAPER_BASIS in item["근거"]:
            continue
        item = {k: v for k, v in item.items() if k not in GRADE_FIELDS}
        out[effect] = {**item, "논문 수": None}
    return out


def graded(sources, count, review, note=""):
    grade = grade_of(count)
    item = {"근거": sources, "논문 수": len(count["all"]), "검수": review}
    if grade:
        item.update({"등급": grade, "표시": LABELS[grade]})
        item.update({"사람 논문 수": len(count["human"]), "직접 논문 수": len(count["direct"])})
        item["효과 없음 논문 수"] = len(count["against"])
    if note:
        item["설명"] = note
    return item


def fill(row, counts, extras, banned):
    """한 성분의 effect_codes·effect_basis를 다시 만들고 기록할 줄을 돌려줌"""
    basis, refer, lines = official_only(row), {}, []
    added = []
    for effect in sorted(set(counts) | set(extras)):
        count = counts.get(effect) or defaultdict(set)
        grade, extra = grade_of(count), extras.get(effect)
        official = effect in basis
        place, why = "", ""
        if official:
            if grade:
                basis[effect] = graded(basis[effect]["근거"], count, basis[effect]["검수"])
            place, why = "effect_codes", "공식 자료"
        elif grade in SHOWN and not banned and effect != SUN:
            added.append((grade, -len(count["all"]), effect))
            place = "effect_codes"
        elif grade or extra:
            why = BANNED_NOTE if banned else SUN_NOTE if effect == SUN and grade in SHOWN else ""
            if grade in SHOWN:
                source = PAPER_BASIS
            elif not grade or (extra and extra["level"] == REFER_ONLY):
                source = REFER_ONLY
            else:
                source = FEW_READ if extra else FEW_PAPERS
            note = why or (extra["note"] if extra else "")
            refer[effect] = graded([source], count, REVIEW, note)
            place = REFER
            why = why or ("논문 1~2편" if grade else "쓸 수 있는 논문 없음")
        else:
            why = "쓸 수 있는 논문 없음"
        lines.append(
            {
                "ingredient_id": row["ingredient_id"],
                "name_ko": row["name_ko"],
                "is_core": row["is_core"],
                "effect_code": effect,
                "등급": grade,
                "사람 논문 수": len(count["human"]),
                "직접 논문 수": len(count["direct"]),
                "효과 없음 논문 수": len(count["against"]),
                "논문 수": len(count["all"]),
                "공식 자료": "·".join(basis[effect]["근거"]) if official else "",
                "넣은 곳": place,
                "이유": why,
            }
        )
    for _, _, effect in sorted(added):
        basis[effect] = graded([PAPER_BASIS], counts[effect], REVIEW)
    codes = list(basis)
    if refer:
        basis[REFER] = refer
    row["effect_codes"] = "{" + ",".join(f'"{c}"' for c in codes) + "}" if codes else ""
    row["effect_basis"] = json.dumps(basis, ensure_ascii=False) if basis else ""
    return lines


def load_extras(evidence, inci_of):
    """effects_extra.csv → {INCI: {효능: 줄}}. 적힌 논문 문장이 evidence에 없으면 멈춤"""
    have = {(r["paper_id"], inci_of[r["ingredient_id"]], r["effect_code"]) for r in evidence}
    known = {inci for _, inci, _ in have}
    extras = defaultdict(dict)
    for x in rd(os.path.join(HERE, "effects_extra.csv")):
        papers = [p for p in x["paper_ids"].split(";") if p]
        ok = x["level"] == REFER_ONLY or (x["level"] == FEW_PAPERS and papers)
        require(ok, ("effects_extra.csv 구분", x))
        missing = [p for p in papers if (p, x["inci"], x["effect_code"]) not in have]
        require(
            x["inci"] not in known or not missing,
            ("effects_extra.csv의 논문 문장이 evidence에 없음", x, missing),
        )
        extras[x["inci"]][x["effect_code"]] = x
    return extras


def main():
    ingredients = rd(os.path.join(OUT, "ingredients.csv"))
    inci_of = {r["ingredient_id"]: r["inci_name"] for r in ingredients}
    evidence = [
        r for r in rd(os.path.join(OUT, "evidence.csv")) if r["evidence_type"] == "efficacy"
    ]
    labeled = rd(os.path.join(OUT, "Neo4j용", "evidence_neo4j.csv"))
    same = ("paper_id", "ingredient_id", "effect_code", "sentence", "relation", "review_status")
    in_both = [
        r for r in labeled if r["evidence_type"] == "efficacy" and r["in_evidence_csv"] == "true"
    ]
    require(
        Counter(tuple(r[c] for c in same) for r in evidence)
        == Counter(tuple(r[c] for c in same) for r in in_both),
        "evidence_neo4j.csv가 evidence.csv와 다름 — 12 다음에 27을 먼저 돌릴 것",
    )
    regulations = rd(os.path.join(OUT, "regulations.csv"))
    prohibited = {
        r["ingredient_id"]
        for r in regulations
        if r["jurisdiction_code"] == "KR" and r["status"] == "prohibited"
    }
    counts, used = count_papers(labeled, inci_of)
    # 문장이 있는 성분인데 목록의 논문이 안 나오면 원본이 바뀐 것
    known = {inci_of[r["ingredient_id"]] for r in evidence}
    stale = {k for k in READ_OUT if k[1] in known} - used
    require(not stale, ("읽고 뺀 효능 논문이 근거에 없음 — 목록을 다시 볼 것", stale))
    extras = load_extras(evidence, inci_of)

    log = []
    for row in ingredients:
        iid = row["ingredient_id"]
        log += fill(row, counts.get(iid, {}), extras.get(row["inci_name"], {}), iid in prohibited)
    write(os.path.join(OUT, "ingredients.csv"), ingredients, table_cols("ingredients"))
    write(os.path.join(LOG, "ingredients_검수_논문효능.csv"), log, LOG_COLS, bom=True)
    print("효능 등급", sorted(Counter(x["등급"] or "없음" for x in log).items()))
    new = [x for x in log if x["넣은 곳"] == "effect_codes" and not x["공식 자료"]]
    print("논문으로 넣은 효능", len(new), "· 참고에만", sum(x["넣은 곳"] == REFER for x in log))


if __name__ == "__main__":
    main()
