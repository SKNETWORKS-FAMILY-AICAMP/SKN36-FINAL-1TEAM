"""12_evidence가 쓰는 순수 함수 — 전에 뺐던 조합·수치 문장을 종류를 나눠 되살림 (2026-12-23 사용자 결정)

조합: 수집 단계가 두 성분이 함께 나온 문장을 모은 combo_pair_evidence.csv.
  '시너지'·'주의'는 읽고 고른 것(evidence_added.csv)에만 쓰고, 여기 것은 '시너지 후보'·'주의 후보'·'함께 언급'으로만 넣는다.
수치: 배합 농도가 아닌 % 문장 중 개선율·변화율(result)과 순도(purity). 숫자가 여러 개라 conc_pct에는 넣지 않고 문장만 둔다.
"""

import re

RELATIONS = ("시너지", "주의", "시너지 후보", "주의 후보", "함께 언급")
SIGNAL = {
    "언급만": ("함께 언급",),
    "시너지 후보": ("시너지 후보",),
    "주의 후보": ("주의 후보",),
    "시너지 후보 / 주의 후보": ("시너지 후보", "주의 후보"),
}
# '시너지 후보'·'주의 후보'였지만 읽어 보니 두 성분을 비교·나열한 문장 → '함께 언급'으로 넣음
MENTION_ONLY = {
    "PMC10650847": "투과 촉진제를 나열한 문장",
    "PMC11743331": "두 성분을 비교한 시험",
    "PMC13028802": "두 성분을 비교한 시험",
    "PMC12710018": "효모의 레티놀·레티날 생산량",
    "PMC12703875": "양을 대상으로 한 시험",
    "PMC10067560": "여드름 약 처방 통계",
    "PMC10600523": "쌀겨기름 성분을 나열한 문장",
    "PMC13373746": "바쿠치올을 바꾼 새 물질의 시험",
    "PMC13090805": "젖산균 시험(락틱애씨드를 바른 것이 아님)",
    "PMC13702442": "레티놀이 피부 속 히알루론산을 늘린 결과",
    "PMC13530080": "동물 상처 시험의 약물 나열",
    "PMC12471997": "자외선차단제가 자극이 적다는 문장(주의가 아님)",
}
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
    """배합 농도가 아닌 % 문장의 종류: 'purity'(순도) · 'result'(개선율·변화율) · ''(넣지 않음)"""
    s = CI.sub(" ", sentence)
    m = PURITY.search(s)
    if m and float(re.search(r"\d+(?:\.\d+)?(?=\s*%)", m.group()).group()) >= MIN_PURITY:
        return "purity"
    return "result" if RESULT.search(s) else ""


def combo_rows(raw, find_id, papers, have, clean):
    """(넣을 행, 뺀 행). find_id(INCI) → 성분 ID 또는 ''. have = 이미 읽고 고른 (성분 A, 성분 B, 논문)"""
    rows, out, seen = [], [], set()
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
        if (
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
        for rel in ("함께 언급",) if pid in MENTION_ONLY else SIGNAL[r["signal"]]:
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
