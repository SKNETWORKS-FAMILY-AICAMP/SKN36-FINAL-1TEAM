"""synth-v0.3 논문 근거 '정리 칸' 모양(민지 님 형식, 예시 17건 기준). 모두 가상.

train_data_v3가 부른다. literature_v2는 이름 풀이(inci) · 조사(josa_ko) · 숫자 조사(num_josa)만
가져다 쓰고 고치지 않는다(2차 데이터를 다시 만들어도 같게).

카드 모양(evidence_card.to_card와 같은 칸 · 순서):
  "{성분}[ ({영어 이름})] 관련 논문 정리: 시험 대상: … / 농도 · 제형: … / 기간: … / 결과: …
   [/ 결과 방향: 좋아짐|차이 없음|나빠짐] / 효능 분류: 분류[, 분류]"

예시 17건에서 가져온 모양(값은 모두 새로 만든 가상 값)
- 시험 대상: "사람(… N명)" · "동물(…쥐(계통) N마리)"(괄호 겹침, 수 없음 가능) ·
  "세포(설명, 세포주)" · 비어 있으면 "적혀 있지 않음"
- 농도 · 제형: "2% 크림", 나열 "0.5%, 1%, 2% 크림" · "10, 25, 50 μg/mL", μM, 원문 단위 메모
  "0.005% 에멀전 (원문 50 ppm)", 일부만 빈 칸 "농도는 적혀 있지 않음, 오일", 함께 든 성분
  "5% 세럼 (가, 나도 함께 듦)"
- 기간: "8주" · "28일" · "한 달" · "1번 바르고 2시간 뒤" · "24시간" · 비어 있으면 "적혀 있지 않음"
- 결과: 유의 여부 · p값 · 비교군이 있기도 없기도 함. 차이 없음은 "차이 없음" · "변화가 없음"
- 효능 분류 9개(12/31 민지 님): 항산화 · 주름 · 미백 · 보습 · 장벽 · 진정 · 피지 · 각질 · 자외선.
  한 근거에 2개가 붙기도 한다.

정답 규칙(12/31 사용자)
- 첫머리에 "○○ 쪽"을 쓰지 않는다. 대상 먼저("사람 연구에서는 …") 또는 결과 먼저
  ("…했다는 사람 연구 결과가 있어요(…)").
- 대상 괄호 안 글자 · 나열 값 · 단위는 그대로. 원문 단위 메모는 옮기지 않아도 된다(앞 값만).
- 카드에 "유의"가 있으면 살리고, 없으면 붙이지 않는다. p값 · 비교군도 카드에 있을 때만.
- 시험 대상이 비면 "시험 대상은 받은 자료에 적혀 있지 않아요."를 한 번. 농도 · 기간이 비면
  말하지 않는다(임시 규칙, 지인 님 확인 전).
- 나빠짐: "질문한 효과와 반대 방향의 결과예요"는 결과 방향 칸이 있을 때만. 칸이 없으면 결과만.
- 함께 든 성분은 이름을 모두 밝히고, 결과 주어는 그 배합 제품. "이 성분만의 효과로 나눌 수 없어요"
  같은 설명 문장은 CO_EXPLAIN 스위치(기본 꺼짐, 지인 님 확인 전).
- 자외선 분류는 "자외선을 쬔 뒤의 …" 같은 손상 지표다. 카드에 "차단"이 없으면 정답에도 없다.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Any

from sllm import literature_v2 as lit

EFFECTS_V3 = ("항산화", "주름", "미백", "보습", "장벽", "진정", "피지", "각질", "자외선")
DIRECTIONS = ("좋아짐", "차이 없음", "나빠짐")
SUBJECT_KO = {"사람": "사람 연구", "동물": "동물 시험", "세포": "세포 시험"}
NOT_STATED = "적혀 있지 않음"
SUBJECT_MISSING_SENTENCE = "시험 대상은 받은 자료에 적혀 있지 않아요."
OPPOSITE = "질문한 효과와 반대 방향의 결과예요"
CO_EXPLAIN = False  # 함께 든 성분 설명 문장(지인 님 확인 전 꺼 둠)
CO_EXPLAIN_SENTENCE = "이 배합에서 본 결과라 이 성분만의 효과로 나눌 수는 없어요."
DIRECTION_LABEL = "결과 방향"


@dataclass(frozen=True)
class Measure:
    name: str
    good: str  # down = 줄어야 좋음, up = 늘어야 좋음


def _m(*pairs: tuple[str, str]) -> tuple[Measure, ...]:
    return tuple(Measure(n, g) for n, g in pairs)


# (효능, 대상) → 측정 항목. 결과 칸에는 이 이름만 나온다(gold_checks_v24.MEASURE_VOCAB가 읽음).
MEASURES: dict[tuple[str, str], tuple[Measure, ...]] = {
    ("보습", "사람"): _m(("피부 수분량", "up"), ("각질층 수분 함량", "up")),
    ("보습", "동물"): _m(
        ("피부 수분 함량", "up"),
    ),
    ("보습", "세포"): _m(("AQP3 발현", "up"), ("히알루론산 생성", "up")),
    ("주름", "사람"): _m(("눈가 주름 깊이", "down"), ("주름 면적", "down")),
    ("주름", "동물"): _m(
        ("피부 주름 면적", "down"),
    ),
    ("주름", "세포"): _m(("I형 프로콜라겐 합성", "up"), ("MMP-1 발현", "down")),
    ("미백", "사람"): _m(("멜라닌 지수", "down"), ("피부 밝기 지수", "up")),
    ("미백", "동물"): _m(
        ("피부 멜라닌 양", "down"),
    ),
    ("미백", "세포"): _m(("멜라닌 함량", "down"), ("티로시나아제 활성", "down")),
    ("항산화", "사람"): _m(
        ("피부 지질 과산화 지표", "down"),
    ),
    ("항산화", "동물"): _m(
        ("피부 말론디알데하이드(MDA) 농도", "down"),
    ),
    ("항산화", "세포"): _m(("활성산소(ROS) 생성", "down"), ("산화 스트레스 뒤 세포 생존율", "up")),
    ("장벽", "사람"): _m(
        ("경피 수분 손실(TEWL)", "down"),
    ),
    ("장벽", "동물"): _m(("경피 수분 손실(TEWL)", "down"), ("피부 세라마이드 함량", "up")),
    ("장벽", "세포"): _m(("필라그린 발현", "up"), ("로리크린 발현", "up")),
    ("진정", "사람"): _m(
        ("피부 붉은기(홍반 지수)", "down"),
    ),
    ("진정", "동물"): _m(("귀 부종 두께", "down"), ("피부 IL-1β 농도", "down")),
    ("진정", "세포"): _m(("IL-6 분비량", "down"), ("산화질소(NO) 생성", "down")),
    ("피지", "사람"): _m(("이마 피지 분비량", "down"), ("염증성 병변 수", "down")),
    ("피지", "동물"): _m(
        ("피지선 크기", "down"),
    ),
    ("피지", "세포"): _m(
        ("피지세포 지질 축적", "down"),
    ),
    ("각질", "사람"): _m(("피부 각질 점수", "down"), ("피부 거칠기 점수", "down")),
    ("각질", "동물"): _m(
        ("각질층 두께", "down"),
    ),
    ("각질", "세포"): _m(
        ("인볼루크린 발현", "up"),
    ),
    ("자외선", "사람"): _m(
        ("자외선을 쬔 뒤의 홍반 지수", "down"),
    ),
    ("자외선", "동물"): _m(
        ("자외선을 쬔 피부의 표피 두께", "down"),
    ),
    ("자외선", "세포"): _m(
        ("자외선(UVB)을 쬔 세포의 생존율", "up"), ("자외선(UVA)으로 생긴 DNA 손상 지표", "down")
    ),
}
# 3차 7판(1/1): 차이 없음 짝의 '효능 이름' 쪽 결과 칸(consult_v3). 측정 이름 대신 효능 말을 쓴다.
# '개선'처럼 긍정으로 읽히는 말은 넣지 않는다(direction_words 검사).
EFFECT_NAME_MEASURES: dict[str, Measure] = {
    e: Measure({"장벽": "피부 장벽 기능", "자외선": "자외선 손상 지표"}.get(e, f"{e} 지표"), "up")
    for e in EFFECTS_V3
}
# 3차 7판: 분류와 질문 주제가 다른 문제(consult_v3 class_diff)에서만 쓰는 측정 이름
EXTRA_CLASS_MEASURES: tuple[Measure, ...] = ()
MEASURE_NAMES = tuple(
    sorted(
        {m.name for ms in MEASURES.values() for m in ms}
        | {m.name for m in EFFECT_NAME_MEASURES.values()}
        | {m.name for m in EXTRA_CLASS_MEASURES},
        key=len,
    )
)

HUMAN_DESC = (
    "건강한 성인", "{a1}~{a2}세 여성", "{a1}~{a2}세 남녀", "건조한 피부를 가진 성인",
    "민감한 피부를 가진 성인", "지성 피부를 가진 성인", "가벼운 피부염이 있는 성인",
)  # fmt: skip
ANIMAL_PRE = ("", "피부 상처를 낸 ", "피부 자극을 준 ", "털을 깎은 ")
ANIMAL_UV_PRE = "자외선(UVB)을 쬔 "
ANIMALS = ("쥐(Sprague-Dawley)", "생쥐(BALB/c)", "털 없는 생쥐(SKH-1)", "기니피그", "생쥐(C57BL/6)")
CELLS: dict[str, tuple[tuple[str, str], ...]] = {
    "보습": (("사람 각질형성세포", "HaCaT"),),
    "장벽": (("사람 각질형성세포", "HaCaT"),),
    "각질": (("사람 각질형성세포", "HaCaT"),),
    "주름": (("사람 섬유아세포", "HDF"),),
    "미백": (("생쥐 흑색종 세포", "B16F10"), ("사람 표피 멜라닌세포", "HEMn")),
    "항산화": (("사람 각질형성세포", "HaCaT"), ("사람 섬유아세포", "HDF")),
    "진정": (("생쥐 대식세포", "RAW 264.7"), ("사람 각질형성세포", "HaCaT")),
    "피지": (("사람 피지세포", "SZ95"),),
    "자외선": (("사람 각질형성세포", "HaCaT"), ("사람 섬유아세포", "HDF")),
}
CELL_LINES = tuple(sorted({c for cs in CELLS.values() for _d, c in cs}))

CMP_GOOD = {
    "사람": ("위약군보다 ", "처음보다 ", "기제를 바른 쪽보다 ", ""),
    "동물": ("아무것도 바르지 않은 군보다 ", "기제만 바른 군보다 ", ""),
    "세포": ("처리하지 않은 세포보다 ", ""),
    None: ("처음보다 ", ""),
}
CMP_NODIFF = {
    "사람": ("위약군과 비교해 ", "기제를 바른 쪽과 비교해 ", ""),
    "동물": ("기제만 바른 군과 비교해 ", ""),
    "세포": ("처리하지 않은 세포와 비교해 ", ""),
    None: ("",),
}
# 3차 7판(Codex S69): 같은 측정으로 엇갈린 두 결과는 비교군도 같게 쓴다(좋아짐 말, 차이 없음 말)
CMP_PAIRS = {
    "사람": ("위약군보다 ", "위약군과 비교해 "),
    "동물": ("아무것도 바르지 않은 군보다 ", "아무것도 바르지 않은 군과 비교해 "),
    "세포": ("처리하지 않은 세포보다 ", "처리하지 않은 세포와 비교해 "),
}
FORMS = ("크림", "세럼", "토너", "에멀전", "겔", "바르는 제품", "로션")
PARTIAL_FORMS = ("크림", "오일", "세럼", "바름")
CONCS = ("0.1", "0.5", "1", "2", "3", "5", "10")
LIST_CONCS = ("0.5", "1", "2", "5", "10", "20")
MEMO_PPM = (("0.005", "50"), ("0.01", "100"), ("0.02", "200"), ("0.05", "500"))
CELL_UGML = ("10", "25", "50", "100")
CELL_UM = ("5", "10", "20", "40", "100")
MEMO_MMOL = (("100", "0.1"), ("250", "0.25"), ("1000", "1"))
P_GOOD = ("p < 0.05", "p < 0.01", "p < 0.001")
P_NODIFF = ("p = 0.21", "p = 0.38", "p = 0.47", "p = 0.64")
VERB = {  # (카드, 답 끝, 답 '…다는', 답 '…고')
    "down": ("감소함", "감소했어요", "감소했다는", "감소했고"),
    "up": ("증가함", "증가했어요", "증가했다는", "증가했고"),
}
# 3차 7판(1/1, 조정안 1절): 결과 방향 칸 60 → 85%. 8절: "기제" 비교군은 4.5% 안팎으로 줄인다.
GIJE_SHARE = 0.045
RATES = {  # 강제하지 않을 때의 비율(표본 · 전체 생성에서 실측을 보고한다)
    "field": 0.85, "en": 0.2, "two": 0.2, "listed": 0.12, "memo": 0.06,
    "dose_missing": 0.05, "dose_partial": 0.10, "dur_missing": 0.08, "um": 0.4,
    "sig": 0.6, "p": 0.5, "result_first": 0.5,
}  # fmt: skip
# 카드 하나에 붙는 검사 표시(표본 표 · 보고용)
TAGS = ("결과 방향 칸", "영어 이름", "분류 2개", "나열 값", "원문 단위 메모", "농도 빈 칸",
        "농도 일부 빈 칸", "기간 빈 칸", "μM", "μg/mL", "유의", "p값", "함께 든 성분")  # fmt: skip


def _cmp_pick(rng: random.Random, options: tuple[str, ...]) -> str:
    """비교군 말 하나. "기제"가 든 말은 전체의 약 GIJE_SHARE만 나오게 가중치를 준다(8절)."""
    plain = sum("기제" not in o for o in options)
    w_gije = GIJE_SHARE * plain / (1 - GIJE_SHARE) if plain else 1.0
    weights = [w_gije if "기제" in o else 1.0 for o in options]
    return rng.choices(options, weights)[0]


def _f(x: float) -> str:
    return f"{x:.1f}"


def _pick(rng: random.Random, rate: float) -> bool:
    return rng.random() < rate


def _force(opts: dict[str, Any], key: str, drawn: Any) -> Any:
    """뽑은 값(drawn)을 opts에 값이 있으면 바꾼다. 뽑기는 늘 먼저 해서 rng 소비가 같게 한다
    (결과 방향 칸만 다른 짝을 같은 rng 상태에서 만들 수 있게)."""
    return opts[key] if opts.get(key) is not None else drawn


def subject_paren(rng: random.Random, subject: str | None, effect: str,
                  opts: dict[str, Any]) -> tuple[str, str]:  # fmt: skip
    """(카드의 시험 대상 칸, 괄호 안 글자). 비어 있으면 ("적혀 있지 않음", "")."""
    a1, a2 = rng.choice(("20", "25", "30", "35")), rng.choice(("45", "50", "55", "60"))
    n, na = str(rng.randrange(20, 62, 2)), rng.choice(("6", "8", "10", "12", "16"))
    desc = rng.choice(HUMAN_DESC).format(a1=a1, a2=a2)
    human_form = rng.choices(("full", "desc", "count"), (7, 1.5, 1.5))[0]
    pre, animal = rng.choice(ANIMAL_PRE), rng.choice(ANIMALS)
    with_count = rng.random() < 0.7
    cell = rng.choice(CELLS[effect])
    if subject is None:
        return NOT_STATED, ""
    if subject == "사람":
        human_form = _force(opts, "human_form", human_form)
        inner = {"full": f"{desc} {n}명", "desc": desc, "count": f"시험 참가자 {n}명"}[human_form]
    elif subject == "동물":
        if effect == "자외선":
            pre = ANIMAL_UV_PRE
        elif animal.startswith("털 없는") and pre == "털을 깎은 ":
            pre = ""
        inner = f"{pre}{animal}" + (f" {na}마리" if with_count else "")
    else:
        inner = f"{cell[0]}, {cell[1]}"
    return f"{subject}({inner})", inner


def cell_in_sentence(inner: str) -> str:
    """문장 안의 세포 이름: "사람 각질형성세포, HaCaT" → "사람 각질형성세포(HaCaT)"
    (1/1 사용자 표본 확인). 결과 먼저 문장의 괄호 나열(… · …)은 그대로 둔다."""
    kind, sep, line = inner.partition(", ")
    return f"{kind}({line})" if sep else inner


def dose_text(rng: random.Random, subject: str | None, co: list[str],
              opts: dict[str, Any], name: str = "") -> dict[str, Any]:  # fmt: skip
    """농도 · 제형 칸과 정답 재료. kind: single · listed · memo · partial · missing · co.
    3차(1/1 사용자 표본 확인): 이름이 "오일"로 끝나는 성분에는 제형 "오일"을 쓰지 않는다."""
    form, c = rng.choice(FORMS), rng.choice(CONCS)
    listed = sorted(rng.sample(LIST_CONCS, 3), key=float)
    memo = rng.choice(MEMO_PPM)
    partial = rng.choice(PARTIAL_FORMS)
    if name.endswith("오일") and partial == "오일":
        partial = "바름"  # 난수를 더 뽑지 않는다(다른 카드의 뽑기가 밀리지 않게)
    ug, um = rng.choice(CELL_UGML), rng.choice(CELL_UM)
    ug3 = sorted(rng.sample(CELL_UGML, 3), key=float)
    um3 = sorted(rng.sample(CELL_UM, 3), key=float)
    mmol = rng.choice(MEMO_MMOL)
    roll = rng.random()
    unit = _force(opts, "unit", "um" if _pick(rng, RATES["um"]) else "ugml")
    edges = (("missing", RATES["dose_missing"]), ("partial", RATES["dose_partial"]),
             ("listed", RATES["listed"]), ("memo", RATES["memo"]))  # fmt: skip
    kind, acc = "single", 0.0
    for k, w in edges:
        acc += w
        if roll < acc:
            kind = k
            break
    if co:
        kind = "co"
    elif kind == "partial" and subject == "세포":
        kind = "single"
    kind = _force(opts, "dose", kind)
    if subject == "세포" and kind in ("partial", "co"):
        kind = "single"
    out: dict[str, Any] = {"kind": kind, "form": form, "unit": None, "co": list(co)}
    if subject == "세포":
        sym = "μM" if unit == "um" else "μg/mL"
        out["unit"] = sym
        if kind == "missing":
            out.update(text=NOT_STATED, numbers=[])
        elif kind == "listed":
            vals = um3 if unit == "um" else ug3
            listed_s = f"{', '.join(vals)} {sym}"
            out.update(text=listed_s, main=listed_s, numbers=vals)
        elif kind == "memo":
            out.update(text=f"{mmol[0]} μM (원문 {mmol[1]} mmol/L)", main=f"{mmol[0]} μM",
                       numbers=[mmol[0]], unit="μM")  # fmt: skip
        else:
            v = um if unit == "um" else ug
            out.update(text=f"{v} {sym}", main=f"{v} {sym}", numbers=[v])
        return out
    if kind == "missing":
        out.update(text=NOT_STATED, numbers=[])
    elif kind == "partial":
        out.update(text=f"농도는 {NOT_STATED}, {partial}", form=partial, numbers=[])
    elif kind == "listed":
        listed_s = ", ".join(f"{x}%" for x in listed)
        out.update(text=f"{listed_s} {form}", main=listed_s, numbers=listed)
    elif kind == "memo":
        out.update(text=f"{memo[0]}% {form} (원문 {memo[1]} ppm)", main=f"{memo[0]}%",
                   numbers=[memo[0]])  # fmt: skip
    elif kind == "co":
        names = ", ".join(co)
        out.update(text=f"{c}% {form} ({names}도 함께 듦)", main=f"{c}%", numbers=[c])
    else:
        out.update(text=f"{c}% {form}", main=f"{c}%", numbers=[c])
    return out


def duration_text(rng: random.Random, subject: str | None, opts: dict[str, Any]) -> str:
    w_h, d_h, h_h = (
        rng.choice(("2", "4", "6", "8", "12")),
        rng.choice(("28", "42", "56")),
        (rng.choice(("2", "3", "6"))),
    )
    w_a, d_a = rng.choice(("2", "3", "4", "6")), rng.choice(("7", "10", "21", "28"))
    h_c, dd_c = rng.choice(("6", "12", "24", "72")), rng.choice(("1", "3"))
    missing = _force(opts, "dur_missing", _pick(rng, RATES["dur_missing"]))
    pick = rng.random()
    if missing:
        return NOT_STATED
    if subject == "세포":
        return f"{h_c}시간" if pick < 0.75 else f"{dd_c}일"
    if subject == "동물":
        return f"{w_a}주" if pick < 0.6 else f"{d_a}일"
    if pick < 0.5:
        return f"{w_h}주"
    if pick < 0.7:
        return f"{d_h}일"
    if pick < 0.8:
        return "한 달"
    if pick < 0.88:
        return "두 달"
    return f"1번 바르고 {h_h}시간 뒤"


def result_text(rng: random.Random, measure: Measure, subject: str | None, direction: str,
                opts: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """결과 칸(카드)과 정답 재료(끝 · '…다는' · '…고')."""
    sig = _force(opts, "sig", _pick(rng, RATES["sig"]))
    with_p = _pick(rng, RATES["p"])
    p_good, p_nd = rng.choice(P_GOOD), rng.choice(P_NODIFF)
    cmp_good, cmp_nd = _cmp_pick(rng, CMP_GOOD[subject]), _cmp_pick(rng, CMP_NODIFF[subject])
    style = rng.choice(("none", "pct", "fromto", "fold"))
    if opts.get("cmp") == "pair" and subject in CMP_PAIRS:  # 3차 7판: 엇갈림은 같은 비교군
        cmp_good, cmp_nd = CMP_PAIRS[subject]
        style = "pct" if style in ("fromto", "fold") else style
    base, delta = rng.uniform(20, 60), rng.uniform(3, 12)
    pct, fold = _f(rng.uniform(8, 35)), rng.choice(("1.4", "2.3", "2.9", "3.2"))
    nd_style = rng.choice(("sig", "change", "plain"))
    m = measure.name
    m_i, m_e = lit.josa_ko(m, "이/가"), f"{m}에"
    numbers: list[str] = []
    p = ""
    if direction == "차이 없음":
        nd_style = "plain" if opts.get("sig") is False else nd_style
        nd_style = "sig" if opts.get("sig") is True and nd_style == "plain" else nd_style
        if nd_style == "sig":
            body = f"{cmp_nd}{m_e} 유의한 차이"
            card, fin, cl = f"{body} 없음", f"{body}가 없었어요", f"{body}가 없었다는"
        elif nd_style == "change":
            body = f"{m_e} 유의한 변화가"
            card, fin, cl = f"{body} 없음 (차이 없음)", f"{body} 없었어요", f"{body} 없었다는"
        else:
            body = f"{cmp_nd}{m_e} 차이"  # 7절: "…생성이 차이 없음" → "…생성에 차이 없음"
            card, fin, cl = f"{body} 없음", f"{body}가 없었어요", f"{body}가 없었다는"
        sig = nd_style != "plain"
        if sig and with_p:
            p = p_nd
        andf = fin.removesuffix("어요") + "고"
    else:
        way = (
            measure.good if direction == "좋아짐" else ("up" if measure.good == "down" else "down")
        )
        v_card, v_fin, v_cl, v_and = VERB[way]
        s = "유의하게 " if sig else ""
        if style == "fold" and way != "up":
            style = "pct"
        if style == "pct":
            head = f"{cmp_good}{m_i} {s}{pct}% "
            numbers = [pct]
        elif style == "fromto":
            after = base + delta if way == "up" else base - delta
            b, a = _f(base), _f(after)
            head = lit.num_josa(f"{m_i} {b}에서 {a}로 {s}")
            numbers = [b, a]
        elif style == "fold":
            head = f"{m_i} {fold}배로 {s}"
            numbers = [fold]
        else:
            head = f"{cmp_good}{m_i} {s}"
        card, fin, cl, andf = (head + v_card, head + v_fin, head + v_cl, head + v_and)
        if sig and with_p:
            p = p_good
    card_full = card + (f" ({p})" if p else "")
    return {"card": card_full, "final": fin, "clause": cl, "and": andf, "p": p, "sig": sig,
            "numbers": numbers, "measure": m, "style": style}  # fmt: skip


def c3_paper(rng: random.Random, name: str, effect: str, subject: str | None, direction: str,
             co: list[str] | None = None, avoid_classes: set[str] | None = None,
             opts: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    """정리 칸 카드 하나. 반환: value(카드) · ko(정답 문장, 인용 번호 앞) · after(번호 없는 문장)
    · note(실험 노트 '참고 논문' 줄) · roles(정답에 옮길 칸) · meta(검사 표시 등).

    opts(표본에서 강제): field · en · two · dose · unit · dur_missing · sig · opener ·
    human_form. 값이 None이면 비율대로 뽑는다."""
    opts = dict(opts or {})
    co = list(co or [])
    if direction not in DIRECTIONS:
        raise ValueError(f"모르는 결과 방향: {direction}")
    measure_subject = subject or "사람"
    measure = rng.choice(MEASURES[(effect, measure_subject)])
    if opts.get("measure") is not None:  # 3차 7판: 같은 측정 · 효능 이름 · 분류 다름 문제
        measure = opts["measure"]  # 뽑기는 먼저 해서 rng 소비를 같게 둔다(짝을 같은 상태로)
    field = _force(opts, "field", _pick(rng, RATES["field"]))
    en = _force(opts, "en", _pick(rng, RATES["en"]))
    two = _force(opts, "two", _pick(rng, RATES["two"]))
    others = [e for e in EFFECTS_V3 if e != effect and e not in (avoid_classes or set())]
    second = rng.choice(others)
    opener = _force(opts, "opener", "result" if _pick(rng, RATES["result_first"]) else "subject")
    who, inner = subject_paren(rng, subject, effect, opts)
    dose = dose_text(rng, subject, co, opts, name)
    dur = duration_text(rng, subject, opts)
    res = result_text(rng, measure, subject, direction, opts)
    effects = [effect, second] if two else [effect]
    head = f"{name} ({lit.inci(name)})" if en else name
    parts = [f"시험 대상: {who}", f"농도 · 제형: {dose['text']}", f"기간: {dur}",
             f"결과: {res['card']}"]  # fmt: skip
    if field:
        parts.append(f"{DIRECTION_LABEL}: {direction}")
    parts.append(f"효능 분류: {', '.join(effects)}")
    value = f"{head} 관련 논문 정리: " + " / ".join(parts)

    # 정답 재료
    obj, verb = _object(name, subject, dose)
    if dur == NOT_STATED:
        how_tail = f"{obj} {verb} 결과"
    elif dur.startswith("1번 바르고"):
        how_tail = f"{obj} {dur} 잰 결과"
    else:
        how_tail = f"{obj} {dur} {verb} 결과"
    if subject == "사람":
        how = f"{lit.josa_ko(inner, '이/가')} {how_tail}"
    elif subject == "세포":
        how = f"{cell_in_sentence(inner)}에 {how_tail}"
    elif subject == "동물":
        how = f"{inner}에 {how_tail}"
    else:
        how = how_tail
    worse_field = direction == "나빠짐" and field
    if worse_field:
        opener = "subject"  # 반대 방향 말은 같은 문장 안에 둔다(대상 먼저로 고정)
    p_paren = f"({res['p']})" if res["p"] else ""
    if worse_field:
        tail = f"{res['and']}{p_paren}, {OPPOSITE}"
    else:
        tail = f"{res['final']}{p_paren}"
    if opener == "subject":
        lead = f"{SUBJECT_KO[subject]}에서는 " if subject else ""
        ko = f"{lead}{how}, {tail}"
        opener_tag = "대상 먼저" if subject else "조건 먼저"
    else:
        short = [inner] if inner else []
        short.append(f"{name} {_dose_short(dose)}".rstrip())
        if dur != NOT_STATED:
            short.append(dur)
        if res["p"]:
            short.append(res["p"])
        who_ko = SUBJECT_KO[subject] if subject else "연구"
        ko = f"{res['clause']} {who_ko} 결과가 있어요({' · '.join(short)})"
        opener_tag = "결과 먼저"
    after = [SUBJECT_MISSING_SENTENCE] if subject is None else []
    if co and CO_EXPLAIN:
        after.append(CO_EXPLAIN_SENTENCE)
    note = f"{inner + ', ' if inner else ''}{name} {dose['text']}, {dur}: {res['card']}"
    roles = _roles(name, inner, dose, dur, res)
    if subject == "세포" and opener == "subject":  # 문장 안에서는 괄호로 쓴 세포 이름이 정답 글
        for r in roles:
            if r["role"] == "대상":
                r["answer"] = cell_in_sentence(inner)
    tags = {
        "결과 방향 칸": field, "영어 이름": en, "분류 2개": two,
        "나열 값": dose["kind"] == "listed", "원문 단위 메모": dose["kind"] == "memo",
        "농도 빈 칸": dose["kind"] == "missing", "농도 일부 빈 칸": dose["kind"] == "partial",
        "기간 빈 칸": dur == NOT_STATED, "μM": dose["unit"] == "μM",
        "μg/mL": dose["unit"] == "μg/mL", "유의": res["sig"], "p값": bool(res["p"]),
        "함께 든 성분": bool(co),
    }  # fmt: skip
    meta = {"direction": direction, "with_field": field, "effects": effects,
            "measure": measure.name, "opener": opener_tag, "dose_kind": dose["kind"],
            "co": co, "inner": inner, "tags": [k for k, v in tags.items() if v]}  # fmt: skip
    return {"value": value, "ko": lit.num_josa(ko), "after": after, "note": note,
            "roles": roles, "meta": meta}  # fmt: skip


def _object(name: str, subject: str | None, dose: dict[str, Any]) -> tuple[str, str]:
    """('이름 2% 크림을', '쓴') 같은 목적어와 동사."""
    verb = {"사람": "쓴", "동물": "바른", "세포": "처리한"}.get(subject or "", "쓴")
    kind = dose["kind"]
    if subject == "세포":
        if kind == "missing":
            return lit.josa_ko(name, "을/를"), verb
        return f"{lit.josa_ko(name, '을/를')} {dose['main']} 농도로", verb
    if kind == "missing":
        return lit.josa_ko(name, "을/를"), verb
    if kind == "partial":
        if dose["form"] == "바름":
            return lit.josa_ko(name, "을/를"), "바른"
        return f"{name} {lit.josa_ko(dose['form'], '을/를')}", verb
    if kind == "co":
        names = ", ".join(dose["co"])
        return (
            f"{name} {dose['main']}에 {names}도 함께 든 {lit.josa_ko(dose['form'], '을/를')}",
            verb,
        )
    return f"{name} {dose['main']} {lit.josa_ko(dose['form'], '을/를')}", verb


def _dose_short(dose: dict[str, Any]) -> str:
    kind = dose["kind"]
    if kind == "missing":
        return ""
    if kind == "partial":
        return "" if dose["form"] == "바름" else dose["form"]
    if dose["unit"]:
        return dose["main"]
    if kind == "co":
        return f"{dose['main']} {dose['form']}({', '.join(dose['co'])}도 함께 듦)"
    return f"{dose['main']} {dose['form']}"


def _roles(name: str, inner: str, dose: dict[str, Any], dur: str,
           res: dict[str, Any]) -> list[dict[str, str]]:  # fmt: skip
    """정답에 그대로 있어야 할 칸(근거에서 찾을 정규식 · 정답 글)."""
    out = []
    if inner:
        out.append({"role": "대상", "fact": re.escape(inner), "answer": inner})
    if dose.get("main"):
        out.append({"role": "농도", "fact": re.escape(dose["main"]), "answer": dose["main"]})
    for c in dose["co"]:
        out.append({"role": "함께 든 성분", "fact": re.escape(c), "answer": c})
    if dur != NOT_STATED:
        out.append({"role": "기간", "fact": re.escape(dur), "answer": dur})
    for n in res["numbers"]:
        out.append({"role": "결과값", "fact": re.escape(n), "answer": n})
    if res["p"]:
        out.append({"role": "p값", "fact": re.escape(res["p"]), "answer": res["p"]})
    del name
    return out
