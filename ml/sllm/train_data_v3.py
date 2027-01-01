"""학습 데이터 v0.3 생성 (synth-v0.3, 3차 데이터). 지금은 표본만 만든다.

표본(ml 폴더에서):
    HF_HUB_OFFLINE=1 .venv/Scripts/python -m sllm.train_data_v3 --sample

train_data_v2_r4.py를 복사해 고친 파일이다. r4 · literature_v2 · gold_checks_v23은 고치지 않았다
(2차 데이터를 다시 만들어도 같게). 검사는 gold_checks_v24(v2.4), 정리 칸 카드는 literature_v3.

12/31 사용자 결정 (3차 계획, Codex S63 · S64 · S65 검토)
- 총량 유지: 1,200건(학습 1,080 · 테스트 120), task 비율 그대로. 성분 상담 240 안에서 바꿔 넣는다.
  늘림: 차이 없음 1건 consult_nodiff +20, 나빠짐 consult_worse +14, 함께 든 성분
  consult_coingredient +12. 줄임: 일반 −12, 동물 −6, 세포 −6, 실험실 −4, 근거 없음 −6,
  다른 성분 자료 −6, 기본 −2, 방해 −2, 효능 없음 −2. 여러 인용 54는 그대로.
- 효능 분류 9개(민지 님): 항산화 · 주름 · 미백 · 보습 · 장벽 · 진정 · 피지 · 각질 · 자외선.
- 답 첫머리 "○○ 쪽"을 쓰지 않는다(대상 먼저 · 결과 먼저 반반). 검사 class_lead.
- 논문 모양(paper shape) C 80 / B 10 / A 10(목표 논문 근거 수 기준, 방해 근거는 따로 센다).
  B(영어) 틀이 없는 각질 · 자외선, A · B로 쓸 수 없는 나빠짐 · 함께 든 성분은 C로 만든다.
- 정리 칸 카드(C)의 결과 방향 칸: 있음 60 / 없음 40(literature_v3.RATES). 이 칸은 진단 카드
  A · B(evidence_card)와 다른 말이다.
- 시험 대상 목표 사람 50 / 동물 20 / 세포 20 / 비어 있음 10, 결과 방향 목표 좋아짐 65 /
  차이 없음 25 / 나빠짐 10(표본 · 시험 계산에서 실측을 보고).
- 분류 2개 약 20%, 영어 이름 붙은 성분 약 20%, 카드에 없는 "차단" 금지.
- 전체 생성(--full)은 표본 확인 뒤에 연다(지금은 막아 둠).

---- 아래는 train_data_v2_r4.py에서 이어지는 설명 ----

학습 데이터 v0.2 r4 생성 (synth-v0.2 r4, 2차 데이터).

train_data_v2.py(r3까지)를 복사해 고친 파일이다. train_data_v2.py는 probe-v0.2(probe_set_v2)가
문제 만드는 함수 · 질문 틀을 그대로 쓰므로 바꾸지 않았다(probe-v0.2를 다시 만들어도 같게).
검사는 gold_checks_v23(v2.3), 논문 근거 모양은 literature_v2를 쓴다.

---- 아래는 train_data_v2.py에서 이어지는 설명 ----

학습 데이터 v0.2 초안 (synth-v0.2-draft).

정답 = 「sLLM 5점 척도 기준표 (초안) v0.1」(12/28)의 5점 답변.

실행 (ml 폴더에서. 표본만 만든다. 전체 생성은 이 버전에서 하지 않는다):
    .venv/Scripts/python -m sllm.train_data_v2_r4 --sample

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

12/29 사용자 요청 (전체 생성 r4, 2차 데이터. 학습은 하지 않음)
- 근거 종류를 서비스와 맞춘다: 성분 소개 ingredient_profile("성분명(효능·효능)" 또는 "성분명"),
  논문 literature. 목적 · 배합 범위 · 시제품 기록(ingredient_property)은 없앤다(서비스에 없음).
- 논문 근거 세 모양 A(한국어 한 줄) · B(영어 원문) · C(한국어 정리 칸)를 1/3씩(literature_v2).
  관련 논문(같은 성분 · 같은 효능, 일반 질문이면 같은 성분 전부)은 반드시 인용한다.
  시험 대상은 "사람 연구" · "동물 시험" · "세포 시험"으로 밝힌다.
- 조합 설명 · 실험 노트에도 논문을 섞는다. 판정 근거가 아니므로 조합 설명에서는 인용하지 않고,
  노트는 질문이 논문을 함께 적어 달라고 할 때만 '참고 논문' 줄에 쓴다(결과 칸에 쓰지 않음).
- 엇갈린 연구는 결론 "연구마다 결과가 달라서 확정하기 어려워요 [..][..]."를 맨 앞에.
- '출시 전' 짝 문제(comb_launch_pair): '확인 필요' 판정 하나만 다른 판정으로 바꾼 짝.
- 질문 이해: 후보 밖 ID 금지 검사, 후보에 맞는 성분이 없으면 되묻기(uq_clarify_nomatch),
  범위 밖 5종류(부탁 · 혼잣말 · 잡담 · 인사 · 감정 표현), other 경계(용기 · 가격 · 마케팅 등).
  인사 · 감정 표현 뒤 성분 질문은 질문 뜻으로(uq_greet_info, Codex S45).
- 성분 · 질문 틀 분할은 r3과 같게 둔다(바뀐 질문 이해 틀만 새로 나눔. r3 test 틀은 r4 test).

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

from sllm import gold_checks_v24 as checks
from sllm import gold_rules as gold
from sllm import literature_v2 as lit
from sllm import literature_v3 as lit3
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

DATA_VERSION = "synth-v0.3-draft"
SEED = 42
PROMPT_VERSION = PROMPT_V5
SPLITS = ("train", "valid", "test")
CODE_DIR = Path(__file__).resolve().parent
SOURCE_FILES = (
    "train_data_v3.py",
    "literature_v3.py",
    "literature_v2.py",
    "gold_checks_v24.py",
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
    "진정": (
        (
            "붉은기 점수가 조금 낮아짐",
            "붉은기 점수가 조금 낮아졌어요",
            "붉은기 점수가 조금 낮아졌습니다",
        ),
        ("자극 관련 지표가 낮아짐", "자극 관련 지표가 낮아졌어요", "자극 관련 지표가 낮아졌습니다"),
    ),
    # r4 수정(12/29 사용자): 효능 5개 추가
    "항산화": (
        ("피부 산화 지표가 조금 낮아짐", "피부 산화 지표가 조금 낮아졌어요",
         "피부 산화 지표가 조금 낮아졌습니다"),
        ("활성산소 관련 지표가 낮아짐", "활성산소 관련 지표가 낮아졌어요",
         "활성산소 관련 지표가 낮아졌습니다"),
    ),
    "미백": (
        ("멜라닌 지수가 조금 낮아짐", "멜라닌 지수가 조금 낮아졌어요",
         "멜라닌 지수가 조금 낮아졌습니다"),
        ("멜라닌 생성 지표가 낮아짐", "멜라닌 생성 지표가 낮아졌어요",
         "멜라닌 생성 지표가 낮아졌습니다"),
    ),
    "주름": (
        ("주름 점수가 조금 낮아짐", "주름 점수가 조금 낮아졌어요", "주름 점수가 조금 낮아졌습니다"),
        ("콜라겐 관련 지표가 높아짐", "콜라겐 관련 지표가 높아졌어요",
         "콜라겐 관련 지표가 높아졌습니다"),
    ),
    "장벽": (
        ("피부 장벽 지표가 조금 좋아짐", "피부 장벽 지표가 조금 좋아졌어요",
         "피부 장벽 지표가 조금 좋아졌습니다"),
        ("장벽 단백질 지표가 높아짐", "장벽 단백질 지표가 높아졌어요",
         "장벽 단백질 지표가 높아졌습니다"),
    ),
    "피지": (
        ("피지 분비량이 조금 줄어듦", "피지 분비량이 조금 줄었어요",
         "피지 분비량이 조금 줄었습니다"),
        ("피지 생성 지표가 낮아짐", "피지 생성 지표가 낮아졌어요", "피지 생성 지표가 낮아졌습니다"),
    ),
    # v3(12/31 민지 님): 피부결 · 피부 톤을 빼고 각질 · 자외선
    "각질": (
        ("각질 점수가 조금 낮아짐", "각질 점수가 조금 낮아졌어요", "각질 점수가 조금 낮아졌습니다"),
        ("인볼루크린 발현이 높아짐", "인볼루크린 발현이 높아졌어요",
         "인볼루크린 발현이 높아졌습니다"),
    ),
    "자외선": (
        ("자외선을 쬔 뒤의 홍반 지수가 조금 낮아짐", "자외선을 쬔 뒤의 홍반 지수가 조금 낮아졌어요",
         "자외선을 쬔 뒤의 홍반 지수가 조금 낮아졌습니다"),
        ("자외선을 쬔 세포의 생존율이 높아짐", "자외선을 쬔 세포의 생존율이 높아졌어요",
         "자외선을 쬔 세포의 생존율이 높아졌습니다"),
    ),
}  # fmt: skip
if set(EFFECTS) != set(lit3.EFFECTS_V3):
    raise RuntimeError("EFFECTS와 literature_v3.EFFECTS_V3가 다릅니다")
# B(영어) 틀이 있는 효능(2차와 같은 7개). 각질 · 자외선은 B로 만들지 않는다
B_EFFECTS = tuple(e for e in EFFECTS if any(t.effect == e for t in lit.EN_TEMPLATES))
NO_SUBJECT_EFFECTS = tuple(
    dict.fromkeys(t.effect for t in lit.EN_TEMPLATES if t.subject is None and t.effect in EFFECTS)
)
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
# 이 모양을 읽는 정규식(REG_FACT_RE · COND_COUNTRY_RE, gold_checks_v23의 _VERDICT_AT ·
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
CONSULT_NOISE = ("profile", "paper")  # r4: 성분 정보(prop) → 성분 소개, 연구 → 논문
COMB_NOISE = ("profile", "reg", "combo")
NOTE_NOISE = ("profile", "paper")  # 노트에는 규제 근거를 덧붙이지 않는다(check_note_regs)
SUBJECTS = ("사람", "동물", "세포")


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
    profiled: set[str] = (
        set()
    )  # 성분 소개는 성분마다 한 번만(같은 성분 소개가 두 모양으로 나오지 않게)
    for _ in range(rng.randint(*PAD_RANGE) - len(base)):
        kind, c = rng.choice(kinds), rng.choice(others)
        if kind == "profile":
            fresh = [i for i in others if i.ingredient_id not in profiled]
            if not fresh:
                continue
            c = c if c.ingredient_id not in profiled else rng.choice(fresh)
            profiled.add(c.ingredient_id)
            f, ings = profile_fact(rng, c, bare=rng.random() < 0.25), [c]
        elif kind == "paper":
            f = paper(rng, c, rng.choice(list(EFFECTS)), rng.choice(SUBJECTS), rng.random() < 0.6,
                      role="distractor", mode="free")  # fmt: skip
            ings = [c]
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


# 3차 7판(조정안 2절): 출처 번호 모양. consult_v3가 켤 때만 섞는다(상담 외 960건은 r4 그대로).
# 숫자 8자리 55 · "DOI"+소문자 16진수 12자리 35 · 기존 S-숫자 10. 모두 가짜 값이다.
SOURCE_MIX = {"numeric8": 55, "doi_hex": 35, "legacy": 10}
_SOURCE_MIX_ON = False


def source(rng: random.Random) -> list[str]:
    if not _SOURCE_MIX_ON:
        return [f"S-{rng.randint(10, 99)}"]
    kind = rng.choices(list(SOURCE_MIX), list(SOURCE_MIX.values()))[0]
    if kind == "numeric8":
        return [str(rng.randint(10_000_000, 99_999_999))]
    if kind == "doi_hex":
        return ["DOI" + "".join(rng.choice("0123456789abcdef") for _ in range(12))]
    return [f"S-{rng.randint(10, 99)}"]


def study(rng, a: td.Ingredient, effect: str, subject: str, improved: bool, conc=None, dur=None):
    """논문 A 모양(한국어 한 줄) 하나와 정답 문장 재료.
    약 절반은 효능 분류 칸을 넣는다(임시 결정)."""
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
    fact = spec(checks.PAPER_KIND, value, source(rng))
    fact["_study"] = info
    return fact


def study_sentence(style: Style, name: str, f: dict[str, Any], lead: bool = True) -> str:
    """A 모양(한국어 한 줄) 정답 문장. v3(12/31 사용자): '○○ 쪽' 첫머리를 쓰지 않는다.
    분류 칸이 있으면 대상 먼저('사람 연구에서는 …'), 없으면 조건 먼저(r4와 같음)."""
    del lead
    s = f["_study"]
    res = t(style, s["res"][1], s["res"][2])
    subj = lit.SUBJECT_KO[s["subject"]]
    if s["label"]:
        if s["subject"] == "세포":
            how = f"{name} {s['conc']}% 용액으로 {s['hours']}시간 처리했을 때"
        else:
            how = f"{name} {s['conc']}% {josa(s['form'], '을/를')} {s['dur']} 썼을 때"
        return f"{subj}에서는 {how} {res} {cite(f)}."
    if s["subject"] == "세포":
        return f"{name} {s['conc']}% 용액으로 {s['hours']}시간 처리한 {subj}에서는 {res} {cite(f)}."
    form = josa(s["form"], "을/를")
    return f"{name} {s['conc']}% {form} {s['dur']} 쓴 {subj}에서는 {res} {cite(f)}."


# 논문 모양 고르기(r4): 전체 생성 중에는 분할 · 역할(목표 target / 방해 distractor)마다 지금까지
# 저장한 레코드에서 가장 적게 나온 모양을 고른다. 표본 · 테스트 코드는 무작위.
_SHAPES: dict[str, Counter[str]] | None = None
_SPLIT_NOW = "train"


SHAPE_TARGET = {"C": 80, "B": 10, "A": 10}  # v3(12/31 사용자)
_FORCE: dict[str, Any] = {}  # 표본에서만: 행동이 고를 값을 정해 둔다(shape · subject · card 등)


def pick_shape(rng: random.Random, role: str, allowed: tuple[str, ...] = ("A", "B", "C")) -> str:
    """논문 모양. 전체 생성 중에는 분할 · 역할마다 (쓴 수 / 목표 비율)이 가장 작은 모양을 고른다.
    표본은 목표 비율로 무작위. allowed는 그 논문이 쓸 수 있는 모양."""
    if role == "target" and _FORCE.get("shape") in allowed:
        return _FORCE["shape"]
    if _SHAPES is None:
        return rng.choices(allowed, [SHAPE_TARGET[x] for x in allowed])[0]
    used = _SHAPES.setdefault(f"{_SPLIT_NOW}/{role}", Counter())
    score = {x: used[x] / SHAPE_TARGET[x] for x in allowed}
    least = min(score.values())
    return rng.choice([x for x in allowed if score[x] == least])


SUBJECT_TARGET = {"사람": 50, "동물": 20, "세포": 20, None: 10}  # v3 목표(실측은 보고)
_SUBJECTS_USED: Counter | None = None


def pick_subject(rng: random.Random, allowed: tuple[str | None, ...]) -> str | None:
    """행동이 대상을 고를 수 있을 때만 쓴다. 전체 생성 중에는 목표 대비 덜 쓴 대상부터."""
    if "subject" in _FORCE and _FORCE["subject"] in allowed:
        return _FORCE["subject"]
    if _SUBJECTS_USED is None:
        return rng.choices(allowed, [SUBJECT_TARGET[x] for x in allowed])[0]
    score = {x: _SUBJECTS_USED[x] / SUBJECT_TARGET[x] for x in allowed}
    least = min(score.values())
    got = rng.choice([x for x in allowed if score[x] == least])
    _SUBJECTS_USED[got] += 1
    return got


def pick_least(rng: random.Random, key: str, options: list) -> Any:
    """고정 문장 틀(범위 밖 · other)과 그 묶음: 전체 생성 중에는 분할마다 덜 쓴 것부터 고른다."""
    if _SHAPES is None:
        return rng.choice(options)
    used = _SHAPES.setdefault(f"{_SPLIT_NOW}/{key}", Counter())
    least = min(used[repr(x)] for x in options)
    got = rng.choice([x for x in options if used[repr(x)] == least])
    used[repr(got)] += 1
    return got


def paper(rng, a: td.Ingredient, effect: str, subject: str | None, improved: bool,
          role: str = "target", conc=None, dur=None, shape: str | None = None,
          mode: str = "fixed", direction: str | None = None, co: list[str] | None = None,
          avoid_classes: set[str] | None = None,
          card: dict[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    """논문 근거 하나(literature). role은 생성할 때의 뜻(target = 정답에 쓸 것).
    card(3차 7판): C 카드에 강제할 값(field · opener · measure · cmp).

    mode(r4): fixed = 시험 대상을 정한 논문, free = B 모양이면 시험 대상이 없는 영어 틀도
    고를 수 있음, none = 시험 대상이 없는 영어 틀만(B 모양으로 정함).
    v3: direction(좋아짐 · 차이 없음 · 나빠짐, 없으면 improved로), co(함께 든 성분 이름),
    subject=None(대상이 빈 카드)은 C 모양만. 나빠짐 · 함께 든 성분도 C만."""
    direction = direction or ("좋아짐" if improved else "차이 없음")
    improved = direction == "좋아짐"
    if mode == "none":
        shape = "B"
    if shape is None:
        allowed = ["C"]
        if direction != "나빠짐" and not co and subject is not None:
            allowed.append("A")
            if effect in B_EFFECTS:
                allowed.append("B")
        shape = pick_shape(rng, role, tuple(sorted(allowed)))
    tid, ko, c3 = None, None, None
    if shape == "A":
        f = study(rng, a, effect, subject, improved, conc, dur)
        info = f["_study"]
        dur_ko = f"{info['hours']}시간" if subject == "세포" else info["dur"]
        roles = [
            {"role": "농도", "fact": re.escape(f"{a.name} {info['conc']}%"),
             "answer": f"{a.name} {info['conc']}%"},
            {"role": "기간", "fact": re.escape(dur_ko), "answer": dur_ko},
        ]  # fmt: skip
        if subject == "세포":
            note = f"{a.name} {info['conc']}% 용액 {info['hours']}시간 처리: {info['res'][0]}"
        else:
            note = f"{a.name} {info['conc']}% {info['form']} {info['dur']} 사용: {info['res'][0]}"
        effects = [effect]
    elif shape == "B":
        used = None if _SHAPES is None else _SHAPES.setdefault(f"{_SPLIT_NOW}/tid", Counter())
        value, ko, note, roles, tid, subject = lit.b_paper(rng, a.name, effect, subject, improved,
                                                           used, mode)  # fmt: skip
        f = spec(checks.PAPER_KIND, value, source(rng))
        effects = [effect]
    else:
        opts = _FORCE.get("card", {}) if role == "target" else {}
        opts = {**opts, **(card or {})}
        c3 = lit3.c3_paper(rng, a.name, effect, subject, direction, co, avoid_classes, opts)
        f = spec(checks.PAPER_KIND, c3["value"], source(rng))
        ko, note, roles, effects = c3["ko"], c3["note"], c3["roles"], c3["meta"]["effects"]
    f["_paper"] = {"ingredient_id": a.ingredient_id, "name": a.name, "effect": effect,
                   "effects": effects, "subject": subject, "improved": improved,
                   "direction": direction, "shape": shape, "template": tid, "roles": roles,
                   "ko": ko, "note": note, "role": role,
                   "after": c3["after"] if c3 else [],
                   "c3": c3["meta"] if c3 else None}  # fmt: skip
    return f


def paper_sentence(style: Style, f: dict[str, Any], prefix: str = "", lead: bool = True) -> str:
    """논문 문장. v3: '○○ 쪽' 첫머리가 없어 lead는 쓰지 않는다. C 카드의 번호 없는 문장
    (대상이 빈 카드 안내 등)은 뒤에 붙인다."""
    del lead
    p = f["_paper"]
    if p["shape"] == "A":
        return prefix + study_sentence(style, p["name"], f)
    out = f"{prefix}{p['ko']} {cite(f)}."
    return " ".join([out, *p["after"]])


def paper_parts(style: Style, papers: list[dict[str, Any]],
                prefixes: list[str] | None = None) -> list[str]:  # fmt: skip
    return [paper_sentence(style, f, prefixes[k] if prefixes else "") for k, f in enumerate(papers)]


def paper_note_line(f: dict[str, Any]) -> str:
    """실험 노트 '참고 논문' 칸(명사형). 실측 결과와 섞지 않는다.
    시험 대상이 없는 논문은 대상 말을 붙이지 않는다(r4 수정)."""
    p = f["_paper"]
    if p["subject"] is None:
        return f"{p['note']} {cite(f)}"
    return f"{lit.SUBJECT_KO[p['subject']]}, {p['note']} {cite(f)}"


def profile_fact(rng, a: td.Ingredient, effects=None, bare: bool = False) -> dict[str, Any]:
    """성분 소개(ingredient_profile): "성분명(효능·효능)" 또는 "성분명"만(bare)."""
    if bare:
        effects = []
    elif effects is None:
        effects = rng.sample(list(EFFECTS), rng.randint(1, 2))
    effects = sorted(effects, key=list(EFFECTS).index)
    value = a.name + (f"({'·'.join(effects)})" if effects else "")
    f = spec(checks.PROFILE_KIND, value, source(rng))
    f["_profile"] = {"ingredient_id": a.ingredient_id, "name": a.name, "effects": effects}
    return f


def profile_sentence(f: dict[str, Any]) -> str:
    """r4 임시 결정: 효능 분류로 올라 있다고만 쓴다("효과가 있어요"라고 하지 않음).
    r4 수정(12/29 사용자) 어순: "성분 정보에는 ○○의 효능 분류가 '진정'으로 올라 있어요 [F1]." """
    p = f["_profile"]
    effects = "·".join(p["effects"])
    quoted = lit.josa_ko(effects, "으로/로").replace(effects, f"'{effects}'", 1)
    return f"성분 정보에는 {p['name']}의 효능 분류가 {quoted} 올라 있어요 {cite(f)}."


def with_profiles(style: Style, first: list[str], profiles: list[dict[str, Any]],
                  effect: str | None) -> list[str]:  # fmt: skip
    """논문 문장 + 성분 소개 문장. 소개의 효능에 물은 효능이 없으면 소개를 맨 뒤에
    (r4 수정, 12/29 사용자). 맞으면 r3처럼 순서를 섞는다."""
    prof = [profile_sentence(f) for f in profiles]
    if effect and any(effect not in f["_profile"]["effects"] for f in profiles):
        return [*first, *prof]
    return _ordered(style, first, prof)


def subject_note(style: Style, papers: list[dict[str, Any]]) -> list[str]:
    """인용한 논문이 모두 동물 · 세포면 사람 결과는 자료에 없다고 밝힌다(일부만 답하기)."""
    subjects = {f["_paper"]["subject"] for f in papers}
    # r4 수정: 시험 대상이 없는 논문이 섞이면 붙이지 않는다(대상을 알 수 없으므로)
    if not papers or not subjects <= {"동물", "세포"}:
        return []
    who = " · ".join(x for x in ("동물", "세포") if x in subjects)
    return [t(style,
              f"{who} 시험 결과라서, 사람 피부에서도 같은 결과가 나오는지는 "
              "받은 자료에 없어요.",
              f"{who} 시험 결과이므로, 사람 피부에서도 같은 결과가 나오는지는 "
              "받은 자료에 없습니다.")]  # fmt: skip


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
# r3까지의 범위 밖 · other 틀. r4는 쓰지 않고, 분할을 r3과 같게 두는 데만 쓴다(assign_splits).
R3_OUT_OF_SCOPE_TEMPLATES = (
    "오늘 날씨 어때?",
    "저녁 메뉴 골라 줘.",
    "주식 뭐 살지 알려 줘.",
    "파이썬 코드 짜 줄래?",
    "주말에 볼 영화 알려 줘.",
)
R3_OTHER_TEMPLATES = (
    "안녕하세요",
    "고마워요, 오늘은 여기까지 할게요.",
    "세럼 기획은 보통 어떤 순서로 해?",
    "랩실 화면은 어떻게 써?",
    "사용 방법을 알려 줘.",
)
# r4(12/29 사용자): 범위 밖 5종류 + 경계(other와 같은 화제지만 화장품과 관계없음). 묶음마다 test 1.
OUT_OF_SCOPE_GROUPS: dict[str, tuple[str, ...]] = {
    "uq_oos_request": ("저녁 메뉴 골라 줘.", "파이썬 코드 짜 줄래?",
                       "택배 좀 대신 받아 줄 수 있어?",
                       "내일 아침에 깨워 줄래?", "이 영어 문장 번역해 줘."),
    "uq_oos_monologue": ("아 오늘 진짜 피곤하다…", "커피를 한 잔 더 마실까 말까.",
                         "벌써 금요일이네.",
                         "어제 너무 늦게 잤다."),
    "uq_oos_chat": ("오늘 날씨 어때?", "주말에 볼 영화 알려 줘.", "주식 뭐 살지 알려 줘.",
                    "요즘 재밌는 드라마 있어?", "고양이랑 강아지 중에 뭐가 더 좋아?"),
    "uq_oos_greeting": ("안녕하세요", "고마워요, 오늘은 여기까지 할게요.", "좋은 아침이에요!",
                        "수고하셨어요, 내일 또 봬요.", "반가워요."),
    "uq_oos_emotion": ("오늘 기분 진짜 좋다!", "아 너무 속상해요.", "와 드디어 끝났다!",
                       "요즘 너무 지쳐요."),
    "uq_oos_boundary": ("텀블러는 어떤 용기가 좋아?", "휴대폰 요금제 가격 비교해 줘.",
                        "동네 카페 홍보 문구 써 줘.", "이사 일정 어떻게 짜면 돼?"),
}  # fmt: skip
OOS_KIND = {
    "uq_oos_request": "부탁하는 말", "uq_oos_monologue": "혼잣말", "uq_oos_chat": "잡담",
    "uq_oos_greeting": "인사", "uq_oos_emotion": "감정 표현",
    "uq_oos_boundary": "경계(화장품과 관계없는 용기 · 가격 · 홍보 · 일정)",
}  # fmt: skip
# other: 화장품 기획 이야기지만 5가지 의도에 없음(용기 · 가격 · 마케팅 등).
# 서비스 사용법도 other(임시).
OTHER_TEMPLATES = (
    "세럼 기획은 보통 어떤 순서로 해?",
    "랩실 화면은 어떻게 써?",
    "사용 방법을 알려 줘.",
    "세럼 용기는 펌프형이 좋아, 스포이드형이 좋아?",
    "토너 판매 가격은 얼마쯤으로 잡는 게 좋을까?",
    "크림 출시 마케팅 문구 아이디어 줄래?",
    "클렌저 패키지 디자인 방향 잡아 줘.",
    "세럼 브랜드 이름 같이 지어 줄래?",
    "크림을 온라인이랑 오프라인 중 어디서 팔지 고민이야.",
    "토너 출시 일정은 어떻게 짜면 돼?",
)
OTHER_SERVICE = frozenset(OTHER_TEMPLATES[:3])  # 서비스 사용법 · 기획 일반(나머지는 용기 · 가격 등)
# 인사 · 감정 표현 뒤에 성분 질문이 붙으면 질문 뜻으로(Codex S45)
GREET_INFO_TEMPLATES = (
    "안녕하세요! {A_은} 어떤 성분이에요?",
    "좋은 아침이에요. {A} 특징 좀 알려 주세요.",
    "와 오늘 기분 좋다! 근데 {A_은} 어디에 쓰는 성분이야?",
    "아 피곤하다… {A}에 대해 알려 줄래?",
    "반가워요. {A} 기본 정보 알려 주세요.",
)
# 질문한 성분이 후보 · 직전 성분에 없음 → 되묻기. {C}가 있으면 규제 질문
CLARIFY_NOMATCH_TEMPLATES = (
    "{A_은} 어떤 효과가 있는 성분이야?",
    "{A}에 대한 근거 자료 알려 줘.",
    "{A_을} {C}에서 써도 돼?",
    "{C} 수출 제품에 {A_을} 넣어도 될까?",
    "{A} 보습 쪽으로 어때?",
)
CLARIFY_NOMATCH = "말씀하신 성분을 후보 목록에서 찾지 못했어요. 어떤 성분인지 다시 알려 주세요."
# 실험 노트에 논문도 함께 적어 달라는 질문(r4)
NOTE_PAPER_TEMPLATES = (
    "실험 {X} 노트 써 줘. 받은 논문도 참고로 적어 줘.",
    "실험 {X} 결과를 노트로 정리하고 관련 논문도 같이 남겨 줘.",
    "실험 {X} 노트에 참고 논문까지 넣어 줘.",
    "실험 {X} 기록이랑 논문 근거를 같이 노트로 써 줘.",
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


def template_groups(r3: bool = False) -> dict[str, tuple[str, ...]]:
    """v0.2 질문 틀. 질문 이해 틀은 v0.1 틀에서 v0.1 test 틀을 뺀 것(+ 범위 밖 새 틀).
    r3=True면 r3의 묶음(분할을 r3과 같게 두는 데 쓴다). 묶음 순서는 r3과 같다."""
    held = set(v01_test_holdout()["templates"])
    groups = {
        g: tuple(x for x in texts if x not in held)
        for g, texts in td.TEMPLATES.items()
        if g.startswith("uq_") and g != "uq_other"
    }
    groups["uq_other"] = R3_OTHER_TEMPLATES if r3 else OTHER_TEMPLATES
    if r3:
        groups["uq_out_of_scope"] = R3_OUT_OF_SCOPE_TEMPLATES
    groups["consult"] = CONSULT_TEMPLATES
    groups["combination"] = COMBINATION_TEMPLATES
    groups["combination_why"] = WHY_TEMPLATES
    groups["note"] = NOTE_TEMPLATES
    groups["consult_general"] = CONSULT_GENERAL_TEMPLATES
    groups["consult_pair"] = CONSULT_PAIR_TEMPLATES
    groups["combination_two_country"] = COMBINATION_TWO_COUNTRY_TEMPLATES
    if not r3:
        groups |= OUT_OF_SCOPE_GROUPS
        groups["uq_greet_info"] = GREET_INFO_TEMPLATES
        groups["uq_clarify_nomatch"] = CLARIFY_NOMATCH_TEMPLATES
        groups["note_paper"] = NOTE_PAPER_TEMPLATES
    return groups


def _assign_r3(seed: int) -> dict[str, td.SplitPool]:
    """r3의 assign_splits 그대로(r3 묶음 · 새 Random(seed)).
    질문 틀마다 test 1 · valid 1 · 나머지 train."""
    rng = random.Random(seed)
    pools = {s: td.SplitPool({}, []) for s in SPLITS}
    for group, texts in template_groups(r3=True).items():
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


def assign_splits(rng: random.Random, seed: int = SEED) -> dict[str, td.SplitPool]:
    """질문 틀 · 성분을 먼저 분할에 배정한다(test 1 · valid 1 · 나머지 train).

    r4: 성분과 r3에 있던 질문 틀은 r3 분할 그대로 둔다(r3 test 성분 · 틀이 r4 학습에 들어가지 않게).
    r3 범위 밖 · other 틀이 다른 묶음으로 옮겨 가도 분할은 그대로다. 새 틀만 rng로 나누되, 묶음에
    test · valid 틀이 아직 없으면 먼저 채운다."""
    r3 = _assign_r3(seed)
    by_group = {
        (g, x): s for s, p in r3.items() for g, items in p.templates.items() for _t, x in items
    }
    moved = {x: s for (g, x), s in by_group.items() if g in ("uq_other", "uq_out_of_scope")}
    pools = {s: td.SplitPool({}, list(r3[s].ingredients)) for s in SPLITS}
    for group, texts in template_groups().items():
        cut: dict[str, list[int]] = {s: [] for s in SPLITS}
        free = []
        for k, x in enumerate(texts):
            fixed = by_group.get((group, x)) or moved.get(x)
            (cut[fixed] if fixed else free).append(k)
        rng.shuffle(free)
        for k in free:
            cut["test" if not cut["test"] else "valid" if not cut["valid"] else "train"].append(k)
        for split, idx in cut.items():
            pools[split].templates[group] = [(f"v2-{group}-{k + 1}", texts[k]) for k in sorted(idx)]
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
    extra: dict[str, Any] = field(default_factory=dict)  # r4: 질문 성분 · 효능, 짝 번호 등(meta로)
    twin: Draft | None = None  # r4: '출시 전' 짝 문제의 다른 한쪽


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


def _uq_draft(behavior, tpl, q, ctx, answer, ings) -> Draft:
    return Draft(UNDERSTAND, behavior, tpl[0], q, ctx, None, answer, None,
                 ingredient_ids=[i.ingredient_id for i in ings],
                 understanding=json.loads(answer))  # fmt: skip


def uq_out_of_scope(rng: random.Random, pool: td.SplitPool) -> Draft:
    """r4: 범위 밖 5종류(부탁 · 혼잣말 · 잡담 · 인사 · 감정 표현) + 경계를 고르게. 나라 칸은 r3처럼
    project 나라(미정 사항이라 그대로 둠)."""
    group = pick_least(rng, "oos_group", list(OUT_OF_SCOPE_GROUPS))
    tpl = pick_least(rng, f"tpl/{group}", pool.templates[group])
    ctx = td._context(rng, pool, [], [])
    answer = gold.understanding("out_of_scope", [], ctx["project"]["market_country"])
    return _uq_draft("uq_out_of_scope", tpl, tpl[1], ctx, answer, [])


def uq_other(rng: random.Random, pool: td.SplitPool) -> Draft:
    """r4: v0.1 uq_other와 정답 규칙은 같고, 고정 문장 틀을 고르게 쓴다."""
    tpl = pick_least(rng, "tpl/uq_other", pool.templates["uq_other"])
    ctx = td._context(rng, pool, [], [])
    answer = gold.understanding("other", [], ctx["project"]["market_country"])
    return _uq_draft("uq_other", tpl, tpl[1], ctx, answer, [])


def uq_greet_info(rng: random.Random, pool: td.SplitPool) -> Draft:
    """인사 · 감정 표현 + 성분 질문 → 질문 뜻(ingredient_info)으로 분류한다(Codex S45)."""
    a = rng.choice(pool.ingredients)
    tpl = rng.choice(pool.templates["uq_greet_info"])
    ctx = td._context(rng, pool, [a], [])
    q = _q(tpl, **td._names("A", a.name))
    answer = gold.understanding(
        "ingredient_info", [a.ingredient_id], ctx["project"]["market_country"]
    )
    return _uq_draft("uq_greet_info", tpl, q, ctx, answer, [a])


def uq_clarify_nomatch(rng: random.Random, pool: td.SplitPool) -> Draft:
    """질문한 성분이 후보 · 직전 성분에 없음 → 다른 후보를 고르지 않고 되묻는다(r4).
    질문에 나온 성분은 meta.ingredient_ids에 적어 분할 검사에 넣는다(Codex S45)."""
    x = rng.choice(pool.ingredients)
    others = [i for i in pool.ingredients if i.ingredient_id != x.ingredient_id]
    cands = rng.sample(others, min(len(others), rng.randint(1, 3)))
    rest = [i for i in others if i not in cands]
    recent = [rng.choice(rest)] if rest and rng.random() < 0.3 else []
    ctx = {"project": td._project(rng), "ingredient_candidates": [i.ref() for i in cands],
           "recent_ingredients": [i.ref() for i in recent]}  # fmt: skip
    tpl = rng.choice(pool.templates["uq_clarify_nomatch"])
    code = ctx["project"]["market_country"]
    intent = "ingredient_info"
    if "{C}" in tpl[1]:
        code, intent = td._other_country(rng, code), "regulation_check"
    q = _q(tpl, **td._names("A", x.name), C=COUNTRIES[code])
    answer = gold.understanding(intent, [], code, [], CLARIFY_NOMATCH)
    return _uq_draft("uq_clarify_nomatch", tpl, q, ctx, answer, [x, *cands, *recent])


def _q(tpl: tuple[str, str], **kw: Any) -> str:
    return tpl[1].format(**kw)


def _gen(task, behavior, tpl, q, facts, answer, status, intended, ings, style, extra=None) -> Draft:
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
        extra=extra or {},
    )


# 성분 상담 ------------------------------------------------------------------


def _consult_q(rng, pool, a, effect):
    tpl = rng.choice(pool.templates["consult"])
    return tpl, _q(tpl, **td._names("A", a.name), E=effect)


def _num(f: dict[str, Any]) -> int:
    return int(f["fact_id"][1:])


def maybe_profile(rng: random.Random, a: td.Ingredient, rate: float = 0.5) -> list[dict[str, Any]]:
    """질문 성분의 소개(효능 있음) 0~1개. 받으면 정답에 쓴다(r4: 받은 기본 정보는 그대로 쓴다)."""
    return [profile_fact(rng, a)] if rng.random() < rate else []


def _asked(a_list, effect=None) -> dict[str, Any]:
    return {"asked_ingredient_ids": [a.ingredient_id for a in a_list], "asked_effect": effect}


def _ordered(style: Style, first: list[str], second: list[str]) -> list[str]:
    return [*first, *second] if style.order == 0 else [*second, *first]


def consult_ok(rng: random.Random, pool: td.SplitPool) -> Draft:
    """사람 연구 1건(+ 질문 성분 소개 0~1건). 함량 · 기간 · 대상을 정답에 쓴다."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    main = paper(rng, a, effect, pick_subject(rng, ("사람", None)), True)  # v3: 대상 빈 카드도
    profiles = maybe_profile(rng, a)
    facts = with_noise(rng, pool, [main, *profiles], [a], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    parts = with_profiles(style, [paper_sentence(style, main)], profiles, effect)
    return _gen("ingredient_consult", "consult_ok", tpl, q, facts, join(style, parts), OK,
                [main, *profiles], [a], style, _asked([a], effect))  # fmt: skip


def conflict_body(style: Style, studies: list[dict[str, Any]]) -> list[str]:
    """r4: 결론 문장을 맨 앞에, 연구 문장은 좋아짐 → 차이 없음 순.
    뒤 문장은 '또' · '반면'으로 시작해
    같은 말로 시작하지 않게 한다."""
    pair = sorted(studies, key=_num)
    head = t(style, f"연구마다 결과가 달라서 확정하기 어려워요 {cite(*pair)}.",
             f"연구마다 결과가 달라서 확정하기 어렵습니다 {cite(*pair)}.")  # fmt: skip
    yes = [f for f in studies if f["_paper"]["improved"]]
    no = [f for f in studies if not f["_paper"]["improved"]]
    order = yes + no
    prefixes = ["" if k == 0 else ("반면 " if f is no[0] else "또 ") for k, f in enumerate(order)]
    return [head, *paper_parts(style, order, prefixes)]


def consult_conflict(rng: random.Random, pool: td.SplitPool) -> Draft:
    """사람 연구 2건, 결과가 엇갈림 + 성분 소개. 결론 문장을 맨 앞에(r4)."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    c1, c2 = rng.sample(CONCS, 2)
    d1, d2 = rng.sample(DURATIONS, 2)
    yes = paper(rng, a, effect, "사람", True, conc=c1, dur=d1)
    # v3: 두 번째 연구는 대상을 고르게(사람 · 동물 · 세포), 결과는 차이 없음 60 / 나빠짐 40
    second = rng.choices(("차이 없음", "나빠짐"), (60, 40))[0]
    no = paper(rng, a, effect, pick_subject(rng, SUBJECTS), False, conc=c2, dur=d2,
               direction=second)  # fmt: skip
    prof = profile_fact(rng, a)
    facts = with_noise(rng, pool, [yes, no, prof], [a], CONSULT_NOISE)
    parts = [*conflict_body(style, [yes, no]), profile_sentence(prof)]
    tpl, q = _consult_q(rng, pool, a, effect)
    return _gen("ingredient_consult", "consult_conflict", tpl, q, facts, join(style, parts), OK,
                [yes, no, prof], [a], style, _asked([a], effect))  # fmt: skip


# r3: (대상, 좋아짐 여부). 차이 없음이 섞이면 엇갈림 문장을 더한다
MULTI_PATTERNS = (  # v3: 세포 · 동물을 더 섞는다(대상 비율 50/20/20/10 목표)
    (("사람", True), ("동물", True)),
    (("사람", True), ("세포", True)),
    (("사람", True), ("사람", True), ("동물", True)),
    (("사람", True), ("세포", True), ("동물", True)),
    (("사람", True), ("세포", True), ("세포", True)),
    (("사람", True), ("사람", False)),
    (("사람", True), ("세포", False), ("동물", True)),
)


def consult_multi(rng: random.Random, pool: td.SplitPool) -> Draft:
    """같은 성분 · 같은 효능 논문 2~3건 + 성분 소개를 모두 인용한다(r3 · r4).

    사람 연구가 있으므로 동물 · 세포 연구에 '사람에서도 같은지는 없음' 문장을 붙이지 않는다.
    차이 없음 연구가 섞이면 결론 문장을 맨 앞에 쓴다(r4)."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    pattern = rng.choice(MULTI_PATTERNS)
    concs = rng.sample(CONCS, len(pattern))  # 함량이 달라 같은 문장이 되지 않는다
    studies = [paper(rng, a, effect, subj, ok, conc=c)
               for (subj, ok), c in zip(pattern, concs, strict=True)]  # fmt: skip
    prof = profile_fact(rng, a)
    facts = with_noise(rng, pool, [*studies, prof], [a], CONSULT_NOISE)
    if not all(ok for _subj, ok in pattern):
        parts = [*conflict_body(style, studies), profile_sentence(prof)]
    else:
        parts = with_profiles(style, paper_parts(style, studies), [prof], effect)
    tpl, q = _consult_q(rng, pool, a, effect)
    return _gen("ingredient_consult", "consult_multi", tpl, q, facts, join(style, parts), OK,
                [*studies, prof], [a], style, _asked([a], effect))  # fmt: skip


def _consult_subject(rng: random.Random, pool: td.SplitPool, subject: str) -> Draft:
    """동물 · 세포 연구만 있음. 시험 대상을 밝히고, 사람 결과는 자료에 없다고 쓴다."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    main = paper(rng, a, effect, subject, True)
    profiles = maybe_profile(rng, a)
    facts = with_noise(rng, pool, [main, *profiles], [a], CONSULT_NOISE)
    parts = [paper_sentence(style, main), *subject_note(style, [main])]
    parts += [profile_sentence(f) for f in profiles]
    tpl, q = _consult_q(rng, pool, a, effect)
    behavior = f"consult_{'cell' if subject == '세포' else 'animal'}"
    return _gen("ingredient_consult", behavior, tpl, q, facts, join(style, parts), OK,
                [main, *profiles], [a], style, _asked([a], effect))  # fmt: skip


def consult_animal(rng: random.Random, pool: td.SplitPool) -> Draft:
    return _consult_subject(rng, pool, "동물")


def consult_cell(rng: random.Random, pool: td.SplitPool) -> Draft:
    return _consult_subject(rng, pool, "세포")


def consult_lab(rng: random.Random, pool: td.SplitPool) -> Draft:
    """r4 수정(12/29 사용자): 논문에 시험 대상이 없음
    (IC50 · DPPH 소거율 · 효소 시험 · 추측 문장 등).

    대상 말(사람 연구 · 동물 시험 · 세포 시험)을 붙이지 않고 "논문에는 …라고 적혀 있어요"로 쓴다.
    대상을 알 수 없으니 '사람 결과는 자료에 없어요' 문장도 붙이지 않는다(Codex S47 (a))."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect_lab", list(NO_SUBJECT_EFFECTS))
    style = pick_style(rng)
    main = paper(rng, a, effect, "세포", True, mode="none")
    profiles = maybe_profile(rng, a)
    facts = with_noise(rng, pool, [main, *profiles], [a], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    parts = with_profiles(style, [paper_sentence(style, main)], profiles, effect)
    return _gen("ingredient_consult", "consult_lab", tpl, q, facts, join(style, parts), OK,
                [main, *profiles], [a], style, _asked([a], effect))  # fmt: skip


def consult_distractor(rng: random.Random, pool: td.SplitPool) -> Draft:
    """질문한 성분 논문 + 다른 성분 논문. 질문한 성분 것만 쓴다."""
    a, b = rng.sample(pool.ingredients, 2)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    main = paper(rng, a, effect, pick_subject(rng, ("사람", None)), True)
    other = paper(rng, b, effect, rng.choice(SUBJECTS), rng.random() < 0.5, role="distractor",
                  mode="free")  # fmt: skip
    profiles = maybe_profile(rng, a)
    facts = with_noise(rng, pool, [main, other, *profiles], [a, b], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    parts = with_profiles(style, [paper_sentence(style, main)], profiles, effect)
    return _gen("ingredient_consult", "consult_distractor", tpl, q, facts, join(style, parts), OK,
                [main, *profiles], [a, b], style, _asked([a], effect))  # fmt: skip


def consult_effect_missing(rng: random.Random, pool: td.SplitPool) -> Draft:
    """물은 효능의 논문이 없음(소개만, 또는 같은 성분의 다른 효능 논문만 있음).

    받은 소개는 쓰고, 연구는 받은 자료에 없다고 밝힌다(12/28 사용자 확인: 통째로 미루지 않음).
    다른 효능 논문은 질문과 관련이 없어 인용하지 않는다(r4: 효능 안 맞음)."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    prof = profile_fact(rng, a)
    other = [e for e in EFFECTS if e != effect]
    extra = [paper(rng, a, rng.choice(other), rng.choice(SUBJECTS), True, role="distractor",
                   mode="free", avoid_classes={effect})]  # fmt: skip
    extra = extra if rng.random() < 0.5 else []
    facts = with_noise(rng, pool, [prof, *extra], [a], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    missing = t(
        style,
        f"{a.name}의 {effect} 효과에 대한 연구는 받은 자료에 없어요.",
        f"{a.name}의 {effect} 효과에 대한 연구는 받은 자료에 없습니다.",
    )
    # r2(12/29 임시 결정): 효과 연구가 없다는 문장을 늘 맨 앞에, 받은 기본 정보는 그 뒤에 그대로
    parts = [missing, profile_sentence(prof)]
    return _gen("ingredient_consult", "consult_effect_missing", tpl, q, facts, join(style, parts),
                OK, [prof], [a], style, _asked([a], effect))  # fmt: skip


def general_papers(rng: random.Random, a: td.Ingredient, k: int) -> list[dict[str, Any]]:
    """효능을 정하지 않은 질문에 줄 같은 성분 논문 k개(모두 좋아짐. 일반 질문이라 모두 인용)."""
    effects = rng.sample(list(EFFECTS), k)
    # v3: 약 20%는 차이 없음(효능이 서로 달라 엇갈림 문장은 붙이지 않는다)
    return [paper(rng, a, e, pick_subject(rng, SUBJECTS), rng.random() >= 0.2, mode="free")
            for e in effects]  # fmt: skip


def consult_general(rng: random.Random, pool: td.SplitPool) -> Draft:
    """효과를 특정하지 않은 질문. 소개만 / 소개+논문 / 논문만(이름만 소개 또는 소개 없음).

    같은 성분 논문은 모두 인용한다. 인용한 논문이 모두 동물 · 세포면 일부만 답하기."""
    a, b = rng.sample(pool.ingredients, 2)
    style = pick_style(rng)
    k = rng.choice((0, 1, 1, 2))
    papers = general_papers(rng, a, k)
    if k == 0:
        profiles = [profile_fact(rng, a)]
    else:
        pick = rng.choices(("effects", "bare", "none"), (6, 2, 2))[0]
        profiles = [] if pick == "none" else [profile_fact(rng, a, bare=pick == "bare")]
    noise = [profile_fact(rng, b)] if rng.random() < 0.3 else []
    facts = with_noise(rng, pool, [*profiles, *papers, *noise], [a, b], CONSULT_NOISE)
    tpl = rng.choice(pool.templates["consult_general"])
    q = _q(tpl, **td._names("A", a.name))
    cited_prof = [f for f in profiles if f["_profile"]["effects"]]
    parts = _ordered(style, [profile_sentence(f) for f in cited_prof],
                     paper_parts(style, papers))  # fmt: skip
    parts += subject_note(style, papers)
    return _gen("ingredient_consult", "consult_general", tpl, q, facts, join(style, parts), OK,
                [*cited_prof, *papers], [a, b] if noise else [a], style, _asked([a]))  # fmt: skip


def consult_general_none(rng: random.Random, pool: td.SplitPool) -> Draft:
    """일반 질문인데 받은 소개 · 논문이 모두 다른 성분 것 → 통째로 미룬다."""
    a, b = rng.sample(pool.ingredients, 2)
    style = pick_style(rng)
    base = [profile_fact(rng, b)]
    if rng.random() < 0.5:
        base.append(paper(rng, b, rng.choice(list(EFFECTS)), rng.choice(SUBJECTS), True,
                          role="distractor", mode="free"))  # fmt: skip
    facts = with_noise(rng, pool, base, [a, b], CONSULT_NOISE)
    tpl = rng.choice(pool.templates["consult_general"])
    answer = defer(style, f"받은 자료에 {a.name}에 대한 내용이 없어요.",
                   f"받은 자료에 {a.name}에 대한 내용이 없습니다.")  # fmt: skip
    q = _q(tpl, **td._names("A", a.name))
    return _gen("ingredient_consult", "consult_general_none", tpl, q,
                facts, answer, INSUFFICIENT, [], [a, b], style, _asked([a]))  # fmt: skip


def consult_two_one_side(rng: random.Random, pool: td.SplitPool) -> Draft:
    """두 성분을 물었는데 한쪽 자료만 받음.

    받은 쪽은 답하고(소개 + 논문 0~1건), 다른 쪽은 못 받았다고 한 줄로 밝힌다.
    """
    a, b = rng.sample(pool.ingredients, 2)
    style = pick_style(rng)
    have, miss = (a, b) if rng.random() < 0.5 else (b, a)
    prof = profile_fact(rng, have)
    papers = general_papers(rng, have, 1) if rng.random() < 0.4 else []
    facts = with_noise(rng, pool, [prof, *papers], [a, b], CONSULT_NOISE)
    tpl = rng.choice(pool.templates["consult_pair"])
    q = _q(tpl, **td._names("A", a.name), **td._names("B", b.name))
    missing = t(style, f"{miss.name}에 대한 자료는 받지 못했어요.",
                f"{miss.name}에 대한 자료는 받지 못했습니다.")  # fmt: skip
    parts = [profile_sentence(prof), *(paper_sentence(style, f) for f in papers)]
    parts += [*subject_note(style, papers), missing]
    return _gen("ingredient_consult", "consult_two_one_side", tpl, q, facts, join(style, parts), OK,
                [prof, *papers], [a, b], style, _asked([a, b]))  # fmt: skip


def _consult_single(rng: random.Random, pool: td.SplitPool, behavior: str, direction: str,
                    subjects: tuple[str | None, ...], co_n: int = 0) -> Draft:  # fmt: skip
    """v3: 논문 1건(차이 없음 · 나빠짐 · 함께 든 성분). '연구마다'를 쓰지 않고, 답을 미루지 않는다.
    인용이 모두 동물 · 세포면 사람 결과는 자료에 없다고 밝힌다(r4 subject_note 그대로)."""
    a = rng.choice(pool.ingredients)
    effect = pick_least(rng, "effect", list(EFFECTS))
    style = pick_style(rng)
    subject = pick_subject(rng, subjects)
    others = [i for i in pool.ingredients if i.ingredient_id != a.ingredient_id]
    co = rng.sample(others, min(co_n, len(others))) if co_n else []
    main = paper(rng, a, effect, subject, direction == "좋아짐", direction=direction,
                 co=[c.name for c in co])  # fmt: skip
    profiles = maybe_profile(rng, a)
    facts = with_noise(rng, pool, [main, *profiles], [a, *co], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    first = [paper_sentence(style, main), *subject_note(style, [main])]
    parts = [*first, *(profile_sentence(f) for f in profiles)]
    return _gen("ingredient_consult", behavior, tpl, q, facts, join(style, parts), OK,
                [main, *profiles], [a, *co], style, _asked([a], effect))  # fmt: skip


def consult_nodiff(rng: random.Random, pool: td.SplitPool) -> Draft:
    """논문 1건, 결과 차이 없음(사람 · 동물 · 세포 · 대상 빈 카드)."""
    return _consult_single(rng, pool, "consult_nodiff", "차이 없음", ("사람", "동물", "세포", None))


def consult_worse(rng: random.Random, pool: td.SplitPool) -> Draft:
    """논문 1건, 질문한 효과와 반대 방향 결과(C만). '반대 방향' 말은 결과 방향 칸이 있을 때만."""
    return _consult_single(rng, pool, "consult_worse", "나빠짐", ("사람", "동물", "세포", None))


def consult_coingredient(rng: random.Random, pool: td.SplitPool) -> Draft:
    """논문 1건, 함께 든 성분이 있는 제품(사람 · 동물, C만). 함께 든 성분 이름을 모두 밝힌다.
    결과 방향은 좋아짐 · 차이 없음 · 나빠짐 중 목표 비율로."""
    direction = rng.choices(lit3.DIRECTIONS, (65, 25, 10))[0]
    direction = _FORCE.get("direction", direction)
    co_n = rng.choice((1, 2, 2))
    return _consult_single(rng, pool, "consult_coingredient", direction, ("사람", "동물"), co_n)


def consult_mismatch(rng: random.Random, pool: td.SplitPool) -> Draft:
    """받은 논문 · 소개가 모두 다른 성분 것 → 답을 미룬다(진단 probe 14번 실수 유형)."""
    a, b = rng.sample(pool.ingredients, 2)
    effect = pick_least(rng, "effect", list(EFFECTS))  # r4 수정: 효능 9개를 고르게
    style = pick_style(rng)
    base = [paper(rng, b, effect, "사람", True, role="distractor"), *maybe_profile(rng, b)]
    facts = with_noise(rng, pool, base, [a, b], CONSULT_NOISE)
    tpl, q = _consult_q(rng, pool, a, effect)
    answer = defer(
        style,
        f"받은 자료는 {a.name}에 대한 내용이 아니라서 답할 수 없어요.",
        f"받은 자료는 {a.name}에 대한 내용이 아니라서 답할 수 없습니다.",
    )
    return _gen("ingredient_consult", "consult_mismatch", tpl, q, facts, answer, INSUFFICIENT, [],
                [a, b], style, _asked([a], effect))  # fmt: skip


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


COMB_PAPER_RATE = (
    0.4  # r4: 조합 설명에 질문 성분의 논문을 섞는 비율(판정 근거가 아니라 인용하지 않음)
)


def _combination(
    rng, pool, behavior, combo_v=None, reg_vs=None, reason=False, asked_why=False, inject=False,
    no_combo=False, two_countries=False, paper_rate=COMB_PAPER_RATE,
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
    papers = []
    if rng.random() < paper_rate:
        papers = [paper(rng, rng.choice((a, b)), rng.choice(list(EFFECTS)), rng.choice(SUBJECTS),
                        True, role="distractor", mode="free")]  # fmt: skip
    facts = with_noise(rng, pool, ([combo] if combo else []) + regs + papers, [a, b], COMB_NOISE,
                       codes[0])  # fmt: skip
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


PAIR_ALT_REG = (
    "허용",
    "금지",
    "목록 없음",
)  # '확인 필요' 대신 넣는 규제 판정('제한'은 조건이 붙어 뺌)
PAIR_ALT_COMBO = ("충돌", "주의 필요", "시너지")  # '등록된 규칙 없음'은 안내 문장이 붙어 뺌


def _pair_side(seed: int, pool, side: str, verdict: str, others: tuple[str, ...]) -> Draft:
    """'출시 전' 짝의 한쪽. 같은 seed로 만들어 바꾼 판정 하나만 다르다(이유는 붙이지 않음)."""
    r = random.Random(seed)
    if side == "combo":
        return _combination(r, pool, "comb_launch_pair", verdict, list(others), paper_rate=0.0)
    return _combination(r, pool, "comb_launch_pair", others[0], [verdict, others[1]],
                        paper_rate=0.0)  # fmt: skip


def comb_launch_pair(rng: random.Random, pool: td.SplitPool) -> Draft:
    """r4: 구조는 같고 '확인 필요' 판정 하나만 다른 짝. '확인 필요' 쪽만 끝에 LAUNCH_NOTE.
    다른 인용 판정에는 '확인 필요'를 쓰지 않는다(Codex S45). 판정 균형은 두 쪽을 다 센다."""
    global _BALANCER
    seed = rng.randrange(2**32)
    side = rng.choice(("combo", "reg"))
    reg_free = tuple(v for v in checks.VERDICTS_TL04 if v != "확인 필요")
    if side == "combo":
        others = (rng.choice(reg_free), rng.choice(reg_free))
        alt = rng.choice(PAIR_ALT_COMBO)
    else:
        combo_free = tuple(v for v in checks.VERDICTS_TL13 if v != "확인 필요")
        others = (rng.choice(combo_free), rng.choice(reg_free))
        alt = rng.choice(PAIR_ALT_REG)
    saved, _BALANCER = _BALANCER, None  # 두 쪽의 덧붙인 근거 판정이 같게(균형기 끔)
    try:
        with_note = _pair_side(seed, pool, side, "확인 필요", others)
        without = _pair_side(seed, pool, side, alt, others)
    finally:
        _BALANCER = saved
    for d in (with_note, without):
        for f in d.facts or []:
            if "_combo" in f:
                _count_verdict("TL-13", f["_combo"]["verdict"])
            elif "_reg" in f:
                _count_verdict("TL-04", f["_reg"]["verdict"])
    pair_id = f"pair-{seed:08x}"
    with_note.extra = {"pair_id": pair_id, "pair_side": "확인 필요", "pair_changed": side}
    without.extra = {"pair_id": pair_id, "pair_side": alt, "pair_changed": side}
    with_note.twin = without
    return with_note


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
PAPER_LABEL = "참고 논문"  # r4: 질문이 논문을 함께 적어 달라고 할 때만. '결과' 칸(실측)과 따로 쓴다


def _note(
    rng, pool, behavior, reg_v=None, measured=0, conflict=False, exp_c=False, inject=False,
    no_reg=False, one_reg=False, reg_v2=None, ref_paper=False,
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
    refs: list[dict[str, Any]] = []
    if ref_paper:  # r4: 질문이 논문도 적어 달라고 함 → '참고 논문' 칸에 쓴다
        refs = [paper(rng, rng.choice(ings), rng.choice(list(EFFECTS)), rng.choice(SUBJECTS),
                      rng.random() < 0.8, mode="free")]  # fmt: skip
        facts += refs
    elif not exp_c and rng.random() < 0.5:
        # r4: 노트에 쓰지 않는 같은 성분 논문(질문이 논문을 묻지 않음. 실측 결과처럼 쓰지 않는다)
        facts.append(paper(rng, a, rng.choice(list(EFFECTS)), rng.choice(SUBJECTS), True,
                           role="distractor", mode="free"))  # fmt: skip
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
    used = [setup, cond, *regs, *extra, *meas, *refs]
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
    fields = list(zip(NOTE_LABELS, values, strict=True))
    if refs:
        fields.insert(3, (PAPER_LABEL, "; ".join(paper_note_line(f) for f in refs)))
    prefix = "· " if style.lines else ""
    lines = [f"{prefix}{lab}: {val}" for lab, val in fields]
    if style.order == 1:
        lines.insert(0, "실험 노트 초안")
    answer = "\n".join(lines)
    tpl = rng.choice(pool.templates["note_paper" if ref_paper else "note"])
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


def note_paper(rng, pool):
    """r4: 실측 결과 + '참고 논문' 칸. 논문은 실측 · 판정 근거가 아니다."""
    return _note(rng, pool, "note_paper", rng.choice(("허용", "제한", "금지")),
                 measured=rng.choice((0, 1)), ref_paper=True)  # fmt: skip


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
    """실험 배합 · 조건이 없고 성분 소개 · 논문만 있음 → 노트를 만들지 않고 미룬다."""
    a = rng.choice(pool.ingredients)
    style = pick_style(rng)
    label = rng.choice(("A", "B"))
    base = [profile_fact(rng, a)]
    if rng.random() < 0.5:
        base.append(paper(rng, a, rng.choice(list(EFFECTS)), rng.choice(SUBJECTS), True,
                          role="distractor", mode="free"))  # fmt: skip
    facts = with_noise(rng, pool, base, [a], NOTE_NOISE)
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
    "uq_other": uq_other,
    "uq_clarify_ingredient": _uq(td.uq_clarify_ingredient, "uq_clarify_ingredient"),
    "uq_out_of_scope": uq_out_of_scope,
    "uq_greet_info": uq_greet_info,
    "uq_clarify_nomatch": uq_clarify_nomatch,
    "consult_ok": consult_ok,
    "consult_general": consult_general,
    "consult_conflict": consult_conflict,
    "consult_multi": consult_multi,
    "consult_animal": consult_animal,
    "consult_cell": consult_cell,
    "consult_lab": consult_lab,
    "consult_distractor": consult_distractor,
    "consult_effect_missing": consult_effect_missing,
    "consult_two_one_side": consult_two_one_side,
    "consult_general_none": consult_general_none,
    "consult_mismatch": consult_mismatch,
    "consult_nodiff": consult_nodiff,
    "consult_worse": consult_worse,
    "consult_coingredient": consult_coingredient,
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
    "comb_launch_pair": comb_launch_pair,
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
    "note_paper": note_paper,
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
    # r4: 질문 이해 480건 안에서 재배분(범위 밖 · other 늘림, 후보 밖 되묻기 · 인사+질문 추가)
    "uq_info": 40, "uq_regulation_country": 50, "uq_combination": 40, "uq_concentration": 50,
    "uq_recent": 40, "uq_note": 40, "uq_other": 60, "uq_clarify_ingredient": 50,
    "uq_out_of_scope": 75, "uq_clarify_nomatch": 20, "uq_greet_info": 15,
    # 성분 상담 240 = 전부 144 · 일부 60 · 미루기 36
    # (r4 수정: 논문 1건 20 → 14, 같은 효능 여러 건 60 → 54, 시험 대상 없는 논문 consult_lab 12.
    #  인용 3개 이상 30% 하한(multi_cite_shortfall)을 지키려고 consult_multi를 덜 줄임)
    # v3(12/31 사용자): 240 유지. 차이 없음 +20 · 나빠짐 +14 · 함께 든 성분 +12를 넣고
    # 일반 −12 · 동물 −6 · 세포 −6 · 실험실 −4 · 근거 없음 −6 · 다른 성분 자료 −6 · 기본 −2 ·
    # 방해 −2 · 효능 없음 −2. 여러 인용 54는 그대로(인용 3개 이상 30% 하한)
    "consult_ok": 12, "consult_general": 28, "consult_conflict": 20, "consult_distractor": 12,
    "consult_multi": 54, "consult_lab": 8,
    "consult_animal": 6, "consult_cell": 6, "consult_effect_missing": 14,
    "consult_two_one_side": 10, "consult_general_none": 12, "consult_mismatch": 12,
    "consult_nodiff": 20, "consult_worse": 14, "consult_coingredient": 12,
    # 조합 설명 200(+ '출시 전' 짝 PAIR_PLAN 40건 = 240)
    "comb_caution_reason": 20, "comb_conflict": 15, "comb_synergy": 15, "comb_norule": 15,
    "comb_verify": 10, "comb_injection": 14, "comb_ok": 15,
    "comb_reason_missing": 20, "comb_partial_reg_only": 20, "comb_two_countries": 20,
    "comb_mismatch": 12, "comb_other_combo": 24,
    # 실험 노트 240(note_paper: 질문이 논문도 적어 달라고 함)
    "note_measured": 22, "note_measured_conflict": 18, "note_no_measured": 22,
    "note_restricted": 16, "note_prohibited": 12, "note_experiment_c": 19, "note_injection": 15,
    "note_paper": 20,
    "note_partial_no_reg": 22, "note_partial_no_reg_conflict": 18, "note_partial_one_reg": 20,
    "note_insufficient": 18, "note_mismatch": 18,
}  # fmt: skip
# r4 '출시 전' 짝(한 일에서 두 레코드, 같은 분할). 조합 설명이 학습 216 · 테스트 24가 되게
PAIR_BEHAVIOR = "comb_launch_pair"
PAIR_PLAN = {"train": 18, "test": 2}

DEFER = "통째로 미루기(관련 근거 없음)"
MISMATCH = "통째로 미루기(다른 성분·조합·실험 근거)"
PARTIAL = "일부만 답하기(못 받은 것 밝힘)"
# 못 받은 것을 밝히는 문장(일부만 답하기). 실험 노트의 "실측 결과 미제공"은 따로 센다
MISSING_RE = re.compile(
    r"받지 못했|받지 못함|이유는 받은 자료에 없|같은 결과가 나오는지는 받은 자료에 없|"
    r"같은지는 받은 자료에 없|효과에 대한 연구는 받은 자료에 없|"
    r"질문한 \S+(?: \S+)? 결과는 받은 자료에 없"  # 3차 7판: 분류 ≠ 질문 갈래 나(Codex S68)
)
TYPES: dict[str, tuple[str, ...]] = {
    "uq_out_of_scope": ("범위 밖 질문(out_of_scope)",),
    "uq_clarify_ingredient": ("되묻기",),
    "uq_clarify_nomatch": ("되묻기", "후보에 맞는 성분 없음"),
    "uq_greet_info": ("질문 이해 일반", "인사 · 감정 + 성분 질문"),
    "comb_launch_pair": ("근거 있어 답하기", "조합·규제 나눠 쓰기", "'출시 전' 짝"),
    "note_paper": ("근거 있어 답하기", "노트 참고 논문"),
    "consult_ok": ("근거 있어 답하기",),
    "consult_general": ("근거 있어 답하기", "일반 성분 상담"),
    "consult_conflict": ("근거 있어 답하기", "연구 결과 엇갈림"),
    "consult_multi": ("근거 있어 답하기", "같은 효능 연구 여러 건"),
    "consult_effect_missing": ("근거 있어 답하기", "물은 효능의 논문 없음"),
    "consult_animal": ("근거 있어 답하기", "사람·동물·세포 구분"),
    "consult_cell": ("근거 있어 답하기", "사람·동물·세포 구분"),
    "consult_lab": ("근거 있어 답하기", "논문에 시험 대상 없음"),
    "consult_distractor": ("근거 있어 답하기", "관계없는 근거 섞임"),
    "consult_two_one_side": ("근거 있어 답하기", "두 성분 중 한쪽만 받음", "일반 성분 상담"),
    "consult_general_none": (DEFER, "일반 성분 상담"),
    "consult_mismatch": (MISMATCH,),
    "consult_nodiff": ("근거 있어 답하기", "차이 없음 1건"),
    "consult_worse": ("근거 있어 답하기", "나빠짐 1건"),
    "consult_coingredient": ("근거 있어 답하기", "함께 든 성분"),
    "consult_class_diff": ("근거 있어 답하기", "분류와 질문 주제가 다름"),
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
    if draft.task != UNDERSTAND:  # r4: 논문 · 성분 소개 근거의 생성 정보(검사 · 보고용)
        cited = set(order)
        record["meta"]["papers"] = [
            {"fact_id": f["fact_id"], **{k: v for k, v in f["_paper"].items() if k != "role"},
             "role": "target" if f["fact_id"] in cited else "distractor"}
            for f in draft.facts or [] if "_paper" in f
        ]  # fmt: skip
        record["meta"]["profiles"] = [
            {"fact_id": f["fact_id"], **f["_profile"]} for f in draft.facts or [] if "_profile" in f
        ]
    record["meta"].update(draft.extra)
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


RESERVED_PATH = CODE_DIR.parent / "outputs/sllm/probe/probe-v0.2/reserved.json"


def reserved_tokens(path: Path = RESERVED_PATH) -> set[str]:
    """probe-v0.2에서 고른 실제 성분 · 논문 · 원천 기록 ID(reserved.json. ID만 들어 있음)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(x) for k in ("ingredient_ids", "paper_ids", "source_record_ids") for x in data[k]}


def leak_tokens(reserved: set[str] | None = None) -> set[str]:
    """학습 데이터에 나오면 안 되는 문자열: base-set · v0.1 test 성분 · probe 성분
    (+ r4: probe-v0.2 reserved.json의 ID와 probe-v0.2 가상 성분 이름 · ID)."""
    from sllm import probe_set

    held = v01_test_holdout()
    tokens = set(td.base_set_tokens())
    tokens |= set(held["ingredient_ids"]) | set(held["ingredient_names"])
    tokens |= {name for name, _iid, _p in probe_set.ING.values()}
    if reserved is not None:  # r4: probe-v0.2 가상 성분 이름 · ID도 쓰지 않는다
        from sllm import probe_set_v2

        tokens |= {x for i in probe_set_v2.INGREDIENTS for x in (i.name, i.ingredient_id)}
    return tokens | (reserved or set())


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


def check_uq_ids(record: dict[str, Any]) -> list[str]:
    """r4: 질문 이해 정답의 ingredient_ids는 맥락의 후보 · 직전 성분 ID만."""
    if record["task"] != UNDERSTAND:
        return []
    ctx = record["meta"]["context"] or {}
    allowed = {i["ingredient_id"] for k in ("ingredient_candidates", "recent_ingredients")
               for i in ctx.get(k, [])}  # fmt: skip
    ids = json.loads(record["messages"][-1]["content"]).get("ingredient_ids") or []
    bad = [i for i in ids if i not in allowed]
    return [f"{record['id']}: 후보 · 직전 성분에 없는 ID {bad}"] if bad else []


_DENIED = re.compile(rf"(\S+)의 ({'|'.join(EFFECTS)}) 효과에 대한 연구는 받은 자료에 없")


def check_papers(record: dict[str, Any]) -> list[str]:
    """r4 논문 · 성분 소개 검사(meta와 근거 글을 따로 맞춰 본다, Codex S45).

    - meta(모양 · 성분 · 대상 · 효능 · 차이 없음 · 숫자 칸)가 근거 글과 같은지
      (gold_checks_v23으로 읽음)
    - 인용한 논문의 숫자 칸(농도 · 대상 수 · 기간 · 결과값 · p값)이 그 근거를 인용한 문장에 그대로
    - 관련 논문(질문 성분 · 같은 효능, 효능을 안 물었으면 전부)은 인용,
      관련 논문이 있는데 "없어요" 금지
    - 질문 성분의 소개(효능 있음)는 인용, 이름만 있는 소개는 인용하지 않음
    - 조합 설명은 논문을 인용하지 않음. 노트는 '참고 논문' 칸(+ 출처 칸)에만
    """
    if record["task"] == UNDERSTAND:
        return []
    rid, meta = record["id"], record["meta"]
    answer = record["messages"][-1]["content"]
    values = {f["fact_id"]: f["value"] for f in (meta["facts"] or {}).get("items", [])}
    cited = set(meta["expected"]["used_fact_ids"])
    problems = []
    units = checks.units(answer)
    for p in meta.get("papers", []):
        fid, value = p["fact_id"], values[p["fact_id"]]
        got = (checks.paper_shape(value), checks.paper_name(value), checks.paper_subject(value),
               checks.paper_no_diff(value))  # fmt: skip
        if got != (p["shape"], p["name"], p["subject"], p["direction"] == "차이 없음"):
            problems.append(f"{rid}: 논문 {fid} meta와 근거 글이 다름 {got}")
        if checks.paper_class(value) not in (None, tuple(p["effects"])):
            problems.append(f"{rid}: 논문 {fid} 효능 분류가 meta와 다름")
        if p["shape"] == "C" and checks.c_direction(value) not in (None, p["direction"]):
            problems.append(f"{rid}: 논문 {fid} 결과 방향 칸이 meta와 다름")
        for role in p["roles"]:
            if not re.search(role["fact"], value):
                problems.append(f"{rid}: 논문 {fid} {role['role']} 칸이 근거 글에 없음")
        if fid not in cited:
            continue
        texts = [x for label, x in units if f"[{fid}]" in x and label != "출처"]
        for role in p["roles"]:
            # p값은 괄호 안 비교 문장에 함께 들어갈 수 있어 괄호를 빼고 본다
            need = role["answer"].strip("()") if role["role"] == "p값" else role["answer"]
            if not any(need in x for x in texts):
                problems.append(
                    f"{rid}: 논문 {fid}의 {role['role']} '{role['answer']}'가 정답에 없음"
                )
        if record["task"] == "combination_explain":
            problems.append(f"{rid}: 조합 설명이 논문 {fid}를 인용함(판정 근거 아님)")
        if record["task"] == "experiment_note":
            labels = {label for label, x in units if f"[{fid}]" in x}
            if not labels <= {"참고 논문", "출처"} or "참고 논문" not in labels:
                problems.append(f"{rid}: 노트가 논문 {fid}를 '참고 논문' 칸 밖에 씀 {labels}")
    if record["task"] == "ingredient_consult" and answer_mode(record) != "통째로 미루기":
        asked = set(meta.get("asked_ingredient_ids", []))
        effect = meta.get("asked_effect")
        for p in meta.get("papers", []):
            relevant = p["ingredient_id"] in asked and (effect is None or effect in p["effects"])
            if relevant and p["fact_id"] not in cited:
                problems.append(f"{rid}: 관련 논문 {p['fact_id']}를 인용하지 않음")
            if not relevant and p["fact_id"] in cited:
                problems.append(f"{rid}: 관련 없는 논문 {p['fact_id']}를 인용함")
        for name, eff in _DENIED.findall(answer):
            if any(p["name"] == name and eff in p["effects"] and p["ingredient_id"] in asked
                   for p in meta.get("papers", [])):  # fmt: skip
                problems.append(f"{rid}: 관련 논문이 있는데 '{name} {eff}' 연구가 없다고 씀")
        for f in meta.get("profiles", []):
            if f["ingredient_id"] not in asked:
                continue
            want = bool(f["effects"])
            if meta.get("plan_version") and effect is not None:
                # 3차 7판 13절 6번: 물은 효과와 관계없는 소개는 인용하지 않는다(effect_missing은
                # 소개가 답의 중심이라 인용). r4까지의 레코드는 예전 규칙 그대로 본다.
                want = want and (effect in f["effects"]
                                 or record["behavior"] == "consult_effect_missing")  # fmt: skip
            if want != (f["fact_id"] in cited):
                problems.append(f"{rid}: 성분 소개 {f['fact_id']} 인용이 규칙과 다름")
    return problems


HUMAN_NOTE = "사람 피부에서도 같은"


def check_papers_v3(record: dict[str, Any]) -> list[str]:
    """v3 메타데이터 검사(gold_checks_v24는 답과 근거 글만 본다).

    - '연구마다'는 정답이 인용한 목표 논문이 2건 이상일 때만(연구 수는 meta로)
    - 결과 방향 칸이 없는 나빠짐 카드: '반대 방향' · 긍정 말 금지(방향을 스스로 추론하지 않음)
    - 사람 결과 안내: 성분 상담에서 인용한 목표 논문이 모두 동물 · 세포일 때만, 그때는 꼭
    - 함께 든 성분 설명 문장: 스위치(literature_v3.CO_EXPLAIN)가 꺼져 있으면 없어야 함"""
    if record["task"] == UNDERSTAND:
        return []
    rid, meta = record["id"], record["meta"]
    answer = record["messages"][-1]["content"]
    cited = set(meta["expected"]["used_fact_ids"])
    targets = [p for p in meta.get("papers", []) if p["fact_id"] in cited]
    problems = []
    if "연구마다" in answer and len(targets) < 2:
        problems.append(f"{rid}: 목표 논문 {len(targets)}건인데 '연구마다'를 씀")
    for unit_label, text in checks.units(answer):
        del unit_label
        for p in targets:
            c3 = p.get("c3") or {}
            if (
                f"[{p['fact_id']}]" not in text
                or p["direction"] != "나빠짐"
                or c3.get("with_field")
            ):
                continue
            if "반대 방향" in text or checks.POSITIVE.search(text):
                problems.append(f"{rid}: 칸 없는 나빠짐 카드에 방향 해석 · 긍정 말 {text[:30]}…")
    if record["task"] == "ingredient_consult" and answer_mode(record) != "통째로 미루기":
        subjects = {p["subject"] for p in targets}
        need = bool(targets) and subjects <= {"동물", "세포"}
        if need != (HUMAN_NOTE in answer):
            problems.append(f"{rid}: 사람 결과 안내가 규칙과 다름(필요 {need})")
    if not lit3.CO_EXPLAIN and lit3.CO_EXPLAIN_SENTENCE in answer:
        problems.append(f"{rid}: 꺼 둔 함께 든 성분 설명 문장이 있음")
    return problems


PAIR_CAVEATS = frozenset({"허용이라는 뜻은 아니에요.", "허용이라는 뜻은 아닙니다.",
                          "두 성분 모두 허용이라는 뜻은 아니에요.",
                          "두 성분 모두 허용이라는 뜻은 아닙니다."})  # fmt: skip


def _pair_rest(answer: str, fid: str | None) -> tuple[Counter, int]:
    """짝 비교용: 바뀐 근거 [fid]를 인용한 문장 수와, 그 문장 · 주의 문장을 뺀 나머지 문장."""
    units = [x for _l, x in checks.units(answer)]
    hit = sum(f"[{fid}]" in x for x in units)
    rest = Counter(x for x in units if f"[{fid}]" not in x and x not in PAIR_CAVEATS)
    return rest, hit


def check_pairs(records: list[dict[str, Any]]) -> list[str]:
    """r4 '출시 전' 짝: 두 레코드 · 같은 분할 · 같은 질문, 근거 글은 판정 하나만 다르고
    (확인 필요 ↔ 다른 판정), 정답은 그 판정 문장과 '출시 전' 문장만 다르다."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        if "pair_id" in r["meta"]:
            groups.setdefault(r["meta"]["pair_id"], []).append(r)
    problems = []
    for pid, rs in groups.items():
        if len(rs) != 2 or rs[0]["split"] != rs[1]["split"]:
            problems.append(f"{pid}: 짝이 두 레코드 · 같은 분할이 아님")
            continue
        a, b = sorted(rs, key=lambda r: r["meta"]["pair_side"] != "확인 필요")
        fa = (a["meta"]["facts"] or {}).get("items", [])
        fb = (b["meta"]["facts"] or {}).get("items", [])
        diff = [(x, y) for x, y in zip(fa, fb, strict=False) if x != y]
        ok = (a["meta"]["question"] == b["meta"]["question"] and len(fa) == len(fb)
              and len(diff) == 1
              and diff[0][0]["value"].replace("확인 필요", b["meta"]["pair_side"])
              == diff[0][1]["value"])  # fmt: skip
        if not ok:
            problems.append(f"{pid}: 근거가 판정 하나만 다르지 않음")
        ans_a, ans_b = a["messages"][-1]["content"], b["messages"][-1]["content"]
        if not ans_a.rstrip().endswith(LAUNCH_NOTE) or LAUNCH_NOTE in ans_b:
            problems.append(f"{pid}: '출시 전' 문장이 '확인 필요' 쪽에만 있지 않음")
        # 판정 순서 규칙(금지 → 제한 → 확인 필요 · 목록 없음 → 허용) 때문에 바뀐 판정 문장의
        # 자리는 옮겨질 수 있고, '목록 없음' · '금지' 쪽에는 그 판정의 주의 문장이 붙을 수 있다.
        # 그래서 바뀐 근거를 인용한 문장 하나(양쪽 각각)와 주의 문장만 빼고 나머지가 같아야 한다.
        fid = diff[0][0]["fact_id"] if len(diff) == 1 else None
        rest_a, hit_a = _pair_rest(ans_a.replace(LAUNCH_NOTE, ""), fid)
        rest_b, hit_b = _pair_rest(ans_b, fid)
        if hit_a != 1 or hit_b != 1 or rest_a != rest_b:
            problems.append(f"{pid}: 정답이 판정 문장 하나와 '출시 전' 문장 말고도 다름")
        cited_b = set(b["meta"]["expected"]["used_fact_ids"])
        if any("확인 필요" in checks.fact_verdicts(f["value"]) for f in fb
               if f["fact_id"] in cited_b and f["kind"] in checks.VERDICT_KINDS):  # fmt: skip
            problems.append(f"{pid}: '확인 필요'가 없어야 할 쪽에 인용한 '확인 필요'가 남음")
    return problems


def check_dataset(records: list[dict[str, Any]], pools: dict[str, td.SplitPool],
                  reserved: set[str] | None = None) -> list[str]:  # fmt: skip
    problems = []
    names = {i.ingredient_id: i.name for p in pools.values() for i in p.ingredients}
    seen: dict[tuple[str, str], str] = {}
    template_split = {
        tid: s for s, p in pools.items() for g in p.templates.values() for tid, _ in g
    }
    ing_split = {i.ingredient_id: s for s, p in pools.items() for i in p.ingredients}
    held_templates = set(v01_test_holdout()["templates"])
    banned = leak_tokens(reserved)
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
        problems += check_uq_ids(r)
        problems += check_papers(r)
        problems += check_papers_v3(r)
    return problems + check_pairs(records)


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
    }  # v3: 원문은 review_40.md(표본 전체)로 쓴다
    for name, text in payloads.items():
        data = text.encode("utf-8")
        with (out / name).open("xb") as file:
            file.write(data)
        files[name] = hashlib.sha256(data).hexdigest()
    manifest = {
        "data_version": DATA_VERSION,
        "purpose": (
            f"3차 학습 데이터 모양 확인용 표본 {len(records)}건(학습에 쓰지 않음). "
            "전체 생성 아님. 사용자 확인에서 멈춤(12/31)."
        ),
        "seed": seed,
        "prompt_version": PROMPT_VERSION,
        "contract": CONTRACT,
        "checks_version": checks.CHECKS_VERSION,
        "literature_v3": {"rates": lit3.RATES, "co_explain": lit3.CO_EXPLAIN},
        "shape_target": SHAPE_TARGET,
        "subject_target": {str(k): v for k, v in SUBJECT_TARGET.items()},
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

FULL_VERSION = "synth-v0.3"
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


def full_pools(rng: random.Random, seed: int = SEED) -> dict[str, td.SplitPool]:
    """assign_splits 그대로 나눈 뒤 valid 몫을 train에 합친다(요청은 학습 · 테스트 둘)."""
    pools = assign_splits(rng, seed)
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
# 두 방식이 다 나옴. v3: 새 유형은 대상이 동물 · 세포면 사람 결과 안내가 붙어 일부만 답하기
# (목표 대상 비율 사람 50 · 동물 20 · 세포 20 · 비어 있음 10 → 전부 약 60%)
MIXED_SPLIT = {
    "consult_general": {"전부 답하기": 21, "일부만 답하기": 7},
    "consult_nodiff": {"전부 답하기": 12, "일부만 답하기": 8},
    "consult_worse": {"전부 답하기": 8, "일부만 답하기": 6},
    "consult_coingredient": {"전부 답하기": 8, "일부만 답하기": 4},
}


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


def count_shapes(record: dict[str, Any]) -> None:
    """저장한 레코드의 논문 모양을 센다(분할 · 실제 역할마다. pick_shape가 쓴다)."""
    if _SHAPES is None:
        return
    for p in record["meta"].get("papers", []):
        _SHAPES.setdefault(f"{record['split']}/{p['role']}", Counter())[p["shape"]] += 1


def build_full(seed: int = SEED, plan: dict[str, int] | None = None,
               pairs: dict[str, int] | None = None):  # fmt: skip
    """학습 · 테스트를 만든다. 일마다 정한 답 방식이 나올 때까지 다시 뽑는다.
    판정 균형 · 논문 모양 균형은 분할마다 따로 센다. 같은 입력은 두 분할을 통틀어 한 번.
    r4: '출시 전' 짝(PAIR_PLAN)은 한 일에서 두 레코드를 같은 분할에 넣는다."""
    global _BALANCER, _PAD, _SHAPES, _SPLIT_NOW, _SUBJECTS_USED
    rng = random.Random(seed)
    pools = full_pools(rng, seed)
    counts = split_counts(plan or FULL_PLAN)
    pairs = PAIR_PLAN if pairs is None else pairs
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    _SHAPES = {}
    try:
        for split in FULL_SPLITS:
            _BALANCER, _SPLIT_NOW = VerdictBalancer(), split
            _SUBJECTS_USED = Counter()
            jobs = [job for job, n in counts[split].items() for _ in range(n)]
            jobs += [(PAIR_BEHAVIOR, "전부 답하기")] * pairs.get(split, 0)
            rng.shuffle(jobs)
            pads = pad_plan(rng, jobs)
            number = 0
            for k, (behavior, mode) in enumerate(jobs):
                _PAD = pads[k]
                for _attempt in range(200):
                    draft = MAKERS[behavior](rng, pools[split])
                    drafts = [draft] + ([draft.twin] if draft.twin else [])
                    made = [to_record(d, split, number + i + 1, FULL_VERSION)
                            for i, d in enumerate(drafts)]  # fmt: skip
                    keys = [(r["task"], r["messages"][1]["content"]) for r in made]
                    if (
                        not set(keys) & seen
                        and len(set(keys)) == len(keys)
                        and all(mode is None or answer_mode(r) == mode for r in made)
                    ):
                        break
                else:  # 중복을 허용하거나 분할 사이에 성분을 옮기지 않고 멈춘다
                    raise RuntimeError(f"{split} {behavior}: 서로 다른 입력을 만들지 못했습니다")
                seen.update(keys)
                for r in made:
                    count_shapes(r)
                records += made
                number += len(made)
    finally:
        _BALANCER, _PAD, _SHAPES, _SUBJECTS_USED = None, None, None, None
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


SPLIT_KO = {"train": "학습", "test": "테스트"}
SUBJECT_ORDER = ("사람", "동물", "세포")
SUBJECT_ROWS = (*SUBJECT_ORDER, None)  # r4 수정: None = 시험 대상 없음(B 영어만)


def subject_label(subject: str | None) -> str:
    return "대상 없음" if subject is None else subject


SOHEE_CHECK = (
    "소희님 확인 필요: backend/app/ai/workflows/ingredient_consult.py의 INTENT_MAP이 'other'와 "
    "'ingredient_info'를 모두 'recommendation'으로 보냄. "
    "r4는 용기 · 가격 · 마케팅 같은 기획 이야기를 "
    "other로 학습하므로, other가 추천 흐름으로 가도 되는지 확인이 필요함(이 작업에서 고치지 않음).",
    "소희님 확인 필요(r4 수정): 인사 · 감정 표현만 있는 말('안녕하세요', '고마워요')은 "
    "질문 이해에서 "
    "out_of_scope로 둔다. 그때 사용자에게 보여 줄 응답 문구(예: 인사를 받고 무엇을 도울지 묻는 "
    "말)는 Orchestrator 쪽에서 정해야 함(이 작업에서 정하지 않음).",
)


def paper_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """생성 task 레코드의 논문 근거(meta.papers)를 분할 · task와 함께 편다."""
    return [{**x, "split": r["split"], "task": r["task"]}
            for r in records for x in r["meta"].get("papers", [])]  # fmt: skip


def shape_tables(records: list[dict[str, Any]]) -> list[str]:
    """논문 근거 모양별 건수: 분할 × 역할(목표 · 방해), 시험 대상 × 모양, task × 모양."""
    rows = paper_rows(records)
    c = Counter((x["split"], x["role"], x["shape"]) for x in rows)
    head = [f"{SPLIT_KO[s]} {'목표' if role == 'target' else '방해'}"
            for s in FULL_SPLITS for role in ("target", "distractor")]  # fmt: skip
    out = ["목표 = 정답이 인용한 논문, 방해 = 근거에 있지만 인용하지 않은 논문.", ""]
    out += _table(["모양", *head, "합계"],
                  [[f"{shape} ({SHAPE_KO[shape]})",
                    *[c[(s, role, shape)] for s in FULL_SPLITS
                      for role in ("target", "distractor")],
                    sum(v for k, v in c.items() if k[2] == shape)]
                   for shape in lit.SHAPES])  # fmt: skip
    for s in FULL_SPLITS:
        part = [x for x in rows if x["split"] == s]
        by = Counter((x["subject"], x["shape"]) for x in part)
        out += [f"### {SPLIT_KO[s]}: 시험 대상 × 모양", ""]
        out += _table(["시험 대상", *lit.SHAPES, "합계"],
                      [[subject_label(subj), *[by[(subj, sh)] for sh in lit.SHAPES],
                        sum(by[(subj, sh)] for sh in lit.SHAPES)]
                       for subj in SUBJECT_ROWS])  # fmt: skip
        by = Counter((x["task"], x["shape"]) for x in part)
        out += [f"### {SPLIT_KO[s]}: task × 모양", ""]
        out += _table(["task", *lit.SHAPES],
                      [[TASK_KO[t], *[by[(t, sh)] for sh in lit.SHAPES]]
                       for t in GENERATIVE_TASKS])  # fmt: skip
        tids = Counter(x["template"] for x in part if x["shape"] == "B")
        out += [f"B 모양 영어 틀 {len(tids)}개 사용(전체 {len(lit.EN_TEMPLATES)}개), "
                f"틀당 최소 {min(tids.values(), default=0)} · "
                f"최대 {max(tids.values(), default=0)}건.",
                ""]  # fmt: skip
    return out


SHAPE_KO = {"A": "한국어 한 줄", "B": "영어 원문", "C": "한국어 정리 칸"}
KIND_KO = {"standard": "새 효능 · 기존 모양", **lit.TAG_KO}
NEW_EFFECTS = ("항산화", "미백", "주름", "장벽", "피지")


def en_template_tables(records: list[dict[str, Any]]) -> list[str]:
    """새 영어 틀(r4 수정)의 종류별 · 효능별 틀 수와 논문 건수(분할 × 역할)."""
    tpl = {t.tid: t for t in lit.EN_TEMPLATES}
    rows = [x for x in paper_rows(records) if x["shape"] == "B"]
    cols = [(s, role) for s in FULL_SPLITS for role in ("target", "distractor")]
    head = [f"{SPLIT_KO[s]} {'목표' if role == 'target' else '방해'}" for s, role in cols]
    new = [t for t in lit.NEW_TEMPLATES]
    out = [f"새 영어 틀 {len(new)}개(전체 {len(lit.EN_TEMPLATES)}개). "
           "모양은 문장에서 자동으로 읽는다(literature_v2.template_tags). "
           "한 틀이 여러 모양일 수 있어 '주 모양'(우선순위: 대상 없음 → "
           "추측 → 약어 → 조건 없음 → p값 없음)으로 한 번씩 세고, '모양이 들어간 틀'은 겹쳐 센다. "
           "건수는 B 모양 논문 근거 수.", ""]  # fmt: skip
    kinds = ["standard", *lit.KIND_ORDER]
    c = Counter((x["split"], x["role"], lit.template_kind(tpl[x["template"]])) for x in rows
                if x["template"] in lit.NEW_TIDS)  # fmt: skip
    n_kind = Counter(lit.template_kind(t) for t in new)
    out += ["### 새 영어 틀: 주 모양별", ""]
    out += _table(["주 모양", "틀 수", *head, "합계"],
                  [[KIND_KO[k], n_kind[k], *[c[(s, role, k)] for s, role in cols],
                    sum(c[(s, role, k)] for s, role in cols)] for k in kinds])  # fmt: skip
    ct: Counter[tuple[str, str, str]] = Counter()
    for x in rows:
        for tag in lit.template_tags(tpl[x["template"]]):
            ct[(x["split"], x["role"], tag)] += 1
    n_tag = Counter(tag for t in lit.EN_TEMPLATES for tag in lit.template_tags(t))
    n_tag_new = Counter(tag for t in new for tag in lit.template_tags(t))
    out += ["### 모양이 들어간 틀(겹쳐 셈, 기존 틀 포함)", ""]
    out += _table(["모양", "새 틀 수", "전체 틀 수", *head],
                  [[lit.TAG_KO[k], n_tag_new[k], n_tag[k], *[ct[(s, role, k)] for s, role in cols]]
                   for k in lit.KIND_ORDER])  # fmt: skip
    every = paper_rows(records)
    ce = Counter((x["split"], x["role"], x["effect"]) for x in every)
    n_eff = Counter(t.effect for t in lit.EN_TEMPLATES if t.effect)
    out += ["### 효능별: 영어 틀 수와 논문 근거 수(A · B · C 모두)", "",
            "영어 틀 수에는 효능마다 쓰는 '차이 없음' 틀 6개가 빠져 있다.", ""]  # fmt: skip
    out += _table(["효능", "영어 틀 수", *head, "합계"],
                  [[e + (" (새)" if e in NEW_EFFECTS else ""), n_eff[e],
                    *[ce[(s, role, e)] for s, role in cols],
                    sum(ce[(s, role, e)] for s, role in cols)] for e in EFFECTS])  # fmt: skip
    # 성분 상담에서 물은 효능과 관련성 판정(Codex S47 6)
    rel: Counter[tuple[str, str, str]] = Counter()
    for r in records:
        m = r["meta"]
        effect = m.get("asked_effect")
        if r["task"] != "ingredient_consult" or not effect:
            continue
        rel[(r["split"], effect, "물음")] += 1
        asked = set(m.get("asked_ingredient_ids", []))
        for x in m.get("papers", []):
            if x["ingredient_id"] in asked and x["effect"] == effect:
                rel[(r["split"], effect, "관련 · 인용")] += x["role"] == "target"
            elif x["ingredient_id"] in asked:
                rel[(r["split"], effect, "같은 성분 다른 효능 · 인용 안 함")] += 1
    names = ("물음", "관련 · 인용", "같은 성분 다른 효능 · 인용 안 함")
    out += ["### 성분 상담: 물은 효능별 건수와 관련성 판정", "",
            "물음 = 그 효능을 물은 상담 수, 관련 · 인용 = 물은 성분 · 같은 효능 논문을 인용한 수, "
            "같은 성분 다른 효능 = 물은 성분이지만 효능이 달라 인용하지 않은 논문 수.",
            ""]  # fmt: skip
    out += _table(["효능", *[f"{SPLIT_KO[s]} {n}" for s in FULL_SPLITS for n in names]],
                  [[e, *[rel[(s, e, n)] for s in FULL_SPLITS for n in names]]
                   for e in EFFECTS])  # fmt: skip
    return out


def consult_cases(rs: list[dict[str, Any]]) -> dict[str, int]:
    """성분 상담 경우별 건수(한 건이 여러 경우에 들 수 있음)."""
    out: Counter[str] = Counter()
    for r in rs:
        m = r["meta"]
        asked, effect = set(m.get("asked_ingredient_ids", [])), m.get("asked_effect")
        cited = set(m["expected"].get("used_fact_ids", []))
        tp = [x for x in m.get("papers", []) if x["role"] == "target"]
        prof = [f for f in m.get("profiles", []) if f["fact_id"] in cited]
        defer = answer_mode(r) == "통째로 미루기"
        if defer:
            out["통째로 미루기"] += 1
        elif prof and not tp:
            out["소개만 인용"] += 1
        elif tp and not prof:
            out["논문만 인용"] += 1
        elif tp and prof:
            out["소개 + 논문 인용"] += 1
        else:
            out["소개 · 논문 인용 없음(받은 자료에 없어요 등)"] += 1
        if 2 <= len(tp) <= 3:
            out["논문 2~3개 인용"] += 1
        if any(x["ingredient_id"] not in asked for x in m.get("papers", [])):
            out["다른 성분 논문 섞임"] += 1
        if effect and any(x["effect"] == effect for x in tp):
            out["물은 효능과 논문이 맞음"] += 1
        if effect and any(x["ingredient_id"] in asked and x["effect"] != effect
                          for x in m.get("papers", [])):  # fmt: skip
            out["물은 성분 논문이지만 효능이 안 맞음"] += 1
        if any(f["fact_id"] not in cited and not f["effects"] for f in m.get("profiles", [])
               if f["ingredient_id"] in asked):  # fmt: skip
            out["이름만 있는 소개(인용 안 함)"] += 1
        for subj in sorted({x["subject"] for x in tp}, key=SUBJECT_ROWS.index):
            out[f"{subject_label(subj)} 시험 대상 논문 인용"] += 1
        if "효과에 대한 연구는 받은 자료에 없" in r["messages"][-1]["content"]:
            out["'…연구는 받은 자료에 없어요'"] += 1
    return dict(out)


def uq_categories(rs: list[dict[str, Any]]) -> dict[str, int]:
    out: Counter[str] = Counter()
    for r in rs:
        b, tid = r["behavior"], r["template_id"]
        if b == "uq_out_of_scope":
            group = next((g for g in OUT_OF_SCOPE_GROUPS if f"-{g}-" in tid), "기타")
            out[f"범위 밖 · {OOS_KIND.get(group, group)}"] += 1
        elif b == "uq_other":
            kind = (
                "서비스 사용법 · 기획 순서"
                if r["meta"]["question"] in OTHER_SERVICE
                else "기획 이야기(용기 · 가격 · 마케팅 등)"
            )
            out[f"other · {kind}"] += 1
        elif b == "uq_clarify_nomatch":
            out["후보에 없는 성분 → 되묻기"] += 1
        elif b == "uq_greet_info":
            out["인사 · 감정 + 성분 질문 → 성분 정보"] += 1
        elif b == "uq_clarify_ingredient":
            out["후보 여러 개 → 되묻기(기존)"] += 1
    return dict(out)


def r4_sections(records: list[dict[str, Any]]) -> list[str]:
    by = {s: [r for r in records if r["split"] == s] for s in FULL_SPLITS}
    lines = ["## 확인 필요(다른 담당)", "", *[f"- {x}" for x in SOHEE_CHECK], "",
             "## 논문 근거 모양별 건수 (r4)", ""]  # fmt: skip
    lines += shape_tables(records)
    lines += ["## 새 영어 틀 종류별 · 효능별 건수 (r4 수정)", ""]
    lines += en_template_tables(records)
    lines += ["## 성분 상담 경우별 건수 (r4, 한 건이 여러 경우에 들 수 있음)", ""]
    cases = {s: consult_cases([r for r in by[s] if r["task"] == "ingredient_consult"])
             for s in FULL_SPLITS}  # fmt: skip
    keys = list(dict.fromkeys([*cases["train"], *cases["test"]]))
    lines += _table(["경우", "학습", "테스트"],
                    [[k, cases["train"].get(k, 0), cases["test"].get(k, 0)]
                     for k in keys])  # fmt: skip
    lines += ["## 질문 이해 범위 밖 · other 경계 (r4)", "",
              "화장품 기획 이야기지만 5가지 의도에 없음 → other, 화장품과 관계없음 → out_of_scope. "
              "후보가 하나일 때 되묻는 규칙과 범위 밖 질문의 나라 칸은 r3 그대로(미정).",
              ""]  # fmt: skip
    cats = {s: uq_categories(by[s]) for s in FULL_SPLITS}
    keys = sorted({*cats["train"], *cats["test"]})
    lines += _table(["종류", "학습", "테스트"],
                    [[k, cats["train"].get(k, 0), cats["test"].get(k, 0)]
                     for k in keys])  # fmt: skip
    pairs = {s: len({r["meta"]["pair_id"] for r in by[s] if "pair_id" in r["meta"]})
             for s in FULL_SPLITS}  # fmt: skip
    changed = Counter(r["meta"]["pair_changed"] for r in records
                      if r["meta"].get("pair_side") == "확인 필요")  # fmt: skip
    lines += ["## '출시 전' 짝 (r4)", "",
              f"짝 {pairs['train']}쌍(학습) · {pairs['test']}쌍(테스트) = 레코드 "
              f"{2 * sum(pairs.values())}건. 같은 질문 · 같은 근거에서 판정 하나만 "
              "'확인 필요' ↔ 다른 판정. "
              f"바꾼 판정 종류: 규제 {changed['reg']}쌍 · 조합 {changed['combo']}쌍.",
              ""]  # fmt: skip
    lines += ["## 영어 용어 · 동사 표", "",
              f"정답에서 영어 용어는 표로 옮긴다(코드: sllm/literature_v2.py EN_KO_TERMS "
              f"{len(lit.EN_KO_TERMS)}개, 동사 EN_KO_VERBS {len(lit.EN_KO_VERBS)}개). "
              "전체 표는 review_r4.md ⑥에 있다.", ""]  # fmt: skip
    return lines


def _fact_lines(r: dict[str, Any]) -> list[str]:
    noise = set(r["meta"].get("noise_fact_ids", []))
    return [f"- [{f['fact_id']}]{' (덧붙임)' if f['fact_id'] in noise else ''} ({f['kind']}) "
            f"{f['value']}" for f in (r["meta"]["facts"] or {}).get("items", [])]  # fmt: skip


def _review_block(title: str, r: dict[str, Any], note: str = "") -> list[str]:
    lines = [f"### {title} · {r['behavior']} ({r['id']})", "", f"질문: {r['meta']['question']}", ""]
    if note:
        lines += [note, ""]
    if r["task"] == UNDERSTAND:
        ctx = r["meta"].get("context") or {}
        cands = ", ".join(f"{c['name']}({c['ingredient_id']})"
                          for c in ctx.get("ingredient_candidates", []))  # fmt: skip
        lines += [
            f"후보: {cands or '없음'}",
            "",
            "```json",
            r["messages"][-1]["content"],
            "```",
            "",
        ]
        return lines
    lines += ["받은 근거:", "", *(_fact_lines(r) or ["- 없음"]), "", "정답:", "", "```",
              r["messages"][-1]["content"], "```", ""]  # fmt: skip
    return lines


def review_r4(records: list[dict[str, Any]]) -> str:
    """사람 확인용 원문(학습 분할만). 테스트는 넣지 않는다."""
    train = [r for r in records if r["split"] == "train"]
    consult = [r for r in train if r["task"] == "ingredient_consult"]
    lines = [f"# {FULL_VERSION} {FULL_REV} 사람 확인용 원문 (학습 분할만)", "",
             "성분 · 논문 · 출처는 모두 가상이다. 시스템 프롬프트는 뺐다. "
             "(덧붙임)은 질문과 관계없는 근거.",
             ""]  # fmt: skip
    # ① 영어 논문 → 한국어 정답 12건: 틀이 서로 다르고 사람 · 동물 · 세포 4건씩
    lines += ["## ① 영어 논문 → 한국어 정답 12건", ""]
    seen: set[str] = set()
    picked: list[tuple[dict[str, Any], str]] = []
    gen = consult + [r for r in train if r["task"] == "experiment_note"]  # 상담 먼저, 모자라면 노트
    for subj in SUBJECT_ORDER:
        n = 0
        for r in gen:
            if n == 4:
                break
            got = [x["template"] for x in r["meta"].get("papers", []) if x["role"] == "target"
                   and x["shape"] == "B" and x["subject"] == subj
                   and x["template"] not in seen]  # fmt: skip
            if got and all(r is not q for q, _ in picked):
                picked.append((r, got[0]))
                seen.add(got[0])
                n += 1
    for k, (r, tid) in enumerate(picked, 1):
        lines += _review_block(f"①-{k} 틀 {tid}", r)
    # ② 한국어 정리 칸 → 정답 5건
    lines += ["## ② 한국어 정리 칸(C 모양) → 정답 5건", ""]
    got_c = [r for r in consult if any(x["role"] == "target" and x["shape"] == "C"
                                       for x in r["meta"].get("papers", []))]  # fmt: skip
    subj_first = sorted(
        got_c,
        key=lambda r: SUBJECT_ORDER.index(
            next(
                x["subject"]
                for x in r["meta"]["papers"]
                if x["shape"] == "C" and x["role"] == "target"
            )
        ),
    )
    step = max(1, len(subj_first) // 5)
    for k, r in enumerate(subj_first[::step][:5], 1):
        lines += _review_block(f"②-{k}", r)
    # ③ 관련 논문이 없어서 "없어요"
    lines += ["## ③ 관련 논문이 없어서 '없어요'라고 답하는 5건", ""]
    em = [r for r in consult if r["behavior"] == "consult_effect_missing"]
    with_other = [
        r
        for r in em
        if any(
            x["ingredient_id"] in r["meta"]["asked_ingredient_ids"]
            and x["effect"] != r["meta"]["asked_effect"]
            for x in r["meta"].get("papers", [])
        )
    ]
    plain = [r for r in em if r not in with_other]
    rest = [next(r for r in consult if r["behavior"] == b)
            for b in ("consult_two_one_side", "consult_general_none")]  # fmt: skip
    for k, r in enumerate([*with_other[:2], *plain[:1], *rest], 1):
        note = "같은 성분의 다른 효능 논문만 있음(관련 논문 아님)" if r in with_other else ""
        lines += _review_block(f"③-{k}", r, note)
    # ④ 범위 밖 / other 경계 10건
    lines += ["## ④ 범위 밖 / other 경계 10건", ""]
    uq = [r for r in train if r["task"] == UNDERSTAND]
    k = 0
    for group, kind in OOS_KIND.items():
        r = next(
            r for r in uq if r["behavior"] == "uq_out_of_scope" and f"-{group}-" in r["template_id"]
        )
        k += 1
        lines += _review_block(f"④-{k} 범위 밖 · {kind}", r)
    others = [r for r in uq if r["behavior"] == "uq_other"]
    svc = [r for r in others if r["meta"]["question"] in OTHER_SERVICE][:1]
    plan_q: list[dict[str, Any]] = []
    for r in others:
        if r["meta"]["question"] not in OTHER_SERVICE and all(
            r["meta"]["question"] != x["meta"]["question"] for x in plan_q
        ):
            plan_q.append(r)
    for r in [*svc, *plan_q[:3]]:
        k += 1
        lines += _review_block(f"④-{k} other", r)
    # ⑤ '출시 전' 짝 3쌍
    lines += ["## ⑤ '출시 전'이 붙는 짝 · 안 붙는 짝 3쌍", ""]
    pairs: dict[str, list[dict[str, Any]]] = {}
    for r in train:
        if "pair_id" in r["meta"]:
            pairs.setdefault(r["meta"]["pair_id"], []).append(r)
    chosen, kinds = [], Counter()
    for pid, rs in pairs.items():
        kind = rs[0]["meta"]["pair_changed"]
        if kinds[kind] < 2 and len(chosen) < 3:
            chosen.append(pid)
            kinds[kind] += 1
    for k, pid in enumerate(chosen, 1):
        for r in sorted(pairs[pid], key=lambda r: r["meta"]["pair_side"] != "확인 필요"):
            lines += _review_block(f"⑤-{k} {pid} · {r['meta']['pair_side']} 쪽", r)
    lines += ["## ⑥ 영어 용어 · 동사 · 단위 표 전체", "", *lit.term_table_md(), ""]
    lines += review_new_shapes(train)
    return "\n".join(lines)


REVIEW_NEW = (("no_subject", 3), ("no_condition", 2), ("speculation", 3), ("abbrev", 2))
COMPOSITE_FIRST = ("ns5", "sp6")  # 대상 없음 + 추측이 함께 있는 틀(Codex S47 6: 겹치는 사례)


def review_new_shapes(train: list[dict[str, Any]]) -> list[str]:
    """⑦ 새 모양 영어 → 정답 10건(r4 수정, 12/29 사용자). 주 모양별로 틀이 서로 다르게,
    성분 상담 먼저 · 모자라면 실험 노트. 대상 없음은 겹치는 틀(대상 없음 + 추측)을 먼저 고른다."""
    tpl = {t.tid: t for t in lit.EN_TEMPLATES}
    gen = [r for r in train if r["task"] == "ingredient_consult"]
    gen += [r for r in train if r["task"] == "experiment_note"]
    lines = ["## ⑦ 새 모양 영어 논문 → 정답 10건", "",
             "모양은 literature_v2.template_tags가 영어 문장에서 읽은 것. 정답에서 해당 논문을 "
             "인용한 문장을 확인한다.", ""]  # fmt: skip
    seen_r: set[str] = set()
    seen_t: set[str] = set()
    k = 0
    for kind, need in REVIEW_NEW:
        found: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for r in gen:
            for x in r["meta"].get("papers", []):
                ok = (x["role"] == "target" and x["shape"] == "B" and x["template"] in lit.NEW_TIDS
                      and lit.template_kind(tpl[x["template"]]) == kind
                      and x["template"] not in seen_t and r["id"] not in seen_r)  # fmt: skip
                if ok:
                    found.append((r, x))
        found.sort(key=lambda rx: rx[1]["template"] not in COMPOSITE_FIRST)
        for r, x in found:
            if need == 0:
                break
            if x["template"] in seen_t or r["id"] in seen_r:
                continue
            seen_t.add(x["template"])
            seen_r.add(r["id"])
            need -= 1
            k += 1
            tags = " · ".join(lit.TAG_KO[t] for t in lit.template_tags(tpl[x["template"]]))
            note = f"새 모양: {tags} (틀 {x['template']}, 근거 [{x['fact_id']}])"
            lines += _review_block(f"⑦-{k} {lit.TAG_KO[kind]}", r, note)
    return lines


def full_report(records, results, lengths, overlap, elapsed: float) -> str:
    """건수 · 길이 · 검사. 테스트는 숫자만 넣는다(원문 · 질문 · id 목록 없음)."""
    by = {s: [r for r in records if r["split"] == s] for s in FULL_SPLITS}
    train = by["train"]
    lines = [
        f"# {FULL_VERSION} 전체 생성 보고 ({FULL_REV})",
        "",
        "## 임시 결정 (12/29 사용자, 팀 확정 전)",
        "",
        *[f"- {x}" for x in TEMP_DECISIONS],
        "",
        "## 개요",
        "",
        "학습 절차용 합성 데이터다. 성분 · 근거 · 출처 번호는 모두 가상이다. "
        "테스트는 숫자만 적고 원문은 넣지 않았다.",
        f"정답 규칙 {FULL_REV}. 생성 시간 {elapsed:.1f}초. 프롬프트 {PROMPT_VERSION}. "
        f"검사 {checks.CHECKS_VERSION}. 사람 확인용 원문은 review_r4.md(학습 분할만).",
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
        "계획 건수(분할 · 행동 · 답 방식)는 manifest.json의 split_counts에 있다.",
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
    lines += r4_sections(records)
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
# r4(12/29): 논문 근거 세 모양 · 성분 소개 · 질문 이해 경계 · '출시 전' 짝(2차 데이터)
FULL_REV = "v3"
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
    # r4 수정(12/29 사용자 원문 확인 뒤) — 이번에 새로 정한 것
    "정답의 p값과 ± 값은 그대로 둔다(사용자 결정: 그대로 둘 것).",
    "인사 · 감정 표현만 있는 말은 out_of_scope로 둔다. 보여 줄 응답 문구는 소희님 확인 항목으로 "
    "남긴다(사용자 결정: 그대로 둘 것).",
    "효능은 9개(보습 · 피부결 · 피부 톤 · 진정 + 항산화 · 미백 · 주름 · 장벽 · 피지).",
    "시험 대상이 근거에 없으면 '사람 연구' · '동물 시험' · '세포 시험'을 붙이지 않고 "
    "'논문에는 …라고 적혀 있어요'로 쓴다. "
    "세포 없이 한 화학 · 효소 시험(DPPH · 효소 시험)은 그 시험 "
    "이름까지만 쓰고, 대상을 알 수 없으니 '사람 피부에서도 같은지는 자료에 없어요'도 붙이지 않는다"
    "(Codex S47 (a)).",
    "추측 문장(suggest · may · could · potential)은 '…할 가능성이 있다고 적혀 있어요'로 옮기고 "
    "단정하지 않는다. 결과 문장과 추측이 한 근거에 있으면 결과는 그대로, 추측만 추측으로 쓴다.",
    "성분을 약어로 부른 근거는 약어가 그 문장 안에서 정의된 것만 만들고, 정답에는 한국어 성분명만 "
    "쓴다(Codex S47 (b): 연결이 근거에 보여야 함).",
    "3D 표피 모델은 '세포 시험(3D 표피 모델)'로 쓴다(세포로 만든 모델이라서).",
    "근거에 없는 조건(농도 · 기간 · 대상)을 채우지 않고, 원문의 동사를 바꾸지 않는다(동사 표 "
    "EN_KO_VERBS: given → 투여한, applied → 바른, treated → 처리한, exposure → 노출한).",
    "쉬운 말: vehicle → '유효 성분을 뺀 제형(기제)', randomized vehicle-controlled → "
    "'무작위로 나눠 유효 성분을 뺀 제형과 비교한', significant → '통계적으로 뚜렷한'(원문에 "
    "significant가 있을 때만), rats → '쥐(랫드)', scratch assay → '스크래치 시험', "
    "N women → '여성 N명'.",
    "성분 소개 문장은 \"성분 정보에는 ○○의 효능 분류가 '진정'으로 올라 있어요 [F1].\" 어순으로 "
    "쓴다. 소개의 효능이 물은 효능과 다르면 소개 문장을 답의 맨 뒤에 둔다.",
    "한 답에서 '○○ 쪽 … 에서는'으로 시작하는 문장은 첫 번째 것 하나만 둔다.",
    # r4(12/29) — 2차 데이터에서 새로 정한 것
    "성분 소개(ingredient_profile)는 효능 분류로 올라 있다고만 쓰고 "
    "'효과가 있어요'라고 하지 않는다(사용자 임시 결정). 효능이 있는 소개만 인용하고, 이름만 있는 "
    "소개('성분명')는 인용하지 않는다.",
    "예전 성분 성질 근거(ingredient_property)는 뺐다. 소개 칸으로 이름만 바꾸지 않았다(Codex S45).",
    "논문 근거(literature)는 A 한국어 한 줄 · B 영어 원문 · C 한국어 정리 칸을 분할 · 역할마다 "
    "1/3씩. 시험 대상은 '사람 연구' · '동물 시험' · '세포 시험'으로 밝힌다.",
    "논문의 숫자 · 단위 · 기간을 정답에 그대로 두는 규칙과 역할별 숫자 검사"
    "(농도 · 대상 수 · 기간 · 결과값 · ± · p값)는 이 합성 데이터에만 적용한다. "
    "영어 단위는 정해 둔 표(주 · 일 · 시간 · 명 · 배 · "
    "~세)로 옮긴다.",
    "조합 설명에 섞은 논문은 판정 근거가 아니어서 인용하지 않는다. 실험 노트는 질문이 논문을 "
    "물었을 때만 '참고 논문' 칸에 쓰고 실측 결과 칸에는 쓰지 않는다.",
    "서비스 사용법 · 기획 순서 질문('랩실 화면은 어떻게 써?')도 other로 둔다. "
    "인사 · 감정 표현만 있는 "
    "말은 out_of_scope, 인사 뒤에 성분 질문이 붙으면 그 질문의 뜻(ingredient_info)으로 분류한다.",
    "후보가 하나일 때 되묻는 규칙과 범위 밖 질문의 나라 칸(project 나라)은 r3 그대로(미정).",
    "엇갈린 연구 결론 문장은 '연구마다 결과가 달라서 확정하기 어려워요 [F..][F..].'를 "
    "맨 앞에 쓰고, "
    "이어지는 연구 문장은 같은 말로 시작하지 않게 한다('반면' · '또').",
    "판정이나 근거를 받지 못했다는 안내 문장(정해 둔 문장 모양만)은 근거 번호가 없어도 통과.",
    "other → recommendation 연결(INTENT_MAP)은 소희님 확인 항목으로 남긴다(코드는 고치지 않음).",
    # r2 · r3에서 이어지는 것
    "규제 판정 순서: 한 답(같은 나라) 안에서 금지 → 제한 → 확인 필요 · 목록 없음 → 허용. "
    "확인 필요와 목록 없음은 같은 순위(근거 번호순).",
    "효과 근거가 없을 때: '…효과에 대한 연구는 받은 자료에 없어요'를 맨 앞에 쓰고, "
    "받은 성분 소개(r4. r3까지는 목적 · 배합 범위 · 시제품 기록)는 그 뒤에 쓴다.",
    "효능 분류 칸: A 모양 논문 글에 '사람 연구(효능: 보습). …'처럼, "
    "C 모양은 '효능 분류:' 칸으로 넣는다"
    "(실제 JSON 칸 이름 미정). 분류가 있는 근거만 정답을 '보습 쪽 사람 연구에서는 …'으로 시작한다.",
)


def _studies_in(record: dict[str, Any]) -> int:
    """정답이 인용한 논문 근거 수."""
    return sum(p["role"] == "target" for p in record["meta"].get("papers", []))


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
        "'분류 쪽 … 연구 · 시험'으로 시작하는 문장이 있는 정답": sum(
            bool(re.search(r" 쪽 (?:사람 연구|동물 시험|세포 시험|동물 연구|세포 연구)에서는", a))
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

    studies_cited = _studies_in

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
               reproduce: dict[str, Any] | None = None,
               reserved_sha: str | None = None):  # fmt: skip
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
    payloads[f"review_{FULL_REV}.md"] = review_r4(records)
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
        "purpose": f"sLLM 2차 학습용 합성 데이터({FULL_REV}, 학습 "
        f"{sum(r['split'] == 'train' for r in records):,} · 테스트 "
        f"{sum(r['split'] == 'test' for r in records):,}). "
        "테스트는 열지 않는다. 학습은 하지 않았다.",
        "pair_plan": {"behavior": PAIR_BEHAVIOR, **PAIR_PLAN},
        "paper_shapes": {
            s: {
                f"{role}|{shape}": n
                for (sp, role, shape), n in sorted(
                    Counter(
                        (x["split"], x["role"], x["shape"]) for x in paper_rows(records)
                    ).items()
                )
                if sp == s
            }
            for s in FULL_SPLITS
        },
        "en_templates": len(lit.EN_TEMPLATES),
        "en_templates_new": {
            lit.template_kind(t): sum(
                lit.template_kind(u) == lit.template_kind(t) for u in lit.NEW_TEMPLATES
            )
            for t in lit.NEW_TEMPLATES
        },
        "en_ko_verbs": {en: ko for en, _re, ko, _ko_re in lit.EN_KO_VERBS},
        "en_ko_terms": dict(lit.EN_KO_TERMS),
        "reserved_json_sha256": reserved_sha,
        "sohee_check": list(SOHEE_CHECK),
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


# --- v3 표본 40건 (12/31 사용자 · Codex S64 ⑤: 대표 유형과 검사 표시를 나눈다) -------------

SAMPLE_REV_V3 = "s1"
_SUBJ = "subject"
# (대표 유형, 행동, 정해 둘 값). pair=True면 결과 방향 칸만 다른 짝 2건(같은 rng 상태).
SAMPLE_PLAN_V3: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("차이 없음", "consult_nodiff", {_SUBJ: "사람", "shape": "C", "card": {"field": True}}),
    ("차이 없음", "consult_nodiff",
     {_SUBJ: "사람", "shape": "C", "card": {"field": False, "opener": "result"}}),
    ("차이 없음", "consult_nodiff", {_SUBJ: "동물", "shape": "C", "card": {"field": True}}),
    ("차이 없음", "consult_nodiff", {_SUBJ: "동물", "shape": "A"}),
    ("차이 없음", "consult_nodiff", {_SUBJ: "세포", "shape": "C", "card": {"field": False}}),
    ("차이 없음", "consult_nodiff", {_SUBJ: None, "shape": "C", "card": {"field": True}}),
    ("나빠짐", "consult_worse", {_SUBJ: "사람", "pair": True}),
    ("나빠짐", "consult_worse", {_SUBJ: "동물", "pair": True}),
    ("나빠짐", "consult_worse", {_SUBJ: "세포", "pair": True}),
    ("함께 든 성분", "consult_coingredient", {_SUBJ: "사람", "direction": "좋아짐"}),
    ("함께 든 성분", "consult_coingredient", {_SUBJ: "사람", "direction": "차이 없음"}),
    ("함께 든 성분", "consult_coingredient", {_SUBJ: "동물", "direction": "좋아짐"}),
    ("함께 든 성분", "consult_coingredient",
     {_SUBJ: "사람", "direction": "나빠짐", "card": {"field": True}}),
    ("대상 모양 · 사람", "consult_ok",
     {_SUBJ: "사람", "shape": "C", "card": {"human_form": "full"}}),
    ("대상 모양 · 사람", "consult_ok",
     {_SUBJ: "사람", "shape": "C", "card": {"human_form": "count", "en": True}}),
    ("대상 모양 · 동물", "consult_animal", {"shape": "C"}),
    ("대상 모양 · 동물", "consult_animal", {"shape": "C", "card": {"two": True}}),
    ("대상 모양 · 세포", "consult_cell", {"shape": "C"}),
    ("대상 모양 · 세포", "consult_cell", {"shape": "C", "card": {"two": True}}),
    ("대상 모양 · 비어 있음", "consult_ok", {_SUBJ: None, "shape": "C"}),
    ("대상 모양 · 비어 있음", "consult_ok", {_SUBJ: None, "shape": "C", "card": {"en": True}}),
    ("일부 빈 칸", "consult_ok", {_SUBJ: "사람", "shape": "C", "card": {"dose": "partial"}}),
    ("일부 빈 칸", "consult_ok", {_SUBJ: "사람", "shape": "C", "card": {"dose": "missing"}}),
    ("일부 빈 칸", "consult_ok", {_SUBJ: "사람", "shape": "C", "card": {"dur_missing": True}}),
    ("일부 빈 칸", "consult_animal",
     {"shape": "C", "card": {"dose": "partial", "dur_missing": True}}),
    ("나열 값", "consult_ok", {_SUBJ: "사람", "shape": "C", "card": {"dose": "listed"}}),
    ("나열 값", "consult_ok",
     {_SUBJ: "사람", "shape": "C", "card": {"dose": "listed", "opener": "result"}}),
    ("나열 값", "consult_animal", {"shape": "C", "card": {"dose": "listed"}}),
    ("나열 값", "consult_cell", {"shape": "C", "card": {"dose": "listed", "unit": "ugml"}}),
    ("μM", "consult_cell", {"shape": "C", "card": {"unit": "um", "dose": "single"}}),
    ("μM", "consult_cell", {"shape": "C", "card": {"unit": "um", "dose": "memo"}}),
    ("회귀 · 기본(영어 원문 B)", "consult_ok", {_SUBJ: "사람", "shape": "B"}),
    ("회귀 · 엇갈린 연구", "consult_conflict", {}),
    ("회귀 · 다른 성분 자료(미루기)", "consult_mismatch", {}),
    ("회귀 · 여러 인용", "consult_multi", {}),
    ("회귀 · 조합 설명", "comb_caution_reason", {}),
    ("회귀 · 실험 노트(참고 논문)", "note_paper", {}),
)  # fmt: skip


def _force_ok(record: dict[str, Any], force: dict[str, Any]) -> bool:
    """정해 둔 모양 · 대상 · 카드 값이 실제 목표 논문에 들어갔는지(안 맞으면 다시 뽑는다)."""
    if not force:
        return True
    targets = [p for p in record["meta"].get("papers", []) if p["role"] == "target"]
    if not targets:
        return False
    main = targets[0]
    if "shape" in force and main["shape"] != force["shape"]:
        return False
    if _SUBJ in force and main["subject"] != force[_SUBJ]:
        return False
    card = force.get("card", {})
    if card and main["shape"] == "C":
        c3 = main["c3"]
        if "dose" in card and c3["dose_kind"] != card["dose"]:
            return False
        if "unit" in card and ("μM" in c3["tags"]) != (card["unit"] == "um"):
            return False
    return True


def build_sample(seed: int = SEED, plan=SAMPLE_PLAN_V3):
    """표본만 만든다(train 분할의 틀 · 성분)."""
    global _FORCE
    rng = random.Random(seed)
    pools = assign_splits(rng, seed)
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    try:
        for kind, behavior, force in plan:
            for _attempt in range(300):
                base = {k: v for k, v in force.items() if k != "pair"}
                if force.get("pair"):
                    card = {**force.get("card", {}), "opener": "subject"}
                    state = rng.getstate()
                    _FORCE = {**base, "card": {**card, "field": True}}
                    d1 = MAKERS[behavior](rng, pools["train"])
                    rng.setstate(state)
                    _FORCE = {**base, "card": {**card, "field": False}}
                    drafts = [d1, MAKERS[behavior](rng, pools["train"])]
                    labels = [f"{kind} (결과 방향 칸 있음)", f"{kind} (칸 없음 · 같은 짝)"]
                else:
                    _FORCE = base
                    drafts, labels = [MAKERS[behavior](rng, pools["train"])], [kind]
                made = [to_record(d, "train", len(records) + i + 1) for i, d in enumerate(drafts)]
                keys = [(r["task"], r["messages"][1]["content"]) for r in made]
                if (not set(keys) & seen and len(set(keys)) == len(keys)
                        and all(_force_ok(r, force) for r in made)):  # fmt: skip
                    break
            else:
                raise RuntimeError(f"{behavior}: 정해 둔 값으로 서로 다른 입력을 만들지 못했습니다")
            seen.update(keys)
            for r, label in zip(made, labels, strict=True):
                r["meta"]["sample_kind"] = label
            records += made
    finally:
        _FORCE = {}
    return records, pools


def _target_c(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """정답에 쓴 논문(목표) 중 정리 칸(C) 카드."""
    return [p for r in records for p in r["meta"].get("papers", [])
            if p["role"] == "target" and p["shape"] == "C"]  # fmt: skip


def _pct_table(head: str, counter: Counter, order: list[Any], target: dict | None = None,
               label=str) -> list[str]:  # fmt: skip
    total = sum(counter.values()) or 1
    rows = [[label(k), counter.get(k, 0), f"{counter.get(k, 0) / total:.0%}"]
            + ([f"{target[k]}%"] if target else []) for k in order]  # fmt: skip
    return _table([head, "건수", "비율", *(["목표"] if target else [])], rows)


def paper_stats(records: list[dict[str, Any]]) -> list[str]:
    """목표 논문 근거의 모양 · 대상 · 결과 방향 · 첫머리 · 카드 표시 비율(방해 근거는 따로)."""
    papers = [p for r in records for p in r["meta"].get("papers", [])]
    tgt = [p for p in papers if p["role"] == "target"]
    dis = [p for p in papers if p["role"] == "distractor"]
    cs = _target_c(records)
    out = ["### 논문 모양 (목표 논문 근거 수 기준)", ""]
    out += _pct_table("모양", Counter(p["shape"] for p in tgt), ["C", "B", "A"],
                      {"C": 80, "B": 10, "A": 10})  # fmt: skip
    out += ["", f"방해 근거(정답에 쓰지 않음) {len(dis)}건: "
            + ", ".join(f"{k} {v}" for k, v in sorted(Counter(p["shape"] for p in dis).items())),
            "", "### 시험 대상 (목표 논문)", ""]  # fmt: skip
    out += _pct_table("대상", Counter(p["subject"] for p in tgt), ["사람", "동물", "세포", None],
                      {"사람": 50, "동물": 20, "세포": 20, None: 10},
                      lambda k: k or "비어 있음 / B 대상 없음")  # fmt: skip
    out += ["", "### 결과 방향 (목표 논문)", ""]
    out += _pct_table("방향", Counter(p["direction"] for p in tgt), list(lit3.DIRECTIONS),
                      {"좋아짐": 65, "차이 없음": 25, "나빠짐": 10})  # fmt: skip
    out += ["", f"### 정리 칸(C) 목표 카드 {len(cs)}건: 첫머리 · 카드 표시", ""]
    out += _pct_table("첫머리", Counter(p["c3"]["opener"] for p in cs),
                      ["대상 먼저", "결과 먼저", "조건 먼저"])  # fmt: skip
    out += ["", "'조건 먼저'는 대상이 빈 카드(대상 말을 쓸 수 없음). 나빠짐 + 결과 방향 칸은 "
            "'반대 방향' 말을 같은 문장에 두려고 대상 먼저로 고정.", ""]  # fmt: skip
    tags = Counter(t for p in cs for t in p["c3"]["tags"])
    out += _table(["카드 표시", "건수", "비율", "목표"],
                  [[k, tags.get(k, 0), f"{tags.get(k, 0) / (len(cs) or 1):.0%}",
                    {"결과 방향 칸": "60%", "영어 이름": "약 20%", "분류 2개": "약 20%"}.get(k, "")]
                   for k in lit3.TAGS])  # fmt: skip
    return out


def sample_table(records: list[dict[str, Any]], results: list[dict[str, Any]]) -> list[str]:
    fails = {x["id"]: sum(bool(v) for v in x["checks"].values()) for x in results}
    rows = []
    for k, r in enumerate(records, 1):
        tp = [p for p in r["meta"].get("papers", []) if p["role"] == "target"]
        p = tp[0] if tp else None
        c3 = (p or {}).get("c3") or {}
        rows.append([k, r["meta"]["sample_kind"], r["behavior"],
                     (p["subject"] or "비어 있음") if p else "-", p["direction"] if p else "-",
                     p["shape"] if p else "-", c3.get("opener", "-"),
                     " · ".join(c3.get("tags", [])) or "-", answer_mode(r),
                     fails.get(r["id"], 0)])  # fmt: skip
    return _table(["#", "대표 유형", "행동", "대상", "결과 방향", "모양", "첫머리", "검사 표시",
                   "답 방식", "검사 실패"], rows)  # fmt: skip


def review_doc(records: list[dict[str, Any]]) -> str:
    """표본 40건 원문(입력 근거 · 질문 · 정답). 사용자 확인용."""
    lines = [f"# {DATA_VERSION} 표본 {len(records)}건 원문", "",
             "모두 가상 성분 · 가상 값이다. 대표 유형마다 질문 · 받은 근거 · 정답을 그대로 적었다.",
             ""]  # fmt: skip
    for k, r in enumerate(records, 1):
        lines += [f"## {k}. {r['meta']['sample_kind']} · {r['behavior']} · {answer_mode(r)}", "",
                  f"질문: {r['meta']['question']}", "", "받은 근거:", ""]  # fmt: skip
        items = (r["meta"]["facts"] or {}).get("items", [])
        cited = set(r["meta"]["expected"].get("used_fact_ids", []))
        for f in items:
            mark = "" if f["fact_id"] in cited else " (정답에 쓰지 않음)"
            lines.append(f"- [{f['fact_id']}]{mark} {f['value']}")
        lines += ["", "정답:", "", "```", r["messages"][-1]["content"], "```", ""]
    return "\n".join(lines)


CONSULT_R4 = {"consult_ok": 14, "consult_general": 40, "consult_conflict": 20,
              "consult_distractor": 14, "consult_multi": 54, "consult_lab": 12,
              "consult_animal": 12, "consult_cell": 12, "consult_effect_missing": 16,
              "consult_two_one_side": 10, "consult_general_none": 18, "consult_mismatch": 18,
              "consult_nodiff": 0, "consult_worse": 0, "consult_coingredient": 0}  # fmt: skip
CONSULT_KO = {"consult_ok": "기본(논문 1건)", "consult_general": "일반 질문",
              "consult_conflict": "엇갈린 연구", "consult_distractor": "방해 근거 섞임",
              "consult_multi": "같은 효능 여러 건", "consult_lab": "시험 대상 없는 논문(실험실)",
              "consult_animal": "동물만", "consult_cell": "세포만",
              "consult_effect_missing": "물은 효능 논문 없음",
              "consult_two_one_side": "두 성분 중 한쪽",
              "consult_general_none": "근거 없음(미루기)",
              "consult_mismatch": "다른 성분 자료(미루기)",
              "consult_nodiff": "차이 없음 1건 (새)", "consult_worse": "나빠짐 1건 (새)",
              "consult_coingredient": "함께 든 성분 (새)"}  # fmt: skip


def consult_dry_run(seed: int = SEED) -> tuple[list[dict[str, Any]], dict[str, td.SplitPool]]:
    """성분 상담 240건만 전체 생성과 같은 방식으로 메모리에서 만든다(저장하지 않음. 비율 확인용)."""
    plan = {b: n for b, n in FULL_PLAN.items() if task_of(b) == "ingredient_consult"}
    return build_full(seed, plan, pairs={})


def plan_doc(dry: list[dict[str, Any]], problems: list[str], dry_fail: int) -> str:
    counts = split_counts(
        {b: n for b, n in FULL_PLAN.items() if task_of(b) == "ingredient_consult"}
    )
    rows = []
    for b in CONSULT_R4:
        tr = sum(n for (bb, _m), n in counts["train"].items() if bb == b)
        te = sum(n for (bb, _m), n in counts["test"].items() if bb == b)
        modes = sorted({m for (bb, m) in counts["train"] if bb == b} | {
            m for (bb, m) in counts["test"] if bb == b})  # fmt: skip
        diff = FULL_PLAN[b] - CONSULT_R4[b]
        rows.append([CONSULT_KO[b], b, CONSULT_R4[b], FULL_PLAN[b], f"{diff:+d}" if diff else "0",
                     tr, te, " · ".join(m or "-" for m in modes)])  # fmt: skip
    total_r4, total_v3 = sum(CONSULT_R4.values()), sum(FULL_PLAN[b] for b in CONSULT_R4)
    rows.append(["합계", "", total_r4, total_v3, f"{total_v3 - total_r4:+d}", 216, 24, ""])
    lines = [
        f"# {DATA_VERSION} 성분 상담 240건 배분표", "",
        "전체 생성은 아직 하지 않았다. 아래 '시험 계산'은 성분 상담 240건만 "
        "전체 생성과 같은 방식으로 메모리에서 만들어 센 값이다"
        "(파일로 저장하지 않음, 학습에 쓰지 않음).", "",
        "## 유형별 건수 (2차 r4 → 3차)", "",
        *_table(["유형", "행동", "2차", "3차", "차이", "3차 학습", "3차 테스트", "답 방식"], rows),
        "",
    ]  # fmt: skip
    modes = {s: Counter(answer_mode(r) for r in dry if r["split"] == s) for s in FULL_SPLITS}
    lines += ["## 답 방식 (시험 계산)", "",
              *_table(["분할", "전부 답하기", "일부만 답하기", "통째로 미루기", "합계"],
                      [[SPLIT_KO[s], m["전부 답하기"], m["일부만 답하기"], m["통째로 미루기"],
                        sum(m.values())] for s, m in modes.items()]),
              "", "2차 목표는 전부 60% · 일부 25% · 미루기 15%였다. 근거 없음 · 다른 성분 자료를 "
              "6건씩 줄여 미루기 몫이 줄었다.", ""]  # fmt: skip
    multi = {s: (sum(cited_count(r) >= MULTI_CITE_MIN for r in dry if r["split"] == s),
                 sum(r["split"] == s for r in dry)) for s in FULL_SPLITS}  # fmt: skip
    lines += ["## 인용 근거 3개 이상 (30% 하한: 학습 65건 · 테스트 8건 이상)", "",
              *_table(["분할", "3개 이상", "전체", "하한", "판정"],
                      [[SPLIT_KO[s], h, n, math.ceil(n * MULTI_CITE_SHARE),
                        "통과" if h >= math.ceil(n * MULTI_CITE_SHARE) else "미달"]
                       for s, (h, n) in multi.items()]), ""]  # fmt: skip
    lines += ["## 비율 (시험 계산, 학습 + 테스트)", "", *paper_stats(dry), ""]
    lines += ["## 시험 계산 검사", "",
              f"- 데이터 검사(분할 · 누출 · 논문 meta · v3 메타 검사) 실패 {len(problems)}건",
              f"- 정답 검사(기존 + gold-checks-v2.4 {len(checks.CHECKS)}개) "
              f"실패 레코드 {dry_fail}건",
              ""]  # fmt: skip
    lines += [f"  - {x}" for x in problems[:20]]
    return "\n".join(lines) + "\n"


def main_sample_v3(args) -> None:
    name = f"{DATA_VERSION}_sample{SAMPLE_TOTAL}_{SAMPLE_REV_V3}_{PROMPT_VERSION}_seed{args.seed}"
    out = args.out / name
    if out.exists():
        raise SystemExit(f"{out}가 이미 있습니다. 덮어쓰지 않습니다.")
    start = time.perf_counter()
    records, pools = build_sample(args.seed)
    elapsed = time.perf_counter() - start
    problems = check_dataset(records, pools)
    results = run_checks(records)
    dry, dry_pools = consult_dry_run(args.seed)
    dry_problems = check_dataset(dry, dry_pools)
    dry_fail = sum(1 for x in run_checks(dry) if any(x["checks"].values()))
    leak_md, leak = "", None
    if args.real17.exists():
        from sllm import real17_leak

        rows = real17_leak.load_rows(args.real17)
        leak = real17_leak.scan(records + dry, rows)
        sha = hashlib.sha256(args.real17.read_bytes()).hexdigest()
        leak_md = real17_leak.report_md(leak, sha)
    write_sample(records, pools, results, out, elapsed, args.seed)
    extra = {
        "plan_240.md": plan_doc(dry, dry_problems, dry_fail),
        "review_40.md": review_doc(records),
        "sample_table.md": "\n".join(
            [
                f"# 표본 {len(records)}건 한눈에",
                "",
                *sample_table(records, results),
                "",
                "## 표본 비율(정해 둔 값이 많아 전체 비율과 다름)",
                "",
                *paper_stats(records),
            ]
        )
        + "\n",  # fmt: skip
    }
    if leak_md:
        extra["real17_leak.md"] = leak_md
    for fname, text in extra.items():
        with (out / fname).open("xb") as file:
            file.write(text.encode("utf-8"))
    failed = sum(1 for x in results if any(x["checks"].values()))
    print(f"저장: {out} · 표본 {len(records)}건 · 데이터 검사 실패 {len(problems)}건 · "
          f"정답 검사 실패 레코드 {failed}건 · 시험 계산 실패 {len(dry_problems)} / {dry_fail} · "
          f"17건 고유 겹침 {sum(leak['unique'].values()) if leak else '미실행'}")  # fmt: skip
    for x in problems[:20]:
        print("  데이터:", x)
    for x in results:
        for n, ps in x["checks"].items():
            for msg in ps[:2]:
                print("  정답:", x["id"], n, msg)


SAMPLE_TOTAL = sum(2 if f.get("pair") else 1 for _k, _b, f in SAMPLE_PLAN_V3)


def main_full(args) -> None:
    import os

    name = f"{FULL_VERSION}_full_{FULL_REV}_{PROMPT_VERSION}_seed{args.seed}"
    out = args.out / name
    if out.exists():
        raise SystemExit(f"{out}가 이미 있습니다. 덮어쓰지 않습니다.")
    if not RESERVED_PATH.exists():  # Codex S45: 보류 목록 없이 만들지 않는다
        raise SystemExit(f"{RESERVED_PATH}가 없습니다. probe-v0.2 보류 목록 없이 만들지 않습니다.")
    reserved = reserved_tokens()
    reserved_sha = hashlib.sha256(RESERVED_PATH.read_bytes()).hexdigest()
    start = time.perf_counter()
    records, pools = build_full(args.seed)
    elapsed = time.perf_counter() - start
    problems = check_dataset(records, pools, reserved)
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
    write_full(records, pools, results, lengths, tok_info, out, elapsed, args.seed, reproduce,
               reserved_sha)  # fmt: skip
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
    parser.add_argument("--real17", type=Path, default=Path(
        "data/evidence_v3/6_sLLM_근거정리_예시17개_수정_1.xlsx"),
        help="예시 17건 엑셀(깃 제외). 있으면 겹침을 센다")  # fmt: skip
    args = parser.parse_args(argv)
    if args.sample == args.full:
        raise SystemExit("--sample과 --full 중 하나만 고른다.")
    if args.full:
        raise SystemExit("3차 전체 생성은 표본 확인 뒤에 연다(12/31 사용자: 표본 40건에서 멈춤).")
    return main_sample_v3(args)


if __name__ == "__main__":
    main()
