"""12_evidence가 쓰는 순수 함수 — 전에 뺐던 조합·수치 문장을 종류를 나눠 되살림 (2026-12-23 사용자 결정)

조합: 수집 단계가 두 성분이 함께 나온 문장을 모은 combo_pair_evidence.csv.
  '시너지'·'주의'는 읽고 고른 것(evidence_added.csv)에만 쓰고, 여기 것은 '시너지 후보'·'주의 후보'·'함께 언급'으로만 넣는다.
수치: 배합 농도가 아닌 % 문장. 식은 후보만 찾고, 읽어서 그 성분의 결과로 확인한 것만 개선율(result)로 넣는다.
  그 성분 이야기지만 결과가 아닌 것(흡수율·부작용·섞은 제품·비교 대상 등)은 'number'에 구분을 붙인다. 순도는 purity.
다른 물질이 이어진 것도 버리지 않고 문장에 적힌 성분이 성분 표에 있으면 그 성분으로 옮긴다(inci_to). 옮길 곳이 없는 것만 뺀다.
"""

import re

RELATIONS = ("시너지", "주의", "시너지 후보", "주의 후보", "함께 언급")
SIGNAL = {
    "언급만": ("함께 언급",),
    "시너지 후보": ("시너지 후보",),
    "주의 후보": ("주의 후보",),
    "시너지 후보 / 주의 후보": ("시너지 후보", "주의 후보"),
}
# evidence_restore_review.csv: 되살린 문장을 모두 읽고 정한 판정(2026-12-23 PR #66 검토 반영)
#   조합은 (논문, 성분 A, 성분 B)마다 — 논문 단위로 정하면 같은 논문의 다른 짝까지 바뀜. 표에 없는 짝은 원본의 신호 그대로
#   수치는 (논문, 성분, 문장 첫머리)마다 — 개선율로 뽑힌 문장은 모두 표에 있어야 함(없으면 12가 멈춤)
MENTION, DROP, RESULT_OK, CONC, PURE = "함께 언급", "제외", "개선율", "배합 농도", "순도"
# 그 성분 이야기이지만 개선율이라고 할 수 없는 수치. evidence_type 'number'로 넣고 구분을 relation에 적음
#   비교 대상: 그 성분과 견준 다른 물질의 값 · 피부 속 변화: 바른 것은 다른 물질이고 피부가 가진 그 성분이 변한 값 · 제조·수율: 만드는 과정의 값
NUMBER_KINDS = (
    "흡수·제형", "부작용", "섞은 제품", "먹는 시험", "주사·시술", "시험 농도", "비슷한 물질",
    "비교 대상", "피부 속 변화", "제조·수율",
)  # fmt: skip
# 글리콜릭애씨드가 아니라 고분자 PLGA(lactic-co-glycolic acid)만 나오는 문장
PLGA = re.compile(
    r"(?:poly\W*)?\(?\W*(?:d\W*,?\W*l\W*)?lact\w*(?:\s+acid)?\W*co\W*glycol\w*(?:\s+acid)?|\bPLGA\b",
    re.I,
)
GLYCOLIC = re.compile(r"\bglycolic\b", re.I)

CI = re.compile(r"\b\d+\s*%\s*(?:CIs?\b|confidence|credible)|±\s*[\d.]+\s*%", re.I)
NUM = r"[~≈+\-−–]?\s*\d+(?:\.\d+)?\s*(?:%|percent)"
UP = r"(?:improv|increas|decreas|reduc|enhanc|inhibit|suppress|elevat|declin|drop|lower|higher|great)\w*"
RESULT = re.compile(
    rf"\b{UP}\b[^.;%]{{0,60}}?\b(?:by|to|of|reach\w*)\s+(?:about|approximately|up to|nearly|over|around)?\s*{NUM}"
    rf"|{NUM}\s+(?:\w+\s+){{0,2}}{UP}\b|\(\s*[+\-−–]\s*\d+(?:\.\d+)?\s*%",
    re.I,
)
PURITY = re.compile(
    r"\bpurit(?:y|ies)\b\W{0,4}(?:of|was|is|>|<|=|≥|≤|:|\s)*\W{0,3}\d+(?:\.\d+)?\s*%"
    r"|\d+(?:\.\d+)?\s*%\s*(?:\(\w/\w\)\s*)?(?:purity|pure\b)",
    re.I,
)
MIN_PURITY = 50  # '0.1% pure retinol'은 순도가 아니라 배합 농도


def key(sentence):
    return re.sub(r"\W", "", sentence.lower())


def number_kind(sentence):
    """배합 농도가 아닌 % 문장의 후보 종류: 'purity'(순도) · 'result'(개선율·변화율, 읽고 확인해야 함) · ''(넣지 않음)"""
    s = CI.sub(" ", sentence)
    m = PURITY.search(s)
    if m and float(re.search(r"\d+(?:\.\d+)?(?=\s*%)", m.group()).group()) >= MIN_PURITY:
        return "purity"
    return "result" if RESULT.search(s) else ""


def load_review(rows):
    """판정표 → ({(논문, INCI A, INCI B): 행}, {(논문, INCI): [행]}). INCI A·B는 순서를 가리지 않음"""
    combo, number = {}, {}
    for r in rows:
        if r["kind"] == "조합":
            k = (r["paper_id"], frozenset((r["inci_a"], r["inci_b"])))
            if k in combo or r["decision"] not in (MENTION, DROP):
                raise ValueError(f"판정표의 조합 행이 잘못됨: {r}")
            combo[k] = r
        elif r["kind"] == "수치" and r["decision"] in (DROP, RESULT_OK, CONC, PURE, *NUMBER_KINDS):
            if (r["decision"] == CONC) != bool(r["value"]):
                raise ValueError(f"판정표의 농도 값이 잘못됨: {r}")
            number.setdefault((r["paper_id"], r["inci_a"]), []).append(r)
        else:
            raise ValueError(f"판정표의 구분이 잘못됨: {r}")
    return combo, number


def judge_number(number, pid, inci, sentence):
    """그 문장의 판정 행. 없으면 None, 둘 이상이면 멈춤"""
    hit = [r for r in number.get((pid, inci), []) if sentence.startswith(r["anchor"])]
    if len(hit) > 1:
        raise ValueError(f"판정표의 문장 첫머리가 겹침: {pid} {inci} {sentence[:60]}")
    return hit[0] if hit else None


def combo_rows(raw, find_id, papers, have, clean, review=None, inci_of=None):
    """(넣을 행, 뺀 행). find_id(INCI) → 성분 ID 또는 ''. have = 이미 읽고 고른 (성분 A, 성분 B, 논문)
    review = load_review()의 조합 판정, inci_of = 성분 ID → 표준 INCI. 판정이 있으면 used에 표시"""
    rows, out, seen, review = [], [], set(), review or {}
    for r in raw:
        pid, s = r["pmcid"].strip().upper(), clean(r["evidence_sentences"])
        a, b = find_id(r["a_inci"]), find_id(r["b_inci"])
        why = []
        if not a:
            why.append(f"성분 표에 하나로 정할 수 없는 이름 {r['a_inci']}")
        if not b:
            why.append(f"성분 표에 하나로 정할 수 없는 이름 {r['b_inci']}")
        if pid not in papers:
            why.append("논문 목록(papers)에 없음(철회·주제 밖 등)")
        judged = None
        if a and b and review:
            judged = review.get((pid, frozenset((inci_of[a], inci_of[b]))))
        if not (judged and judged["inci_to"]) and (
            "GLYCOLIC ACID" in (r["a_inci"].upper(), r["b_inci"].upper())
            and PLGA.search(s)
            and not GLYCOLIC.search(PLGA.sub(" ", s))
        ):
            why.append("글리콜릭애씨드가 아니라 고분자 PLGA")
        if a and a == b:
            why.append("같은 성분")
        a, b = sorted((a, b))
        if (a, b, pid) in have:
            why.append("읽고 고른 조합 근거에 이미 있음")
        if judged:
            judged["used"] = True
            if judged["decision"] == DROP:
                why.append("읽고 뺌: " + judged["reason"])
            elif judged["inci_to"]:  # 문장에 적힌 성분으로 바로잡음
                move = dict(x.split(">") for x in judged["inci_to"].split(";"))
                move = {find_id(old): find_id(new) for old, new in move.items()}
                if not all(move.values()) or not set(move) <= {a, b}:
                    raise ValueError(f"판정표의 바꿀 성분이 잘못됨: {judged}")
                a, b = sorted(move.get(x, x) for x in (a, b))
        if why:
            out.append(
                {
                    "pair": r["pair"],
                    "a_inci": r["a_inci"],
                    "b_inci": r["b_inci"],
                    "pmcid": pid,
                    "signal": r["signal"],
                    "문장": s,
                    "사유": " · ".join(why),
                }
            )
            continue
        for rel in (MENTION,) if judged else SIGNAL[r["signal"]]:
            if (a, b, pid, rel) in seen:
                continue
            seen.add((a, b, pid, rel))
            rows.append(
                {
                    "evidence_type": "combo",
                    "ingredient_id": a,
                    "ingredient_b": b,
                    "effect_code": "",
                    "conc_pct": "",
                    "relation": rel,
                    "paper_id": pid,
                    "sentence": s,
                    "review_status": "자동 추출",
                }
            )
    return rows, out
