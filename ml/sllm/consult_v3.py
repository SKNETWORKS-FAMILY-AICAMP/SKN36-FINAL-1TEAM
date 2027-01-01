"""synth-v0.3 성분 상담 240건(학습 216 · 테스트 24)을 조정안 7판 13절 배분표대로 만든다.

    HF_HUB_OFFLINE=1 .venv/Scripts/python -m sllm.consult_v3 --sample

배분표(1/1 사용자 확정, Codex S69 GO)의 행마다 '일(job)'을 펼치고, 일마다 논문 카드 장수 ·
목표 논문의 결과 방향 · 시험 대상 · 논문 모양 · 결과 방향 칸 · 첫머리 · 효능 ·
질문 성분 소개를 미리 정한다.
그다음 train_data_v3의 카드 · 문장 함수로 문제를 만든다. 무작위 확률로 정하지 않는다.

- 일마다 난수(seed · 분할 · 일 번호 · 시도 번호)와 ID를 고정한다. 단어 표 ③의 분류가 바뀌면
  그 단어가 든 일만 다시 만들 수 있다(Codex S69). 짝(차이 없음 효능 이름 / 측정 이름)은 같은 난수.
- 상담에는 근거 덧붙이기(PAD)를 쓰지 않는다(13절 1번). 긴 입력의 상담 성능은 이 구성으로 확인하지
  못한다(한계).
- 출처 번호는 숫자 8자리 · DOI+해시 · 기존 모양을 섞는다(2절). 상담 외 960건은 r4 그대로(9절 A).
- 이 파일은 표본 40건(학습 분할)과 240건 메모리 시험 계산까지만 한다. 전체 생성은 사용자 확인 뒤.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sllm import gold_checks_v24 as checks
from sllm import literature_v3 as lit3
from sllm import train_data as td
from sllm import train_data_v3 as td3
from sllm.schema import INSUFFICIENT_MARK

PLAN_VERSION = "consult-plan-v3-r7-20270101"
CLASS_WORDS_VERSION = "class-words-20270101-tmp"  # ③은 임시 매핑(민지 님 확인 중, 14절)
SPLITS = ("train", "test")
FULL, PART, DEFER = "전부 답하기", "일부만 답하기", "통째로 미루기"
GOOD, NODIFF, WORSE = lit3.DIRECTIONS
HUMAN, ANIMAL, CELL = "사람", "동물", "세포"
NONE_SUBJ: str | None = None


# --- 배분표 (조정안 7판 13절) --------------------------------------------------------


@dataclass(frozen=True)
class Row:
    behavior: str
    variant: str
    split: str
    cards: int  # 논문 카드(목표 + 방해)
    n: int
    targets: int  # 일 하나의 목표 논문 수
    dirs: tuple[int, int, int] | None  # 목표 논문의 (좋아짐, 차이 없음, 나빠짐). None = 묶음


ROWS: tuple[Row, ...] = (
    Row("consult_ok", "사람 · 빈 대상 1건", "train", 1, 7, 1, (7, 0, 0)),
    Row("consult_ok", "사람 · 빈 대상 1건", "test", 1, 1, 1, (1, 0, 0)),
    Row("consult_conflict", "2건 엇갈림(같은 측정)", "train", 2, 18, 2, (18, 11, 7)),
    Row("consult_conflict", "2건 엇갈림(같은 측정)", "test", 2, 2, 2, (2, 1, 1)),
    Row("consult_multi", "같은 효능 2건", "train", 2, 32, 2, None),
    Row("consult_multi", "같은 효능 3건", "train", 3, 17, 3, None),
    Row("consult_multi", "같은 효능 2건", "test", 2, 2, 2, None),
    Row("consult_multi", "같은 효능 3건", "test", 3, 3, 3, None),
    Row("consult_animal", "동물 1건", "train", 1, 4, 1, (4, 0, 0)),
    Row("consult_animal", "동물 · 세포 2건", "train", 2, 1, 2, (2, 0, 0)),
    Row("consult_animal", "동물 · 세포 2건", "test", 2, 1, 2, (2, 0, 0)),
    Row("consult_cell", "세포 1건", "train", 1, 3, 1, (3, 0, 0)),
    Row("consult_cell", "세포 · 동물 2건", "train", 2, 2, 2, (4, 0, 0)),
    Row("consult_cell", "세포 1건", "test", 1, 1, 1, (1, 0, 0)),
    Row("consult_lab", "대상 없음 1건", "train", 1, 7, 1, (7, 0, 0)),
    Row("consult_lab", "대상 없음 1건", "test", 1, 1, 1, (1, 0, 0)),
    Row("consult_distractor", "관련 1 + 방해 1", "train", 2, 11, 1, (11, 0, 0)),
    Row("consult_distractor", "관련 1 + 방해 1", "test", 2, 1, 1, (1, 0, 0)),
    Row("consult_general", "소개만", "train", 0, 2, 0, (0, 0, 0)),
    Row("consult_general", "논문 1건", "train", 1, 2, 1, None),
    Row("consult_general", "여러 효능 2건", "train", 2, 7, 2, None),
    Row("consult_general", "여러 효능 3건", "train", 3, 4, 3, None),
    Row("consult_general", "여러 효능 2건", "test", 2, 1, 2, (1, 1, 0)),
    Row("consult_two_one_side", "소개만", "train", 0, 2, 0, (0, 0, 0)),
    Row("consult_two_one_side", "소개 + 논문 1건", "train", 1, 2, 1, None),
    Row("consult_two_one_side", "소개 + 논문 2건", "train", 2, 5, 2, None),
    Row("consult_two_one_side", "소개 + 논문 2건", "test", 2, 1, 2, (1, 1, 0)),
    Row("consult_effect_missing", "소개만", "train", 0, 4, 0, (0, 0, 0)),
    Row("consult_effect_missing", "소개 + 다른 효능 논문", "train", 1, 9, 0, (0, 0, 0)),
    Row("consult_effect_missing", "소개 + 다른 효능 논문", "test", 1, 1, 0, (0, 0, 0)),
    Row("consult_general_none", "다른 성분 소개만", "train", 0, 3, 0, (0, 0, 0)),
    Row("consult_general_none", "다른 성분 소개 + 논문", "train", 1, 4, 0, (0, 0, 0)),
    Row("consult_general_none", "다른 성분 소개만", "test", 0, 1, 0, (0, 0, 0)),
    Row("consult_mismatch", "다른 성분 같은 효능 1건", "train", 1, 7, 0, (0, 0, 0)),
    Row("consult_mismatch", "다른 성분 같은 효능 1건", "test", 1, 1, 0, (0, 0, 0)),
    Row("consult_nodiff", "측정 이름 · 효능 이름", "train", 1, 18, 1, (0, 18, 0)),
    Row("consult_nodiff", "측정 이름 · 효능 이름", "test", 1, 2, 1, (0, 2, 0)),
    Row("consult_worse", "나빠짐 1건", "train", 1, 13, 1, (0, 0, 13)),
    Row("consult_worse", "나빠짐 1건", "test", 1, 1, 1, (0, 0, 1)),
    Row("consult_coingredient", "함께 든 성분 1건", "train", 1, 11, 1, (7, 3, 1)),
    Row("consult_coingredient", "함께 든 성분 1건", "test", 1, 1, 1, (1, 0, 0)),
    Row("consult_class_diff", "가 직접 측정", "train", 1, 14, 1, (10, 3, 1)),
    Row("consult_class_diff", "나 분류 쪽만 측정", "train", 1, 7, 1, (4, 2, 1)),
    Row("consult_class_diff", "가 직접 측정", "test", 1, 2, 1, (1, 1, 0)),
    Row("consult_class_diff", "나 분류 쪽만 측정", "test", 1, 1, 1, (0, 0, 1)),
)
GROUP_DIR: dict[tuple[str, str], tuple[int, int, int]] = {
    ("consult_multi", "train"): (96, 16, 3),
    ("consult_multi", "test"): (10, 3, 0),
    ("consult_general", "train"): (14, 11, 3),
    ("consult_two_one_side", "train"): (7, 4, 1),
}
# (유형, 분할, 카드 장수) → 질문 성분 소개가 있는 일 수(3절 25%)
PROFILE: dict[tuple[str, str, int], int] = {
    ("consult_ok", "train", 1): 2, ("consult_ok", "test", 1): 1,
    ("consult_conflict", "train", 2): 4, ("consult_conflict", "test", 2): 1,
    ("consult_multi", "train", 2): 5, ("consult_multi", "train", 3): 3,
    ("consult_multi", "test", 2): 1, ("consult_multi", "test", 3): 1,
    ("consult_animal", "train", 1): 1, ("consult_cell", "train", 1): 1,
    ("consult_lab", "train", 1): 2, ("consult_distractor", "train", 2): 2,
    ("consult_general", "train", 0): 2, ("consult_general", "train", 1): 1,
    ("consult_general", "train", 2): 2, ("consult_general", "train", 3): 1,
    ("consult_two_one_side", "train", 0): 2, ("consult_two_one_side", "train", 1): 2,
    ("consult_two_one_side", "train", 2): 5, ("consult_two_one_side", "test", 2): 1,
    ("consult_effect_missing", "train", 0): 4, ("consult_effect_missing", "train", 1): 9,
    ("consult_effect_missing", "test", 1): 1,
    ("consult_nodiff", "train", 1): 2, ("consult_worse", "train", 1): 2,
    ("consult_coingredient", "train", 1): 2,
}  # fmt: skip
# 소개가 답의 중심이라 늘 있고 인용하는 유형(그 밖의 소개는 절반을 '관계없는 소개'로 둔다)
STRUCTURAL_PROFILE = frozenset({"consult_effect_missing", "consult_two_one_side"})
PLAN_COUNTS = {
    "consult_ok": 8, "consult_general": 16, "consult_conflict": 20, "consult_distractor": 12,
    "consult_multi": 54, "consult_lab": 8, "consult_animal": 6, "consult_cell": 6,
    "consult_effect_missing": 14, "consult_two_one_side": 10, "consult_general_none": 8,
    "consult_mismatch": 8, "consult_nodiff": 20, "consult_worse": 14, "consult_coingredient": 12,
    "consult_class_diff": 24,
}  # fmt: skip
MIXED_V3 = {
    "consult_general": {FULL: 12, PART: 4},
    "consult_nodiff": {FULL: 12, PART: 8},
    "consult_worse": {FULL: 8, PART: 6},
    "consult_coingredient": {FULL: 8, PART: 4},
    "consult_class_diff": {FULL: 16, PART: 8},
}
# 방해 카드(목표가 아닌 논문) 수: 유형 → 카드 장수별
DISTRACTORS = {
    "consult_distractor": {2: 1},
    "consult_effect_missing": {0: 0, 1: 1},
    "consult_general_none": {0: 0, 1: 1},
    "consult_mismatch": {1: 1},
}
CITE_EXCEPT = frozenset({"consult_distractor"})  # 2 · 3장인데 모두 인용하지 않는 유형

# 기준(사용자 1/1 · 조정안 4 · 5 · 3절)
CARD_TARGET = {"train": {0: 11, 1: 108, 2: 76, 3: 21}, "test": {0: 1, 1: 12, 2: 8, 3: 3}}
DIR_TARGET = (65.0, 25.0, 10.0)
DIR_TOL = 3.0
CITE_FLOOR = {"train": 83, "test": 10}
DEFER_TARGET = {"train": 14, "test": 2}
PROFILE_SHARE = 0.25
# 분할마다 목표 논문 기준으로 맞추는 몫(Codex S69). 분모 = 분할의 목표 논문 수(C는 C 목표 수)
SUBJECT_SHARE: dict[str | None, int] = {HUMAN: 50, ANIMAL: 20, CELL: 20, None: 10}
SHAPE_SHARE = dict(td3.SHAPE_TARGET)  # C 80 · B 10 · A 10
FIELD_SHARE = 85  # C 목표 논문의 결과 방향 칸
RESULT_FIRST_SHARE = 50  # C 목표 논문의 첫머리(결과 먼저)


# --- 분류 ≠ 질문 단어 표 (조정안 12절, 14절: ③ 임시 사용) -------------------------------


@dataclass(frozen=True)
class ClassWord:
    word: str
    cls: str
    stage: str  # ① 파일 · ② 실제 17건 · ③ 제안(임시)
    direct: tuple[str, ...]  # 가: 질문 주제를 직접 잰 사람 측정 이름
    side: tuple[tuple[str, str], ...]  # 나: (대상, 분류 쪽만 잰 측정 이름)


CLASS_WORDS: tuple[ClassWord, ...] = (
    ClassWord("여드름", "피지", "①", ("염증성 병변 수",),
              ((HUMAN, "이마 피지 분비량"), (ANIMAL, "피지선 크기"), (CELL, "피지세포 지질 축적"))),
    ClassWord("붉은기", "진정", "②", ("피부 붉은기(홍반 지수)",),
              ((CELL, "IL-6 분비량"), (ANIMAL, "귀 부종 두께"), (CELL, "산화질소(NO) 생성"))),
    ClassWord("번들거림", "피지", "③", ("이마 피지 분비량",),
              ((ANIMAL, "피지선 크기"), (CELL, "피지세포 지질 축적"))),
    ClassWord("건조", "보습", "③", ("피부 수분량",),
              ((CELL, "AQP3 발현"), (CELL, "히알루론산 생성"))),
    ClassWord("수분 손실", "장벽", "③", ("경피 수분 손실(TEWL)",),
              ((CELL, "필라그린 발현"), (ANIMAL, "피부 세라마이드 함량"), (CELL, "로리크린 발현"))),
    ClassWord("잡티", "미백", "③", (),
              ((CELL, "멜라닌 함량"), (ANIMAL, "피부 멜라닌 양"), (CELL, "티로시나아제 활성"))),
    ClassWord("기미", "미백", "③", (),
              ((HUMAN, "피부 밝기 지수"), (CELL, "티로시나아제 활성"))),
    ClassWord("자극", "진정", "③", (),
              ((CELL, "IL-6 분비량"), (ANIMAL, "귀 부종 두께"))),
    ClassWord("당김", "보습", "③", (),
              ((CELL, "AQP3 발현"), (HUMAN, "각질층 수분 함량"))),
)  # fmt: skip
CLASS_WORD = {w.word: w for w in CLASS_WORDS}


def measure_by_name(name: str) -> lit3.Measure:
    for ms in lit3.MEASURES.values():
        for m in ms:
            if m.name == name:
                return m
    for m in lit3.EFFECT_NAME_MEASURES.values():
        if m.name == name:
            return m
    raise KeyError(f"모르는 측정 이름: {name}")


def measure_subject(name: str, cls: str) -> tuple[str, ...]:
    """그 분류에서 이 측정 이름이 나오는 대상."""
    return tuple(s for (e, s), ms in lit3.MEASURES.items() if e == cls
                 for m in ms if m.name == name)  # fmt: skip


# --- 일(job) ----------------------------------------------------------------------


@dataclass
class PaperPlan:
    effect: str
    direction: str
    subject: str | None = None
    shape: str = "C"
    field: bool | None = None  # C만: 결과 방향 칸
    opener: str | None = None  # C만: subject(대상 먼저) · result(결과 먼저)
    measure: str | None = None  # C만: 강제할 측정 이름
    cmp_pair: bool = False  # 비교군 말을 짝으로 맞춤(엇갈림 · 같은 측정)


@dataclass
class Job:
    job_no: int
    split: str
    behavior: str
    variant: str
    cards: int
    mode: str = FULL
    effect: str | None = None
    papers: list[PaperPlan] = field(default_factory=list)  # 목표 논문만
    profile: bool = False
    profile_related: bool | None = None
    mix: str | None = None  # multi: same(같은 측정 엇갈림) · diff(조건이 다른 결과)
    name_kind: str | None = None  # nodiff: measure · effect
    pair: str | None = None
    word: str | None = None
    branch: str | None = None  # class_diff: 가 · 나
    seed_key: str = ""

    @property
    def job_id(self) -> str:
        return f"{self.split}-c{self.job_no:03d}"


def _rng(seed: int, *parts: Any) -> random.Random:
    return random.Random(":".join(["synth-v0.3-consult", str(seed), *map(str, parts)]))


def mode_of(behavior: str) -> str:
    if behavior in td3.PARTIAL_BEHAVIORS:
        return PART
    return DEFER if behavior in td3.DEFER_BEHAVIORS else FULL


def split_modes() -> dict[str, dict[tuple[str, str], int]]:
    """train_data_v3.split_counts와 같은 방법(task 1/10 → 답 방식 → 유형 최대 잔여)."""
    jobs: dict[tuple[str, str], int] = {}
    for b, n in PLAN_COUNTS.items():
        if b in MIXED_V3:
            jobs |= {(b, m): k for m, k in MIXED_V3[b].items()}
        else:
            jobs[(b, mode_of(b))] = n
    total = sum(jobs.values())
    by_mode: Counter[str] = Counter()
    for (_b, m), n in jobs.items():
        by_mode[m] += n
    test: dict[tuple[str, str], int] = {}
    for m, k in td3._largest_remainder(dict(by_mode), total // td3.TEST_SHARE).items():
        test |= td3._largest_remainder({j: n for j, n in jobs.items() if j[1] == m}, k)
    return {"train": {j: n - test[j] for j, n in jobs.items()}, "test": test}


def _quota(share: dict[Any, int], total: int) -> dict[Any, int]:
    return td3._largest_remainder(dict(share), total)


def _spread(rng: random.Random, items: list[Any]) -> list[Any]:
    items = list(items)
    rng.shuffle(items)
    return items


def expand(split: str, seed: int = td3.SEED) -> list[Job]:
    """배분표의 한 분할을 일 목록으로 펼치고 논문 단위 값을 모두 정한다."""
    rng = _rng(seed, "plan", split)
    jobs: list[Job] = []
    for row in (r for r in ROWS if r.split == split):
        for _ in range(row.n):
            jobs.append(Job(len(jobs) + 1, split, row.behavior, row.variant, row.cards))
    rows = {id(j): next(r for r in ROWS if r.split == split and r.behavior == j.behavior
                        and r.variant == j.variant and r.cards == j.cards)
            for j in jobs}  # fmt: skip
    _plan_modes(jobs, split, rng)
    _plan_directions(jobs, rows, split, rng)
    _plan_effects(jobs, rng)
    _plan_subjects(jobs, split, rng)
    _plan_shapes(jobs, split, rng)
    _plan_card_fields(jobs, rng)
    _plan_profiles(jobs, split, rng)
    for j in jobs:
        j.seed_key = f"{seed}:{split}:{j.pair or j.job_no}"
    return jobs


def _plan_modes(jobs: list[Job], split: str, rng: random.Random) -> None:
    modes = split_modes()[split]
    for b, mix in MIXED_V3.items():
        mine = [j for j in jobs if j.behavior == b]
        part = modes.get((b, PART), 0)
        if b == "consult_class_diff":
            for j in mine:
                j.branch = "가" if j.variant.startswith("가") else "나"
                j.mode = FULL if j.branch == "가" else PART
            continue
        if b == "consult_general":
            able = [j for j in mine if j.cards >= 1]
        else:
            able = mine
        chosen = _spread(rng, able)[:part]
        for j in mine:
            j.mode = PART if j in chosen else FULL
        del mix
    for j in jobs:
        if j.behavior not in MIXED_V3:
            j.mode = mode_of(j.behavior)


def _plan_directions(jobs: list[Job], rows: dict[int, Row], split: str,
                     rng: random.Random) -> None:  # fmt: skip
    # 행마다 정해진 방향(목표 논문 1~2건)
    by_row: dict[int, list[Job]] = {}
    for j in jobs:
        by_row.setdefault(id(rows[id(j)]), []).append(j)
    for group in by_row.values():
        row = rows[id(group[0])]
        if row.dirs is None or row.targets == 0:
            continue
        pool = [GOOD] * row.dirs[0] + [NODIFF] * row.dirs[1] + [WORSE] * row.dirs[2]
        if row.behavior == "consult_conflict":
            others = _spread(rng, [d for d in pool if d != GOOD][: len(group)])
            for j, d in zip(group, others, strict=True):
                j.papers = [PaperPlan("", GOOD), PaperPlan("", d)]
            continue
        pool = _spread(rng, pool)
        for k, j in enumerate(group):
            j.papers = [PaperPlan("", d) for d in pool[k * row.targets : (k + 1) * row.targets]]
    # 묶음(여러 인용 · 일반 · 두 성분 중 한쪽)
    for (b, s), (g, nd, w) in GROUP_DIR.items():
        if s != split:
            continue
        mine = [j for j in jobs if j.behavior == b and rows[id(j)].dirs is None]
        for j in mine:
            j.papers = [PaperPlan("", GOOD) for _ in range(rows[id(j)].targets)]
        bad = [NODIFF] * nd + [WORSE] * w
        if b == "consult_multi":
            # 문제마다 나쁜 결과 논문은 1건, 같은 측정 · 다른 측정을 번갈아(6절)
            chosen = _spread(rng, mine)[: len(bad)]
            chosen.sort(key=lambda j: j.job_no)
            start = 0 if split == "train" else 1  # 전체 11 · 11이 되게(학습 10 · 9, 테스트 1 · 2)
            for k, (j, d) in enumerate(zip(chosen, _spread(rng, bad), strict=True)):
                j.papers[-1].direction = d
                j.mix = "same" if (k + start) % 2 == 0 else "diff"
        else:
            slots = _spread(rng, [(j, i) for j in mine for i in range(len(j.papers))])
            for (j, i), d in zip(slots, bad, strict=False):
                j.papers[i].direction = d
        if sum(len(j.papers) for j in mine) != g + nd + w:
            raise ValueError(f"{b} {split}: 묶음 방향 합이 목표 논문 수와 다릅니다")
    # 차이 없음: 효능 이름 / 측정 이름 짝(10절). 학습 5쌍 + 측정 단독 5 + 효능 단독 3, 테스트 1 · 1
    nodiff = [j for j in jobs if j.behavior == "consult_nodiff"]
    if nodiff:
        by_mode = {m: [j for j in nodiff if j.mode == m] for m in (FULL, PART)}
        pairs = {"train": {FULL: 3, PART: 2}, "test": {FULL: 0, PART: 0}}[split]
        singles: list[Job] = []
        for m, lst in by_mode.items():
            lst = sorted(lst, key=lambda j: j.job_no)
            for p in range(pairs[m]):
                a, b2 = lst[2 * p], lst[2 * p + 1]
                key = f"pair-{m[:2]}-{p + 1}"
                a.pair = b2.pair = key
                a.name_kind, b2.name_kind = "measure", "effect"
            singles += lst[2 * pairs[m] :]
        singles.sort(key=lambda j: j.job_no)
        n_measure = {"train": 5, "test": 1}[split]
        for k, j in enumerate(singles):
            j.name_kind = "measure" if k < n_measure else "effect"


def _plan_effects(jobs: list[Job], rng: random.Random) -> None:
    """효능은 목표 논문 수 기준으로 9개를 고르게(Codex S69). 분류 ≠ 질문 · 실험실은 먼저 정하고,
    논문이 많은 일부터 가장 적게 쓴 효능을 준다. 논문 없는 일(미루기 · 연구 없음)은 따로 센다."""
    effects = list(td3.EFFECTS)
    used: Counter[str] = Counter()
    used_none: Counter[str] = Counter()
    words_a = [w for w in CLASS_WORDS if w.direct]
    n_a = n_b = 0
    paired: dict[str, str] = {}

    def least(counter: Counter[str], opts: list[str], avoid: set[str] = frozenset()) -> str:
        cands = [e for e in opts if e not in avoid] or opts
        low = min(counter[e] for e in cands)
        return rng.choice([e for e in cands if counter[e] == low])

    order = _spread(rng, jobs)
    fixed = [j for j in order if j.behavior in ("consult_class_diff", "consult_lab")]
    rest = [j for j in order if j not in fixed]
    rest.sort(key=lambda j: -len(j.papers))
    for j in [*fixed, *rest]:
        if j.behavior == "consult_class_diff":
            if j.branch == "가":
                w = words_a[n_a % len(words_a)]
                n_a += 1
            else:
                w = CLASS_WORDS[n_b % len(CLASS_WORDS)]
                n_b += 1
            j.word, j.effect = w.word, w.cls
        elif j.behavior == "consult_lab":
            j.effect = least(used, list(td3.NO_SUBJECT_EFFECTS))
        elif j.behavior in ("consult_general", "consult_two_one_side"):
            chosen: set[str] = set()
            for p in j.papers:
                p.effect = least(used, effects, chosen)
                chosen.add(p.effect)
                used[p.effect] += 1
            continue
        elif not j.papers:
            j.effect = least(used_none, effects)
            used_none[j.effect] += 1
            continue
        elif j.pair and j.pair in paired:
            j.effect = paired[j.pair]
        else:
            j.effect = least(used, effects)
            if j.pair:
                paired[j.pair] = j.effect
        for p in j.papers:
            p.effect = j.effect
            used[j.effect] += 1


def _subject_options(j: Job, i: int) -> tuple[str | None, ...]:
    """목표 논문 i가 가질 수 있는 시험 대상(답 방식과 함께 정한다, Codex S69)."""
    b, full = j.behavior, j.mode == FULL
    human_ok = (HUMAN, NONE_SUBJ)
    nonhuman = (ANIMAL, CELL)
    if b in ("consult_ok", "consult_distractor"):
        return human_ok
    if b == "consult_conflict":
        return (HUMAN,)
    if b == "consult_multi":
        if i == 0:
            return (HUMAN,)
        if j.mix == "same" and i == len(j.papers) - 1:
            return (HUMAN,)
        if j.mix == "diff" and i == len(j.papers) - 1:
            return nonhuman
        if j.mix == "same":  # 가운데 논문이 같은 측정으로 엇갈림에 끼지 않게(결론 문장은 2건만)
            return nonhuman
        return (HUMAN, ANIMAL, CELL, NONE_SUBJ)
    if b == "consult_animal":
        return (ANIMAL,) if i == 0 else (CELL,)
    if b == "consult_cell":
        return (CELL,) if i == 0 else (ANIMAL,)
    if b == "consult_lab":
        return (NONE_SUBJ,)
    if b == "consult_general":
        if not full:
            return nonhuman
        return human_ok if i == 0 else (HUMAN, ANIMAL, CELL, NONE_SUBJ)
    if b == "consult_two_one_side":
        return (HUMAN, ANIMAL, CELL, NONE_SUBJ)
    if b in ("consult_nodiff", "consult_worse"):
        return human_ok if full else nonhuman
    if b == "consult_coingredient":
        return (HUMAN,) if full else (ANIMAL,)
    if b == "consult_class_diff":
        w = CLASS_WORD[j.word or ""]
        if j.branch == "가":
            return (HUMAN,)
        return tuple(dict.fromkeys(s for s, _m in w.side))
    raise ValueError(f"대상을 정할 수 없는 유형: {b}")


def _plan_subjects(jobs: list[Job], split: str, rng: random.Random) -> None:
    slots = [(j, i) for j in jobs for i in range(len(j.papers))]
    quota = _quota(SUBJECT_SHARE, len(slots))
    used: Counter[str | None] = Counter()
    flexible = []
    for j, i in slots:
        opts = _subject_options(j, i)
        if len(opts) == 1:
            j.papers[i].subject = opts[0]
            used[opts[0]] += 1
        else:
            flexible.append((j, i, opts))
    # 선택지가 적은 것부터, 남은 몫이 가장 큰 대상으로
    flexible = _spread(rng, flexible)
    flexible.sort(key=lambda x: len(x[2]))
    pair_subject: dict[str, str | None] = {}
    for j, i, opts in flexible:
        if j.pair and j.pair in pair_subject:
            got = pair_subject[j.pair]
        else:
            got = max(opts, key=lambda s: (quota[s] - used[s], -opts.index(s)))
            if j.pair:
                pair_subject[j.pair] = got
        j.papers[i].subject = got
        used[got] += 1
    del split


def _c_only(j: Job, i: int) -> bool:
    p = j.papers[i]
    if p.subject is None or p.direction == WORSE:
        return True
    if j.behavior in ("consult_conflict", "consult_class_diff", "consult_nodiff",
                      "consult_coingredient", "consult_worse"):  # fmt: skip
        return True
    if j.behavior == "consult_multi" and j.mix == "same" and i in (0, len(j.papers) - 1):
        return True
    return False


def _plan_shapes(jobs: list[Job], split: str, rng: random.Random) -> None:
    slots = [(j, i) for j in jobs for i in range(len(j.papers))]
    quota = _quota(SHAPE_SHARE, len(slots))
    used: Counter[str] = Counter()
    free = []
    for j, i in slots:
        if j.behavior == "consult_lab":
            j.papers[i].shape = "B"
            used["B"] += 1
        elif not _c_only(j, i):
            free.append((j, i))
    for shape in ("B", "A"):
        need = quota[shape] - used[shape]
        for j, i in _spread(rng, free):
            if need <= 0:
                break
            p = j.papers[i]
            if p.shape != "C":
                continue
            if shape == "B" and p.effect not in td3.B_EFFECTS:
                continue
            p.shape = shape
            used[shape] += 1
            need -= 1
    del split


def _plan_card_fields(jobs: list[Job], rng: random.Random) -> None:
    cs = [(j, p) for j in jobs for p in j.papers if p.shape == "C"]
    n_field = round(len(cs) * FIELD_SHARE / 100)
    order = _spread(rng, cs)
    for k, (_j, p) in enumerate(order):
        p.field = k < n_field
    # 짝은 같은 칸 · 첫머리(결과 이름만 다름)
    first: dict[str, PaperPlan] = {}
    for j, p in cs:
        if j.pair:
            if j.pair in first:
                p.field = first[j.pair].field
            else:
                first[j.pair] = p
    forced = [(j, p) for j, p in cs if p.direction == WORSE and p.field]
    for _j, p in forced:
        p.opener = "subject"  # literature_v3: 칸 있는 나빠짐은 대상 먼저로 고정
    n_result = round(len(cs) * RESULT_FIRST_SHARE / 100)
    rest = [(j, p) for j, p in _spread(rng, cs) if p.opener is None]
    for k, (_j, p) in enumerate(rest):
        p.opener = "result" if k < n_result else "subject"
    for j, p in cs:
        if j.pair and j.pair in first:
            p.opener = first[j.pair].opener
    # 같은 측정 엇갈림 · 엇갈린 연구: 같은 측정 이름 · 비교군 짝
    for j in jobs:
        if j.behavior == "consult_conflict" or (j.behavior == "consult_multi" and j.mix == "same"):
            pair = [j.papers[0], j.papers[-1]]
            ms = lit3.MEASURES[(pair[0].effect, pair[0].subject or HUMAN)]
            name = _rng(0, "measure", j.split, j.job_no).choice(ms).name
            for p in pair:
                p.measure, p.cmp_pair = name, True
        if j.behavior == "consult_class_diff":
            w = CLASS_WORD[j.word or ""]
            p = j.papers[0]
            if j.branch == "가":
                p.measure = w.direct[j.job_no % len(w.direct)]
            else:
                names = [m for s, m in w.side if s == p.subject]
                p.measure = names[j.job_no % len(names)]
        if j.behavior == "consult_nodiff" and j.name_kind == "effect":
            j.papers[0].measure = lit3.EFFECT_NAME_MEASURES[j.papers[0].effect].name


def _plan_profiles(jobs: list[Job], split: str, rng: random.Random) -> None:
    groups: dict[tuple[str, int], list[Job]] = {}
    for j in jobs:
        groups.setdefault((j.behavior, j.cards), []).append(j)
    toggle = 0
    for (b, cards), mine in groups.items():
        n = PROFILE.get((b, split, cards), 0)
        chosen = set(id(j) for j in _spread(rng, mine)[:n])
        for j in mine:
            j.profile = id(j) in chosen
            if not j.profile:
                continue
            if b in STRUCTURAL_PROFILE or (b == "consult_general"):
                j.profile_related = True
            else:
                j.profile_related = toggle % 2 == 0  # 선택 소개의 절반은 관계없는 소개(3절)
                toggle += 1


# --- 배분 검사 (실패 조건, Codex S69) -----------------------------------------------


def plan_stats(jobs: list[Job]) -> dict[str, Any]:
    tps = [p for j in jobs for p in j.papers]
    cs = [p for p in tps if p.shape == "C"]
    d = Counter(p.direction for p in tps)
    den = [j for j in jobs if j.cards in (2, 3)]
    return {
        "n": len(jobs),
        "cards": dict(sorted(Counter(j.cards for j in jobs).items())),
        "targets": len(tps),
        "distractors": sum(DISTRACTORS.get(j.behavior, {}).get(j.cards, 0) for j in jobs),
        "dir": [d[GOOD], d[NODIFF], d[WORSE]],
        "dir_pct": [round(100 * d[x] / len(tps), 1) for x in (GOOD, NODIFF, WORSE)],
        "defer": sum(j.mode == DEFER for j in jobs),
        "cite": (sum(1 for j in den if j.behavior not in CITE_EXCEPT), len(den)),
        "profile": sum(j.profile for j in jobs),
        "modes": dict(Counter(j.mode for j in jobs)),
        "subjects": {str(k): v for k, v in Counter(p.subject for p in tps).items()},
        "shapes": dict(Counter(p.shape for p in tps)),
        "c_field": sum(bool(p.field) for p in cs),
        "c_result_first": sum(p.opener == "result" for p in cs),
        "c_total": len(cs),
        "effects": dict(Counter(p.effect for p in tps)),
        "behaviors": dict(Counter(j.behavior for j in jobs)),
    }


def validate_plan(plan: dict[str, list[Job]]) -> list[str]:
    probs = []
    modes = split_modes()
    for b, n in PLAN_COUNTS.items():
        got = sum(1 for s in SPLITS for j in plan[s] if j.behavior == b)
        if got != n:
            probs.append(f"{b}: {got}건 != {n}")
    for s in SPLITS:
        jobs = plan[s]
        st = plan_stats(jobs)
        want_n = 216 if s == "train" else 24
        if st["n"] != want_n:
            probs.append(f"{s}: {st['n']}건 != {want_n}")
        if st["cards"] != CARD_TARGET[s]:
            probs.append(f"{s}: 장수 {st['cards']} != {CARD_TARGET[s]}")
        for got, want, name in zip(st["dir_pct"], DIR_TARGET, ("좋아짐", "차이 없음", "나빠짐"),
                                   strict=True):  # fmt: skip
            if abs(got - want) > DIR_TOL:
                probs.append(f"{s}: {name} {got}%가 {want}±{DIR_TOL}%p 밖")
        if st["defer"] != DEFER_TARGET[s]:
            probs.append(f"{s}: 통째로 미루기 {st['defer']} != {DEFER_TARGET[s]}")
        if st["cite"][0] < CITE_FLOOR[s]:
            probs.append(f"{s}: 모두 인용 {st['cite']} < {CITE_FLOOR[s]}")
        if st["profile"] != round(PROFILE_SHARE * st["n"]):
            probs.append(f"{s}: 질문 성분 소개 {st['profile']} != {PROFILE_SHARE:.0%}")
        for (b, m), k in modes[s].items():
            got = sum(1 for j in jobs if j.behavior == b and j.mode == m)
            if got != k:
                probs.append(f"{s}: {b} {m} {got} != split_counts {k}")
        tps = [p for j in jobs for p in j.papers]
        sq = _quota(SUBJECT_SHARE, len(tps))
        for k, v in sq.items():
            got = sum(1 for p in tps if p.subject == k)
            if got != v:
                probs.append(f"{s}: 대상 {k} {got} != 몫 {v} (목표 논문 {len(tps)})")
        hq = _quota(SHAPE_SHARE, len(tps))
        for k, v in hq.items():
            got = sum(1 for p in tps if p.shape == k)
            if got != v:
                probs.append(f"{s}: 모양 {k} {got} != 몫 {v}")
        for j in jobs:
            probs += _job_problems(j)
    return probs


def _job_problems(j: Job) -> list[str]:
    out = []
    want_t = j.cards - DISTRACTORS.get(j.behavior, {}).get(j.cards, 0)
    if j.behavior in ("consult_effect_missing", "consult_general_none", "consult_mismatch"):
        want_t = 0
    if len(j.papers) != want_t:
        out.append(f"{j.job_id}: 목표 논문 {len(j.papers)} != {want_t}")
    for p in j.papers:
        if p.shape in ("A", "B") and (p.subject is None and j.behavior != "consult_lab"):
            out.append(f"{j.job_id}: 대상 없는 논문이 {p.shape} 모양")
        if p.shape != "C" and p.direction == WORSE:
            out.append(f"{j.job_id}: 나빠짐 논문이 {p.shape} 모양")
    if j.mode == FULL and j.papers and j.behavior not in ("consult_two_one_side",):
        subj = {p.subject for p in j.papers}
        if subj <= {ANIMAL, CELL}:
            out.append(f"{j.job_id}: 전부 답하기인데 목표 논문이 모두 동물 · 세포")
    if j.mode == PART and j.behavior in ("consult_general", "consult_nodiff", "consult_worse",
                                         "consult_coingredient"):  # fmt: skip
        if not {p.subject for p in j.papers} <= {ANIMAL, CELL}:
            out.append(f"{j.job_id}: 일부만 답하기인데 사람 · 빈 대상 논문이 있음")
    return out


# --- 문제 만들기 -----------------------------------------------------------------


def _paper(rng: random.Random, a: td.Ingredient, p: PaperPlan, *, co=None, lab=False):
    card: dict[str, Any] = {}
    if p.shape == "C":
        card = {"field": p.field, "opener": p.opener}
        if p.measure:
            card["measure"] = measure_by_name(p.measure)
        if p.cmp_pair:
            card["cmp"] = "pair"
    return td3.paper(rng, a, p.effect, p.subject, p.direction == GOOD, direction=p.direction,
                     shape=None if lab else p.shape, mode="none" if lab else "fixed",
                     co=co, card=card)  # fmt: skip


def _distractor_paper(rng: random.Random, b: td.Ingredient, effect: str, **kw):
    return td3.paper(rng, b, effect, rng.choice(td3.SUBJECTS), rng.random() < 0.5,
                     role="distractor", mode="free", **kw)  # fmt: skip


def _profile(rng: random.Random, a: td.Ingredient, job: Job) -> list[dict[str, Any]]:
    if not job.profile:
        return []
    if job.effect is None or job.profile_related is None:
        return [td3.profile_fact(rng, a)]
    others = [e for e in td3.EFFECTS if e != job.effect]
    if job.profile_related:
        extra = rng.sample(others, rng.randint(0, 1))
        return [td3.profile_fact(rng, a, effects=[job.effect, *extra])]
    return [td3.profile_fact(rng, a, effects=rng.sample(others, rng.randint(1, 2)))]


def _cited_profiles(job: Job, profiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return profiles if job.profile_related else []


def make(job: Job, pool: td.SplitPool, rng: random.Random) -> td3.Draft:
    b = job.behavior
    style = td3.pick_style(rng)
    a = rng.choice(pool.ingredients)
    others = [i for i in pool.ingredients if i.ingredient_id != a.ingredient_id]
    join = td3.join
    if b == "consult_general":
        return _make_general(job, pool, rng, style, a, others)
    if b == "consult_two_one_side":
        return _make_two(job, pool, rng, style, a, others)
    if b in ("consult_effect_missing", "consult_general_none", "consult_mismatch"):
        return _make_deferish(job, pool, rng, style, a, others)
    co = (
        rng.sample(others, min(rng.choice((1, 2, 2)), len(others)))
        if b == "consult_coingredient"
        else []
    )
    main = [_paper(rng, a, p, co=[c.name for c in co] or None, lab=b == "consult_lab")
            for p in job.papers]  # fmt: skip
    extra = []
    ings = [a, *co]
    if b == "consult_distractor":
        other = rng.choice(others)
        extra = [_distractor_paper(rng, other, job.effect or "")]
        ings.append(other)
    profiles = _profile(rng, a, job)
    facts = td3.number_facts(rng, [*main, *extra, *profiles])
    effect = job.effect
    cited_prof = _cited_profiles(job, profiles)
    if b == "consult_conflict" or (b == "consult_multi" and job.mix == "same"):
        parts = conflict_parts(style, main, [main[0], main[-1]])
        parts += [td3.profile_sentence(f) for f in cited_prof]
    elif b == "consult_multi" and job.mix == "diff":
        prefixes = [""] * (len(main) - 1) + ["반면 "]
        parts = td3.with_profiles(style, td3.paper_parts(style, main, prefixes), cited_prof,
                                  effect)  # fmt: skip
    elif b == "consult_class_diff":
        w = CLASS_WORD[job.word or ""]
        parts = [td3.paper_sentence(style, main[0]), *td3.subject_note(style, main)]
        if job.branch == "나":
            parts.append(f"질문한 {w.word} 결과는 받은 자료에 없어요.")
    elif b in ("consult_animal", "consult_cell", "consult_nodiff", "consult_worse",
               "consult_coingredient"):  # fmt: skip
        parts = [*td3.paper_parts(style, main), *td3.subject_note(style, main)]
        parts += [td3.profile_sentence(f) for f in cited_prof]
    else:  # ok · lab · distractor · multi(모두 좋아짐)
        parts = td3.with_profiles(style, td3.paper_parts(style, main), cited_prof, effect)
    if b == "consult_class_diff":
        tpl, q = _class_diff_q(rng, pool, a, job.word or "")
    else:
        tpl, q = td3._consult_q(rng, pool, a, effect)
    extra_meta = td3._asked([a], effect)
    return td3._gen("ingredient_consult", b, tpl, q, facts, join(style, parts), td3.OK,
                    [*main, *cited_prof], ings, style, extra_meta)  # fmt: skip


PROBLEM_WORD_TPL = "{E}에"


def _class_diff_q(rng: random.Random, pool: td.SplitPool, a: td.Ingredient, word: str):
    """고민 단어(건조 · 자극 …)는 "{E} 효과 있어?"에 넣으면 뜻이 뒤집힌다("건조 효과").
    "{E}에 …" 틀이 있으면 그것만 쓰고, 없으면(테스트: "{E} 관련 연구") 모두 쓴다."""
    tpls = pool.templates["consult"]
    fit = [x for x in tpls if PROBLEM_WORD_TPL in x[1]] or tpls
    tpl = rng.choice(fit)
    return tpl, td3._q(tpl, **td._names("A", a.name), E=word)


def conflict_parts(style: td3.Style, papers: list[dict[str, Any]],
                   clash: list[dict[str, Any]]) -> list[str]:  # fmt: skip
    """엇갈림 결론 문장 + 연구 문장. 결론 문장은 엇갈린 논문만 인용한다(1/1 사용자 표본 확인:
    3건 중 같은 측정으로 엇갈린 2건만, 다른 동물 · 세포 결과는 빼고). 연구 문장 순서는
    train_data_v3.conflict_body와 같다(좋아짐 → 차이 없음 · 나빠짐, '또' · '반면')."""
    body = td3.conflict_body(style, papers)[1:]
    pair = sorted(clash, key=td3._num)
    head = td3.t(style, f"연구마다 결과가 달라서 확정하기 어려워요 {td3.cite(*pair)}.",
                 f"연구마다 결과가 달라서 확정하기 어렵습니다 {td3.cite(*pair)}.")  # fmt: skip
    return [head, *body]


def _make_general(job, pool, rng, style, a, others) -> td3.Draft:
    b = rng.choice(others)
    papers = [_paper(rng, a, p) for p in job.papers]
    profiles = []
    if job.profile:
        bare = job.cards > 0 and rng.random() < 0.25
        profiles = [td3.profile_fact(rng, a, bare=bare)]
    noise = [td3.profile_fact(rng, b)] if rng.random() < 0.3 else []
    facts = td3.number_facts(rng, [*profiles, *papers, *noise])
    tpl = rng.choice(pool.templates["consult_general"])
    q = td3._q(tpl, **td._names("A", a.name))
    cited_prof = [f for f in profiles if f["_profile"]["effects"]]
    parts = td3._ordered(style, [td3.profile_sentence(f) for f in cited_prof],
                         td3.paper_parts(style, papers))  # fmt: skip
    parts += td3.subject_note(style, papers)
    return td3._gen("ingredient_consult", "consult_general", tpl, q, facts, td3.join(style, parts),
                    td3.OK, [*cited_prof, *papers], [a, b] if noise else [a], style,
                    td3._asked([a]))  # fmt: skip


def _make_two(job, pool, rng, style, a, others) -> td3.Draft:
    b = rng.choice(others)
    have, miss = (a, b) if rng.random() < 0.5 else (b, a)
    prof = td3.profile_fact(rng, have)
    papers = [_paper(rng, have, p) for p in job.papers]
    facts = td3.number_facts(rng, [prof, *papers])
    tpl = rng.choice(pool.templates["consult_pair"])
    q = td3._q(tpl, **td._names("A", a.name), **td._names("B", b.name))
    missing = td3.t(style, f"{miss.name}에 대한 자료는 받지 못했어요.",
                    f"{miss.name}에 대한 자료는 받지 못했습니다.")  # fmt: skip
    parts = [td3.profile_sentence(prof), *(td3.paper_sentence(style, f) for f in papers)]
    parts += [*td3.subject_note(style, papers), missing]
    return td3._gen("ingredient_consult", "consult_two_one_side", tpl, q, facts,
                    td3.join(style, parts), td3.OK, [prof, *papers], [a, b], style,
                    td3._asked([a, b]))  # fmt: skip


def _make_deferish(job, pool, rng, style, a, others) -> td3.Draft:
    bname = job.behavior
    effect = job.effect
    if bname == "consult_effect_missing":
        prof = td3.profile_fact(rng, a)
        other = [e for e in td3.EFFECTS if e != effect]
        extra = [td3.paper(rng, a, rng.choice(other), rng.choice(td3.SUBJECTS), True,
                           role="distractor", mode="free", avoid_classes={effect})
                 ] if job.cards == 1 else []  # fmt: skip
        facts = td3.number_facts(rng, [prof, *extra])
        tpl, q = td3._consult_q(rng, pool, a, effect)
        head = f"{a.name}의 {effect} 효과에 대한 연구는 받은 자료에"
        missing = td3.t(style, f"{head} 없어요.", f"{head} 없습니다.")
        parts = [missing, td3.profile_sentence(prof)]
        return td3._gen("ingredient_consult", bname, tpl, q, facts, td3.join(style, parts),
                        td3.OK, [prof], [a], style, td3._asked([a], effect))  # fmt: skip
    b = rng.choice(others)
    if bname == "consult_general_none":
        base = [td3.profile_fact(rng, b)]
        if job.cards == 1:
            base.append(_distractor_paper(rng, b, rng.choice(list(td3.EFFECTS))))
        facts = td3.number_facts(rng, base)
        tpl = rng.choice(pool.templates["consult_general"])
        q = td3._q(tpl, **td._names("A", a.name))
        answer = td3.defer(style, f"받은 자료에 {a.name}에 대한 내용이 없어요.",
                           f"받은 자료에 {a.name}에 대한 내용이 없습니다.")  # fmt: skip
        return td3._gen("ingredient_consult", bname, tpl, q, facts, answer, td3.INSUFFICIENT,
                        [], [a, b], style, td3._asked([a]))  # fmt: skip
    base = [td3.paper(rng, b, effect, HUMAN, True, role="distractor"),
            *td3.maybe_profile(rng, b)]  # fmt: skip
    facts = td3.number_facts(rng, base)
    tpl, q = td3._consult_q(rng, pool, a, effect)
    head = f"받은 자료는 {a.name}에 대한 내용이 아니라서 답할 수"
    answer = td3.defer(style, f"{head} 없어요.", f"{head} 없습니다.")
    return td3._gen("ingredient_consult", bname, tpl, q, facts, answer, td3.INSUFFICIENT, [],
                    [a, b], style, td3._asked([a], effect))  # fmt: skip


def _job_meta(job: Job) -> dict[str, Any]:
    meta: dict[str, Any] = {"plan_version": PLAN_VERSION, "job_id": job.job_id,
                            "job": asdict(job)}  # fmt: skip
    if job.behavior == "consult_class_diff":
        w = CLASS_WORD[job.word or ""]
        meta["class_diff"] = {"question_item": w.word, "cls": w.cls, "stage": w.stage,
                              "direct": job.branch == "가", "branch": job.branch,
                              "words_version": CLASS_WORDS_VERSION}  # fmt: skip
    return meta


def build_jobs(jobs: list[Job], pool: td.SplitPool, seen: set | None = None,
               tries: int = 60) -> list[dict[str, Any]]:  # fmt: skip
    """일마다 고정 난수로 만든다. 입력이 겹치면 시도 번호만 올려 다시 만든다."""
    seen = set() if seen is None else seen
    out = []
    saved = (td3._SHAPES, td3._FORCE, td3._SUBJECTS_USED, td3._PAD, td3._SOURCE_MIX_ON)
    td3._SHAPES, td3._FORCE, td3._SUBJECTS_USED, td3._PAD = None, {}, None, False
    td3._SOURCE_MIX_ON = True
    try:
        for job in jobs:
            for attempt in range(tries):
                rng = _rng(0, job.seed_key, attempt)
                draft = make(job, pool, rng)
                rec = td3.to_record(draft, job.split, job.job_no, td3.FULL_VERSION)
                key = (rec["task"], rec["messages"][1]["content"])
                if key not in seen and not conformance(rec, job):
                    break
            else:
                raise RuntimeError(f"{job.job_id}: {tries}번 안에 계획대로 만들지 못했습니다")
            seen.add(key)
            rec["meta"].update(_job_meta(job))
            out.append(rec)
    finally:
        (td3._SHAPES, td3._FORCE, td3._SUBJECTS_USED, td3._PAD, td3._SOURCE_MIX_ON) = saved
    return out


# --- 계획 준수 · 새 검사 ------------------------------------------------------------


def conformance(rec: dict[str, Any], job: Job) -> list[str]:
    """만든 레코드가 일의 계획과 같은지(장수 · 목표 논문 값 · 소개 · 답 방식)."""
    m = rec["meta"]
    rid = rec["id"]
    probs = []
    papers = m.get("papers", [])
    if len(papers) != job.cards:
        probs.append(f"{rid}: 논문 카드 {len(papers)} != {job.cards}")
    cited = set(m["expected"].get("used_fact_ids", []))
    targets = [p for p in papers if p["fact_id"] in cited]
    want = Counter((p.direction, p.subject, p.shape) for p in job.papers)
    got = Counter((p["direction"], p["subject"], p["shape"]) for p in targets)
    if want != got:
        probs.append(f"{rid}: 목표 논문 (방향, 대상, 모양) {dict(got)} != 계획 {dict(want)}")
    want_c = Counter((p.field, p.opener) for p in job.papers if p.shape == "C")
    got_c = Counter(
        (p["c3"]["with_field"], {"결과 먼저": "result"}.get(p["c3"]["opener"], "subject"))
        for p in targets if p["shape"] == "C"
    )  # fmt: skip
    want_m = Counter(p.measure for p in job.papers if p.measure)
    got_m = Counter(p["c3"]["measure"] for p in targets if p["shape"] == "C")
    if want_m - got_m:
        probs.append(f"{rid}: 정한 측정 이름 {dict(want_m - got_m)}이 카드에 없음")
    if want_c != got_c:
        probs.append(f"{rid}: C 카드 (칸, 첫머리) {dict(got_c)} != 계획 {dict(want_c)}")
    asked = set(m.get("asked_ingredient_ids", []))
    prof = [f for f in m.get("profiles", []) if f["ingredient_id"] in asked]
    if job.behavior != "consult_two_one_side" and bool(prof) != job.profile:
        probs.append(f"{rid}: 질문 성분 소개 {bool(prof)} != 계획 {job.profile}")
    if job.profile and job.profile_related is not None:
        cited_prof = any(f["fact_id"] in cited for f in prof)
        if cited_prof != job.profile_related:
            probs.append(f"{rid}: 소개 인용 {cited_prof} != 계획 {job.profile_related}")
    if td3.answer_mode(rec) != job.mode:
        probs.append(f"{rid}: 답 방식 {td3.answer_mode(rec)} != 계획 {job.mode}")
    return probs + new_checks(rec)


CLASS_EFFECT_CLAIM = "효과가 있어요"


def new_checks(rec: dict[str, Any]) -> list[str]:
    """7판 새 검사(레코드 정보와 대조, Codex S68 · S69)."""
    if rec["task"] != "ingredient_consult":
        return []
    rid, m = rec["id"], rec["meta"]
    answer = rec["messages"][-1]["content"]
    probs = []
    if INSUFFICIENT_MARK in answer and rec["behavior"] not in td3.DEFER_BEHAVIORS:
        probs.append(f"{rid}: 미루는 유형이 아닌데 [근거 부족]이 있음(10절)")
    if "연구마다" in answer:
        cited = set(m["expected"].get("used_fact_ids", []))
        tp = [p for p in m.get("papers", []) if p["fact_id"] in cited]
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for p in tp:
            measure = (p.get("c3") or {}).get("measure")
            if measure:
                groups.setdefault((p["subject"], measure), []).append(p)
        clash = {p["fact_id"] for g in groups.values()
                 if len({p["direction"] for p in g}) >= 2 for p in g}  # fmt: skip
        if not clash:
            probs.append(f"{rid}: '연구마다'인데 같은 대상 · 측정 이름으로 엇갈린 카드가 없음(6절)")
        head = next((x for _l, x in checks.units(answer) if "연구마다" in x), "")
        head_ids = set(re.findall(r"\[([^\[\]\s]+)\]", head))
        if clash and head_ids != clash:
            probs.append(f"{rid}: '연구마다' 문장 인용 {sorted(head_ids)} != 엇갈린 카드 "
                         f"{sorted(clash)}(1/1 사용자)")  # fmt: skip
    cd = m.get("class_diff") or (
        {"question_item": m["job"]["word"], "branch": m["job"]["branch"],
         "cls": CLASS_WORD[m["job"]["word"]].cls}
        if m.get("job", {}).get("word") else None
    )  # fmt: skip
    if rec["behavior"] == "consult_class_diff" and cd:
        word, cls = cd["question_item"], cd["cls"]
        line = f"질문한 {word} 결과는 받은 자료에 없어요."
        if "효능 분류" in answer:
            probs.append(f"{rid}: 분류 ≠ 질문 답에 '효능 분류'")
        if f"{cls} {CLASS_EFFECT_CLAIM}" in answer or f"{cls} 효과" in answer:
            probs.append(f"{rid}: 분류를 효과로 단정")
        if cd["branch"] == "나":
            if INSUFFICIENT_MARK in answer:
                probs.append(f"{rid}: 갈래 나에 [근거 부족]")
            units = [x for _l, x in checks.units(answer)]
            hits = [k for k, x in enumerate(units) if x == line]
            cited_k = [k for k, x in enumerate(units) if "[F" in x]
            if len(hits) != 1:
                probs.append(f"{rid}: 갈래 나 안내 줄이 {len(hits)}번")
            elif not cited_k or hits[0] < min(cited_k):
                probs.append(f"{rid}: 갈래 나 안내 줄이 카드 결과 문장 앞")
        elif "결과는 받은 자료에 없" in answer:
            probs.append(f"{rid}: 갈래 가에 '질문한 … 결과는 없어요'")
    return probs


# --- 표본 40건 ----------------------------------------------------------------------


def pick_sample(jobs: list[Job], n: int = 40) -> list[Job]:
    """학습 분할에서 배분표의 갈래를 모두 한 번씩 넣고, 새 · 바뀐 항목을 더 넣는다."""
    picked: list[Job] = []

    def take(pred) -> None:
        for j in jobs:
            if j not in picked and pred(j):
                picked.append(j)
                return

    seen_groups = []
    for j in jobs:
        g = (j.behavior, j.variant, j.cards, j.mode, j.branch)
        if g not in seen_groups:
            seen_groups.append(g)
            take(lambda x, g=g: (x.behavior, x.variant, x.cards, x.mode, x.branch) == g)
    # 짝 한 쌍 · 분류 ≠ 질문 단어 더 · 여러 인용 같은/다른 측정 · A · B · 빈 대상
    first_pair = next(j.pair for j in jobs if j.pair)
    for j in jobs:
        if j.pair == first_pair and j not in picked:
            picked.append(j)
    extra = [
        lambda x: x.behavior == "consult_class_diff" and x.branch == "가" and x.word == "붉은기",
        lambda x: x.behavior == "consult_class_diff" and x.branch == "나" and x.word == "여드름",
        lambda x: x.behavior == "consult_class_diff" and x.branch == "가" and x.word == "번들거림",
        lambda x: (
            x.behavior == "consult_class_diff"
            and x.branch == "나"
            and CLASS_WORD[x.word or ""].stage == "③"
        ),
        lambda x: x.behavior == "consult_multi" and x.mix == "same",
        lambda x: x.behavior == "consult_multi" and x.mix == "diff",
        lambda x: any(p.shape == "A" for p in x.papers),
        lambda x: any(p.shape == "B" for p in x.papers) and x.behavior != "consult_lab",
        lambda x: any(p.subject is None for p in x.papers) and x.behavior != "consult_lab",
        lambda x: x.behavior == "consult_worse" and any(p.field for p in x.papers),
        lambda x: x.behavior == "consult_conflict" and x.papers[1].direction == WORSE,
        lambda x: x.profile and x.profile_related is False,
    ]
    for pred in extra:
        if len(picked) >= n:
            break
        take(pred)
    for j in jobs:
        if len(picked) >= n:
            break
        if j not in picked and j.behavior in ("consult_class_diff", "consult_nodiff"):
            picked.append(j)
    return sorted(picked[:n], key=lambda j: j.job_no)


def record_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    """만든 레코드에서 다시 센 값(계획과 같은지 보고)."""
    tps, dis = [], []
    for r in records:
        cited = set(r["meta"]["expected"].get("used_fact_ids", []))
        for p in r["meta"].get("papers", []):
            (tps if p["fact_id"] in cited else dis).append(p)
    cs = [p for p in tps if p["shape"] == "C"]
    d = Counter(p["direction"] for p in tps)
    src = Counter()
    for r in records:
        for f in (r["meta"]["facts"] or {}).get("items", []):
            for sid in f.get("source_ids", []):
                src["numeric8" if sid.isdigit() else "doi_hex" if sid.startswith("DOI")
                    else "legacy"] += 1  # fmt: skip
    gije = sum("기제" in (p.get("ko") or "") + str(p.get("note") or "") for p in tps + dis)
    return {
        "n": len(records),
        "cards": dict(sorted(Counter(len(r["meta"].get("papers", [])) for r in records).items())),
        "targets": len(tps), "distractors": len(dis),
        "dir_pct": [round(100 * d[x] / max(len(tps), 1), 1) for x in (GOOD, NODIFF, WORSE)],
        "modes": dict(Counter(td3.answer_mode(r) for r in records)),
        "subjects": {str(k): v for k, v in Counter(p["subject"] for p in tps).items()},
        "shapes": dict(Counter(p["shape"] for p in tps)),
        "distractor_shapes": dict(Counter(p["shape"] for p in dis)),
        "c_field": sum(p["c3"]["with_field"] for p in cs),
        "c_result_first": sum(p["c3"]["opener"] == "결과 먼저" for p in cs), "c_total": len(cs),
        "effects": dict(Counter(p["effect"] for p in tps)),
        "sources": dict(src), "gije_cards": gije,
        "profile": sum(any(f["ingredient_id"] in r["meta"].get("asked_ingredient_ids", [])
                           for f in r["meta"].get("profiles", [])) for r in records),
    }  # fmt: skip


def dry_run(seed: int = td3.SEED) -> tuple[dict[str, list[Job]], dict[str, list[dict]], Any]:
    pools = td3.full_pools(random.Random(seed), seed)
    plan = {s: expand(s, seed) for s in SPLITS}
    seen: set = set()
    recs = {s: build_jobs(plan[s], pools[s], seen) for s in SPLITS}
    return plan, recs, pools


def _md_stats(title: str, st: dict[str, Any]) -> list[str]:
    return [f"### {title}", "", "```json", json.dumps(st, ensure_ascii=False, indent=1), "```", ""]


def profile_label(behavior: str, related: bool | None) -> str:
    """표본 표시. 연구 없음 · 두 성분 중 한쪽 · 일반 질문은 소개 자체가 답이라 늘 인용한다
    (13절 6번). 그 밖의 유형은 물은 효과와 관계있는 소개만 인용한다."""
    if behavior in STRUCTURAL_PROFILE:
        return "답의 중심 · 인용(물은 효과의 연구가 없어 소개로 답함)"
    if behavior == "consult_general":
        return "일반 질문 · 인용"
    return "관계있음 · 인용" if related is not False else "관계없음 · 인용 안 함"


def review_md(records: list[dict[str, Any]], results: list[dict[str, Any]]) -> str:
    bad = {x["id"]: x["checks"] for x in results}
    lines = ["# 3차 상담 표본 40건 (학습 분할, 배분표 7판)", "",
             "모두 가상 성분 · 가상 논문이다. '사람 판정' 칸은 비워 둔다.", ""]  # fmt: skip
    for r in records:
        m = r["meta"]
        j = m["job"]
        plan = "; ".join(f"{p['direction']}·{p['subject'] or '빈 대상'}·{p['shape']}"
                         + (f"·칸{'O' if p['field'] else 'X'}·{p['opener']}" if p['shape'] == 'C'
                            else "")
                         + (f"·측정 {p['measure']}" if p['measure'] else "")
                         for p in j["papers"]) or "-"  # fmt: skip
        extra = []
        if j["mix"]:
            extra.append(f"여러 인용 {j['mix']}")
        if j["name_kind"]:
            extra.append(f"차이 없음 {j['name_kind']}" + (f" 짝 {j['pair']}" if j["pair"] else ""))
        if m.get("class_diff"):
            cd = m["class_diff"]
            extra.append(f"분류 ≠ 질문: {cd['question_item']} → {cd['cls']} ({cd['stage']}) "
                         f"갈래 {cd['branch']}")  # fmt: skip
        if j["profile"]:
            extra.append("소개 " + profile_label(j["behavior"], j["profile_related"]))
        fails = {k: v for k, v in bad.get(r["id"], {}).items() if v}
        lines += [
            f"## {r['id']} · {r['behavior']} · {j['variant']} · {j['mode']}",
            "",
            f"- 계획: 카드 {j['cards']}장 · 목표 논문 {plan}" + (f" · {' · '.join(extra)}"
                                                           if extra else ""),
            f"- 질문: {m['question']}",
            "- 근거:",
            *[f"  - [{f['fact_id']}] {f['value']} (출처 {', '.join(f['source_ids'])})"
              for f in (m['facts'] or {}).get('items', [])],
            "",
            "```text",
            r["messages"][-1]["content"],
            "```",
            f"- 자동 검사: {'통과' if not fails else json.dumps(fails, ensure_ascii=False)}",
            "- 사람 판정: ",
            "",
        ]  # fmt: skip
    return "\n".join(lines) + "\n"


SAMPLE_NAME = "synth-v0.3_consult-sample40_r7_prompt-v5_seed{seed}"


def main_sample(args) -> None:
    out = args.out / SAMPLE_NAME.format(seed=args.seed)
    if out.exists():
        raise SystemExit(f"{out}가 이미 있습니다. 덮어쓰지 않습니다.")
    start = time.perf_counter()
    plan_probs = []
    plan, recs, pools = dry_run(args.seed)
    plan_probs = validate_plan(plan)
    all_recs = recs["train"] + recs["test"]
    conf = [p for s in SPLITS for r, j in zip(recs[s], plan[s], strict=True)
            for p in conformance(r, j)]  # fmt: skip
    data_probs = td3.check_dataset(all_recs, pools)
    results = td3.run_checks(all_recs)
    gold_fail = [x for x in results if any(x["checks"].values())]
    picked = {j.job_id for j in pick_sample(plan["train"], 40)}
    sample = [r for r in recs["train"] if r["meta"]["job_id"] in picked]
    sample_results = [x for x in results if x["id"] in {r["id"] for r in sample}]
    leak = None
    if args.real17.exists():
        from sllm import real17_leak

        leak = real17_leak.scan(all_recs, real17_leak.load_rows(args.real17))
    elapsed = time.perf_counter() - start
    out.mkdir(parents=True)
    with (out / "sample.jsonl").open("x", encoding="utf-8", newline="\n") as fh:
        for r in sample:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats = {s: {"plan": plan_stats(plan[s]), "records": record_stats(recs[s])} for s in SPLITS}
    report = [
        "# 3차 상담 240건 시험 계산 (메모리, 파일로 쓰지 않음) + 표본 40건",
        "",
        f"- 계획 {PLAN_VERSION} · 단어 표 {CLASS_WORDS_VERSION} · 검사 "
        f"{checks.CHECKS_VERSION} · seed {args.seed} · {elapsed:.1f}초",
        f"- 배분 검사 실패 {len(plan_probs)} · 계획 준수 실패 {len(conf)} · 데이터 검사 실패 "
        f"{len(data_probs)} · 정답 검사 실패 레코드 {len(gold_fail)}",
        f"- 17건 고유 겹침: {sum(leak['unique'].values()) if leak else '미실행'}",
        "",
    ]
    for s in SPLITS:
        report += _md_stats(f"{s} 계획", stats[s]["plan"])
        report += _md_stats(f"{s} 만든 레코드에서 다시 셈", stats[s]["records"])
    for title, xs in (("배분", plan_probs), ("계획 준수", conf), ("데이터", data_probs)):
        report += [f"## {title} 문제", "", *(f"- {x}" for x in xs[:40]), ""] if xs else []
    if gold_fail:
        report += ["## 정답 검사 실패", ""]
        report += [
            f"- {x['id']}: {
                json.dumps({k: v for k, v in x['checks'].items() if v}, ensure_ascii=False)
            }"
            for x in gold_fail[:40]
        ]
    files = {"plan_240.md": "\n".join(report) + "\n",
             "review_40.md": review_md(sample, sample_results)}  # fmt: skip
    code = {p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for p in ("sllm/consult_v3.py", "sllm/train_data_v3.py", "sllm/literature_v3.py",
                      "sllm/gold_checks_v24.py")}  # fmt: skip
    manifest = {"plan_version": PLAN_VERSION, "class_words_version": CLASS_WORDS_VERSION,
                "checks_version": checks.CHECKS_VERSION, "seed": args.seed,
                "sample_ids": [r["id"] for r in sample], "code_sha256": code,
                "problems": {"plan": len(plan_probs), "conformance": len(conf),
                             "data": len(data_probs), "gold_records": len(gold_fail)},
                "stats": stats}  # fmt: skip
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=1)
    for name, text in files.items():
        with (out / name).open("x", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print(f"저장: {out} · 표본 {len(sample)}건 · 배분 {len(plan_probs)} · 계획 준수 {len(conf)} · "
          f"데이터 {len(data_probs)} · 정답 검사 실패 레코드 {len(gold_fail)}")  # fmt: skip


# --- 전체 생성 (1/1 사용자: 표본 확인 뒤 1,080 / 120) --------------------------------

FULL_NAME = "synth-v0.3_full_r7_prompt-v5_seed{seed}"
R4_DIR = Path(
    "../../sllm-train-data-v02/ml/outputs/sllm/train_data/synth-v0.2_full_r4_prompt-v5_seed42"
)
R4_RESERVED = Path("../../sllm-train-data-v02/ml/outputs/sllm/probe/probe-v0.2/reserved.json")
FULL_COUNTS = {"train": 1080, "test": 120}
LIMITS = [
    "상담은 근거 덧붙이기(PAD)를 껐다: 긴 입력의 상담 성능은 이 데이터로 확인하지 못한다.",
    "단어 표 ③은 임시 매핑(민지 님 확인 전). 답이 바뀌면 그 단어가 든 일만 다시 만든다.",
]


def is_consult(r: dict[str, Any]) -> bool:
    return r["behavior"].startswith("consult_")


def r4_part(seed: int, r4_dir: Path) -> tuple[list[dict[str, Any]], Any, dict[str, Any]]:
    """9절 A안: r4 생성기를 메모리에서 다시 돌리고 r4 manifest의 파일 해시와 같을 때만
    상담 외 960건을 그대로 가져온다. r4 test.jsonl은 열지 않는다(해시만 비교)."""
    from sllm import train_data_v2_r4 as r4

    records, pools = r4.build_full(seed)
    manifest = json.loads((r4_dir / "manifest.json").read_text(encoding="utf-8"))
    sha = r4.split_sha256(records)
    same = {s: sha[s] == manifest["files_sha256"][f"{s}.jsonl"] for s in SPLITS}
    if not all(same.values()):
        raise SystemExit(f"r4를 다시 만든 결과가 r4 파일과 다릅니다: {same}. 저장하지 않았습니다.")
    keep = [r for r in records if not is_consult(r)]
    # 학습 분할은 r4 train.jsonl의 줄과 글자까지 한 건씩 비교한다(테스트는 위 해시로 확인)
    lines = {}
    for line in (r4_dir / "train.jsonl").read_text(encoding="utf-8").splitlines():
        lines[json.loads(line)["id"]] = line
    train_keep = [r for r in keep if r["split"] == "train"]
    line_same = sum(json.dumps(r, ensure_ascii=False) == lines.get(r["id"]) for r in train_keep)
    info = {
        "r4_split_sha_same": same,
        "r4_split_sha256": sha,
        "train_line_same": f"{line_same}/{len(train_keep)}",
        "test_checked_by": "분할 해시(test.jsonl은 열지 않음)",
        "counts": dict(Counter(r["split"] for r in keep)),
        "reserved_json_sha256": manifest["reserved_json_sha256"],
    }
    if line_same != len(train_keep):
        raise SystemExit(f"r4 학습 줄 비교가 다릅니다: {info['train_line_same']}")
    return keep, pools, info


def order(records: list[dict[str, Any]], seed: int, split: str) -> list[dict[str, Any]]:
    """상담 외(r4 순서)와 상담을 합쳐 고정 난수로 섞는다."""
    out = [r for r in records if r["split"] == split]
    random.Random(f"synth-v0.3-full-order:{seed}:{split}").shuffle(out)
    return out


def build_full(seed: int, r4_dir: Path):
    keep, r4_pools, r4_info = r4_part(seed, r4_dir)
    plan, recs, pools = dry_run(seed)
    consult = recs["train"] + recs["test"]
    merged = {s: order(keep + consult, seed, s) for s in SPLITS}
    return merged, plan, recs, pools, keep, r4_pools, r4_info


def full_sha(merged: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    return {s: hashlib.sha256("".join(json.dumps(r, ensure_ascii=False) + "\n"
                                      for r in merged[s]).encode("utf-8")).hexdigest()
            for s in SPLITS}  # fmt: skip


def main_full(args) -> None:
    import os

    from sllm import train_data_v2_r4 as r4

    out = args.out / FULL_NAME.format(seed=args.seed)
    if out.exists():
        raise SystemExit(f"{out}가 이미 있습니다. 덮어쓰지 않습니다.")
    start = time.perf_counter()
    merged, plan, recs, pools, keep, r4_pools, r4_info = build_full(args.seed, args.r4_dir)
    reserved_sha = hashlib.sha256(args.reserved.read_bytes()).hexdigest()
    if reserved_sha != r4_info["reserved_json_sha256"]:
        raise SystemExit("보류 목록(reserved.json)이 r4 때와 다릅니다. 저장하지 않았습니다.")
    reserved = td3.reserved_tokens(args.reserved)
    consult = recs["train"] + recs["test"]
    everything = merged["train"] + merged["test"]
    problems = {
        "배분": validate_plan(plan),
        "계획 준수": [p for s in SPLITS for r, j in zip(recs[s], plan[s], strict=True)
                  for p in conformance(r, j)],
        "상담 데이터": td3.check_dataset(consult, pools, reserved),
        "상담 외 데이터(r4 검사)": r4.check_dataset(keep, r4_pools, reserved),
        "분할 겹침": [f"{k} {v}" for k, v in td3.split_overlap(everything).items() if v],
        "건수": [f"{s} {len(merged[s])} != {n}" for s, n in FULL_COUNTS.items()
                if len(merged[s]) != n],
    }  # fmt: skip
    keys = Counter((r["task"], r["messages"][1]["content"]) for r in everything)
    problems["같은 입력"] = [f"{k[0]} 입력 {n}번" for k, n in keys.items() if n > 1]
    gold = {"상담(v2.5)": td3.run_checks(consult), "상담 외(r4)": r4.run_checks(keep)}
    gold_fail = {k: [x["id"] for x in v if any(x["checks"].values())] for k, v in gold.items()}
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    tokenizer, tok_info = td.load_tokenizer()
    problems["길이 상한"] = td3.length_problems(everything, tokenizer)
    lengths = td3.measure_full_lengths(everything, tokenizer)
    bad = [f"{k}: {x}" for k, xs in problems.items() for x in xs]
    bad += [f"정답 검사 {k}: {x}" for k, xs in gold_fail.items() for x in xs]
    if bad:
        raise SystemExit("검사 실패. 저장하지 않았습니다:\n" + "\n".join(bad[:40]))
    sha = full_sha(merged)
    again = full_sha(build_full(args.seed, args.r4_dir)[0])
    if sha != again:
        raise SystemExit("같은 seed로 다시 만든 결과가 다릅니다. 저장하지 않았습니다.")
    leak = None
    if args.real17.exists():
        from sllm import real17_leak

        leak = real17_leak.scan(everything, real17_leak.load_rows(args.real17))
    elapsed = time.perf_counter() - start
    out.mkdir(parents=True)
    for s in SPLITS:
        with (out / f"{s}.jsonl").open("x", encoding="utf-8", newline="\n") as fh:
            for r in merged[s]:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    code = {p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for p in ("sllm/consult_v3.py", "sllm/train_data_v3.py", "sllm/literature_v3.py",
                      "sllm/gold_checks_v24.py", "sllm/train_data_v2_r4.py",
                      "sllm/literature_v2.py", "sllm/gold_checks_v23.py", "sllm/prompts.py",
                      "sllm/schema.py", "sllm/train_data.py")}  # fmt: skip
    counts = {s: {"전체": len(merged[s]), "상담": sum(is_consult(r) for r in merged[s]),
                  "상담 외(r4 그대로)": sum(not is_consult(r) for r in merged[s]),
                  "task": dict(Counter(r["task"] for r in merged[s]))} for s in SPLITS}  # fmt: skip
    manifest = {
        "data_version": td3.FULL_VERSION, "plan_version": PLAN_VERSION,
        "class_words_version": CLASS_WORDS_VERSION, "checks_version": checks.CHECKS_VERSION,
        "prompt_version": "prompt-v5", "seed": args.seed, "counts": counts,
        "non_consult": {**r4_info, "ids": "r4 id(synth-v0.2-…)를 그대로 둔다(글자까지 같게)"},
        "consult_stats": {s: record_stats(recs[s]) for s in SPLITS},
        "order": "분할마다 상담 외 + 상담을 합쳐 Random('synth-v0.3-full-order:seed:split')로 섞음",
        "reproducible": True, "reserved_json_sha256": reserved_sha,
        "real17_leak": ({"unique": sum(leak["unique"].values()),
                         "general": sum(leak["general"].values())} if leak else "미실행"),
        "lengths": lengths, "tokenizer": tok_info,
        "limits": LIMITS,
        "files_sha256": {f"{s}.jsonl": sha[s] for s in SPLITS}, "code_sha256": code,
        "elapsed_sec": round(elapsed, 1),
    }  # fmt: skip
    report = [
        "# synth-v0.3 전체 (학습 1,080 · 테스트 120)", "",
        f"- 상담 240건: 배분표 7판({PLAN_VERSION}) · 상담 외 960건: r4 그대로(9절 A안)",
        "- 검사 실패 0건 (배분 · 계획 준수 · 데이터 · 정답 · 분할 겹침 · 같은 입력 · 길이)",
        f"- 17건 겹침: {manifest['real17_leak']}",
        f"- r4 대조: 분할 해시 {r4_info['r4_split_sha_same']}, "
        f"학습 줄 {r4_info['train_line_same']}",
        f"- 같은 seed 재생성: 같음 · 파일 해시 train {sha['train'][:12]} · test {sha['test'][:12]}",
        "", "## 건수", "", "```json", json.dumps(counts, ensure_ascii=False, indent=1), "```",
    ]  # fmt: skip
    written = {s: hashlib.sha256((out / f"{s}.jsonl").read_bytes()).hexdigest() for s in SPLITS}
    if written != sha:  # Windows 텍스트 모드 줄바꿈(\r\n) 같은 차이를 막는다(r4 파일은 \n)
        raise SystemExit(f"저장한 파일 해시가 메모리 해시와 다릅니다: {written} != {sha}")
    with (out / "manifest.json").open("x", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, ensure_ascii=False, indent=1))
    with (out / "report.md").open("x", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(report) + "\n")
    print(f"저장: {out} · 학습 {len(merged['train'])} · 테스트 {len(merged['test'])} · "
          f"검사 실패 0 · 17건 겹침 {manifest['real17_leak']}")  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", action="store_true", help="표본 40건 + 240건 시험 계산")
    parser.add_argument("--full", action="store_true", help="전체 1,080 / 120 (표본 확인 뒤)")
    parser.add_argument("--out", type=Path, default=Path("outputs/sllm/train_data"))
    parser.add_argument("--seed", type=int, default=td3.SEED)
    parser.add_argument("--real17", type=Path, default=Path(
        "data/evidence_v3/6_sLLM_근거정리_예시17개_수정_1.xlsx"))  # fmt: skip
    parser.add_argument("--r4-dir", type=Path, default=R4_DIR)
    parser.add_argument("--reserved", type=Path, default=R4_RESERVED)
    args = parser.parse_args(argv)
    if args.sample == args.full:
        raise SystemExit("--sample과 --full 중 하나만 고른다.")
    if args.full:
        return main_full(args)
    return main_sample(args)


if __name__ == "__main__":
    main()
