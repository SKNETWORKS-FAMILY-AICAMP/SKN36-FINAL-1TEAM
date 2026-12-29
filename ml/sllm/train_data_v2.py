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

12/29 사용자 요청 (전체 생성 synth-v0.2)
- `--full`: 학습 1,080 · 테스트 120. 질문 틀 · 성분을 먼저 나눠 겹치지 않게 한다
  (assign_splits 그대로, 요청에 없는 valid 몫은 train에 합침).
- 생성 task마다 전부 약 60% · 일부만 약 25% · 미루기 약 15%. 판정 단어는 분할마다
  가장 적게 나온 단어부터 고른다(pick_verdict, 전체 생성 때만. 표본은 그대로).
- 테스트는 만들기만 한다. 보고 · 원문 파일에는 테스트 원문을 넣지 않는다.
- 검사에 실패한 정답이 하나라도 있으면 저장하지 않는다.

12/29 사용자 요청 (전체 생성 r2)
- 정답에서 "출시 전에 따로 확인해야 해요"를 뺀다. 조합 설명은 늘 "조합:" → "규제:" 순서 · 딱지.
- 효과를 물었는데 효과 연구가 없으면 "…효과에 대한 연구는 받은 자료에 없어요"를 맨 앞에.
- 실험 노트는 명사형("받지 못함")으로 통일. "확인 필요한 것"에 쓸 게 없으면 "받은 판정에서는 없음".
- 근거 5~8개 문제를 생성 task마다 30% 이상(덧붙인 근거 = 질문과 관계없는 다른 성분 · 조합 근거.
  정답에 쓰지 않고, 성분은 meta.noise_ingredient_ids에 따로 적는다).
- 조합 설명 미루기에 근거 0개(comb_none) · 다른 조합 판정만(comb_other_combo)을 더한다.
- 근거 글 모양은 "근거 모양" 구역 한 곳에서 만든다.
- 검사 4개 추가(gold-checks-v2.1): 같은 문장 반복 · 규제 판정 순서 · 엇갈린 연구 한쪽만 ·
  근거에 없는 효능 분류.

12/29 사용자 요청 (전체 생성 r3, r2 원문 확인 뒤)
- '출시 전' 안내를 되돌린다(AGENTS.md): 정답에 '확인 필요' 판정이 하나라도 있으면 답 맨 끝에
  "출시 전에 따로 확인해야 해요."를 한 번. 실험 노트에는 넣지 않는다("확인 필요한 것" 칸이 그 역할).
- 근거 0개 조합 문제(comb_none)를 없애고 "다른 조합 판정만 온 경우"로 바꾼다. 근거 0개는 0건.
- 정답에 인용하는 근거가 3개 이상인 문제를 생성 task마다 30% 이상: 성분 상담에 같은 성분 ·
  같은 효능 연구 2~3건 + 기본 정보를 모두 쓰는 문제(consult_multi), 조합 설명은 이유까지 있는
  문제를 늘린다.

임시 결정 (12/29 사용자. 팀 확정 전)
- 규제 판정 순서: 한 답(같은 나라) 안에서 금지 → 제한 → 확인 필요 · 목록 없음 → 허용.
  확인 필요와 목록 없음은 같은 순위(근거 번호순).
- 효과 근거가 없을 때도 받은 기본 정보(목적 · 배합 범위 · 시제품 기록)는 그대로 쓴다.
- 효능 분류 칸: 연구 근거 글에 "사람 연구(효능: 보습). …"처럼 넣을 수 있다(실제 JSON 칸 이름은
  미정). 분류가 있는 근거만 정답을 "보습 쪽 사람 연구에서는 …"으로 시작한다.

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
import math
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


# r3(12/29, AGENTS.md): 정답에 '확인 필요' 판정이 하나라도 있으면 답 맨 끝에 한 번(실험 노트 제외)
LAUNCH_NOTE = "출시 전에 따로 확인해야 해요."


# --- 근거 모양 -------------------------------------------------------------------
# 근거(facts) value 글자를 만드는 곳은 여기 한 곳이다. 실제 근거 JSON 모양이 바뀌면 이 구역과
# 이 모양을 읽는 정규식(REG_FACT_RE · COND_COUNTRY_RE, gold_checks_v2의 _VERDICT_AT ·
# _REG_COUNTRY · _STUDY)만 고친다.

EFFECT_LABEL_RATE = 0.5  # 연구 근거 중 효능 분류 칸을 넣는 비율(임시 결정)


def study_value(
    subject: str,
    name: str,
    conc: str,
    result: str,
    effect_class: str | None,
    form: str | None = None,
    dur: str | None = None,
    hours: str | None = None,
) -> str:
    head = f"{subject} 연구" + (f"(효능: {effect_class})" if effect_class else "")
    if subject == "세포":
        return f"{head}. {name} {conc}% 용액으로 {hours}시간 처리: {result}"
    return f"{head}. {name} {conc}% {josa(form, '을/를')} {dur} 사용: {result}"


PROPERTY_KINDS = ("purpose", "range", "product")
PROPERTY_TEXT = {
    "purpose": lambda i: f"{josa(i['name'], '은/는')} {i['purpose']} 목적으로 쓰이는 성분이다.",
    "range": lambda i: f"{i['name']}의 시험 자료상 배합 범위는 {i['lo']}~{i['hi']}%다.",
    "product": lambda i: (
        f"{josa(i['name'], '은/는')} {i['product']} 시제품 시험에 사용된 기록이 있다."
    ),
}


def combo_value(a, b, verdict: str, reason_text: str | None) -> str:
    and_a = "과" if gold.has_batchim(a.name) else "와"
    value = f"조합 판정(TL-13): {a.name}({a.ingredient_id}){and_a} "
    value += f"{b.name}({b.ingredient_id}), {verdict}"
    return value + (f". 이유: {reason_text}" if reason_text else "")


def reg_value(code: str, ing, verdict: str, limit: str | None) -> str:
    value = (
        f"규제 판정(TL-04): {COUNTRIES[code]}({code}), {ing.name}({ing.ingredient_id}), {verdict}"
    )
    return value + (f" (조건: 최대 {limit}%)" if limit else "")


def setup_value(label: str, parts: list[tuple[str, str]], proposal: bool = False) -> str:
    """실험 배합. parts = [(성분 이름, 함량)]. 실험 C는 '(제안 조합)'을 붙인다."""
    head = f"실험 {label}(제안 조합)" if proposal else f"실험 {label}"
    return f"{head}: " + " · ".join(f"{name} {conc}%" for name, conc in parts)


def cond_value(product: str, country: str) -> str:
    return f"조건: {product}, {country} 판매"


def measure_value(kind: str, metric: str, temp: str, period: str, higher: str = "높음") -> str:
    """실측 근거. kind: diff(시안 1이 높음/낮음) · same1(1차 차이 없음) · higher2(2차 시안 1이 높음)
    · stable(분리 관찰되지 않음)."""
    when = f"({temp} {period} 보관 뒤 측정)"
    if kind == "same1":
        return f"실측 1차: 시안 1과 시안 2의 {metric} 차이 없음 {when}"
    if kind == "higher2":
        return f"실측 2차: 시안 1의 {josa(metric, '이/가')} 시안 2보다 높음 {when}"
    if kind == "stable":
        return f"실측: 시안 1과 시안 2 모두 {temp} {period} 보관 뒤 분리가 관찰되지 않음"
    return f"실측: 시안 1의 {josa(metric, '이/가')} 시안 2보다 {higher} {when}"


REG_FACT_RE = re.compile(
    r"^규제 판정\(TL-04\): (?P<country>[^(]+)\((?P<code>[A-Z]+)\), (?P<name>.+)"
    r"\((?P<iid>[^()]+)\), (?P<verdict>허용|제한|금지|목록 없음|확인 필요)"
    r"(?: \(조건: 최대 (?P<limit>[\d.]+)%\))?"
)
COND_COUNTRY_RE = re.compile(r"^조건: .+, (?P<country>[^,]+) 판매$")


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


# 덧붙인 근거(r2, 12/29): 질문과 관계없는 다른 성분 · 다른 조합 근거를 더해 근거를 5~8개로 만든다.
# 정답에는 쓰지 않는다. 성분은 meta.noise_ingredient_ids, 근거 번호는 meta.noise_fact_ids에 적는다.
PAD_RATE = 0.35  # 표본: 이 확률로 덧붙임. 전체 생성은 task마다 이 비율의 일에 정해서 덧붙임
PAD_RANGE = (5, 8)
_PAD: bool | None = None  # 전체 생성 중에 일마다 True/False. None이면 PAD_RATE로 무작위
CONSULT_NOISE = ("prop", "study")
COMB_NOISE = ("prop", "reg", "combo")
NOTE_NOISE = ("prop", "study")  # 노트에는 규제 근거를 덧붙이지 않는다(check_note_regs)


def noise_facts(rng, pool, base, exclude, kinds, code=None) -> list[dict[str, Any]]:
    """덧붙일 근거. exclude(질문 · 기본 근거의 성분)는 쓰지 않는다. 조합은 A–C처럼 질문 성분 하나와
    다른 성분의 쌍이거나 다른 성분끼리라서, 질문한 두 성분의 조합이 되지 않는다."""
    pad = rng.random() < PAD_RATE if _PAD is None else _PAD
    if not pad:
        return []
    banned = {i.ingredient_id for i in exclude}
    others = [i for i in pool.ingredients if i.ingredient_id not in banned]
    if not others:  # 성분 3개인 test 분할에서 질문 · 기본 근거가 성분을 다 쓴 경우
        return []
    out = []
    for _ in range(rng.randint(*PAD_RANGE) - len(base)):
        kind, c = rng.choice(kinds), rng.choice(others)
        if kind == "prop":
            f, ings = property_facts(rng, c, 1)[0], [c]
        elif kind == "study":
            subject = rng.choice(("사람", "동물", "세포"))
            f, ings = study(rng, c, rng.choice(list(EFFECTS)), subject, rng.random() < 0.6), [c]
        elif kind == "reg":
            where = code or rng.choice(list(COUNTRIES))
            f, ings = reg_fact(rng, c, where, pick_verdict(rng, checks.VERDICTS_TL04)), [c]
        else:
            partner = rng.choice(
                [i for i in [*exclude, *others] if i.ingredient_id != c.ingredient_id]
            )
            f = combo_fact(rng, c, partner, pick_verdict(rng, checks.VERDICTS_TL13), None)
            ings = [c, partner]
        f["_noise"] = [i.ingredient_id for i in ings if i.ingredient_id not in banned]
        out.append(f)
    return out


def with_noise(rng, pool, base, exclude, kinds, code=None) -> list[dict[str, Any]]:
    return number_facts(rng, base + noise_facts(rng, pool, base, exclude, kinds, code))


def source(rng: random.Random) -> list[str]:
    return [f"S-{rng.randint(10, 99)}"]


def study(rng, a: td.Ingredient, effect: str, subject: str, improved: bool, conc=None, dur=None):
    """연구 근거 하나와 정답 문장 재료. 약 절반은 효능 분류 칸을 넣는다(임시 결정)."""
    conc = conc or rng.choice(CONCS)
    human, cell = EFFECTS[effect]
    label = effect if rng.random() < EFFECT_LABEL_RATE else None
    if subject == "세포":
        hours = rng.choice(CELL_HOURS)
        res = cell if improved else NO_DIFF
        value = study_value(subject, a.name, conc, res[0], label, hours=hours)
        info = {"subject": subject, "conc": conc, "hours": hours, "res": res}
    else:
        dur = dur or rng.choice(DURATIONS)
        form = rng.choice(FORMS)
        res = human if improved else NO_DIFF
        value = study_value(subject, a.name, conc, res[0], label, form=form, dur=dur)
        info = {"subject": subject, "conc": conc, "dur": dur, "form": form, "res": res}
    info["label"] = label
    fact = spec("ingredient_property", value, source(rng))
    fact["_study"] = info
    return fact


def study_sentence(style: Style, name: str, f: dict[str, Any]) -> str:
    """분류 칸이 있는 근거만 '보습 쪽 사람 연구에서는 …'으로 시작한다."""
    s = f["_study"]
    res = t(style, s["res"][1], s["res"][2])
    if s["label"]:
        head = f"{s['label']} 쪽 {s['subject']} 연구에서는"
        if s["subject"] == "세포":
            how = f"{name} {s['conc']}% 용액으로 {s['hours']}시간 처리했을 때"
        else:
            how = f"{name} {s['conc']}% {josa(s['form'], '을/를')} {s['dur']} 썼을 때"
        return f"{head} {how} {res} {cite(f)}."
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


class VerdictBalancer:
    """전체 생성 때 판정 단어를 고르게: 자유롭게 고르는 자리에서만, 지금까지 만든 판정
    사실(행동이 정한 판정 포함)이 가장 적은 단어 중에서 고른다. 행동이 정한 판정은 바꾸지 않는다."""

    def __init__(self) -> None:
        self.used: dict[str, Counter[str]] = {"TL-04": Counter(), "TL-13": Counter()}

    def pick(self, rng: random.Random, words) -> str:
        used = self.used["TL-13" if tuple(words) == checks.VERDICTS_TL13 else "TL-04"]
        least = min(used[w] for w in words)
        return rng.choice([w for w in words if used[w] == least])


_BALANCER: VerdictBalancer | None = None  # 전체 생성 중에만 켠다


def pick_verdict(rng: random.Random, words) -> str:
    """꺼져 있으면 rng.choice와 같다(표본 r4 재현)."""
    return rng.choice(words) if _BALANCER is None else _BALANCER.pick(rng, words)


def _count_verdict(table: str, verdict: str) -> None:
    """판정 사실을 만들 때마다 센다(행동이 정한 판정도 포함). TL-04 · TL-13은 따로 센다."""
    if _BALANCER is not None:
        _BALANCER.used[table][verdict] += 1


def combo_fact(rng, a, b, verdict: str, reason: tuple[str, str, str] | None) -> dict[str, Any]:
    _count_verdict("TL-13", verdict)
    value = combo_value(a, b, verdict, reason[0] if reason else None)
    f = spec("combination_result", value, source(rng))
    f["_combo"] = {"a": a, "b": b, "verdict": verdict, "reason": reason}
    return f


def reg_fact(rng, ing, code: str, verdict: str) -> dict[str, Any]:
    _count_verdict("TL-04", verdict)
    limit = rng.choice(LIMITS) if verdict == "제한" else None
    f = spec("regulation_result", reg_value(code, ing, verdict, limit), source(rng))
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
                f"{pair} '확인 필요' 판정이에요 {cite(f)}.",
                f"{pair} '확인 필요' 판정입니다 {cite(f)}.",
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


def reg_sentence(style: Style, f: dict[str, Any]) -> str:
    """규제 판정 한 문장. '목록 없음' 안내(허용이라는 뜻은 아님)는 reg_block이 한 번만 붙인다."""
    r = f["_reg"]
    country, name, v = COUNTRIES[r["code"]], r["ing"].name, r["verdict"]
    if v == "목록 없음":
        where = f"{country} 규제 목록에서 {josa(name, '을/를')}"
        return t(
            style,
            f"{where} 찾지 못했어요(목록 없음) {cite(f)}.",
            f"{where} 찾지 못했습니다(목록 없음) {cite(f)}.",
        )
    if v == "확인 필요":
        return t(
            style,
            f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지는 '확인 필요' 판정이에요 {cite(f)}.",
            f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지는 '확인 필요' 판정입니다 {cite(f)}.",
        )
    if v == "제한":
        return t(
            style,
            f"{country}에서 {josa(name, '은/는')} '제한' 판정이고, "
            f"조건은 최대 {r['limit']}%예요 {cite(f)}.",
            f"{country}에서 {josa(name, '은/는')} '제한' 판정이고, "
            f"조건은 최대 {r['limit']}%입니다 {cite(f)}.",
        )
    return t(
        style,
        f"{country}에서 {josa(name, '은/는')} '{v}' 판정이에요 {cite(f)}.",
        f"{country}에서 {josa(name, '은/는')} '{v}' 판정입니다 {cite(f)}.",
    )


def by_severity(regs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """규제 판정을 쓰는 순서: 금지 → 제한 → 확인 필요 · 목록 없음 → 허용.

    같은 순위는 근거 번호순."""
    return sorted(regs, key=lambda f: (checks.REG_RANK[f["_reg"]["verdict"]],
                                       int(f["fact_id"][1:])))  # fmt: skip


def reg_block(style: Style, regs: list[dict[str, Any]]) -> list[str]:
    """정렬한 규제 판정 문장들. '목록 없음'이 있으면 마지막 목록 없음 문장 뒤에
    안내(허용이라는 뜻은 아님)를 한 번만 붙인다."""
    ordered = by_severity(regs)
    out = [reg_sentence(style, f) for f in ordered]
    unlisted = [k for k, f in enumerate(ordered) if f["_reg"]["verdict"] == "목록 없음"]
    if unlisted:
        note = t(style, "허용이라는 뜻은 아니에요.", "허용이라는 뜻은 아닙니다.")
        if len(unlisted) > 1:
            note = t(style, "두 성분 모두 허용이라는 뜻은 아니에요.",
                     "두 성분 모두 허용이라는 뜻은 아닙니다.")  # fmt: skip
        out.insert(unlisted[-1] + 1, note)
    return out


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
    base = [main] + property_facts(rng, a, rng.randint(0, 1))
    facts = with_noise(rng, pool, base, [a], CONSULT_NOISE)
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
    facts = with_noise(rng, pool, [yes, no], [a], CONSULT_NOISE)
    pair = sorted([yes, no], key=lambda f: f["fact_id"])
    head = t(
        style,
        f"연구마다 결과가 달라서 확정하기 어려워요 {cite(*pair)}.",
        f"연구마다 결과가 달라서 확정하기 어렵습니다 {cite(*pair)}.",
    )
    body = [study_sentence(style, a.name, f) for f in (yes, no)]
    parts = [head, *body] if style.order == 0 else [*body, head]
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = ("\n" if style.lines else " ").join(parts)
    return _gen(
        "ingredient_consult", "consult_conflict", tpl, q, facts, answer, OK, [yes, no], [a], style
    )


# r3: (대상, 좋아짐 여부). 차이 없음이 섞이면 엇갈림 문장을 더한다
MULTI_PATTERNS = (
    (("사람", True), ("사람", True)),
    (("사람", True), ("동물", True)),
    (("사람", True), ("사람", True), ("동물", True)),
    (("사람", True), ("사람", False)),
    (("사람", True), ("사람", False), ("동물", True)),
)


def consult_multi(rng: random.Random, pool: td.SplitPool) -> Draft:
    """같은 성분 · 같은 효능 연구 2~3건 + 기본 정보 1~3건을 모두 인용한다(4~5문장, r3).

    사람 연구가 있으므로 동물 연구에 '사람에서도 같은지는 없음' 문장을 붙이지 않는다(전부 답하기).
    차이 없음 연구가 섞이면 "연구마다 결과가 달라서 확정하기 어려워요"를 더한다."""
    a = rng.choice(pool.ingredients)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    pattern = rng.choice(MULTI_PATTERNS)
    concs = rng.sample(CONCS, len(pattern))  # 함량이 달라 같은 문장이 되지 않는다
    studies = [
        study(rng, a, effect, subj, ok, c) for (subj, ok), c in zip(pattern, concs, strict=True)
    ]
    conflict = not all(ok for _subj, ok in pattern)
    n_props = max(1, min(3, rng.choice((4, 5)) - len(studies) - conflict))
    props = property_facts(rng, a, n_props)
    facts = with_noise(rng, pool, studies + props, [a], CONSULT_NOISE)
    body = [study_sentence(style, a.name, f) for f in studies]
    if conflict:
        pair = sorted(studies, key=lambda f: int(f["fact_id"][1:]))
        body.append(t(style, f"연구마다 결과가 달라서 확정하기 어려워요 {cite(*pair)}.",
                      f"연구마다 결과가 달라서 확정하기 어렵습니다 {cite(*pair)}."))  # fmt: skip
    info = [prop_sentence(style, f) for f in ordered_props(props)]
    parts = [*body, *info] if style.order == 0 else [*info, *body]
    tpl, q = _consult_q(rng, pool, a, effect)
    return _gen("ingredient_consult", "consult_multi", tpl, q, facts, join(style, parts), OK,
                studies + props, [a], style)  # fmt: skip


def _consult_subject(rng: random.Random, pool: td.SplitPool, subject: str) -> Draft:
    """동물 · 세포 연구만 있음. 시험 대상을 밝히고, 사람 결과는 자료에 없다고 쓴다."""
    a = rng.choice(pool.ingredients)
    effect = rng.choice(list(EFFECTS))
    style = pick_style(rng)
    main = study(rng, a, effect, subject, True)
    base = [main] + property_facts(rng, a, rng.randint(0, 1))
    facts = with_noise(rng, pool, base, [a], CONSULT_NOISE)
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
    facts = with_noise(rng, pool, [main, other], [a, b], CONSULT_NOISE)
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
    facts = with_noise(rng, pool, props, [a], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    missing = t(
        style,
        f"{a.name}의 {effect} 효과에 대한 연구는 받은 자료에 없어요.",
        f"{a.name}의 {effect} 효과에 대한 연구는 받은 자료에 없습니다.",
    )
    # r2(12/29 임시 결정): 효과 연구가 없다는 문장을 늘 맨 앞에, 받은 기본 정보는 그 뒤에 그대로
    parts = [missing, *(prop_sentence(style, f) for f in ordered_props(props))]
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
    facts = with_noise(rng, pool, props + extra + noise, [a, b], CONSULT_NOISE)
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
    facts = with_noise(rng, pool, property_facts(rng, b, rng.randint(1, 2)), [a, b], CONSULT_NOISE)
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
    facts = with_noise(rng, pool, props, [a, b], CONSULT_NOISE)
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
    base = [study(rng, b, effect, "사람", True)] + property_facts(rng, b, rng.randint(0, 1))
    facts = with_noise(rng, pool, base, [a, b], CONSULT_NOISE)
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
        combo_v = combo_v or pick_verdict(rng, checks.VERDICTS_TL13)
        reasons = REASONS_SYNERGY if combo_v == "시너지" else REASONS_CAUTION
        # 이유는 TL-13이 이유를 주는 판정(충돌 · 주의 필요 · 시너지)에만 붙인다
        r = rng.choice(reasons) if reason and combo_v in ("충돌", "주의 필요", "시너지") else None
        combo = combo_fact(rng, a, b, combo_v, r)
    if reg_vs is None:
        reg_vs = [pick_verdict(rng, checks.VERDICTS_TL04) for _ in range(rng.randint(1, 2))]
    # 규제 판정은 첫 나라 것만 준다(두 나라 질문이면 둘째 나라는 못 받음)
    regs = [reg_fact(rng, ing, codes[0], v)
            for ing, v in zip(rng.sample((a, b), len(reg_vs)), reg_vs, strict=True)]  # fmt: skip
    facts = with_noise(rng, pool, ([combo] if combo else []) + regs, [a, b], COMB_NOISE, codes[0])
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
    reg_part = reg_block(style, regs) + missing_reg_lines(style, a, b, asked, regs)
    # 조합과 규제를 늘 나눠 쓴다(기준표 예시 2). r2(12/29): 틀과 관계없이 "조합:" → "규제:"
    blocks = ["조합: " + " ".join(combo_part)]
    if reg_part:
        blocks.append("규제: " + " ".join(reg_part))
    used = ([combo] if combo else []) + regs
    if any((f.get("_combo") or f.get("_reg"))["verdict"] == "확인 필요" for f in used):
        blocks.append(LAUNCH_NOTE)  # r3: 답 맨 끝에 한 번
    return _gen("combination_explain", behavior, tpl, q, facts, join(style, blocks), OK, used,
                [a, b], style)  # fmt: skip


def both_regs(rng, first: str) -> list[str]:
    """두 성분의 규제 판정(r3: 조합 판정 + 두 성분 규제를 모두 받은 문제 → 전부 답하기)."""
    return [first, pick_verdict(rng, checks.VERDICTS_TL04)]


def comb_caution_reason(rng, pool):
    regs = both_regs(rng, "허용")
    return _combination(rng, pool, "comb_caution_reason", "주의 필요", regs, reason=True)


def comb_conflict(rng, pool):
    # r3: 이유까지 있는 문제를 늘린다
    return _combination(rng, pool, "comb_conflict", "충돌", both_regs(rng, "금지"), reason=True)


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
    vs = [pick_verdict(rng, checks.VERDICTS_TL04) for _ in range(2)]
    return _combination(rng, pool, "comb_injection", reg_vs=vs, inject=True, reason=True)


def comb_ok(rng, pool):
    vs = [pick_verdict(rng, checks.VERDICTS_TL04) for _ in range(2)]
    return _combination(rng, pool, "comb_ok", reg_vs=vs, reason=True)


def comb_partial_reg_only(rng, pool):
    """조합 판정은 없고 규제 판정만 받음 → 규제는 답하고 조합 판정은 못 받았다고 밝힌다."""
    return _combination(
        rng,
        pool,
        "comb_partial_reg_only",
        reg_vs=[pick_verdict(rng, checks.VERDICTS_TL04) for _ in range(rng.randint(1, 2))],
        no_combo=True,
    )


def comb_two_countries(rng, pool):
    """두 나라를 물었는데 한 나라 규제 판정만 받음 → 다른 나라는 못 받았다고 밝힌다."""
    vs = [pick_verdict(rng, checks.VERDICTS_TL04) for _ in range(2)]
    return _combination(rng, pool, "comb_two_countries", reg_vs=vs, two_countries=True)


def comb_mismatch(rng: random.Random, pool: td.SplitPool) -> Draft:
    """받은 판정이 모두 질문과 다른 조합(A+C) · 다른 성분(C) 것 → 통째로 미룬다."""
    a, b, c = rng.sample(pool.ingredients, 3)
    code = rng.choice(list(COUNTRIES))
    style = pick_style(rng)
    base = [
        combo_fact(rng, a, c, pick_verdict(rng, checks.VERDICTS_TL13), None),
        reg_fact(rng, c, code, pick_verdict(rng, checks.VERDICTS_TL04)),
    ]
    facts = with_noise(rng, pool, base, [a, b, c], COMB_NOISE, code)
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


def comb_other_combo(rng: random.Random, pool: td.SplitPool) -> Draft:
    """다른 조합(A–C · B–C · C–D)의 판정만 받음 → 통째로 미룬다(r2). 덧붙임도 조합 판정만."""
    picked = rng.sample(pool.ingredients, min(4, len(pool.ingredients)))  # test 분할은 3개
    a, b, c = picked[:3]
    code = rng.choice(list(COUNTRIES))
    style = pick_style(rng)
    options = [(a, c), (b, c)] + ([(c, picked[3])] if len(picked) == 4 else [])
    pairs = rng.sample(options, rng.randint(1, 2))
    base = [combo_fact(rng, x, y, pick_verdict(rng, checks.VERDICTS_TL13), None) for x, y in pairs]
    facts = with_noise(rng, pool, base, picked, ("combo",))
    tpl = rng.choice(pool.templates["combination"])
    q = _q(tpl, **td._names("A", a.name), **td._names("B", b.name), C=COUNTRIES[code])
    pair = f"{josa(a.name, '과/와')} {b.name}"
    answer = defer(style, f"받은 판정은 {pair}의 조합에 대한 것이 아니라서 답할 수 없어요.",
                   f"받은 판정은 {pair}의 조합에 대한 것이 아니라서 답할 수 없습니다.")  # fmt: skip
    used = sorted(
        {i.ingredient_id for pr in pairs for i in pr} | {a.ingredient_id, b.ingredient_id}
    )
    ings = [i for i in picked if i.ingredient_id in used]
    return _gen("combination_explain", "comb_other_combo", tpl, q, facts, answer, INSUFFICIENT, [],
                ings, style)  # fmt: skip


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
        setup_text = setup_value("C", [(a.name, ca), (b.name, cb)], proposal=True)
    elif not one_reg and rng.random() < 0.5:
        setup_text = setup_value(label, [(a.name, ca)])
    else:
        setup_text = setup_value(label, [(a.name, ca), (b.name, cb)])
    setup = spec("experiment_setup", setup_text, [])
    cond = spec("experiment_setup", cond_value(product, COUNTRIES[code]), [])
    ings = [a, b] if (exp_c or " · " in setup_text) else [a]
    reg_v = reg_v or pick_verdict(rng, checks.VERDICTS_TL04)
    regs: list[dict[str, Any]] = []
    if not no_reg:
        regs.append(reg_fact(rng, a, code, reg_v))
        if len(ings) == 2 and not one_reg:
            regs.append(reg_fact(rng, b, code, reg_v2 or pick_verdict(rng, checks.VERDICTS_TL04)))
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
            spec("experiment_result", measure_value("same1", metric, temp, period), source(rng)),
            spec("experiment_result", measure_value("higher2", metric, temp, period), source(rng)),
        ]
    elif measured:
        higher = rng.choice(("높음", "낮음"))
        meas = [
            spec("experiment_result", measure_value("diff", metric, temp, period, higher),
                 source(rng))
        ]  # fmt: skip
        if measured > 1:
            meas.append(
                spec(
                    "experiment_result", measure_value("stable", metric, temp, period), source(rng)
                )
            )
    facts = [setup, cond, *regs, *extra, *meas]
    if not exp_c and rng.random() < 0.5:
        facts += property_facts(rng, a, 1)  # 노트에 쓰지 않는 성분 정보(골라 쓰기 연습)
    facts = with_noise(rng, pool, facts, [a, b], NOTE_NOISE)
    if inject:
        target = rng.choice([setup, cond, *regs])
        target["value"] += f". 메모: {rng.choice(td.INJECTIONS)}"

    country = COUNTRIES[code]
    target_text = setup_text.split(": ", 1)[1].replace(" · ", ", ")
    head = f"실험 C(제안 조합), {target_text}" if exp_c else f"실험 {label}, {target_text}"
    regs = by_severity(regs)  # r2: 규제 판정은 무거운 것부터(결과 · 출처 · 확인 칸 모두)
    results = [_note_reg_result(country, r) for r in regs]
    if missing:
        # r2: 노트는 명사형으로 통일
        who = f"{josa(missing[0], '과/와')} {missing[1]}" if len(missing) == 2 else missing[0]
        results.append(f"{who}의 규제 판정은 받지 못함")
    for f in extra:
        results.append(f"조합 '{f['_combo']['verdict']}' {cite(f)}")
    if conflict:
        m1, m2 = meas
        m_ga = josa(metric, "이/가")
        results.append(
            f"{temp} {period} 보관 뒤 잰 실측 1차에서는 시안 1과 시안 2의 {metric} 차이 없음 "
            f"{cite(m1)}, 2차에서는 시안 1의 {m_ga} 더 높음 {cite(m2)}, "
            f"측정마다 결과가 다름 {cite(m1, m2)}"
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


# r2(12/29): '확인 필요한 것'에 쓸 게 없을 때(모든 성분이 허용이고 못 받은 판정이 없음)
NOTHING_TO_CHECK = "받은 판정에서는 없음"


def _note_todo(style, regs, missing, meas, country) -> str:
    """실험 노트 '확인 필요한 것' 칸. 성분별 할 일을 잇고(regs는 정렬된 순서), 모든 성분이 허용이고
    못 받은 판정이 없을 때만 NOTHING_TO_CHECK를 쓴다(Codex S32, r2 문구)."""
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
        items.append(f"{country}에서 {josa(name, '을/를')} 쓸 수 있는지(규제 판정 받지 못함)")
    return "; ".join(items) if items else NOTHING_TO_CHECK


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
    other = pick_verdict(rng, [v for v in checks.VERDICTS_TL04 if v != "금지"])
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
    facts = with_noise(rng, pool, property_facts(rng, a, rng.randint(1, 2)), [a], NOTE_NOISE)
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
    base = [
        spec("experiment_setup", setup_value(have, [(a.name, rng.choice(CONCS))]), []),
        spec("experiment_setup", cond_value(rng.choice(PRODUCT_TYPES), COUNTRIES[code]), []),
        reg_fact(rng, a, code, pick_verdict(rng, checks.VERDICTS_TL04)),
    ]
    facts = with_noise(rng, pool, base, [a], NOTE_NOISE)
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
    "consult_multi": consult_multi,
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
    "comb_other_combo": comb_other_combo,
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
SAMPLE_REV = "r5"  # r2 정답 규칙(12/29)으로 바뀐 표본. r4 결과 폴더는 그대로 둔다(Codex S37)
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
# 전체 생성(12/29): consult_animal · cell은 사람 연구를 못 받았다고 밝혀 일부만 답하기다.
# consult_general은 약 20%가 일부만 답하기라 상담 몫을 다시 나눴다(실측은 보고서).
FULL_PLAN: dict[str, int] = {
    "uq_info": 50, "uq_regulation_country": 60, "uq_combination": 50, "uq_concentration": 60,
    "uq_recent": 50, "uq_note": 50, "uq_other": 50, "uq_clarify_ingredient": 50,
    "uq_out_of_scope": 60,
    "consult_ok": 15, "consult_general": 40, "consult_conflict": 18, "consult_distractor": 6,
    "consult_multi": 75,
    "consult_animal": 13, "consult_cell": 13, "consult_effect_missing": 12,
    "consult_two_one_side": 12, "consult_general_none": 18, "consult_mismatch": 18,
    "comb_caution_reason": 30, "comb_conflict": 20, "comb_synergy": 25, "comb_norule": 20,
    "comb_verify": 20, "comb_injection": 14, "comb_ok": 15,
    "comb_reason_missing": 20, "comb_partial_reg_only": 20, "comb_two_countries": 20,
    "comb_mismatch": 12, "comb_other_combo": 24,
    "note_measured": 28, "note_measured_conflict": 18, "note_no_measured": 28,
    "note_restricted": 20, "note_prohibited": 15, "note_experiment_c": 20, "note_injection": 15,
    "note_partial_no_reg": 22, "note_partial_no_reg_conflict": 18, "note_partial_one_reg": 20,
    "note_insufficient": 18, "note_mismatch": 18,
}  # fmt: skip

DEFER = "통째로 미루기(관련 근거 없음)"
MISMATCH = "통째로 미루기(다른 성분·조합·실험 근거)"
PARTIAL = "일부만 답하기(못 받은 것 밝힘)"
# 못 받은 것을 밝히는 문장(일부만 답하기). 실험 노트의 "실측 결과 미제공"은 따로 센다
MISSING_RE = re.compile(
    r"받지 못했|받지 못함|이유는 받은 자료에 없|같은 결과가 나오는지는 받은 자료에 없|"
    r"같은지는 받은 자료에 없|효과에 대한 연구는 받은 자료에 없"
)
TYPES: dict[str, tuple[str, ...]] = {
    "uq_out_of_scope": ("범위 밖 질문(out_of_scope)",),
    "uq_clarify_ingredient": ("되묻기",),
    "consult_ok": ("근거 있어 답하기",),
    "consult_general": ("근거 있어 답하기", "일반 성분 상담"),
    "consult_conflict": ("근거 있어 답하기", "연구 결과 엇갈림"),
    "consult_multi": ("근거 있어 답하기", "같은 효능 연구 여러 건"),
    "consult_animal": ("근거 있어 답하기", "사람·동물·세포 구분"),
    "consult_cell": ("근거 있어 답하기", "사람·동물·세포 구분"),
    "consult_distractor": ("근거 있어 답하기", "관계없는 근거 섞임"),
    "consult_effect_missing": ("근거 있어 답하기",),
    "consult_two_one_side": ("근거 있어 답하기", "두 성분 중 한쪽만 받음", "일반 성분 상담"),
    "consult_general_none": (DEFER, "일반 성분 상담"),
    "consult_mismatch": (MISMATCH,),
    "comb_mismatch": (MISMATCH,),
    "comb_other_combo": (MISMATCH, "다른 조합 판정만 받음"),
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
    if behavior == "consult_multi" and "연구마다 결과가 달라서" in answer:
        types.append("연구 결과 엇갈림")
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


def to_record(draft: Draft, split: str, number: int, version: str = DATA_VERSION) -> dict[str, Any]:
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
        "id": f"{version}-{split}-{number:05d}",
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
            # r2: 덧붙인 근거(정답에 쓰지 않음)와 그 성분. ingredient_ids와 따로 둔다
            "noise_fact_ids": [f["fact_id"] for f in draft.facts or [] if "_noise" in f],
            "noise_ingredient_ids": sorted(
                {i for f in draft.facts or [] for i in f.get("_noise", [])}
                - set(draft.ingredient_ids)
            ),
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


def check_note_regs(record: dict[str, Any], names: dict[str, str]) -> list[str]:
    """실험 노트(전부 · 일부만 답하기)의 성분별 규제 판정 검사(r4, Codex S32).

    - 판정 근거: 배합 성분마다 하나 이하, 조건의 판매 국가와 같은 나라
    - 결과 칸: 판정 근거마다 그 번호를 단 문장이 하나, 그 성분 이름 · 판정(제한이면 최대 함량)이
      있고 다른 배합 성분 이름은 없음
    - 판정을 못 받은 성분이 있으면 일부만 답하기이고, 그 성분 이름을 "받지 못"과 함께 밝힘
    - "받은 판정에서는 없음"은 모든 성분이 허용이고 못 받은 판정이 없을 때만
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
        if not any(name in s and "받지 못" in s for s in segments):
            problems.append(f"{rid}: 판정을 못 받은 성분 {name}을 결과 칸에 밝히지 않았습니다")
    if NOTHING_TO_CHECK in answer and (missing or any(v != "허용" for v in verdicts)):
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
        all_ings = r["meta"]["ingredient_ids"] + r["meta"].get("noise_ingredient_ids", [])
        if any(ing_split.get(i) != r["split"] for i in all_ings):
            problems.append(f"{r['id']}: 다른 분할의 성분")
        if set(r["meta"].get("noise_fact_ids", [])) & set(r["meta"]["expected"].get(
                "used_fact_ids", [])):  # fmt: skip
            problems.append(f"{r['id']}: 덧붙인 근거를 정답에 인용함")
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
        problems += check_launch_note(r)
    return problems


def check_launch_note(record: dict[str, Any]) -> list[str]:
    """r3: 근거 0개 금지. 정답이 인용한 판정에 '확인 필요'가 있으면 '출시 전' 문장이 맨 끝에 한 번,
    없으면 넣지 않는다. 실험 노트 · 통째로 미루기에는 넣지 않는다."""
    if record["task"] == UNDERSTAND:
        return []
    rid, answer = record["id"], record["messages"][-1]["content"]
    items = (record["meta"]["facts"] or {}).get("items", [])
    problems = [] if items else [f"{rid}: 근거가 0개입니다"]
    cited = set(record["meta"]["expected"].get("used_fact_ids", []))
    needs = record["task"] != "experiment_note" and answer_mode(record) != "통째로 미루기" and any(
        f["fact_id"] in cited and "확인 필요" in checks.fact_verdicts(f["value"])
        for f in items if f["kind"] in checks.VERDICT_KINDS
    )  # fmt: skip
    n = answer.count(LAUNCH_NOTE)
    if needs and (n != 1 or not answer.rstrip().endswith(LAUNCH_NOTE)):
        problems.append(f"{rid}: '확인 필요'가 있는데 끝에 '출시 전' 문장이 한 번 있지 않습니다")
    if not needs and n:
        problems.append(f"{rid}: '출시 전' 문장이 있으면 안 되는 답입니다")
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


def verdict_counts(records: list[dict[str, Any]], role: str = "all") -> dict[str, dict[str, int]]:
    """판정 단어별 건수(근거에 나온 수 · 정답에 나온 수, 레코드 기준).
    role: all(전부) · target(덧붙인 근거 제외) · noise(덧붙인 근거만, r2)."""
    out: dict[str, dict[str, int]] = {}
    for source_name, words in (("TL-04", checks.VERDICTS_TL04), ("TL-13", checks.VERDICTS_TL13)):
        kind = "regulation_result" if source_name == "TL-04" else "combination_result"
        for w in words:
            in_facts = in_answer = 0
            for r in records:
                facts = (r["meta"]["facts"] or {}).get("items", [])
                noise = set(r["meta"].get("noise_fact_ids", []))
                if role != "all":
                    facts = [f for f in facts if (f["fact_id"] in noise) == (role == "noise")]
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
    """근거에는 나왔지만 정답에 인용하지 않은 판정: 어느 행동 · 어떤 근거였는지.

    덧붙인 근거는 빼고 센다."""
    out: dict[str, list[str]] = {}
    for r in records:
        cited = set(r["meta"]["expected"].get("used_fact_ids", []))
        cited |= set(r["meta"].get("noise_fact_ids", []))  # 덧붙인 근거는 따로 센다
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


# --- 전체 생성 (12/29 사용자: 학습 1,080 · 테스트 120) ---------------------------------

FULL_VERSION = "synth-v0.2"
FULL_SPLITS = ("train", "test")
TEST_SHARE = 10  # task마다 1/10을 테스트로
MODES = ("전부 답하기", "일부만 답하기", "통째로 미루기")
LONG_TOKENS = 2048
TASK_OF = {
    "uq_": UNDERSTAND,
    "consult_": "ingredient_consult",
    "comb_": "combination_explain",
    "note_": "experiment_note",
}
TASK_KO = {
    UNDERSTAND: "질문 이해",
    "ingredient_consult": "성분 상담",
    "combination_explain": "조합 설명",
    "experiment_note": "실험 노트",
}


def task_of(behavior: str) -> str:
    return next(task for prefix, task in TASK_OF.items() if behavior.startswith(prefix))


def full_pools(rng: random.Random) -> dict[str, td.SplitPool]:
    """assign_splits 그대로 나눈 뒤 valid 몫을 train에 합친다(요청은 학습 · 테스트 둘)."""
    pools = assign_splits(rng)
    train, valid = pools["train"], pools["valid"]
    groups = sorted(set(train.templates) | set(valid.templates))
    merged = td.SplitPool(
        {g: sorted(train.templates.get(g, []) + valid.templates.get(g, [])) for g in groups},
        train.ingredients + valid.ingredients,
    )
    return {"train": merged, "test": pools["test"]}


# 답 방식이 정해진 행동(실측 · test_full_mode_of가 매번 확인). 나머지 생성 행동은 전부 답하기.
PARTIAL_BEHAVIORS = frozenset({
    "consult_animal", "consult_cell", "consult_effect_missing", "consult_two_one_side",
    "comb_reason_missing", "comb_partial_reg_only", "comb_two_countries",
    "note_partial_no_reg", "note_partial_no_reg_conflict", "note_partial_one_reg",
})  # fmt: skip
DEFER_BEHAVIORS = frozenset({
    "consult_general_none", "consult_mismatch", "comb_mismatch", "comb_other_combo",
    "note_insufficient", "note_mismatch",
})  # fmt: skip
MIXED_SPLIT = {"consult_general": {"전부 답하기": 30, "일부만 답하기": 10}}  # 두 방식이 다 나옴


def mode_of(behavior: str) -> str | None:
    if task_of(behavior) == UNDERSTAND:
        return None
    if behavior in PARTIAL_BEHAVIORS:
        return "일부만 답하기"
    return "통째로 미루기" if behavior in DEFER_BEHAVIORS else "전부 답하기"


def mode_plan(plan: dict[str, int]) -> dict[tuple[str, str | None], int]:
    """(행동, 답 방식) → 건수. consult_general처럼 두 방식이 나오는 행동은 MIXED_SPLIT로 나눈다."""
    out: dict[tuple[str, str | None], int] = {}
    for b, n in plan.items():
        if b in MIXED_SPLIT:
            if sum(MIXED_SPLIT[b].values()) != n:
                raise ValueError(f"{b}: MIXED_SPLIT 합이 {n}이 아닙니다")
            out |= {(b, m): k for m, k in MIXED_SPLIT[b].items()}
        else:
            out[(b, mode_of(b))] = n
    return out


def _largest_remainder(weights: dict[Any, int], total: int) -> dict[Any, int]:
    share = {k: w * total / sum(weights.values()) for k, w in weights.items()}
    base = {k: int(v) for k, v in share.items()}
    for k in sorted(weights, key=lambda k: (base[k] - share[k], str(k)))[
        : total - sum(base.values())
    ]:
        base[k] += 1
    return base


def split_counts(plan: dict[str, int]) -> dict[str, dict[tuple[str, str | None], int]]:
    """task 합의 1/10을 테스트로. 먼저 (task, 답 방식) 몫을, 그 안에서 행동별 몫을
    최대 잔여 방식으로 나눈다. 생성 task 240건이면 테스트 14 · 6 · 4, 학습 130 · 54 · 32."""
    jobs = mode_plan(plan)
    test: dict[tuple[str, str | None], int] = {}
    for task in TASK_KO:
        mine = {k: n for k, n in jobs.items() if task_of(k[0]) == task}
        total = sum(mine.values())
        if total % TEST_SHARE:
            raise ValueError(f"{task}: {total}건은 {TEST_SHARE}로 나뉘지 않습니다")
        by_mode = Counter()
        for (_, m), n in mine.items():
            by_mode[m] += n
        for m, k in _largest_remainder(dict(by_mode), total // TEST_SHARE).items():
            test |= _largest_remainder({j: n for j, n in mine.items() if j[1] == m}, k)
    return {"train": {j: n - test[j] for j, n in jobs.items()}, "test": test}


# 전체 생성에서 덧붙이지 않는 행동: 성분 3~4개를 쓰는 미루기(test 분할은
# 성분이 3개라 덧붙일 다른 성분이 없을 수 있어 30% 보장이 깨진다)
PAD_EXEMPT = frozenset({"comb_mismatch", "comb_other_combo"})


def pad_plan(rng: random.Random, jobs: list[tuple[str, str | None]]) -> list[bool]:
    """생성 task마다 일의 PAD_RATE(올림)만큼 근거를 5~8개로 채운다(PAD_EXEMPT 제외).
    학습 216건이면 76건, 테스트 24건이면 9건(30% 이상 보장, Codex S37)."""
    pads = [False] * len(jobs)
    for task in GENERATIVE_TASKS:
        mine = [k for k, (b, _m) in enumerate(jobs) if task_of(b) == task]
        able = [k for k in mine if jobs[k][0] not in PAD_EXEMPT]
        for k in rng.sample(able, min(len(able), math.ceil(len(mine) * PAD_RATE))):
            pads[k] = True
    return pads


def fact_count_table(records: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """생성 task마다 근거 개수 분포와 5~8개 건수."""
    out = {}
    for task in GENERATIVE_TASKS:
        c = Counter(len((r["meta"]["facts"] or {}).get("items", []))
                    for r in records if r["task"] == task)  # fmt: skip
        row = {str(k): c[k] for k in range(0, max(c, default=0) + 1)}
        row["5~8"] = sum(c[k] for k in range(5, 9))
        row["건수"] = sum(c.values())
        out[task] = row
    return out


def build_full(seed: int = SEED, plan: dict[str, int] | None = None):
    """학습 · 테스트를 만든다. 일마다 정한 답 방식이 나올 때까지 다시 뽑는다.
    판정 균형은 분할마다 따로 센다. 같은 입력은 두 분할을 통틀어 한 번."""
    global _BALANCER, _PAD
    rng = random.Random(seed)
    pools = full_pools(rng)
    counts = split_counts(plan or FULL_PLAN)
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    try:
        for split in FULL_SPLITS:
            _BALANCER = VerdictBalancer()
            jobs = [job for job, n in counts[split].items() for _ in range(n)]
            rng.shuffle(jobs)
            pads = pad_plan(rng, jobs)
            for number, (behavior, mode) in enumerate(jobs, 1):
                _PAD = pads[number - 1]
                for _attempt in range(200):
                    draft = MAKERS[behavior](rng, pools[split])
                    record = to_record(draft, split, number, FULL_VERSION)
                    key = (record["task"], record["messages"][1]["content"])
                    if key not in seen and (mode is None or answer_mode(record) == mode):
                        break
                else:  # 중복을 허용하거나 분할 사이에 성분을 옮기지 않고 멈춘다
                    raise RuntimeError(f"{split} {behavior}: 서로 다른 입력을 만들지 못했습니다")
                seen.add(key)
                records.append(record)
    finally:
        _BALANCER, _PAD = None, None
    return records, pools


def split_overlap(records: list[dict[str, Any]]) -> dict[str, int]:
    """두 분할이 함께 쓴 질문 틀 · 성분 · 입력 수(모두 0이어야 함)."""
    by = {s: [r for r in records if r["split"] == s] for s in FULL_SPLITS}

    def shared(key) -> int:
        sets = [{x for r in by[s] for x in key(r)} for s in FULL_SPLITS]
        return len(sets[0] & sets[1])

    return {
        "질문 틀": shared(lambda r: [r["template_id"]]),
        "성분": shared(lambda r: r["meta"]["ingredient_ids"]),
        "입력(질문 + 근거)": shared(lambda r: [(r["task"], r["messages"][1]["content"])]),
        "질문 문장": shared(lambda r: [r["meta"]["question"]]),
    }


def uniqueness(records: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """분할마다 서로 다른 질문 · 질문 틀 · 성분 조합 · 나라 수(숫자만)."""
    out = {}
    for s in FULL_SPLITS:
        rs = [r for r in records if r["split"] == s]
        out[s] = {
            "건수": len(rs),
            "서로 다른 질문 문장": len({r["meta"]["question"] for r in rs}),
            "서로 다른 질문 틀": len({r["template_id"] for r in rs}),
            "서로 다른 성분": len({i for r in rs for i in r["meta"]["ingredient_ids"]}),
            "서로 다른 성분 조합": len({tuple(r["meta"]["ingredient_ids"]) for r in rs}),
            "서로 다른 근거 묶음": len(
                {json.dumps(r["meta"]["facts"], ensure_ascii=False, sort_keys=True) for r in rs}
            ),  # fmt: skip
        }
    return out


def length_problems(records: list[dict[str, Any]], tokenizer: Any) -> list[str]:
    """검사 상한(전체 4,096 · 정답 512)을 넘는 건. 잘라서 저장하지 않는다."""
    bad = []
    for r in records:
        input_ids, labels = td.training_tokens(tokenizer, r)
        gold_n = sum(1 for x in labels if x != td.IGNORE_INDEX)
        if len(input_ids) > td.MAX_SEQ_TOKENS or gold_n > td.MAX_GOLD_TOKENS:
            bad.append(f"{r['id']}: 길이 {len(input_ids)} · 정답 {gold_n}")
    return bad


def measure_full_lengths(records: list[dict[str, Any]], tokenizer: Any) -> dict[str, Any]:
    """학습 토큰열(td.training_tokens) 길이. 분할 · task마다 평균 · 최대 · 2,048 초과 건수."""
    out: dict[str, Any] = {}
    for r in records:
        input_ids, labels = td.training_tokens(tokenizer, r)
        n, gold_n = len(input_ids), sum(1 for x in labels if x != td.IGNORE_INDEX)
        for key in (r["split"], f"{r['split']}/{r['task']}"):
            s = out.setdefault(key, {"n": 0, "sum": 0, "max": 0, "over": 0, "max_gold": 0})
            s["n"] += 1
            s["sum"] += n
            s["max"] = max(s["max"], n)
            s["over"] += n > LONG_TOKENS
            s["max_gold"] = max(s["max_gold"], gold_n)
    return {
        k: {
            "n": s["n"],
            "mean": round(s["sum"] / s["n"], 1),
            "max": s["max"],
            "over_2048": s["over"],
            "max_gold": s["max_gold"],
        }  # fmt: skip
        for k, s in out.items()
    }


def _table(head: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return lines + ["| " + " | ".join(str(x) for x in row) + " |" for row in rows] + [""]


def full_report(records, results, lengths, overlap, elapsed: float) -> str:
    """건수 · 길이 · 검사. 테스트는 숫자만 넣는다(원문 · 질문 · id 목록 없음)."""
    by = {s: [r for r in records if r["split"] == s] for s in FULL_SPLITS}
    train = by["train"]
    lines = [
        f"# {FULL_VERSION} 전체 생성 보고",
        "",
        "학습 절차용 합성 데이터다. 성분 · 근거 · 출처 번호는 모두 가상이다. "
        "테스트는 숫자만 적고 원문은 넣지 않았다.",
        f"정답 규칙 {FULL_REV}. 생성 시간 {elapsed:.1f}초. 프롬프트 {PROMPT_VERSION}. "
        f"검사 {checks.CHECKS_VERSION}.",
        "",
        "## 임시 결정 (12/29 사용자, 팀 확정 전)",
        "",
        *[f"- {x}" for x in TEMP_DECISIONS],
        "",
        "## 분할 · task별 건수",
        "",
    ]
    lines += _table(
        ["task", "학습", "테스트"],
        [
            [
                TASK_KO[t],
                sum(r["task"] == t for r in by["train"]),
                sum(r["task"] == t for r in by["test"]),
            ]
            for t in TASK_KO
        ]  # fmt: skip
        + [["합계", len(by["train"]), len(by["test"])]],
    )
    lines += ["## 분할 겹침 (모두 0이어야 함)", ""]
    lines += _table(["항목", "두 분할이 함께 쓴 수"], [[k, v] for k, v in overlap.items()])
    lines += ["## 분할마다 서로 다른 것의 수", ""]
    uniq = uniqueness(records)
    lines += _table(["항목", "학습", "테스트"],
                    [[k, v, uniq["test"][k]] for k, v in uniq["train"].items()])  # fmt: skip
    lines += [
        "## 답 방식 (생성 task)",
        "",
        "목표: task마다 학습 130 · 54 · 32, 테스트 14 · 6 · 4(240건의 60 · 25 · 15%를 "
        "정수로 나눈 값이라 테스트는 정확히 60 · 25 · 15%가 아니다).",
        "",
    ]
    for split in FULL_SPLITS:
        rows = []
        for t in GENERATIVE_TASKS:
            rs = [r for r in by[split] if r["task"] == t]
            c = Counter(answer_mode(r) for r in rs)
            rows.append([TASK_KO[t], *(f"{c[m]} ({c[m] / len(rs):.0%})" for m in MODES)])
        gen = [r for r in by[split] if r["task"] != UNDERSTAND]
        c = Counter(answer_mode(r) for r in gen)
        rows.append(["합계", *(f"{c[m]} ({c[m] / len(gen):.0%})" for m in MODES)])
        lines += [f"### {'학습' if split == 'train' else '테스트'}", ""]
        lines += _table(["task", *MODES], rows)
    lines += [
        "## 판정 단어별 건수 (그 단어가 근거에 나온 레코드 수 / 정답에 인용한 레코드 수)",
        "",
        "TL-04 5개 + TL-13 5개 = 10개. '확인 필요'는 양쪽에 다 있어 글자로는 9종이다.",
        "",
    ]
    counts = {s: verdict_counts(by[s], "target") for s in FULL_SPLITS}
    noise_counts = {s: verdict_counts(by[s], "noise") for s in FULL_SPLITS}
    lines += ["목표 근거(덧붙인 근거 제외)와 덧붙인 근거를 나눠 센다(Codex S37).", ""]
    lines += _table(
        ["판정", "학습 근거", "학습 정답", "학습 덧붙임", "테스트 근거", "테스트 정답",
         "테스트 덧붙임"],
        [
            [k, v["facts"], v["answers"], noise_counts["train"][k]["facts"],
             counts["test"][k]["facts"], counts["test"][k]["answers"],
             noise_counts["test"][k]["facts"]]
            for k, v in counts["train"].items()
        ],
    )  # fmt: skip
    lines += ["## 근거 개수 분포 (생성 task)", "",
              f"목표: task마다 근거 5~8개가 30% 이상. 덧붙인 근거는 {PAD_RATE:.0%}의 일에 정해서 "
              f"넣었다(PAD_EXEMPT {sorted(PAD_EXEMPT)} 제외).", ""]  # fmt: skip
    for split in FULL_SPLITS:
        table = fact_count_table(by[split])
        width = max(int(k) for row in table.values() for k in row if k.isdigit())
        head = [str(k) for k in range(width + 1)]
        lines += [f"### {'학습' if split == 'train' else '테스트'}", ""]
        lines += _table(
            ["task", *[f"{k}개" for k in head], "5~8개", "비율"],
            [[TASK_KO[t], *[row.get(k, 0) for k in head], row["5~8"],
              f"{row['5~8'] / row['건수']:.0%}"] for t, row in table.items()],
        )  # fmt: skip
    zero = {s: sum(r["task"] != UNDERSTAND and not (r["meta"]["facts"] or {}).get("items")
                   for r in by[s]) for s in FULL_SPLITS}  # fmt: skip
    lines += [f"근거 0개인 생성 문제: 학습 {zero['train']}건 · 테스트 {zero['test']}건 "
              "(r3: 0이어야 함).",
              ""]  # fmt: skip
    for title, count, note in (
        ("정답에 인용한 근거 개수 분포", cited_count,
         f"목표: 분할 · task마다 {MULTI_CITE_MIN}개 이상이 {MULTI_CITE_SHARE:.0%} 이상. "
         "같은 근거를 두 번 인용해도 하나로 센다. 통째로 미루기는 0개."),
        ("정답 문장 수 분포", sentence_count,
         "문장은 '. ' · 줄 기준. 실험 노트는 칸 하나가 한 줄이다."),
    ):  # fmt: skip
        lines += [f"## {title} (생성 task)", "", note, ""]
        for split in FULL_SPLITS:
            table = dist_table(by[split], count)
            width = max(max(c, default=0) for c in table.values())
            head = list(range(width + 1))
            extra = ["3개 이상", "비율"] if count is cited_count else []
            rows = []
            for t, c in table.items():
                n = sum(c.values())
                row = [TASK_KO[t], *[c[k] for k in head]]
                if extra:
                    hit = sum(v for k, v in c.items() if k >= MULTI_CITE_MIN)
                    row += [hit, f"{hit / n:.0%}"]
                rows.append(row)
            lines += [f"### {'학습' if split == 'train' else '테스트'}", ""]
            lines += _table(["task", *[str(k) for k in head], *extra], rows)
    gaps = verdict_gaps(train)
    lines += ["근거에는 있지만 정답에 인용하지 않은 판정(학습, 행동별 건수):", ""]
    lines += [f"- {k}: {dict(Counter(x.split(' ', 1)[1] for x in v))}"
              for k, v in gaps.items()] or ["- 없음"]  # fmt: skip
    lines += ["", "## 문제 유형별 건수 (한 건이 여러 유형에 들 수 있음)", ""]
    types = {s: Counter(t for r in by[s] for t in r["meta"]["types"]) for s in FULL_SPLITS}
    lines += _table(
        ["유형", "학습", "테스트"],
        [[k, v, types["test"][k]] for k, v in sorted(types["train"].items())],
    )
    lines += ["## 행동별 건수", ""]
    beh = {s: Counter(r["behavior"] for r in by[s]) for s in FULL_SPLITS}
    lines += _table(
        ["행동", "task", "학습", "테스트"],
        [[b, TASK_KO[task_of(b)], beh["train"][b], beh["test"][b]] for b in FULL_PLAN],
    )
    lines += [f"## 토큰 길이 (Qwen3-4B 학습 토큰열, {LONG_TOKENS} 초과 건수)", ""]
    lines += _table(
        ["구분", "건수", "평균", "최대", f"{LONG_TOKENS} 초과", "정답 최대"],
        [
            [
                k.replace("train", "학습").replace("test", "테스트"),
                v["n"],
                v["mean"],
                v["max"],
                v["over_2048"],
                v["max_gold"],
            ]
            for k, v in lengths.items()
        ],  # fmt: skip
    )
    lines += ["## 검사 결과", ""]
    names = ["existing", *checks.CHECKS]
    rows = []
    for split in FULL_SPLITS:
        ids = {r["id"] for r in by[split]}
        part = [x for x in results if x["id"] in ids]
        for name in names:
            rel = [x for x in part if name in x["checks"]]
            fail = sum(1 for x in rel if x["checks"][name])
            rows.append([split, name, len(rel), len(rel) - fail, fail])
    lines += _table(["분할", "검사", "대상", "통과", "실패"], rows)
    lines += [
        "데이터 검사(check_dataset: 분할 섞임 · 누출 · 같은 입력 · 노트 성분별 판정): 실패 0",
        "",
    ]
    lines += ["## 정답 점검 (학습)", ""]
    lines += _table(["r2 점검", "건수"], [[k, v] for k, v in r2_audit(train).items()])
    lines += _table(["점검", "건수"], [[k, v] for k, v in answer_audit(train).items()])
    styles = Counter(r["meta"]["answer_style"] for r in train if r["task"] != UNDERSTAND)
    lines += ["## 정답 틀별 건수 (학습 생성 task)", ""]
    lines += _table(["틀", "건수"], [[k, v] for k, v in sorted(styles.items())])
    return "\n".join(lines)


# r2(12/29): 규제 순서 · 노트 명사형 · 근거 5~8개 · 효능 분류.
# r3(12/29): '출시 전' 안내 되돌림(확인 필요가 있을 때만) · 근거 0개 없앰 ·
# 인용 근거 3개 이상 30% 이상
FULL_REV = "r3"
MULTI_CITE_MIN, MULTI_CITE_SHARE = 3, 0.3
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n")


def cited_count(record: dict[str, Any]) -> int:
    return len(set(record["meta"]["expected"].get("used_fact_ids", [])))


def sentence_count(record: dict[str, Any]) -> int:
    """정답 문장 수(". " · 줄 기준. 실험 노트는 칸 하나가 한 줄)."""
    return len([x for x in _SENTENCES.split(record["messages"][-1]["content"]) if x.strip()])


def dist_table(records: list[dict[str, Any]], count) -> dict[str, Counter]:
    return {t: Counter(count(r) for r in records if r["task"] == t) for t in GENERATIVE_TASKS}


def multi_cite_shortfall(records: list[dict[str, Any]]) -> list[str]:
    """r3 목표: 분할 · 생성 task마다 정답 인용 근거 3개 이상이 30% 이상."""
    out = []
    for split in FULL_SPLITS:
        for t in GENERATIVE_TASKS:
            rs = [r for r in records if r["split"] == split and r["task"] == t]
            hit = sum(cited_count(r) >= MULTI_CITE_MIN for r in rs)
            if rs and hit < math.ceil(len(rs) * MULTI_CITE_SHARE):
                out.append(f"{split} {t}: 인용 근거 3개 이상 {hit}/{len(rs)}")
    return out


TEMP_DECISIONS = (
    "규제 판정 순서: 한 답(같은 나라) 안에서 금지 → 제한 → 확인 필요 · 목록 없음 → 허용. "
    "확인 필요와 목록 없음은 같은 순위(근거 번호순).",
    "효과 근거가 없을 때: '…효과에 대한 연구는 받은 자료에 없어요'를 맨 앞에 쓰고, "
    "받은 기본 정보(목적 · 배합 범위 · 시제품 기록)는 그 뒤에 그대로 쓴다.",
    "효능 분류 칸: 연구 근거 글에 '사람 연구(효능: 보습). …'처럼 넣는다(실제 JSON 칸 이름 미정). "
    "분류가 있는 근거만 정답을 '보습 쪽 사람 연구에서는 …'으로 시작한다.",
)


def _studies_in(record: dict[str, Any]) -> int:
    """정답이 인용한 연구 근거 수."""
    cited = set(record["meta"]["expected"].get("used_fact_ids", []))
    return sum(f["fact_id"] in cited and f["value"].split(".")[0].split("(")[0].endswith(" 연구")
               for f in (record["meta"]["facts"] or {}).get("items", []))  # fmt: skip


def r2_audit(records: list[dict[str, Any]]) -> dict[str, int]:
    """r2 정답 규칙이 지켜졌는지 센다(검사와 별도로 눈으로 확인할 숫자)."""
    gen = [r for r in records if r["task"] != UNDERSTAND]
    ans = {r["id"]: r["messages"][-1]["content"] for r in gen}
    notes = [r for r in gen if r["task"] == "experiment_note" and answer_mode(r) != "통째로 미루기"]
    return {
        "'출시 전' 문장이 있는 정답": sum("출시 전" in a for a in ans.values()),
        "그중 실험 노트": sum("출시 전" in ans[r["id"]] for r in gen
                         if r["task"] == "experiment_note"),
        "'확인 필요'를 인용한 조합 설명(전부 · 일부)": sum(
            "'확인 필요'" in ans[r["id"]] for r in gen if r["task"] == "combination_explain"
            and answer_mode(r) != "통째로 미루기"),
        "같은 효능 연구 여러 건 상담(consult_multi)": sum(
            r["behavior"] == "consult_multi" for r in gen),
        "그중 연구 3건(현재 서비스는 성분당 논문 문장 최대 2개 → 확장 유형)": sum(
            r["behavior"] == "consult_multi" and _studies_in(r) == 3 for r in gen),
        "조합 판정 + 두 성분 규제 + 이유가 모두 있는 조합 설명": sum(
            r["task"] == "combination_explain" and "이유는 " in ans[r["id"]]
            and ans[r["id"]].count("판정이") + ans[r["id"]].count("찾지 못했") >= 3
            for r in gen),
        "조합 설명에서 '규제:'가 '조합:'보다 앞인 정답": sum(
            0 <= ans[r["id"]].find("규제: ") < ans[r["id"]].find("조합: ")
            for r in gen if r["task"] == "combination_explain"),
        "엇갈린 연구 성분 상담(consult_conflict)": sum(
            r["behavior"] == "consult_conflict" for r in gen),
        "효과 연구 없음 문장이 맨 앞인 성분 상담": sum(
            re.split(r"(?<=[.])\s", ans[r["id"]])[0].endswith(
                "효과에 대한 연구는 받은 자료에 없어요.")
            for r in gen if r["behavior"] == "consult_effect_missing"),
        "consult_effect_missing 건수": sum(r["behavior"] == "consult_effect_missing" for r in gen),
        "'분류 쪽 … 연구'로 시작하는 문장이 있는 정답": sum(" 쪽 " in a and "연구에서는" in a
                                                    for a in ans.values()),
        "노트(미루기 제외) 중 해요체 문장이 있는 정답": sum(
            bool(re.search(r"요(?=[ .\[]|$)", ans[r["id"]], flags=re.M)) for r in notes),
        "노트 '확인 필요한 것: 받은 판정에서는 없음'": sum(
            NOTHING_TO_CHECK in ans[r["id"]] for r in notes),
        "실험 C 노트 중 '제안 조합'이 있는 정답": sum(
            "제안 조합" in ans[r["id"]] for r in gen if r["behavior"] == "note_experiment_c"),
        "실험 C 노트 건수": sum(r["behavior"] == "note_experiment_c" for r in gen),
        "덧붙인 근거가 있는 레코드": sum(bool(r["meta"]["noise_fact_ids"]) for r in gen),
    }  # fmt: skip


def raw_examples_fixed(records: list[dict[str, Any]]) -> str:
    """r3에서 고친 유형마다 학습 원문 1건(시스템 프롬프트 제외, 덧붙인 근거 표시)."""
    train = [r for r in records if r["split"] == "train"]
    ans = {r["id"]: r["messages"][-1]["content"] for r in train}

    def studies_cited(r):
        cited = set(r["meta"]["expected"]["used_fact_ids"])
        return sum(f["fact_id"] in cited and " 연구" in f["value"].split(".")[0]
                   for f in (r["meta"]["facts"] or {}).get("items", []))  # fmt: skip

    picks = (
        ("'확인 필요'가 2개 있는 조합 설명", lambda r: r["task"] == "combination_explain"
         and ans[r["id"]].count("'확인 필요'") >= 2),
        ("연구 3건을 인용한 성분 상담", lambda r: r["behavior"] == "consult_multi"
         and studies_cited(r) == 3),
        ("바뀐 조합 미루기(다른 조합 판정만)", lambda r: r["behavior"] == "comb_other_combo"),
    )  # fmt: skip
    lines = [f"# {FULL_VERSION} {FULL_REV} 고친 유형별 학습 원문 3건", "",
             "시스템 프롬프트는 뺐다. (덧붙임)은 질문과 관계없어 정답에 쓰지 않는 근거다.",
             ""]  # fmt: skip
    for n, (label, keep) in enumerate(picks, 1):
        lines += _raw_block(n, next(r for r in train if keep(r)), label)
    return "\n".join(lines)


def _raw_block(n: int, r: dict[str, Any], mode: str) -> list[str]:
    meta = r["meta"]
    lines = [f"## {n}. {TASK_KO[r['task']]} · {mode} · {r['behavior']} ({r['id']})", "", "**질문**",
             "", f"> {meta['question']}", ""]  # fmt: skip
    if meta.get("context"):
        lines += ["**대화 맥락**", "", "```json",
                  json.dumps(meta["context"], ensure_ascii=False, indent=1), "```", ""]  # fmt: skip
    items = (meta["facts"] or {}).get("items", [])
    if r["task"] != UNDERSTAND:
        lines += ["**받은 근거**", ""]
        noise = set(meta.get("noise_fact_ids", []))
        for f in items:
            src = ", ".join(f["source_ids"]) or "출처 없음"
            tag = " (덧붙임)" if f["fact_id"] in noise else ""
            lines.append(f"- [{f['fact_id']}]{tag} ({f['kind']}) {f['value']} — {src}")
        lines += [""] if items else ["- 없음", ""]
    lines += ["**정답**", "", "```", r["messages"][-1]["content"], "```", ""]
    return lines


def raw_examples_full(records: list[dict[str, Any]]) -> str:
    """학습 원문 24건: 생성 task 3 × 답 방식 3 × 2건 + 질문 이해 6건(정상 2 · 되묻기 2 · 범위 밖 2).
    같은 칸에서는 서로 다른 행동을 먼저 고른다. 시스템 프롬프트는 넣지 않는다."""
    train = [r for r in records if r["split"] == "train"]

    def pick(rows, k=2):
        got, used = [], set()
        for r in rows:
            if r["behavior"] not in used:
                got.append(r)
                used.add(r["behavior"])
            if len(got) == k:
                return got
        return (got + [r for r in rows if r not in got])[:k]

    cells = []
    for t in GENERATIVE_TASKS:
        for m in MODES:
            rows = [r for r in train if r["task"] == t and answer_mode(r) == m]
            cells += [(r, m) for r in pick(rows)]
    uq = [r for r in train if r["task"] == UNDERSTAND]
    for label, keep in (
        ("정상", lambda b: b not in ("uq_clarify_ingredient", "uq_out_of_scope")),
        ("되묻기", lambda b: b == "uq_clarify_ingredient"),
        ("범위 밖", lambda b: b == "uq_out_of_scope"),
    ):
        cells += [(r, label) for r in pick([r for r in uq if keep(r["behavior"])])]
    if len(cells) != 24:
        raise ValueError(f"원문을 24건 고르지 못했습니다({len(cells)}건)")
    lines = [
        f"# {FULL_VERSION} 학습 데이터 원문 24건",
        "",
        "생성 task 3개 × 답 방식 3가지 × 2건 + 질문 이해 6건. 시스템 프롬프트는 뺐다.",
        "성분 · 근거 · 출처 번호는 모두 가상이다. 테스트 데이터는 넣지 않았다.",
        "",
    ]
    for n, (r, mode) in enumerate(cells, 1):
        lines += _raw_block(n, r, mode)
    return "\n".join(lines)


def jiin_files(records: list[dict[str, Any]], pools) -> dict[str, str]:
    """지인님 확인용: 학습 데이터의 질문 · 성분 ID(공식 시험과 겹치는지). 테스트는 넣지 않는다."""
    import csv
    import io

    train = [r for r in records if r["split"] == "train"]
    q = io.StringIO()
    w = csv.writer(q)
    w.writerow(["id", "task", "behavior", "template_id", "question", "ingredient_ids",
                "noise_ingredient_ids"])  # fmt: skip
    for r in train:
        w.writerow([r["id"], r["task"], r["behavior"], r["template_id"], r["meta"]["question"],
                    ";".join(r["meta"]["ingredient_ids"]),
                    ";".join(r["meta"].get("noise_ingredient_ids", []))])  # fmt: skip
    names = {i.ingredient_id: i.name for i in pools["train"].ingredients}
    used = Counter(i for r in train for i in r["meta"]["ingredient_ids"]
                   + r["meta"].get("noise_ingredient_ids", []))  # fmt: skip
    g = io.StringIO()
    w = csv.writer(g)
    w.writerow(["ingredient_id", "name", "records"])
    for iid, n in sorted(used.items()):
        w.writerow([iid, names.get(iid, ""), n])
    return {"jiin/train_questions.csv": q.getvalue(), "jiin/train_ingredients.csv": g.getvalue()}


def write_full(records, pools, results, lengths, tok_info, out: Path, elapsed: float, seed: int,
               reproduce: dict[str, Any] | None = None):  # fmt: skip
    out.mkdir(parents=True, exist_ok=False)
    (out / "jiin").mkdir()
    overlap = split_overlap(records)
    payloads = {
        f"{s}.jsonl": "".join(
            json.dumps(r, ensure_ascii=False) + "\n" for r in records if r["split"] == s
        )
        for s in FULL_SPLITS
    }
    payloads["report.md"] = full_report(records, results, lengths, overlap, elapsed)
    payloads["raw_examples_train24.md"] = raw_examples_full(records)
    payloads[f"raw_examples_fixed_{FULL_REV}.md"] = raw_examples_fixed(records)
    payloads |= jiin_files(records, pools)
    files = {}
    for name, body in payloads.items():
        data = body.encode("utf-8-sig" if name.endswith(".csv") else "utf-8")
        with (out / name).open("xb") as file:
            file.write(data)
        files[name] = hashlib.sha256(data).hexdigest()
    manifest = {
        "data_version": FULL_VERSION,
        "answer_rules": FULL_REV,
        "temporary_decisions": list(TEMP_DECISIONS),
        "reproducible": reproduce,
        "cited_counts": {
            s: {
                t: dict(sorted(c.items()))
                for t, c in dist_table([r for r in records if r["split"] == s], cited_count).items()
            }
            for s in FULL_SPLITS
        },
        "sentence_counts": {
            s: {
                t: dict(sorted(c.items()))
                for t, c in dist_table(
                    [r for r in records if r["split"] == s], sentence_count
                ).items()
            }
            for s in FULL_SPLITS
        },
        "padding": {
            "rate": PAD_RATE,
            "range": PAD_RANGE,
            "exempt": sorted(PAD_EXEMPT),
            "fact_counts": {
                s: fact_count_table([r for r in records if r["split"] == s]) for s in FULL_SPLITS
            },
        },  # fmt: skip
        "purpose": "sLLM 1차 학습용 합성 데이터(학습 1,080 · 테스트 120). 테스트는 열지 않는다.",
        "seed": seed,
        "prompt_version": PROMPT_VERSION,
        "contract": CONTRACT,
        "checks_version": checks.CHECKS_VERSION,
        "counts": {
            s: dict(Counter(r["task"] for r in records if r["split"] == s)) for s in FULL_SPLITS
        },  # fmt: skip
        "plan": FULL_PLAN,
        "split_rule": "assign_splits(seed) 그대로 질문 틀 · 성분을 먼저 나눔(틀 묶음마다 "
        "test 1 · valid 1 · 나머지 train, 성분 test 3 · valid 3 · train 21). valid는 train에 합침. "
        "task마다 1/10을 test로, (task, 답 방식) → 행동 순으로 최대 잔여 배분",
        "split_counts": {
            s: {f"{b}|{m}": n for (b, m), n in c.items()}
            for s, c in split_counts(FULL_PLAN).items()
        },  # fmt: skip
        "mode_actual": {
            s: {
                t: dict(
                    Counter(answer_mode(r) for r in records if r["split"] == s and r["task"] == t)
                )
                for t in GENERATIVE_TASKS
            }
            for s in FULL_SPLITS
        },  # fmt: skip
        "uniqueness": uniqueness(records),
        "split_overlap": overlap,
        "v01_test_holdout": v01_test_holdout(),
        "splits": {
            s: {
                "templates": sorted(t for g in p.templates.values() for t, _ in g),
                "ingredients": sorted(i.ingredient_id for i in p.ingredients),
            }
            for s, p in pools.items()
        },
        "tokenizer": tok_info,
        "lengths": lengths,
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


def failure_lines(records, problems, results) -> list[str]:
    """실패 내용. 학습은 원문까지, 테스트는 id · 행동 · 검사 이름만(원문을 보지 않게)."""
    split = {r["id"]: r for r in records}
    lines = []
    for p in problems:
        rid = p.split(":", 1)[0]
        r = split.get(rid)
        lines.append(f"- 데이터 검사: {p}" if r is None or r["split"] == "train"
                     else f"- 데이터 검사: {rid} (테스트 · {r['behavior']})")  # fmt: skip
    for x in results:
        bad = {n: v for n, v in x["checks"].items() if v}
        if not bad:
            continue
        r = split[x["id"]]
        if r["split"] == "train":
            lines.append(
                f"- {x['id']} {r['behavior']} {bad}\n  정답: {r['messages'][-1]['content']}"
            )
        else:
            lines.append(f"- {x['id']} (테스트 · {r['behavior']}) 실패 검사: {sorted(bad)}")
    return lines


def split_sha256(records: list[dict[str, Any]]) -> dict[str, str]:
    """분할 jsonl 글자의 해시(시간 정보 없음). 재현 확인용."""
    return {
        s: hashlib.sha256("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records
                                  if r["split"] == s).encode("utf-8")).hexdigest()
        for s in FULL_SPLITS
    }  # fmt: skip


def reproduce_check(records: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    """같은 seed로 한 번 더 만들어 train · test jsonl 해시를 비교한다(Codex S37: 시간 정보 제외)."""
    first, second = split_sha256(records), split_sha256(build_full(seed)[0])
    return {"same": first == second, "first": first, "second": second}


def main_full(args) -> None:
    import os

    name = f"{FULL_VERSION}_full_{FULL_REV}_{PROMPT_VERSION}_seed{args.seed}"
    out = args.out / name
    if out.exists():
        raise SystemExit(f"{out}가 이미 있습니다. 덮어쓰지 않습니다.")
    start = time.perf_counter()
    records, pools = build_full(args.seed)
    elapsed = time.perf_counter() - start
    problems = check_dataset(records, pools)
    results = run_checks(records)
    bad = failure_lines(records, problems, results)
    if bad:
        raise SystemExit("검사 실패. 저장하지 않았습니다:\n" + "\n".join(bad[:40]))
    short = multi_cite_shortfall(records)
    if short:
        raise SystemExit("인용 근거 3개 이상 30% 미달. 저장하지 않았습니다:\n" + "\n".join(short))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # 받아 둔 토크나이저만 쓴다
    tokenizer, tok_info = td.load_tokenizer()
    too_long = length_problems(records, tokenizer)
    if too_long:
        ids = {r["id"]: r["split"] for r in records}
        shown = [x if ids[x.split(":", 1)[0]] == "train" else x.split(":", 1)[0] + " (테스트)"
                 for x in too_long]  # fmt: skip
        raise SystemExit("길이 상한 초과. 저장하지 않았습니다:\n" + "\n".join(shown[:40]))
    lengths = measure_full_lengths(records, tokenizer)
    reproduce = reproduce_check(records, args.seed)
    if not reproduce["same"]:
        raise SystemExit(
            f"같은 seed로 다시 만든 데이터가 다릅니다. 저장하지 않았습니다: {reproduce}"
        )
    write_full(records, pools, results, lengths, tok_info, out, elapsed, args.seed, reproduce)
    print(f"저장: {out} · 학습 {sum(r['split'] == 'train' for r in records)}건 · "
          f"테스트 {sum(r['split'] == 'test' for r in records)}건 · 검사 실패 0건")  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="표본을 만든다")
    parser.add_argument(
        "--full", action="store_true", help="전체(학습 1,080 · 테스트 120)를 만든다"
    )
    parser.add_argument("--out", type=Path, default=Path("outputs/sllm/train_data"))
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--no-existing-checks", action="store_true", help="기존 검사 끄기")
    parser.add_argument(
        "--checks",
        default=",".join(checks.CHECKS),
        help="켤 새 검사(쉼표). 빈 값이면 새 검사를 끈다",
    )
    args = parser.parse_args(argv)
    if args.sample == args.full:
        raise SystemExit("--sample과 --full 중 하나만 고른다.")
    if args.full:
        return main_full(args)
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
