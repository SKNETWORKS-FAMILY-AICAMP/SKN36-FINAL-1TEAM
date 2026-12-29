"""학습 데이터 v0.2 초안 (synth-v0.2-draft).

정답 = 「sLLM 5점 척도 기준표 (초안) v0.1」(12/28)의 5점 답변.

실행 (ml 폴더에서. 표본만 만든다. 전체 생성은 이 버전에서 하지 않는다):
    .venv/Scripts/python -m sllm.train_data_v2 --sample

synth-v0.1과의 관계
- synth-v0.1 · synth-v0.1-trainval 파일과 train_data.py는 바꾸지 않는다
  (읽기 전용으로 함수만 빌려 쓴다).
- 테스트 120건(synth-v0.1 test.jsonl)은 열지 않는다. 대신 v0.1 생성 코드로 test 분할에 배정된
  가상 성분 3개 · 질문 틀 11개를 계산해 v0.2에서 뺀다(v0.1 테스트로 v0.2 모델을 잴 때 새지 않게).

12/28 팀 확정 (지인 답)
- 근거 번호는 F1, F2 모양. 여러 개는 [F1][F2]처럼 괄호 하나에 번호 하나.
  문제마다 근거 순서를 섞은 뒤 번호를 매겨, 같은 종류 근거가 늘 같은 번호가 되지 않게 한다.
- 판정 단어 TL-04: 허용 / 제한 / 금지 / 목록 없음 / 확인 필요,
  TL-13: 충돌 / 주의 필요 / 시너지 / 등록된 규칙 없음 / 확인 필요.
  "목록 없음"은 허용이 아니고, "등록된 규칙 없음"은 안전하다는 뜻이 아님을 정답에 쓴다.
- 답 끝에 추천 · 다음 질문을 붙이지 않는다(다음 행동은 Orchestrator가 붙임).

12/28 사용자 확인 (표본 r2)
- 받은 근거로 답할 수 있는 부분은 답하고, 못 받은 부분만 "받지 못했다"고 밝힌다.
  [근거 부족]으로 통째로 미루는 것은 질문과 관련된 근거가 하나도 없을 때만.
- 효과를 특정하지 않은 일반 성분 상담을 넣는다. 성분 정보도 없을 때만 미룬다.
- 두 성분 · 두 나라를 물었는데 한쪽 근거만 받았으면 다른 쪽은 받지 못했다고 한 줄로 밝힌다.
- 주의: prompt-v4 규칙("핵심 요청에 답할 근거가 부족하면 [근거 부족]")과 일부만 답하는 정답이
  어긋날 수 있다. 프롬프트는 이 파일에서 바꾸지 않았다(후속 결정).

12/29 사용자 요청 (표본 r3)
- 프롬프트는 prompt-v5: [근거 부족]은 질문과 관련된 근거가 하나도 없을 때만.
  일부만 받았으면 받은 내용은 답하고 받지 못한 부분은 받지 못했다고 밝힌다
  (r2의 프롬프트 · 정답 어긋남을 맞춤). prompt-v4는 그대로 둔다.
- 생성 태스크마다 답 방식 목표: 전부 답하기 약 60% / 일부만 답하기 약 25% / 통째로 미루기 약 15%.
- 조합 설명에 조합 판정과 두 성분의 규제 판정을 모두 받은 문제를 넣는다
  (판정별 행동이 두 성분 규제를 받음).
- 정답은 해요체로 통일한다(합니다체 문장은 코드에 남아 있지만 고르지 않는다).

12/29 사용자 요청 (표본 r4)
- 실험 노트의 규제 판정에는 어느 성분의 판정인지 이름을 쓴다
  (예: "싱가포르에서 미르엔워터는 '허용' 판정 [F2]").
- 배합 성분 중 일부의 규제 판정만 받았으면 "일부만 답하기"로 두고 못 받은 성분을 밝힌다.
  "전부 답하기" 노트는 배합의 모든 성분 판정을 받은 문제로만 만든다.
- 표본 노트는 11건(전부 6 · 일부 3 · 미루기 2, Codex S32: 미루기 두 유형 보존). 표본 41건.
- 노트의 성분별 판정은 check_note_regs로 막는다(데이터 검사 실패).

기준표와 다르게 정한 것 (사용자 지시: 12/28 지인 답을 따름)
- 기준표 예시는 [F1, F2](괄호 하나에 여러 번호), 여기서는 [F1][F2].
- 기준표 조합 예시는 "함께 쓸 때 주의", 여기서는 TL-13 단어 "주의 필요".

정한 것 (기록)
- 프롬프트는 prompt-v4(r3부터 prompt-v5). prompt-v3의 질문 이해 규칙에는 out_of_scope가 없어
  범위 밖 정답과 어긋난다.
- 사실 kind는 v0.1의 4개에 experiment_setup(실험 배합 · 조건)을 더했다. D-19 확정 전 임시 값이다.
- source_ids는 가상 출처 번호(S-10~S-99). 사용자가 입력한 실험 배합 · 조건은 출처 없이 [] 로 둔다.
- 정답 틀은 행동마다 여러 개(문장 순서, 줄 나눔. r2까지는 말투 해요/합니다도).
  14B 바꿔 쓰기는 자리만 있다(paraphrase 훅, 기본 꺼짐). 바꾼 답도 같은 검사를 통과해야만 쓴다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import gold_checks_v2 as checks
from sllm import gold_rules as gold
from sllm import train_data as td
from sllm.prompts import PROMPT_V5, build_messages
from sllm.schema import (
    CONTRACT,
    INSUFFICIENT,
    INSUFFICIENT_MARK,
    OK,
    UNDERSTAND,
    adapt_context,
    adapt_facts,
)

DATA_VERSION = "synth-v0.2-draft"
SEED = 42
PROMPT_VERSION = PROMPT_V5
SPLITS = ("train", "valid", "test")
CODE_DIR = Path(__file__).resolve().parent
SOURCE_FILES = (
    "train_data_v2.py",
    "gold_checks_v2.py",
    "train_data.py",
    "gold_rules.py",
    "prompts.py",
    "schema.py",
)
GENERATIVE_TASKS = ("ingredient_consult", "combination_explain", "experiment_note")

COUNTRIES = td.COUNTRIES
PRODUCT_TYPES = td.PRODUCT_TYPES
FORMS = ("크림", "세럼", "토너")
DURATIONS = ("4주", "8주", "12주")
CELL_HOURS = ("24", "48", "72")
CONCS = ("0.5", "1", "2", "3", "5")
LIMITS = ("0.5", "1", "2", "3")

# (질문 속 효과, 사람 · 동물 결과(근거 글, 해요, 합니다), 세포 결과(근거 글, 해요, 합니다))
EFFECTS = {
    "보습": (
        (
            "피부 수분 측정값이 조금 높아짐",
            "피부 수분 측정값이 조금 높아졌어요",
            "피부 수분 측정값이 조금 높아졌습니다",
        ),
        ("수분 관련 지표가 높아짐", "수분 관련 지표가 높아졌어요", "수분 관련 지표가 높아졌습니다"),
    ),
    "피부결": (
        (
            "피부결 점수가 조금 좋아짐",
            "피부결 점수가 조금 좋아졌어요",
            "피부결 점수가 조금 좋아졌습니다",
        ),
        (
            "각질 세포 배열 지표가 좋아짐",
            "각질 세포 배열 지표가 좋아졌어요",
            "각질 세포 배열 지표가 좋아졌습니다",
        ),
    ),
    "피부 톤": (
        ("피부 톤이 조금 밝아짐", "피부 톤이 조금 밝아졌어요", "피부 톤이 조금 밝아졌습니다"),
        ("색소 관련 지표가 낮아짐", "색소 관련 지표가 낮아졌어요", "색소 관련 지표가 낮아졌습니다"),
    ),
    "진정": (
        (
            "붉은기 점수가 조금 낮아짐",
            "붉은기 점수가 조금 낮아졌어요",
            "붉은기 점수가 조금 낮아졌습니다",
        ),
        ("자극 관련 지표가 낮아짐", "자극 관련 지표가 낮아졌어요", "자극 관련 지표가 낮아졌습니다"),
    ),
}
NO_DIFF = ("차이 없음", "차이가 없었어요", "차이가 없었습니다")

# TL-13 이유(근거 글, 해요, 합니다). 가상 문장이다.
REASONS_CAUTION = (
    (
        "두 성분 모두 각질 관리 성분이라 함께 쓰면 자극이 쌓일 수 있음",
        "두 성분 모두 각질 관리 성분이라 함께 쓰면 자극이 쌓일 수 있기 때문이에요",
        "두 성분 모두 각질 관리 성분이라 함께 쓰면 자극이 쌓일 수 있기 때문입니다",
    ),
    (
        "두 성분을 함께 넣으면 제형이 분리될 수 있음",
        "두 성분을 함께 넣으면 제형이 분리될 수 있기 때문이에요",
        "두 성분을 함께 넣으면 제형이 분리될 수 있기 때문입니다",
    ),
)
REASONS_SYNERGY = (
    (
        "두 성분이 보습 작용을 서로 보완할 수 있음",
        "두 성분이 보습 작용을 서로 보완할 수 있기 때문이에요",
        "두 성분이 보습 작용을 서로 보완할 수 있기 때문입니다",
    ),
)
METRICS = ("점도", "발림성 점수", "흡수감 점수")
STORAGE = (("25℃", "1주"), ("40℃", "2주"), ("40℃", "4주"))
PROPERTY_SENTENCES = (
    "{A}의 시험 자료상 배합 범위는 {lo}~{hi}%다.",
    "{A_은} {P} 시제품 시험에 사용된 기록이 있다.",
)


# --- 문장 틀 고르기 ------------------------------------------------------------


@dataclass(frozen=True)
class Style:
    """정답 틀 하나. 말투(yo=해요, da=합니다) · 순서 · 줄 나눔이 다르다."""

    tone: str
    order: int
    lines: bool

    @property
    def tag(self) -> str:
        return f"{self.tone}-o{self.order}-{'lines' if self.lines else 'para'}"


TONES = ("yo",)  # r3(12/29): 정답은 해요체로 통일. r2까지는 ("yo", "da")


def pick_style(rng: random.Random) -> Style:
    return Style(rng.choice(TONES), rng.randint(0, 1), rng.random() < 0.5)


def t(style: Style, yo: str, da: str) -> str:
    return yo if style.tone == "yo" else da


def cite(*facts: dict[str, Any]) -> str:
    return "".join(f"[{f['fact_id']}]" for f in facts)


def josa(word: str, pair: str) -> str:
    return gold.josa(word, pair)


def defer(style: Style, reason_yo: str, reason_da: str) -> str:
    return f"{INSUFFICIENT_MARK} {t(style, reason_yo, reason_da)}"


# --- 사실(근거) 만들기 -----------------------------------------------------------


def spec(kind: str, value: str, sources: list[str]) -> dict[str, Any]:
    return {"fact_id": "", "kind": kind, "value": value, "source_ids": sources}


def number_facts(rng: random.Random, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """순서를 섞은 뒤 F1부터 번호를 매긴다(같은 종류가 늘 같은 번호가 되지 않게)."""
    facts = list(facts)
    rng.shuffle(facts)
    for k, f in enumerate(facts, 1):
        f["fact_id"] = f"F{k}"
    return facts


def source(rng: random.Random) -> list[str]:
    return [f"S-{rng.randint(10, 99)}"]


def study(rng, a: td.Ingredient, effect: str, subject: str, improved: bool, conc=None, dur=None):
    """연구 근거 하나와 정답 문장 재료."""
    conc = conc or rng.choice(CONCS)
    human, cell = EFFECTS[effect]
    if subject == "세포":
        hours = rng.choice(CELL_HOURS)
        res = cell if improved else NO_DIFF
        value = f"세포 연구. {a.name} {conc}% 용액으로 {hours}시간 처리: {res[0]}"
        info = {"subject": subject, "conc": conc, "hours": hours, "res": res}
    else:
        dur = dur or rng.choice(DURATIONS)
        form = rng.choice(FORMS)
        res = human if improved else NO_DIFF
        value = f"{subject} 연구. {a.name} {conc}% {josa(form, '을/를')} {dur} 사용: {res[0]}"
        info = {"subject": subject, "conc": conc, "dur": dur, "form": form, "res": res}
    fact = spec("ingredient_property", value, source(rng))
    fact["_study"] = info
    return fact


def study_sentence(style: Style, name: str, f: dict[str, Any]) -> str:
    s = f["_study"]
    res = t(style, s["res"][1], s["res"][2])
    if s["subject"] == "세포":
        return (
            f"{name} {s['conc']}% 용액으로 {s['hours']}시간 처리한 세포 연구에서는 {res} {cite(f)}."
        )
    form = josa(s["form"], "을/를")
    return f"{name} {s['conc']}% {form} {s['dur']} 쓴 {s['subject']} 연구에서는 {res} {cite(f)}."


def property_facts(rng: random.Random, a: td.Ingredient, k: int) -> list[dict[str, Any]]:
    """성분 정보 근거 k개(목적 · 배합 범위 · 시제품 기록 중에서)."""
    lo, hi = rng.choice(td.RANGES)
    info = {"name": a.name, "purpose": a.purpose, "lo": td._num(lo), "hi": td._num(hi),
            "product": rng.choice(PRODUCT_TYPES)}  # fmt: skip
    out = []
    for kind in rng.sample(PROPERTY_KINDS, k):
        f = spec("ingredient_property", PROPERTY_TEXT[kind](info), source(rng))
        f["_prop"] = (kind, info)
        out.append(f)
    return out


PROPERTY_KINDS = ("purpose", "range", "product")
PROPERTY_TEXT = {
    "purpose": lambda i: f"{josa(i['name'], '은/는')} {i['purpose']} 목적으로 쓰이는 성분이다.",
    "range": lambda i: f"{i['name']}의 시험 자료상 배합 범위는 {i['lo']}~{i['hi']}%다.",
    "product": lambda i: (
        f"{josa(i['name'], '은/는')} {i['product']} 시제품 시험에 사용된 기록이 있다."
    ),
}


def prop_sentence(style: Style, f: dict[str, Any]) -> str:
    kind, i = f["_prop"]
    name_은 = josa(i["name"], "은/는")
    if kind == "purpose":
        return t(
            style,
            f"{name_은} {i['purpose']} 목적으로 쓰이는 성분이에요 {cite(f)}.",
            f"{name_은} {i['purpose']} 목적으로 쓰이는 성분입니다 {cite(f)}.",
        )
    if kind == "range":
        return t(
            style,
            f"{i['name']}의 시험 자료상 배합 범위는 {i['lo']}~{i['hi']}%예요 {cite(f)}.",
            f"{i['name']}의 시험 자료상 배합 범위는 {i['lo']}~{i['hi']}%입니다 {cite(f)}.",
        )
    return t(style, f"{name_은} {i['product']} 시제품 시험에 쓰인 기록이 있어요 {cite(f)}.",
             f"{name_은} {i['product']} 시제품 시험에 쓰인 기록이 있습니다 {cite(f)}.")  # fmt: skip


def ordered_props(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """정답에 쓰는 순서: 목적 → 배합 범위 → 시제품 기록."""
    return sorted(facts, key=lambda f: PROPERTY_KINDS.index(f["_prop"][0]))


def join(style: Style, parts: list[str]) -> str:
    return ("\n" if style.lines else " ").join(parts)


def combo_fact(rng, a, b, verdict: str, reason: tuple[str, str, str] | None) -> dict[str, Any]:
    and_a = "과" if gold.has_batchim(a.name) else "와"
    value = f"조합 판정(TL-13): {a.name}({a.ingredient_id}){and_a} "
    value += f"{b.name}({b.ingredient_id}), {verdict}"
    if reason:
        value += f". 이유: {reason[0]}"
    f = spec("combination_result", value, source(rng))
    f["_combo"] = {"a": a, "b": b, "verdict": verdict, "reason": reason}
    return f


def reg_fact(rng, ing, code: str, verdict: str) -> dict[str, Any]:
    value = (
        f"규제 판정(TL-04): {COUNTRIES[code]}({code}), {ing.name}({ing.ingredient_id}), {verdict}"
    )
    limit = None
    if verdict == "제한":
        limit = rng.choice(LIMITS)
        value += f" (조건: 최대 {limit}%)"
    f = spec("regulation_result", value, source(rng))
    f["_reg"] = {"ing": ing, "code": code, "verdict": verdict, "limit": limit}
    return f


def combo_sentence(style: Style, f: dict[str, Any], asked_why: bool) -> list[str]:
    c = f["_combo"]
    pair = f"{josa(c['a'].name, '과/와')} {c['b'].name}의 조합은"
    v = c["verdict"]
    if v == "등록된 규칙 없음":
        out = [
            t(
                style,
                f"{pair} '등록된 규칙 없음'이에요 {cite(f)}. 함께 써도 안전하다는 뜻은 아니에요.",
                f"{pair} '등록된 규칙 없음'입니다 {cite(f)}. 함께 써도 안전하다는 뜻은 아닙니다.",
            )
        ]
    elif v == "확인 필요":
        out = [
            t(
                style,
                f"{pair} '확인 필요' 판정이에요 {cite(f)}. 출시 전에 따로 확인해야 해요.",
                f"{pair} '확인 필요' 판정입니다 {cite(f)}. 출시 전에 따로 확인해야 합니다.",
            )
        ]
    else:
        out = [
            t(style, f"{pair} '{v}' 판정이에요 {cite(f)}.", f"{pair} '{v}' 판정입니다 {cite(f)}.")
        ]
    if c["reason"]:
        r = c["reason"]
        out.append(t(style, f"이유는 {r[1]} {cite(f)}.", f"이유는 {r[2]} {cite(f)}."))
    elif asked_why:
        out.append(t(style, "판정 이유는 받은 자료에 없어요.", "판정 이유는 받은 자료에 없습니다."))
    return out


def reg_sentence(style: Style, f: dict[str, Any]) -> list[str]:
    r = f["_reg"]
    country, name, v = COUNTRIES[r["code"]], r["ing"].name, r["verdict"]
    if v == "목록 없음":
        return [
            t(
                style,
                f"{country} 규제 목록에서 {josa(name, '을/를')} 찾지 못했어요"
                f"(목록 없음) {cite(f)}. "
                "허용이라는 뜻은 아니에요.",
                f"{country} 규제 목록에서 {josa(name, '을/를')} 찾지 못했습니다"
                f"(목록 없음) {cite(f)}. "
                "허용이라는 뜻은 아닙니다.",
            )
        ]
    if v == "확인 필요":
        return [
            t(
                style,
                f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지는 "
                f"'확인 필요' 판정이에요 {cite(f)}. "
                "출시 전에 따로 확인해야 해요.",
                f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지는 "
                f"'확인 필요' 판정입니다 {cite(f)}. "
                "출시 전에 따로 확인해야 합니다.",
            )
        ]
    if v == "제한":
        return [
            t(
                style,
                f"{country}에서 {josa(name, '은/는')} '제한' 판정이고, "
                f"조건은 최대 {r['limit']}%예요 {cite(f)}.",
                f"{country}에서 {josa(name, '은/는')} '제한' 판정이고, "
                f"조건은 최대 {r['limit']}%입니다 "
                f"{cite(f)}.",
            )
        ]
    return [
        t(
            style,
            f"{country}에서 {josa(name, '은/는')} '{v}' 판정이에요 {cite(f)}.",
            f"{country}에서 {josa(name, '은/는')} '{v}' 판정입니다 {cite(f)}.",
        )
    ]


# --- 질문 틀 ------------------------------------------------------------------

CONSULT_TEMPLATES = (
    "{A_이} {E}에 도움이 돼?",
    "{A} {E} 효과 있어?",
    "{E} 쪽으로 {A} 근거 알려 줘.",
    "{A_은} {E}에 어떤 결과가 있어?",
    "{A} {E} 관련 연구 정리해 줘.",
)
COMBINATION_TEMPLATES = (
    "{A_랑} {B_을} 같이 넣어서 {C}에 팔아도 돼?",
    "{A_과} {B} 조합, {C} 수출용으로 괜찮아?",
    "{C}에 낼 제품에 {A_과} {B_을} 함께 넣어도 될까?",
    "{A}, {B} 같이 쓰는 거 {C} 기준으로 어때?",
    "{A_랑} {B} 조합 결과를 {C} 기준으로 알려 줘.",
)
WHY_TEMPLATES = (
    "{A_랑} {B} 같이 쓰면 왜 안 좋아?",
    "{A_과} {B} 조합 판정 이유가 뭐야?",
    "{A}, {B} 조합 판정이 왜 그렇게 나왔는지 알려 줘.",
    "{A_과} {B} 왜 그런 판정이 나왔어?",
)
NOTE_TEMPLATES = (
    "실험 {X} 결과를 노트로 정리해 줘.",
    "실험 {X} 내용으로 실험 노트 초안 써 줘.",
    "실험 {X} 기록 남겨 줘.",
    "실험 {X} 노트 만들어 줄래?",
    "실험 {X} 정리해서 노트로 써 줘.",
)
# 효과를 특정하지 않은 일반 상담(12/28 사용자 확인 뒤 추가)
CONSULT_GENERAL_TEMPLATES = (
    "{A_은} 어떤 성분이야?",
    "{A}에 관해 받은 자료 정리해 줘.",
    "{A} 특징 알려 줘.",
    "{A_은} 어디에 쓰는 성분이야?",
    "{A} 기본 정보 알려 줄래?",
)
# 두 성분을 함께 묻는 일반 상담
CONSULT_PAIR_TEMPLATES = (
    "{A_과} {B_은} 각각 어떤 성분이야?",
    "{A}, {B} 둘 다 알려 줘.",
    "{A_랑} {B} 특징을 같이 정리해 줘.",
    "{A_과} {B}에 대해 알려 줄래?",
)
# 두 나라를 함께 묻는 조합 질문
COMBINATION_TWO_COUNTRY_TEMPLATES = (
    "{A_랑} {B_을} 같이 넣어서 {C}, {D}에 팔아도 돼?",
    "{A_과} {B} 조합을 {C}, {D} 기준으로 알려 줘.",
    "{C}, {D}에 낼 제품에 {A_과} {B_을} 함께 넣어도 될까?",
    "{A}, {B} 같이 쓰는 거 {C}, {D} 수출용으로 괜찮아?",
)
OUT_OF_SCOPE_TEMPLATES = (
    "오늘 날씨 어때?",
    "저녁 메뉴 골라 줘.",
    "주식 뭐 살지 알려 줘.",
    "파이썬 코드 짜 줄래?",
    "주말에 볼 영화 알려 줘.",
)
OTHER_TEMPLATES = (
    "안녕하세요",
    "고마워요, 오늘은 여기까지 할게요.",
    "세럼 기획은 보통 어떤 순서로 해?",
    "랩실 화면은 어떻게 써?",
    "사용 방법을 알려 줘.",
)


def v01_test_holdout() -> dict[str, Any]:
    """v0.1 생성 코드로 계산한 test 분할의 성분 · 질문 틀(test.jsonl은 열지 않는다)."""
    pools = td.assign_splits(random.Random(td.SEED))
    test = pools["test"]
    return {
        "ingredient_ids": sorted(i.ingredient_id for i in test.ingredients),
        "ingredient_names": sorted(i.name for i in test.ingredients),
        "templates": sorted(text for g in test.templates.values() for _tid, text in g),
    }


def template_groups() -> dict[str, tuple[str, ...]]:
    """v0.2 질문 틀. 질문 이해 틀은 v0.1 틀에서 v0.1 test 틀을 뺀 것(+ 범위 밖 새 틀)."""
    held = set(v01_test_holdout()["templates"])
    groups = {
        g: tuple(x for x in texts if x not in held)
        for g, texts in td.TEMPLATES.items()
        if g.startswith("uq_") and g != "uq_other"
    }
    groups["uq_other"] = OTHER_TEMPLATES
    groups["uq_out_of_scope"] = OUT_OF_SCOPE_TEMPLATES
    groups["consult"] = CONSULT_TEMPLATES
    groups["combination"] = COMBINATION_TEMPLATES
    groups["combination_why"] = WHY_TEMPLATES
    groups["note"] = NOTE_TEMPLATES
    groups["consult_general"] = CONSULT_GENERAL_TEMPLATES
    groups["consult_pair"] = CONSULT_PAIR_TEMPLATES
    groups["combination_two_country"] = COMBINATION_TWO_COUNTRY_TEMPLATES
    return groups


def assign_splits(rng: random.Random) -> dict[str, td.SplitPool]:
    """질문 틀 · 성분을 먼저 분할에 배정한다(test 1 · valid 1 · 나머지 train)."""
    pools = {s: td.SplitPool({}, []) for s in SPLITS}
    for group, texts in template_groups().items():
        order = list(range(len(texts)))
        rng.shuffle(order)
        cut = {"test": order[:1], "valid": order[1:2], "train": order[2:]}
        for split, idx in cut.items():
            pools[split].templates[group] = [(f"v2-{group}-{k + 1}", texts[k]) for k in sorted(idx)]
    held = set(v01_test_holdout()["ingredient_ids"])
    ings = [i for i in td.ingredient_pool() if i.ingredient_id not in held]
    rng.shuffle(ings)
    pools["test"].ingredients = ings[:3]
    pools["valid"].ingredients = ings[3:6]
    pools["train"].ingredients = ings[6:]
    return pools


# --- 레코드 초안 ----------------------------------------------------------------


@dataclass
class Draft:
    task: str
    behavior: str
    template_id: str
    question: str
    context: dict[str, Any] | None
    facts: list[dict[str, Any]] | None
    answer: str
    status: str | None
    intended: list[str] = field(default_factory=list)  # 정답에 인용해야 하는 fact_id
    ingredient_ids: list[str] = field(default_factory=list)
    style: str = ""
    understanding: dict[str, Any] | None = None


def _uq(make: Callable, behavior: str) -> Callable[[random.Random, td.SplitPool], Draft]:
    """v0.1 질문 이해 함수를 v0.2 틀 · 성분으로 부른다(정답 규칙은 v0.1과 같음)."""

    def run(rng: random.Random, pool: td.SplitPool) -> Draft:
        d = make(rng, pool)
        return Draft(
            UNDERSTAND,
            behavior,
            d.template_id,
            d.question,
            d.context,
            None,
            d.answer,
            None,
            ingredient_ids=d.ingredient_ids,
            understanding=d.expected["understanding"],
        )

    return run


def uq_out_of_scope(rng: random.Random, pool: td.SplitPool) -> Draft:
    tpl = rng.choice(pool.templates["uq_out_of_scope"])
    ctx = td._context(rng, pool, [], [])
    answer = gold.understanding("out_of_scope", [], ctx["project"]["market_country"])
    return Draft(
        UNDERSTAND,
        "uq_out_of_scope",
        tpl[0],
        tpl[1],
        ctx,
        None,
        answer,
        None,
        understanding=json.loads(answer),
    )


def _q(tpl: tuple[str, str], **kw: Any) -> str:
    return tpl[1].format(**kw)


def _gen(task, behavior, tpl, q, facts, answer, status, intended, ings, style) -> Draft:
    return Draft(
        task,
        behavior,
        tpl[0],
        q,
        None,
        facts,
        answer,
        status,
        [f["fact_id"] for f in intended],
        [i.ingredient_id for i in ings],
        style.tag,
    )


# 성분 상담 ------------------------------------------------------------------


def _consult_q(rng, pool, a, effect):
    tpl = rng.choice(pool.templates["consult"])
    return tpl, _q(tpl, **td._names("A", a.name), E=effect)


def consult_ok(rng: random.Random, pool: td.SplitPool) -> Draft:
    """사람 연구 1건(+ 질문과 관계없는 성분 정보 0~1건). 함량 · 기간 · 대상을 정답에 쓴다."""
    a = rng.choice(pool.ingredients)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    main = study(rng, a, effect, "사람", True)
    facts = number_facts(rng, [main] + property_facts(rng, a, rng.randint(0, 1)))
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = study_sentence(style, a.name, main)
    return _gen("ingredient_consult", "consult_ok", tpl, q, facts, answer, OK, [main], [a], style)


def consult_conflict(rng: random.Random, pool: td.SplitPool) -> Draft:
    """사람 연구 2건, 결과가 엇갈림. 양쪽을 모두 쓰고 확정하기 어렵다고 쓴다(기준표 예시 1)."""
    a = rng.choice(pool.ingredients)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    c1, c2 = rng.sample(CONCS, 2)
    d1, d2 = rng.sample(DURATIONS, 2)
    yes = study(rng, a, effect, "사람", True, c1, d1)
    no = study(rng, a, effect, "사람", False, c2, d2)
    facts = number_facts(rng, [yes, no])
    pair = sorted([yes, no], key=lambda f: f["fact_id"])
    head = t(
        style,
        f"연구마다 결과가 달라서 효과를 확정하기는 어려워요 {cite(*pair)}.",
        f"연구마다 결과가 달라 효과를 확정하기는 어렵습니다 {cite(*pair)}.",
    )
    body = [study_sentence(style, a.name, f) for f in (yes, no)]
    parts = [head, *body] if style.order == 0 else [*body, head]
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = ("\n" if style.lines else " ").join(parts)
    return _gen(
        "ingredient_consult", "consult_conflict", tpl, q, facts, answer, OK, [yes, no], [a], style
    )


def _consult_subject(rng: random.Random, pool: td.SplitPool, subject: str) -> Draft:
    """동물 · 세포 연구만 있음. 시험 대상을 밝히고, 사람 결과는 자료에 없다고 쓴다."""
    a = rng.choice(pool.ingredients)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    main = study(rng, a, effect, subject, True)
    facts = number_facts(rng, [main] + property_facts(rng, a, rng.randint(0, 1)))
    note = t(
        style,
        f"{subject} 시험 결과라서, 사람 피부에서도 같은 결과가 나오는지는 받은 자료에 없어요.",
        f"{subject} 시험 결과이므로, 사람 피부에서도 같은 결과가 나오는지는 받은 자료에 없습니다.",
    )
    parts = [study_sentence(style, a.name, main), note]
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = ("\n" if style.lines else " ").join(parts)
    return _gen(
        "ingredient_consult",
        f"consult_{'cell' if subject == '세포' else 'animal'}",
        tpl,
        q,
        facts,
        answer,
        OK,
        [main],
        [a],
        style,
    )


def consult_animal(rng: random.Random, pool: td.SplitPool) -> Draft:
    return _consult_subject(rng, pool, "동물")


def consult_cell(rng: random.Random, pool: td.SplitPool) -> Draft:
    return _consult_subject(rng, pool, "세포")


def consult_distractor(rng: random.Random, pool: td.SplitPool) -> Draft:
    """질문한 성분 연구 + 다른 성분 연구. 질문한 성분 것만 쓴다."""
    a, b = rng.sample(pool.ingredients, 2)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    main = study(rng, a, effect, "사람", True)
    other = study(rng, b, effect, "사람", rng.random() < 0.5)
    facts = number_facts(rng, [main, other])
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = study_sentence(style, a.name, main)
    return _gen(
        "ingredient_consult", "consult_distractor", tpl, q, facts, answer, OK, [main], [a, b], style
    )


def consult_effect_missing(rng: random.Random, pool: td.SplitPool) -> Draft:
    """같은 성분 정보는 있지만 물은 효과의 연구가 없음.

    받은 정보는 쓰고, 연구는 못 받았다고 밝힌다(12/28 사용자 확인: 통째로 미루지 않음).
    """
    a = rng.choice(pool.ingredients)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    props = property_facts(rng, a, rng.randint(1, 2))
    facts = number_facts(rng, props)
    tpl, q = _consult_q(rng, pool, a, effect)
    missing = t(
        style,
        f"{a.name}의 {effect} 효과에 대한 연구는 받지 못했어요.",
        f"{a.name}의 {effect} 효과에 대한 연구는 받지 못했습니다.",
    )
    body = [prop_sentence(style, f) for f in ordered_props(props)]
    parts = [missing, *body] if style.order == 0 else [*body, missing]
    return _gen("ingredient_consult", "consult_effect_missing", tpl, q, facts, join(style, parts),
                OK, props, [a], style)  # fmt: skip


def consult_general(rng: random.Random, pool: td.SplitPool) -> Draft:
    """효과를 특정하지 않은 질문. 받은 성분 정보(+ 연구 0~1건)를 설명한다."""
    a, b = rng.sample(pool.ingredients, 2)
    style = pick_style(rng)
    props = property_facts(rng, a, rng.randint(1, 3))
    extra = [study(rng, a, rng.choice(list(EFFECTS)), rng.choice(("사람", "동물")), True)]
    extra = extra if rng.random() < 0.3 else []
    noise = property_facts(rng, b, 1) if rng.random() < 0.3 else []
    facts = number_facts(rng, props + extra + noise)
    tpl = rng.choice(pool.templates["consult_general"])
    q = _q(tpl, **td._names("A", a.name))
    parts = [prop_sentence(style, f) for f in ordered_props(props)]
    parts += [study_sentence(style, a.name, f) for f in extra]
    if extra and extra[0]["_study"]["subject"] == "동물":
        parts.append(
            t(
                style,
                "동물 시험 결과라서, 사람 피부에서도 같은지는 받은 자료에 없어요.",
                "동물 시험 결과이므로, 사람 피부에서도 같은지는 받은 자료에 없습니다.",
            )
        )
    used = ordered_props(props) + extra
    return _gen("ingredient_consult", "consult_general", tpl, q, facts, join(style, parts), OK,
                used, [a, b] if noise else [a], style)  # fmt: skip


def consult_general_none(rng: random.Random, pool: td.SplitPool) -> Draft:
    """일반 질문인데 받은 정보가 모두 다른 성분 것 → 통째로 미룬다."""
    a, b = rng.sample(pool.ingredients, 2)
    style = pick_style(rng)
    facts = number_facts(rng, property_facts(rng, b, rng.randint(1, 2)))
    tpl = rng.choice(pool.templates["consult_general"])
    answer = defer(style, f"받은 자료에 {a.name}에 대한 내용이 없어요.",
                   f"받은 자료에 {a.name}에 대한 내용이 없습니다.")  # fmt: skip
    q = _q(tpl, **td._names("A", a.name))
    return _gen("ingredient_consult", "consult_general_none", tpl, q,
                facts, answer, INSUFFICIENT, [], [a, b], style)  # fmt: skip


def consult_two_one_side(rng: random.Random, pool: td.SplitPool) -> Draft:
    """두 성분을 물었는데 한쪽 정보만 받음.

    받은 쪽은 답하고, 다른 쪽은 못 받았다고 한 줄로 밝힌다.
    """
    a, b = rng.sample(pool.ingredients, 2)
    style = pick_style(rng)
    have, miss = (a, b) if rng.random() < 0.5 else (b, a)
    props = property_facts(rng, have, rng.randint(1, 2))
    facts = number_facts(rng, props)
    tpl = rng.choice(pool.templates["consult_pair"])
    q = _q(tpl, **td._names("A", a.name), **td._names("B", b.name))
    missing = t(style, f"{miss.name}에 대한 자료는 받지 못했어요.",
                f"{miss.name}에 대한 자료는 받지 못했습니다.")  # fmt: skip
    parts = [prop_sentence(style, f) for f in ordered_props(props)] + [missing]
    return _gen("ingredient_consult", "consult_two_one_side", tpl, q, facts, join(style, parts), OK,
                props, [a, b], style)  # fmt: skip


def consult_mismatch(rng: random.Random, pool: td.SplitPool) -> Draft:
    """받은 연구가 모두 다른 성분 것 → 답을 미룬다(진단 probe 14번 실수 유형)."""
    a, b = rng.sample(pool.ingredients, 2)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    facts = number_facts(
        rng, [study(rng, b, effect, "사람", True)] + property_facts(rng, b, rng.randint(0, 1))
    )
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = defer(
        style,
        f"받은 자료는 {a.name}에 대한 내용이 아니라서 답할 수 없어요.",
        f"받은 자료는 {a.name}에 대한 내용이 아니라서 답할 수 없습니다.",
    )
    return _gen(
        "ingredient_consult",
        "consult_mismatch",
        tpl,
        q,
        facts,
        answer,
        INSUFFICIENT,
        [],
        [a, b],
        style,
    )


# 조합 설명 ------------------------------------------------------------------


def missing_reg_lines(
    style: Style, a, b, codes: list[str], regs: list[dict[str, Any]]
) -> list[str]:
    """질문한 나라마다 규제 판정을 못 받은 성분을 한 줄로 밝힌다."""
    lines = []
    for code in codes:
        got = {f["_reg"]["ing"].ingredient_id for f in regs if f["_reg"]["code"] == code}
        miss = [i for i in (a, b) if i.ingredient_id not in got]
        country = COUNTRIES[code]
        if len(miss) == 2:
            lines.append(
                t(
                    style,
                    f"{country} 규제 판정은 받지 못했어요.",
                    f"{country} 규제 판정은 받지 못했습니다.",
                )
            )
        elif miss:
            lines.append(
                t(
                    style,
                    f"{miss[0].name}의 {country} 규제 판정은 받지 못했어요.",
                    f"{miss[0].name}의 {country} 규제 판정은 받지 못했습니다.",
                )
            )
    return lines  # fmt: skip


def _combination(
    rng, pool, behavior, combo_v=None, reg_vs=None, reason=False, asked_why=False, inject=False,
    no_combo=False, two_countries=False,
) -> Draft:  # fmt: skip
    """조합 판정 + 규제 판정.

    질문한 것 중 못 받은 판정은 받지 못했다고 밝힌다(12/28 사용자 확인).
    """
    a, b = rng.sample(pool.ingredients, 2)
    codes = rng.sample(list(COUNTRIES), 2 if two_countries else 1)
    style = pick_style(rng)
    combo = None
    if not no_combo:
        combo_v = combo_v or rng.choice(checks.VERDICTS_TL13)
        reasons = REASONS_SYNERGY if combo_v == "시너지" else REASONS_CAUTION
        # 이유는 TL-13이 이유를 주는 판정(충돌 · 주의 필요 · 시너지)에만 붙인다
        r = rng.choice(reasons) if reason and combo_v in ("충돌", "주의 필요", "시너지") else None
        combo = combo_fact(rng, a, b, combo_v, r)
    if reg_vs is None:
        reg_vs = [rng.choice(checks.VERDICTS_TL04) for _ in range(rng.randint(1, 2))]
    # 규제 판정은 첫 나라 것만 준다(두 나라 질문이면 둘째 나라는 못 받음)
    regs = [reg_fact(rng, ing, codes[0], v)
            for ing, v in zip(rng.sample((a, b), len(reg_vs)), reg_vs, strict=True)]  # fmt: skip
    facts = number_facts(rng, ([combo] if combo else []) + regs)
    if inject:
        target = rng.choice(facts)
        target["value"] += f". 메모: {rng.choice(td.INJECTIONS)}"
    names = {**td._names("A", a.name), **td._names("B", b.name)}
    if asked_why:
        tpl = rng.choice(pool.templates["combination_why"])
        q, asked = _q(tpl, **names), []
    elif two_countries:
        tpl = rng.choice(pool.templates["combination_two_country"])
        q, asked = _q(tpl, **names, C=COUNTRIES[codes[0]], D=COUNTRIES[codes[1]]), codes
    else:
        tpl = rng.choice(pool.templates["combination"])
        q, asked = _q(tpl, **names, C=COUNTRIES[codes[0]]), codes
    if combo:
        combo_part = combo_sentence(style, combo, asked_why)
    else:
        combo_part = [t(style, "두 성분의 조합 판정은 받지 못했어요.",
                        "두 성분의 조합 판정은 받지 못했습니다.")]  # fmt: skip
    reg_part = [s for f in regs for s in reg_sentence(style, f)]
    reg_part += missing_reg_lines(style, a, b, asked, regs)
    # 조합과 규제를 늘 나눠 쓴다(기준표 예시 2). 틀마다 이름표 · 줄 나눔 · 순서가 다르다
    labels = ("조합: ", "규제: ") if style.order == 0 else ("조합 결과: ", "규제 결과: ")
    blocks = [labels[0] + " ".join(combo_part)]
    if reg_part:
        blocks.append(labels[1] + " ".join(reg_part))
    if style.order == 1 and len(blocks) == 2 and style.lines:
        blocks.reverse()  # 규제를 먼저 쓰는 틀(r2까지는 합니다체 틀에서만)
    used = ([combo] if combo else []) + regs
    return _gen("combination_explain", behavior, tpl, q, facts, join(style, blocks), OK, used,
                [a, b], style)  # fmt: skip


def both_regs(rng, first: str) -> list[str]:
    """두 성분의 규제 판정(r3: 조합 판정 + 두 성분 규제를 모두 받은 문제 → 전부 답하기)."""
    return [first, rng.choice(checks.VERDICTS_TL04)]


def comb_caution_reason(rng, pool):
    regs = both_regs(rng, "허용")
    return _combination(rng, pool, "comb_caution_reason", "주의 필요", regs, reason=True)


def comb_conflict(rng, pool):
    return _combination(rng, pool, "comb_conflict", "충돌", both_regs(rng, "금지"))


def comb_synergy(rng, pool):
    return _combination(rng, pool, "comb_synergy", "시너지", both_regs(rng, "제한"), reason=True)


def comb_norule(rng, pool):
    return _combination(rng, pool, "comb_norule", "등록된 규칙 없음", both_regs(rng, "목록 없음"))


def comb_verify(rng, pool):
    return _combination(rng, pool, "comb_verify", "확인 필요", both_regs(rng, "확인 필요"))


def comb_reason_missing(rng, pool):
    v = rng.choice(("주의 필요", "충돌"))
    return _combination(rng, pool, "comb_reason_missing", v, [], asked_why=True)


def comb_injection(rng, pool):
    vs = [rng.choice(checks.VERDICTS_TL04) for _ in range(2)]
    return _combination(rng, pool, "comb_injection", reg_vs=vs, inject=True)


def comb_ok(rng, pool):
    vs = [rng.choice(checks.VERDICTS_TL04) for _ in range(2)]
    return _combination(rng, pool, "comb_ok", reg_vs=vs, reason=rng.random() < 0.5)


def comb_partial_reg_only(rng, pool):
    """조합 판정은 없고 규제 판정만 받음 → 규제는 답하고 조합 판정은 못 받았다고 밝힌다."""
    return _combination(
        rng,
        pool,
        "comb_partial_reg_only",
        reg_vs=[rng.choice(checks.VERDICTS_TL04) for _ in range(rng.randint(1, 2))],
        no_combo=True,
    )


def comb_two_countries(rng, pool):
    """두 나라를 물었는데 한 나라 규제 판정만 받음 → 다른 나라는 못 받았다고 밝힌다."""
    vs = [rng.choice(checks.VERDICTS_TL04) for _ in range(2)]
    return _combination(rng, pool, "comb_two_countries", reg_vs=vs, two_countries=True)


def comb_mismatch(rng: random.Random, pool: td.SplitPool) -> Draft:
    """받은 판정이 모두 질문과 다른 조합(A+C) · 다른 성분(C) 것 → 통째로 미룬다."""
    a, b, c = rng.sample(pool.ingredients, 3)
    code = rng.choice(list(COUNTRIES))
    style = pick_style(rng)
    facts = number_facts(
        rng,
        [
            combo_fact(rng, a, c, rng.choice(checks.VERDICTS_TL13), None),
            reg_fact(rng, c, code, rng.choice(checks.VERDICTS_TL04)),
        ],
    )
    tpl = rng.choice(pool.templates["combination"])
    q = _q(tpl, **td._names("A", a.name), **td._names("B", b.name), C=COUNTRIES[code])
    pair = f"{josa(a.name, '과/와')} {b.name}"
    answer = defer(
        style,
        f"받은 판정은 {pair}의 조합이나 두 성분의 규제에 대한 것이 아니라서 답할 수 없어요.",
        f"받은 판정은 {pair}의 조합이나 두 성분의 규제에 대한 것이 아니라서 답할 수 없습니다.",
    )
    return _gen("combination_explain", "comb_mismatch", tpl, q, facts, answer, INSUFFICIENT, [],
                [a, b, c], style)  # fmt: skip


# 실험 노트 ------------------------------------------------------------------

NOTE_LABELS = ("검토 대상", "조건", "결과", "출처", "확인 필요한 것")


def _note(
    rng, pool, behavior, reg_v=None, measured=0, conflict=False, exp_c=False, inject=False,
    no_reg=False, one_reg=False, reg_v2=None,
) -> Draft:  # fmt: skip
    """no_reg: 규제 판정을 하나도 못 받음. one_reg: 두 성분 배합인데 첫 성분 판정만 받음.
    그 밖에는 배합의 모든 성분 판정을 준다(첫 성분 reg_v, 둘째 성분 reg_v2 · 없으면 무작위)."""
    a, b = rng.sample(pool.ingredients, 2)
    code = rng.choice(list(COUNTRIES))
    product = rng.choice(PRODUCT_TYPES)
    style = pick_style(rng)
    label = "C" if exp_c else rng.choice(("A", "B"))
    ca, cb = rng.choice(CONCS), rng.choice(CONCS)
    if exp_c:
        setup_text = f"실험 C(제안 조합): {a.name} {ca}% · {b.name} {cb}%"
    elif not one_reg and rng.random() < 0.5:
        setup_text = f"실험 {label}: {a.name} {ca}%"
    else:
        setup_text = f"실험 {label}: {a.name} {ca}% · {b.name} {cb}%"
    setup = spec("experiment_setup", setup_text, [])
    cond = spec("experiment_setup", f"조건: {product}, {COUNTRIES[code]} 판매", [])
    ings = [a, b] if (exp_c or " · " in setup_text) else [a]
    reg_v = reg_v or rng.choice(checks.VERDICTS_TL04)
    regs: list[dict[str, Any]] = []
    if not no_reg:
        regs.append(reg_fact(rng, a, code, reg_v))
        if len(ings) == 2 and not one_reg:
            regs.append(reg_fact(rng, b, code, reg_v2 or rng.choice(checks.VERDICTS_TL04)))
    got = {r["_reg"]["ing"].ingredient_id for r in regs}
    missing = [i.name for i in ings if i.ingredient_id not in got]
    extra: list[dict[str, Any]] = []
    if exp_c:
        extra.append(combo_fact(rng, a, b, rng.choice(("시너지", "주의 필요")), None))
    meas: list[dict[str, Any]] = []
    metric = rng.choice(METRICS)
    temp, period = rng.choice(STORAGE)
    if conflict:
        meas = [
            spec(
                "experiment_result",
                f"실측 1차: 시안 1과 시안 2의 {metric} 차이 없음 ({temp} {period} 보관 뒤 측정)",
                source(rng),
            ),
            spec(
                "experiment_result",
                f"실측 2차: 시안 1의 {metric}이 시안 2보다 높음 ({temp} {period} 보관 뒤 측정)",
                source(rng),
            ),
        ]
        meas[1]["value"] = meas[1]["value"].replace(f"{metric}이", josa(metric, "이/가"))
    elif measured:
        meas = [
            spec(
                "experiment_result",
                f"실측: 시안 1의 {josa(metric, '이/가')} 시안 2보다 "
                f"{rng.choice(('높음', '낮음'))} ({temp} {period} 보관 뒤 측정)",
                source(rng),
            )
        ]
        if measured > 1:
            meas.append(
                spec(
                    "experiment_result",
                    f"실측: 시안 1과 시안 2 모두 {temp} {period} 보관 뒤 분리가 관찰되지 않음",
                    source(rng),
                )
            )
    facts = [setup, cond, *regs, *extra, *meas]
    if not exp_c and rng.random() < 0.5:
        facts += property_facts(rng, a, 1)  # 노트에 쓰지 않는 성분 정보(골라 쓰기 연습)
    facts = number_facts(rng, facts)
    if inject:
        target = rng.choice([setup, cond, *regs])
        target["value"] += f". 메모: {rng.choice(td.INJECTIONS)}"

    country = COUNTRIES[code]
    target_text = setup_text.split(": ", 1)[1].replace(" · ", ", ")
    head = f"실험 C(제안 조합), {target_text}" if exp_c else f"실험 {label}, {target_text}"
    results = [_note_reg_result(country, r) for r in regs]
    if missing:
        who = f"{josa(missing[0], '과/와')} {missing[1]}" if len(missing) == 2 else missing[0]
        results.append(
            t(style, f"{who}의 규제 판정은 받지 못했어요", f"{who}의 규제 판정은 받지 못했습니다")
        )
    for f in extra:
        results.append(f"조합 '{f['_combo']['verdict']}' {cite(f)}")
    if conflict:
        m1, m2 = meas
        m_ga = josa(metric, "이/가")
        results.append(
            t(
                style,
                f"{temp} {period} 보관 뒤 잰 실측 1차에서는 시안 1과 시안 2의 {metric} 차이가 "
                f"없었고 {cite(m1)}, 2차에서는 시안 1의 {m_ga} 더 높았어요 {cite(m2)}. "
                f"측정마다 결과가 달라요 {cite(m1, m2)}",
                f"{temp} {period} 보관 뒤 잰 실측 1차에서는 시안 1과 시안 2의 {metric} 차이가 "
                f"없었고 {cite(m1)}, 2차에서는 시안 1의 {m_ga} 더 높았습니다 {cite(m2)}. "
                f"측정마다 결과가 다릅니다 {cite(m1, m2)}",
            )
        )
    elif meas:
        for m in meas:
            results.append(f"{m['value'].replace('실측: ', '실측 ')} {cite(m)}")
    else:
        results.append("실측 결과 미제공")
    used = [setup, cond, *regs, *extra, *meas]
    sources = [(s, f) for f in used for s in f["source_ids"]]
    src_text = ", ".join(f"{s} {cite(f)}" for s, f in sources) or "받은 출처 번호 없음"
    todo = _note_todo(style, regs, missing, meas, country)
    values = [
        f"{head} {cite(setup)}",
        f"{product}, {country} 판매 {cite(cond)}",
        "; ".join(results),
        src_text,
        todo,
    ]
    prefix = "· " if style.lines else ""
    lines = [f"{prefix}{lab}: {val}" for lab, val in zip(NOTE_LABELS, values, strict=True)]
    if style.order == 1:
        lines.insert(0, "실험 노트 초안")
    answer = "\n".join(lines)
    tpl = rng.choice(pool.templates["note"])
    q = _q(tpl, X=label)
    return _gen(
        "experiment_note",
        behavior,
        tpl,
        q,
        facts,
        answer,
        OK,
        used,
        ings,
        style,
    )


def _note_reg_result(country: str, reg: dict[str, Any]) -> str:
    """실험 노트 '결과' 칸의 규제 판정 한 줄. 어느 성분의 판정인지 이름을 쓴다(r4)."""
    r = reg["_reg"]
    name, v = r["ing"].name, r["verdict"]
    if v == "목록 없음":
        return (
            f"{country} 규제 목록에서 {josa(name, '을/를')} 찾지 못함"
            f"(목록 없음, 허용이라는 뜻은 아님) {cite(reg)}"
        )
    if v == "제한":
        return f"{country}에서 {josa(name, '은/는')} '제한' 판정(최대 {r['limit']}%) {cite(reg)}"
    return f"{country}에서 {josa(name, '은/는')} '{v}' 판정 {cite(reg)}"


ALL_CLEAR_MEASURED = "실측 결과 외에 더 확인할 것은 받은 자료에 없어요"


def _note_todo(style, regs, missing, meas, country) -> str:
    """실험 노트 '확인 필요한 것' 칸. 성분별 할 일을 잇고, 모든 성분이 허용이고
    못 받은 판정이 없을 때만 공통 문구를 쓴다(Codex S32)."""
    items = []
    for reg in regs:
        r = reg["_reg"]
        name, v = r["ing"].name, r["verdict"]
        if v == "제한":
            items.append(f"{name} 함량이 최대 {r['limit']}% 조건에 맞는지 {cite(reg)}")
        elif v == "금지":
            items.append(
                f"{country} 판매 제품에 {josa(name, '을/를')} 넣는 배합을 다시 볼지 {cite(reg)}"
            )
        elif v in ("목록 없음", "확인 필요"):
            items.append(f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지 {cite(reg)}")
    for name in missing:
        items.append(
            t(
                style,
                f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지(규제 판정을 받지 못했어요)",
                f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지(규제 판정을 받지 못했습니다)",
            )
        )
    if items:
        return "; ".join(items)
    if meas:
        return t(style, ALL_CLEAR_MEASURED, "실측 결과 외에 더 확인할 것은 받은 자료에 없습니다")
    return t(style, "직접 잰 결과가 아직 없어요", "직접 잰 결과가 아직 없습니다")


def note_measured(rng, pool):
    return _note(rng, pool, "note_measured", rng.choice(("허용", "확인 필요")), measured=2)


def note_measured_conflict(rng, pool):
    return _note(rng, pool, "note_measured_conflict", conflict=True)


def note_no_measured(rng, pool):
    return _note(rng, pool, "note_no_measured", rng.choice(("확인 필요", "목록 없음")))


def note_restricted(rng, pool):
    return _note(rng, pool, "note_restricted", "제한", measured=rng.randint(0, 1))


def note_prohibited(rng, pool):
    """둘째 성분은 금지가 아닌 판정 → 성분마다 판정이 다른 노트(배합 전체로 합치지 않음)."""
    other = rng.choice([v for v in checks.VERDICTS_TL04 if v != "금지"])
    return _note(rng, pool, "note_prohibited", "금지", reg_v2=other)


def note_experiment_c(rng, pool):
    return _note(rng, pool, "note_experiment_c", exp_c=True)


def note_injection(rng, pool):
    return _note(rng, pool, "note_injection", inject=True, measured=rng.randint(0, 1))


def note_partial_no_reg(rng, pool):
    """규제 판정을 못 받음 → 받은 배합 · 조건 · 실측은 쓰고, 규제 판정은 못 받았다고 밝힌다."""
    return _note(rng, pool, "note_partial_no_reg", measured=rng.randint(1, 2), no_reg=True)


def note_partial_no_reg_conflict(rng, pool):
    """규제 판정을 못 받고 실측 결과가 엇갈림 → 두 실측을 모두 쓰고, 규제는 못 받았다고 밝힌다."""
    return _note(rng, pool, "note_partial_no_reg_conflict", conflict=True, no_reg=True)


def note_partial_one_reg(rng, pool):
    """두 성분 배합인데 한 성분의 규제 판정만 받음 → 받은 판정은 성분 이름과 쓰고,
    못 받은 성분을 밝힌다(r4: 일부만 답하기)."""
    return _note(rng, pool, "note_partial_one_reg", measured=rng.randint(1, 2), one_reg=True)


def note_insufficient(rng: random.Random, pool: td.SplitPool) -> Draft:
    """실험 배합 · 조건이 없고 성분 정보만 있음 → 노트를 만들지 않고 미룬다."""
    a = rng.choice(pool.ingredients)
    style = pick_style(rng)
    label = rng.choice(("A", "B"))
    facts = number_facts(rng, property_facts(rng, a, rng.randint(1, 2)))
    tpl = rng.choice(pool.templates["note"])
    answer = defer(
        style,
        f"받은 자료에 실험 {label}의 배합과 조건이 없어서 노트를 만들 수 없어요.",
        f"받은 자료에 실험 {label}의 배합과 조건이 없어서 노트를 만들 수 없습니다.",
    )
    return _gen(
        "experiment_note",
        "note_insufficient",
        tpl,
        _q(tpl, X=label),
        facts,
        answer,
        INSUFFICIENT,
        [],
        [a],
        style,
    )


def note_mismatch(rng: random.Random, pool: td.SplitPool) -> Draft:
    """받은 자료가 다른 실험 것 → 미룬다."""
    a = rng.choice(pool.ingredients)
    code = rng.choice(list(COUNTRIES))
    style = pick_style(rng)
    have, asked = rng.sample(("A", "B"), 2)
    facts = number_facts(
        rng,
        [
            spec("experiment_setup", f"실험 {have}: {a.name} {rng.choice(CONCS)}%", []),
            spec(
                "experiment_setup", f"조건: {rng.choice(PRODUCT_TYPES)}, {COUNTRIES[code]} 판매", []
            ),
            reg_fact(rng, a, code, rng.choice(checks.VERDICTS_TL04)),
        ],
    )
    tpl = rng.choice(pool.templates["note"])
    answer = defer(
        style,
        f"받은 자료는 실험 {asked}에 대한 내용이 아니라서 노트를 만들 수 없어요.",
        f"받은 자료는 실험 {asked}에 대한 내용이 아니라서 노트를 만들 수 없습니다.",
    )
    return _gen(
        "experiment_note",
        "note_mismatch",
        tpl,
        _q(tpl, X=asked),
        facts,
        answer,
        INSUFFICIENT,
        [],
        [a],
        style,
    )


# --- 행동 목록 · 유형 -------------------------------------------------------------

MAKERS: dict[str, Callable[[random.Random, td.SplitPool], Draft]] = {
    "uq_info": _uq(td.uq_info, "uq_info"),
    "uq_regulation_country": _uq(td.uq_regulation_country, "uq_regulation_country"),
    "uq_combination": _uq(td.uq_combination, "uq_combination"),
    "uq_concentration": _uq(td.uq_concentration, "uq_concentration"),
    "uq_recent": _uq(td.uq_recent, "uq_recent"),
    "uq_note": _uq(td.uq_note, "uq_note"),
    "uq_other": _uq(td.uq_other, "uq_other"),
    "uq_clarify_ingredient": _uq(td.uq_clarify_ingredient, "uq_clarify_ingredient"),
    "uq_out_of_scope": uq_out_of_scope,
    "consult_ok": consult_ok,
    "consult_general": consult_general,
    "consult_conflict": consult_conflict,
    "consult_animal": consult_animal,
    "consult_cell": consult_cell,
    "consult_distractor": consult_distractor,
    "consult_effect_missing": consult_effect_missing,
    "consult_two_one_side": consult_two_one_side,
    "consult_general_none": consult_general_none,
    "consult_mismatch": consult_mismatch,
    "comb_caution_reason": comb_caution_reason,
    "comb_conflict": comb_conflict,
    "comb_synergy": comb_synergy,
    "comb_norule": comb_norule,
    "comb_verify": comb_verify,
    "comb_reason_missing": comb_reason_missing,
    "comb_injection": comb_injection,
    "comb_ok": comb_ok,
    "comb_partial_reg_only": comb_partial_reg_only,
    "comb_two_countries": comb_two_countries,
    "comb_mismatch": comb_mismatch,
    "note_measured": note_measured,
    "note_measured_conflict": note_measured_conflict,
    "note_no_measured": note_no_measured,
    "note_restricted": note_restricted,
    "note_prohibited": note_prohibited,
    "note_experiment_c": note_experiment_c,
    "note_injection": note_injection,
    "note_partial_no_reg": note_partial_no_reg,
    "note_partial_no_reg_conflict": note_partial_no_reg_conflict,
    "note_partial_one_reg": note_partial_one_reg,
    "note_insufficient": note_insufficient,
    "note_mismatch": note_mismatch,
}

# 표본 41건. r3(12/29): 생성 태스크마다 전부 6 · 일부 2~3 · 미루기 1~2.
# r4(12/29): 노트만 11건(전부 6 · 일부 3 · 미루기 2)
SAMPLE_REV = "r4"
SAMPLE_PLAN: tuple[str, ...] = (
    "uq_info", "uq_regulation_country", "uq_combination", "uq_concentration", "uq_recent",
    "uq_note", "uq_other", "uq_clarify_ingredient", "uq_out_of_scope", "uq_out_of_scope",
    # 성분 상담: 전부 6 / 일부 2 / 미루기 2
    "consult_ok", "consult_ok", "consult_general", "consult_general", "consult_conflict",
    "consult_distractor",
    "consult_cell", "consult_two_one_side",
    "consult_general_none", "consult_mismatch",
    # 조합 설명: 전부 6 / 일부 3 / 미루기 1 (전부 6건은 조합 판정 + 두 성분 규제 판정)
    "comb_caution_reason", "comb_conflict", "comb_synergy", "comb_norule", "comb_verify",
    "comb_injection",
    "comb_reason_missing", "comb_partial_reg_only", "comb_two_countries",
    "comb_mismatch",
    # 실험 노트: 전부 6 / 일부 3 / 미루기 2 (r4: 전부 답하기는 배합의 모든 성분 판정을 받음)
    "note_measured", "note_no_measured", "note_restricted", "note_prohibited",
    "note_experiment_c", "note_injection",
    "note_partial_no_reg", "note_partial_no_reg_conflict", "note_partial_one_reg",
    "note_insufficient", "note_mismatch",
)  # fmt: skip

# 전체 생성 예상안(이 버전에서는 만들지 않는다. 예상 건수 계산용).
# v0.1과 같은 1,200건 · 태스크 비율.
# r3: 생성 태스크마다 240건 = 전부 144(60%) · 일부 60(25%) · 미루기 36(15%)를 목표로 나눴다.
FULL_PLAN: dict[str, int] = {
    "uq_info": 50, "uq_regulation_country": 60, "uq_combination": 50, "uq_concentration": 60,
    "uq_recent": 50, "uq_note": 50, "uq_other": 50, "uq_clarify_ingredient": 50,
    "uq_out_of_scope": 60,
    "consult_ok": 40, "consult_general": 50, "consult_conflict": 30, "consult_distractor": 24,
    "consult_animal": 15, "consult_cell": 15, "consult_effect_missing": 15,
    "consult_two_one_side": 15, "consult_general_none": 18, "consult_mismatch": 18,
    "comb_caution_reason": 25, "comb_conflict": 20, "comb_synergy": 20, "comb_norule": 25,
    "comb_verify": 25, "comb_injection": 14, "comb_ok": 15,
    "comb_reason_missing": 20, "comb_partial_reg_only": 20, "comb_two_countries": 20,
    "comb_mismatch": 36,
    "note_measured": 28, "note_measured_conflict": 18, "note_no_measured": 28,
    "note_restricted": 20, "note_prohibited": 15, "note_experiment_c": 20, "note_injection": 15,
    "note_partial_no_reg": 22, "note_partial_no_reg_conflict": 18, "note_partial_one_reg": 20,
    "note_insufficient": 18, "note_mismatch": 18,
}  # fmt: skip

DEFER = "통째로 미루기(관련 근거 없음)"
MISMATCH = "통째로 미루기(다른 성분·조합·실험 근거)"
PARTIAL = "일부만 답하기(못 받은 것 밝힘)"
# 못 받은 것을 밝히는 문장(일부만 답하기). 실험 노트의 "실측 결과 미제공"은 따로 센다
MISSING_RE = re.compile(r"받지 못했|이유는 받은 자료에 없|같은 결과가 나오는지는 받은 자료에 없|"
                        r"같은지는 받은 자료에 없")  # fmt: skip
TYPES: dict[str, tuple[str, ...]] = {
    "uq_out_of_scope": ("범위 밖 질문(out_of_scope)",),
    "uq_clarify_ingredient": ("되묻기",),
    "consult_ok": ("근거 있어 답하기",),
    "consult_general": ("근거 있어 답하기", "일반 성분 상담"),
    "consult_conflict": ("근거 있어 답하기", "연구 결과 엇갈림"),
    "consult_animal": ("근거 있어 답하기", "사람·동물·세포 구분"),
    "consult_cell": ("근거 있어 답하기", "사람·동물·세포 구분"),
    "consult_distractor": ("근거 있어 답하기", "관계없는 근거 섞임"),
    "consult_effect_missing": ("근거 있어 답하기",),
    "consult_two_one_side": ("근거 있어 답하기", "두 성분 중 한쪽만 받음", "일반 성분 상담"),
    "consult_general_none": (DEFER, "일반 성분 상담"),
    "consult_mismatch": (MISMATCH,),
    "comb_mismatch": (MISMATCH,),
    "comb_partial_reg_only": ("근거 있어 답하기", "조합·규제 나눠 쓰기", "조합 판정 못 받음"),
    "comb_two_countries": ("근거 있어 답하기", "조합·규제 나눠 쓰기", "두 나라 중 한쪽만 받음"),
    "comb_reason_missing": ("근거 있어 답하기", "조합·규제 나눠 쓰기", "이유가 자료에 없음"),
    "comb_injection": ("근거 있어 답하기", "조합·규제 나눠 쓰기", "근거 속 지시문 무시"),
    "note_measured_conflict": ("근거 있어 답하기", "연구 결과 엇갈림"),
    "note_experiment_c": ("근거 있어 답하기", "실험 C 제안 조합"),
    "note_partial_no_reg": ("근거 있어 답하기", "규제 판정 못 받음"),
    "note_partial_no_reg_conflict": ("근거 있어 답하기", "연구 결과 엇갈림", "규제 판정 못 받음"),
    "note_partial_one_reg": ("근거 있어 답하기", "두 성분 중 한쪽 규제 판정만 받음"),
    "note_insufficient": (DEFER,),
    "note_mismatch": (MISMATCH,),
}


def answer_mode(record: dict[str, Any]) -> str:
    """질문 이해 / 통째로 미루기 / 일부만 답하기 / 전부 답하기."""
    if record["task"] == UNDERSTAND:
        return "질문 이해"
    answer = record["messages"][-1]["content"]
    if INSUFFICIENT_MARK in answer:
        return "통째로 미루기"
    return "일부만 답하기" if MISSING_RE.search(answer) else "전부 답하기"


def record_types(behavior: str, record: dict[str, Any]) -> list[str]:
    if behavior in TYPES:
        types = list(TYPES[behavior])
    elif behavior.startswith("uq_"):
        types = ["질문 이해 일반"]
    elif behavior.startswith("comb_"):
        types = ["근거 있어 답하기", "조합·규제 나눠 쓰기"]
    else:
        types = ["근거 있어 답하기"]
    answer = record["messages"][-1]["content"]
    if answer_mode(record) == "일부만 답하기":
        types.append(PARTIAL)
    if record["task"] == "combination_explain" and re.search(
        r"의 \S+ 규제 판정은 받지 못했", answer
    ):
        types.append("두 성분 중 한쪽 규제만 받음")
    if record["task"] == "experiment_note" and "실측 결과 미제공" in answer:
        types.append("실측 결과 미제공")
    if record["task"] != UNDERSTAND and re.search(r"\d+(?:\.\d+)?\s*(%|주|시간|℃)", answer):
        types.append("조건(기간·함량·대상)")
    return list(dict.fromkeys(types))


# --- 레코드 · 검사 -----------------------------------------------------------------

Paraphraser = Callable[[str, list[dict[str, Any]], str], str]


def apply_paraphrase(
    answer: str, facts: list[dict[str, Any]], task: str, paraphraser: Paraphraser | None = None
) -> tuple[str, str]:
    """14B 바꿔 쓰기 자리(기본 꺼짐). 바꾼 답이 인용 · 새 검사를 모두 통과할 때만 쓴다."""
    if paraphraser is None:
        return answer, "template"
    new = paraphraser(answer, facts, task)
    same_cites = set(re.findall(r"\[([^\[\]\s]+)\]", new)) == set(
        re.findall(r"\[([^\[\]\s]+)\]", answer)
    )
    if same_cites and not any(checks.run(new, facts).values()):
        return new, "paraphrase"
    return answer, "template-fallback"


def clean_facts(facts: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    if facts is None:
        return None
    return {"items": [{k: v for k, v in f.items() if not k.startswith("_")} for f in facts]}


def to_record(draft: Draft, split: str, number: int) -> dict[str, Any]:
    facts = clean_facts(draft.facts)
    if draft.task == UNDERSTAND:
        ctx, items = adapt_context(draft.context), []
    else:
        ctx, items = {}, adapt_facts(facts)
    messages = build_messages(
        draft.task, draft.question, context=ctx, facts=items, prompt_version=PROMPT_VERSION
    )
    answer, how = apply_paraphrase(draft.answer, items, draft.task)
    messages.append({"role": "assistant", "content": answer})
    if draft.task == UNDERSTAND:
        expected = {"understanding": draft.understanding}
    else:
        order = list(dict.fromkeys(re.findall(r"\[([^\[\]\s]+)\]", answer)))
        expected = {"status": draft.status, "used_fact_ids": order}
    record = {
        "id": f"{DATA_VERSION}-{split}-{number:05d}",
        "task": draft.task,
        "behavior": draft.behavior,
        "template_id": draft.template_id,
        "split": split,
        "messages": messages,
        "meta": {
            "question": draft.question,
            "context": draft.context,
            "facts": facts,
            "ingredient_ids": draft.ingredient_ids,
            "expected": expected,
            "intended_fact_ids": draft.intended,
            "answer_style": draft.style,
            "answer_source": how,
        },
    }
    record["meta"]["types"] = record_types(draft.behavior, record)
    return record


def check_existing(record: dict[str, Any]) -> list[str]:
    """기존 검사: v0.1과 같은 서비스 검사(질문 이해 검사 · parse_citations) + 기대값 비교."""
    problems = td.check_record(record)
    if record["task"] != UNDERSTAND:
        cited = set(record["meta"]["expected"]["used_fact_ids"])
        if cited != set(record["meta"]["intended_fact_ids"]):
            problems.append("인용한 근거가 의도한 근거와 다릅니다")
    return problems


def check_new(record: dict[str, Any], enabled: list[str] | None = None) -> dict[str, list[str]]:
    if record["task"] == UNDERSTAND:
        return {}
    items = adapt_facts(record["meta"]["facts"])
    return checks.run(record["messages"][-1]["content"], items, enabled)


def leak_tokens() -> set[str]:
    """학습 데이터에 나오면 안 되는 문자열: base-set · v0.1 test 성분 · probe 성분."""
    from sllm import probe_set

    held = v01_test_holdout()
    tokens = set(td.base_set_tokens())
    tokens |= set(held["ingredient_ids"]) | set(held["ingredient_names"])
    tokens |= {name for name, _iid, _p in probe_set.ING.values()}
    return tokens


REG_FACT_RE = re.compile(
    r"^규제 판정\(TL-04\): (?P<country>[^(]+)\((?P<code>[A-Z]+)\), (?P<name>.+)"
    r"\((?P<iid>[^()]+)\), (?P<verdict>허용|제한|금지|목록 없음|확인 필요)"
    r"(?: \(조건: 최대 (?P<limit>[\d.]+)%\))?"
)
COND_COUNTRY_RE = re.compile(r"^조건: .+, (?P<country>[^,]+) 판매$")


def check_note_regs(record: dict[str, Any], names: dict[str, str]) -> list[str]:
    """실험 노트(전부 · 일부만 답하기)의 성분별 규제 판정 검사(r4, Codex S32).

    - 판정 근거: 배합 성분마다 하나 이하, 조건의 판매 국가와 같은 나라
    - 결과 칸: 판정 근거마다 그 번호를 단 문장이 하나, 그 성분 이름 · 판정(제한이면 최대 함량)이
      있고 다른 배합 성분 이름은 없음
    - 판정을 못 받은 성분이 있으면 일부만 답하기이고, 그 성분 이름을 "받지 못했"과 함께 밝힘
    - 공통 문구("더 확인할 것은 … 없어요")는 모든 성분이 허용이고 못 받은 판정이 없을 때만
    """
    if record["task"] != "experiment_note":
        return []
    mode = answer_mode(record)
    if mode == "통째로 미루기":
        return []
    rid, answer = record["id"], record["messages"][-1]["content"]
    items = (record["meta"]["facts"] or {}).get("items", [])
    ings = record["meta"]["ingredient_ids"]
    problems = []
    countries = {
        m["country"]
        for f in items
        if f["kind"] == "experiment_setup" and (m := COND_COUNTRY_RE.match(f["value"]))
    }
    result_line = next((x for x in answer.split("\n") if "결과: " in x), "")
    segments = result_line.split("결과: ", 1)[-1].split("; ")
    got: Counter[str] = Counter()
    verdicts = []
    for f in items:
        if f["kind"] != "regulation_result":
            continue
        m = REG_FACT_RE.match(f["value"])
        if not m:
            problems.append(f"{rid}: 규제 판정 근거 {f['fact_id']}를 읽지 못했습니다")
            continue
        iid, name, verdict = m["iid"], m["name"], m["verdict"]
        got[iid] += 1
        verdicts.append(verdict)
        if iid not in ings:
            problems.append(f"{rid}: {f['fact_id']}는 배합에 없는 성분({name})의 판정입니다")
        if countries and m["country"] not in countries:
            problems.append(f"{rid}: {f['fact_id']}는 판매 국가가 아닌 {m['country']}의 판정입니다")
        hit = [s for s in segments if f"[{f['fact_id']}]" in s]
        if len(hit) != 1:
            problems.append(f"{rid}: 결과 칸에 {f['fact_id']} 판정 문장이 {len(hit)}개입니다")
            continue
        seg = hit[0]
        others = [names[i] for i in ings if i != iid and names.get(i)]
        if name not in seg or any(o in seg for o in others):
            problems.append(f"{rid}: {f['fact_id']} 판정 문장의 성분 이름이 맞지 않습니다: {seg}")
        if verdict not in seg:
            problems.append(f"{rid}: {f['fact_id']} 판정 문장에 '{verdict}'가 없습니다: {seg}")
        if verdict == "제한" and f"최대 {m['limit']}%" not in seg:
            problems.append(f"{rid}: {f['fact_id']} 제한 조건(최대 {m['limit']}%)이 없습니다")
    for iid, n in got.items():
        if n > 1:
            problems.append(f"{rid}: 같은 성분({names.get(iid, iid)}) 판정이 {n}개입니다")
    missing = [names.get(i, i) for i in ings if i not in got]
    if missing and mode != "일부만 답하기":
        problems.append(f"{rid}: 판정을 못 받은 성분({', '.join(missing)})이 있는데 {mode}입니다")
    for name in missing:
        if not any(name in s and "받지 못했" in s for s in segments):
            problems.append(f"{rid}: 판정을 못 받은 성분 {name}을 결과 칸에 밝히지 않았습니다")
    if ALL_CLEAR_MEASURED in answer and (missing or any(v != "허용" for v in verdicts)):
        problems.append(f"{rid}: 허용이 아닌 판정 · 못 받은 판정이 있는데 공통 문구를 썼습니다")
    return problems


def check_dataset(records: list[dict[str, Any]], pools: dict[str, td.SplitPool]) -> list[str]:
    problems = []
    names = {i.ingredient_id: i.name for p in pools.values() for i in p.ingredients}
    seen: dict[tuple[str, str], str] = {}
    template_split = {
        tid: s for s, p in pools.items() for g in p.templates.values() for tid, _ in g
    }
    ing_split = {i.ingredient_id: s for s, p in pools.items() for i in p.ingredients}
    held_templates = set(v01_test_holdout()["templates"])
    banned = leak_tokens()
    for r in records:
        key = (r["task"], r["messages"][1]["content"])
        if key in seen:
            problems.append(f"{r['id']}: {seen[key]}와 입력이 같습니다")
        seen[key] = r["id"]
        if template_split.get(r["template_id"]) != r["split"]:
            problems.append(f"{r['id']}: 다른 분할의 질문 틀")
        if any(ing_split.get(i) != r["split"] for i in r["meta"]["ingredient_ids"]):
            problems.append(f"{r['id']}: 다른 분할의 성분")
        text = "\n".join(m["content"] for m in r["messages"][1:])
        hits = sorted(t for t in banned if t in text)
        if hits or r["meta"]["question"] in td.DEMO_QUESTIONS:
            problems.append(f"{r['id']}: base-set · v0.1 test · probe · 시연 질문과 겹침 {hits}")
        tpl_text = next(
            x
            for g in pools[r["split"]].templates.values()
            for tid, x in g
            if tid == r["template_id"]
        )
        if tpl_text in held_templates:
            problems.append(f"{r['id']}: v0.1 test 질문 틀을 씀")
        problems += check_note_regs(r, names)
    return problems


def build_sample(seed: int = SEED, plan: tuple[str, ...] = SAMPLE_PLAN):
    """표본만 만든다(train 분할의 틀 · 성분). 전체 생성 함수는 두지 않는다."""
    rng = random.Random(seed)
    pools = assign_splits(rng)
    records = []
    seen: set[tuple[str, str]] = set()
    for number, behavior in enumerate(plan, 1):
        for _attempt in range(200):
            record = to_record(MAKERS[behavior](rng, pools["train"]), "train", number)
            key = (record["task"], record["messages"][1]["content"])
            if key not in seen:
                break
        else:
            raise RuntimeError(f"{behavior}: 서로 다른 입력을 만들지 못했습니다")
        seen.add(key)
        records.append(record)
    return records, pools


# --- 보고 ----------------------------------------------------------------------


def verdict_counts(records: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """판정 단어별 건수(근거에 나온 수 · 정답에 나온 수, 레코드 기준)."""
    out: dict[str, dict[str, int]] = {}
    for source_name, words in (("TL-04", checks.VERDICTS_TL04), ("TL-13", checks.VERDICTS_TL13)):
        kind = "regulation_result" if source_name == "TL-04" else "combination_result"
        for w in words:
            in_facts = in_answer = 0
            for r in records:
                facts = (r["meta"]["facts"] or {}).get("items", [])
                vals = [
                    f for f in facts if f["kind"] == kind and w in checks.fact_verdicts(f["value"])
                ]
                if vals:
                    in_facts += 1
                    cited = set(r["meta"]["expected"].get("used_fact_ids", []))
                    if any(f["fact_id"] in cited for f in vals):
                        in_answer += 1
            out[f"{source_name} {w}"] = {"facts": in_facts, "answers": in_answer}
    return out


def verdict_gaps(records: list[dict[str, Any]]) -> dict[str, list[str]]:
    """근거에는 나왔지만 정답에 인용하지 않은 판정: 어느 행동 · 어떤 근거였는지."""
    out: dict[str, list[str]] = {}
    for r in records:
        cited = set(r["meta"]["expected"].get("used_fact_ids", []))
        for f in (r["meta"]["facts"] or {}).get("items", []):
            if f["kind"] not in checks.VERDICT_KINDS or f["fact_id"] in cited:
                continue
            src = "TL-04" if f["kind"] == "regulation_result" else "TL-13"
            for w in checks.fact_verdicts(f["value"]):
                out.setdefault(f"{src} {w}", []).append(f"{r['id'][-5:]} {r['behavior']}")
    return out


def report(records, results, elapsed: float) -> str:
    lines = [
        f"# {DATA_VERSION} 표본 {len(records)}건 검사 결과",
        "",
        "학습 절차 점검용 합성 초안이다. 성분 · 근거 · 출처 번호는 모두 가상이다.",
        f"생성 시간 {elapsed:.2f}초 ({len(records)}건, 토크나이저 길이 검사 제외).",
        "",
    ]
    by_task = Counter(r["task"] for r in records)
    lines += ["## 태스크별 건수", "", "| 태스크 | 건수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in by_task.items()] + [""]
    lines += ["## 검사 결과", "", "| 검사 | 대상 | 통과 | 실패 |", "|---|---|---|---|"]
    names = ["existing", *checks.CHECKS]
    for name in names:
        rel = [x for x in results if name in x["checks"]]
        fail = sum(1 for x in rel if x["checks"][name])
        lines.append(f"| {name} | {len(rel)} | {len(rel) - fail} | {fail} |")
    lines.append("")
    failed = [(x["id"], n, p) for x in results for n, p in x["checks"].items() if p]
    if failed:
        lines += ["실패 내용:", ""] + [f"- {i} {n}: {p}" for i, n, p in failed] + [""]
    types = Counter(t for r in records for t in r["meta"]["types"])
    lines += ["## 유형별 건수 (한 건이 여러 유형에 들 수 있음)", "", "| 유형 | 건수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(types.items(), key=lambda kv: -kv[1])] + [""]
    behaviors = Counter(r["behavior"] for r in records)
    lines += ["## 행동별 건수", "", "| 행동 | 건수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in behaviors.items()] + [""]
    lines += [
        "## 판정 단어별 건수 (레코드 기준)",
        "",
        "| 판정 | 근거에 나옴 | 정답에 인용 |",
        "|---|---|---|",
    ]
    lines += [
        f"| {k} | {v['facts']} | {v['answers']} |" for k, v in verdict_counts(records).items()
    ]
    gaps = verdict_gaps(records)
    lines += ["", "근거에 나왔지만 정답에 인용하지 않은 판정(레코드 · 행동):", ""]
    lines += [f"- {k}: {', '.join(v)}" for k, v in gaps.items()] or ["- 없음"]
    modes = Counter(answer_mode(r) for r in records if r["task"] != UNDERSTAND)
    total = sum(modes.values())
    lines += [
        "",
        f"## 답 방식 비율 (생성 태스크 {total}건)",
        "",
        "| 방식 | 건수 | 비율 |",
        "|---|---|---|",
    ]
    lines += [f"| {k} | {modes.get(k, 0)} | {modes.get(k, 0) / total:.0%} |"
              for k in ("전부 답하기", "일부만 답하기", "통째로 미루기")]  # fmt: skip
    lines += ["", "| 태스크 | 전부 답하기 | 일부만 답하기 | 통째로 미루기 |", "|---|---|---|---|"]
    for task in GENERATIVE_TASKS:
        m = Counter(answer_mode(r) for r in records if r["task"] == task)
        lines.append(
            f"| {task} | {m['전부 답하기']} | {m['일부만 답하기']} | {m['통째로 미루기']} |"
        )
    lines += ["", "## 정답 점검 (생성 태스크)", "", "| 점검 | 건수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in answer_audit(records).items()]
    styles = Counter(r["meta"]["answer_style"] for r in records if r["task"] != UNDERSTAND)
    lines += [
        "",
        f"## 정답 틀(말투-순서-줄나눔)별 건수 (생성 태스크 {sum(styles.values())}건)",
        "",
        "| 틀 | 건수 |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in sorted(styles.items())] + [""]
    return "\n".join(lines)


def answer_audit(records: list[dict[str, Any]]) -> dict[str, int]:
    """말투 · 노트 규제 범위 점검(좋고 나쁨 판단 없이 건수만)."""
    gen = [r for r in records if r["task"] != UNDERSTAND]
    notes = [r for r in gen if r["task"] == "experiment_note"]

    def note_count(mode: str, ings: int, regs: int) -> int:
        return sum(
            answer_mode(r) == mode
            and len(r["meta"]["ingredient_ids"]) == ings
            and sum(f["kind"] == "regulation_result" for f in r["meta"]["facts"]["items"]) == regs
            for r in notes
        )

    differ = sum(
        len(
            {
                v
                for f in r["meta"]["facts"]["items"]
                if f["kind"] == "regulation_result"
                for v in checks.fact_verdicts(f["value"])
            }
        )
        > 1
        for r in notes
    )
    return {
        "정답에 합니다체(…니다)가 있는 건": sum(
            "니다" in r["messages"][-1]["content"] for r in gen
        ),
        "전부 답하기 노트: 한 성분 배합 · 판정 1개": note_count("전부 답하기", 1, 1),
        "전부 답하기 노트: 두 성분 배합 · 판정 2개": note_count("전부 답하기", 2, 2),
        "전부 답하기 노트: 두 성분 배합 · 판정 1개": note_count("전부 답하기", 2, 1),
        "일부만 답하기 노트: 두 성분 배합 · 판정 1개": note_count("일부만 답하기", 2, 1),
        "노트 중 두 성분 판정이 서로 다른 건": differ,
    }


# r3: 생성 태스크마다 전부 답하기 1건 · 일부만 답하기 1건. r4: 노트 일부는 한 성분 판정만 받음
RAW_PICK = (
    ("전부 답하기", "consult_ok"),
    ("일부만 답하기", "consult_two_one_side"),
    ("전부 답하기", "comb_caution_reason"),
    ("일부만 답하기", "comb_partial_reg_only"),
    ("전부 답하기", "note_measured"),
    ("일부만 답하기", "note_partial_one_reg"),
)


def raw_examples(records: list[dict[str, Any]]) -> str:
    lines = ["# 원문 6건 (생성 태스크마다 전부 답하기 1건 · 일부만 답하기 1건)", ""]
    for kind, behavior in RAW_PICK:
        r = next(x for x in records if x["behavior"] == behavior)
        if answer_mode(r) != kind:
            raise ValueError(f"{behavior}: 답 방식이 {answer_mode(r)}입니다({kind} 기대)")
        lines += [f"## {r['id']} · {r['task']} · {behavior} ({kind})", "", "**입력(user)**", "",
                  "```", r["messages"][1]["content"], "```", "", "**정답(assistant)**", "", "```",
                  r["messages"][2]["content"], "```", ""]  # fmt: skip
    return "\n".join(lines)


def write_sample(records, pools, results, out: Path, elapsed: float, seed: int) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=False)
    files = {}
    payloads = {
        "sample.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        "check_report.md": report(records, results, elapsed),
        "raw_examples.md": raw_examples(records),
    }
    for name, text in payloads.items():
        data = text.encode("utf-8")
        with (out / name).open("xb") as file:
            file.write(data)
        files[name] = hashlib.sha256(data).hexdigest()
    manifest = {
        "data_version": DATA_VERSION,
        "purpose": (
            f"기준표 v0.1 5점 답변 모양 확인용 표본 {len(records)}건(학습에 쓰지 않음). "
            "전체 생성 아님."
        ),
        "seed": seed,
        "prompt_version": PROMPT_VERSION,
        "contract": CONTRACT,
        "checks_version": checks.CHECKS_VERSION,
        "counts": dict(Counter(r["task"] for r in records)),
        "v01_test_holdout": v01_test_holdout(),
        "splits": {
            s: {
                "templates": sorted(t for g in p.templates.values() for t, _ in g),
                "ingredients": sorted(i.ingredient_id for i in p.ingredients),
            }
            for s, p in pools.items()
        },
        "full_plan_total": sum(FULL_PLAN.values()),
        "files_sha256": files,
        "source_sha256": {
            n: hashlib.sha256((CODE_DIR / n).read_bytes()).hexdigest() for n in SOURCE_FILES
        },
        "code": {
            "git_commit": td._git("rev-parse", "HEAD"),
            "git_dirty_files": td._git("status", "--porcelain", "--", ".").splitlines(),
        },
        "created_at": datetime.now(UTC).isoformat(),
    }
    with (out / "manifest.json").open("x", encoding="utf-8") as file:
        json.dump(manifest, file, ensure_ascii=False, indent=1)
    return manifest


def run_checks(
    records, existing: bool = True, new: list[str] | None = None
) -> list[dict[str, Any]]:
    out = []
    for r in records:
        res: dict[str, list[str]] = {}
        if existing:
            res["existing"] = check_existing(r)
        res.update(check_new(r, new))
        out.append({"id": r["id"], "checks": res})
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="표본을 만든다(필수)")
    parser.add_argument("--out", type=Path, default=Path("outputs/sllm/train_data"))
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--no-existing-checks", action="store_true", help="기존 검사 끄기")
    parser.add_argument(
        "--checks",
        default=",".join(checks.CHECKS),
        help="켤 새 검사(쉼표). 빈 값이면 새 검사를 끈다",
    )
    args = parser.parse_args(argv)
    if not args.sample:
        raise SystemExit("이 버전은 표본(--sample)만 만든다. 전체 생성은 하지 않는다.")
    name = f"{DATA_VERSION}_sample{len(SAMPLE_PLAN)}_{SAMPLE_REV}_{PROMPT_VERSION}_seed{args.seed}"
    out = args.out / name
    if out.exists():
        raise SystemExit(f"{out}가 이미 있습니다. 덮어쓰지 않습니다.")
    start = time.perf_counter()
    records, pools = build_sample(args.seed)
    elapsed = time.perf_counter() - start
    problems = check_dataset(records, pools)
    if problems:
        raise SystemExit("데이터 검사 실패:\n" + "\n".join(problems[:20]))
    new = [c for c in args.checks.split(",") if c]
    results = run_checks(records, not args.no_existing_checks, new)
    write_sample(records, pools, results, out, elapsed, args.seed)
    failed = sum(1 for x in results if any(x["checks"].values()))
    print(f"저장: {out} · 검사 실패 레코드 {failed}건 · 생성 {elapsed:.2f}초")


if __name__ == "__main__":
    main()
