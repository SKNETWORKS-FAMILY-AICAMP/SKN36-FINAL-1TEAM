"""실제 근거 로더 real-v0.1 — 민지 v12 논문 문장으로 성분 상담 학습 문항 초안을 만든다.

실행 (ml 폴더에서):
    .venv/Scripts/python -m sllm.real_evidence            # 만들기
    .venv/Scripts/python -m sllm.real_evidence --check-tokens   # 프롬프트 토큰 길이도 잰다

무엇을 만드나
- 성분 상담(ingredient_consult) 문항의 입력(system · user 메시지)과 근거 · 출처 · 표시 칸.
- 문항 종류는 합성 데이터(train_data.py)와 같다.
  consult_ok          질문한 성분의 근거만 받는다.
  consult_distractor  질문한 성분 근거 + 다른 성분 근거 1~2개를 받는다(질문한 성분 것만 써야 함).
  consult_insufficient 다른 성분 근거만 받는다(근거 부족).
- 근거 구성은 서비스(backend evidence.find_evidence)와 같다: 성분마다 성분 소개
  (ingredient_profile) + 기능성 고시(functional_notice, 있을 때) + 논문 문장 1~2개(literature).
  논문 문장은 민지 파일의 service_fact를 그대로 쓴다(앞에 "성분명(INCI) 관련 논문:"이 붙은 값).

지켜야 할 한계 (Codex S9 반영)
- **초안이다.** 정답(gold)은 비워 두고(null) draft_only=true로 둔다. 한국어 정답 방식은
  12/27 멘토링에서 정한다. export_training은 근거 검수 통과 + 정답 승인 문항만 내보낸다.
- 번역 · 검수는 아직 하지 않았다: translation_status · review_status = pending.
  출처 표시 문구(ATTRIBUTION_NOTICE)는 검수가 끝난 뒤 내보낼 때 붙인다.
- valid · test는 **내부 점검용**이다. 나지인님 공식 평가(고정 Test)와 다르다.
- 모델 입력 · 인용 ID는 service_fact.fact_id이고, EV 번호는 evidence_id(검수 · 원문 추적용)다.
- 이번 결과의 프롬프트는 prompt-v3다. v4가 확정되면 --prompt-version으로 다시 만들고 검사한다.
- 실제 문장은 저장소에 넣지 않는다. 입력 · 출력은 모두 깃 제외 폴더(ml/data, ml/outputs)에 있다.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import gold_rules as gold
from sllm.prompts import PROMPT_VERSION, build_messages
from sllm.schema import INSUFFICIENT, OK, adapt_facts, parse_citations

DATA_VERSION = "real-v0.1"
SEED = 42
TASK = "ingredient_consult"
SPLITS = ("train", "valid", "test")
FOLD_SPLIT = {1: "train", 2: "train", 3: "train", 4: "valid", 5: "test"}
BEHAVIORS = ("consult_ok", "consult_distractor", "consult_insufficient")
# 문항 수. train은 합성 상담(96 · 48 · 48)과 같은 2:1:1, 실제:합성 1:1(시작값).
# valid · test는 늘리지 않고 내부 점검에 필요한 만큼만 만든다.
COUNTS: dict[str, dict[str, int]] = {
    "train": {"consult_ok": 96, "consult_distractor": 48, "consult_insufficient": 48},
    "valid": {"consult_ok": 40, "consult_distractor": 20, "consult_insufficient": 20},
    "test": {"consult_ok": 40, "consult_distractor": 20, "consult_insufficient": 20},
}
MAX_PAPER_FACTS = 2  # 서비스와 같다(backend evidence.MAX_PAPER_FACTS)
TARGET_K_WEIGHTS = {1: 5, 2: 3}  # 합성 consult_ok의 1 · 2개 비중(5:3)과 같다
OTHER_K = (1, 2)  # 다른 성분 문장 수(합성과 같다)
CAP_PER_INGREDIENT = 12  # 한 성분이 질문 성분으로 나오는 최대 문항 수
EFFECT_TEMPLATE_RATE = 0.7  # 효능을 묻는 질문 비율(나머지는 일반 질문)
CAUTION_DIRECTIONS = ("섞임", "차이 없음")
HUMAN_SUBJECT = "사람"

# 서비스 근거 형식(backend evidence.py)
PROFILE_KIND, FUNCTIONAL_KIND, PAPER_KIND = "ingredient_profile", "functional_notice", "literature"
FUNCTIONAL_SOURCE_ID = "8"

GOLD_STATUS_DRAFT = "정답 방식 미정 · 검수 전 임시본"
GOLD_STATUS_APPROVED = "승인"
REVIEW_PASS = "pass"
PENDING = "pending"
TRANSLATION_DONE = "done"  # 번역 · 요약을 사람이 검수까지 마친 상태
RETRIES = 5  # 문항 하나를 만들 때 다른 성분으로 다시 시도하는 횟수
ATTRIBUTION_NOTICE = "AI로 번역·요약 후 사람이 검수함"  # 검수 완료 뒤 내보낼 때만 붙인다

ML_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = ML_DIR / "data" / "pr_sllm_20261226"
OUT_DIR = ML_DIR / "outputs" / "sllm" / "real_evidence" / DATA_VERSION
INPUTS = {
    "evidence": "evidence_candidates_1294_구분유지.jsonl",
    "neo4j": "evidence_neo4j_v12.csv",
    "licenses": "논문_라이선스_버전.csv",
    "ingredients": "ingredients_v12.csv",
}
# 민지 v12(2026-12-26). 다른 파일이 들어오면 멈춘다(바뀐 파일로 만들려면 값을 고치고 기록한다).
EXPECTED_SHA256 = {
    "evidence": "337a27db9a3a472408e5460800a19e748e473f72459a703e6da2c1b172f96484",
    "neo4j": "1d8da96054191e0f59a7a01b55856278d5a249bfcdfb4a30035dc56361bd5355",
    "licenses": "29c717822bb2d45193600eb028dc8ec48f9b45aac53f4d6f70ae8a7889d8a70c",
    "ingredients": "7bc6ab5458a9b7056c7d4adc1141cb3a5026442a90649218ce84720414094960",
}
CODE_DIR = Path(__file__).resolve().parent
SOURCE_FILES = ("real_evidence.py", "prompts.py", "schema.py", "gold_rules.py")

# 서비스와 다른 점(알고 쓰는 것). manifest에 그대로 남긴다.
# meta.expected 칸의 뜻(정답 생성 · 내보내기 검사에서 쓴다)
EXPECTED_SEMANTICS = {
    "used_fact_ids": "정답이 반드시 모두 인용해야 하는 근거(질문 성분의 논문 문장)",
    "allowed_fact_ids": "정답이 인용해도 되는 근거(질문 성분 블록 전체). 소개 · 고시 근거는 "
    "그 내용(이름 · 효능 분류 · 고시 함량)에만 쓴다",
}

KNOWN_DIFFERENCES = (
    "backend evidence.py는 논문 근거를 fact_id 'paper:성분:논문:순번', value '문장. (연도)'로 "
    "만든다. 이 데이터는 민지 v12 service_fact(fact_id 'paper:성분:논문:해시', value 앞에 "
    "'성분명(INCI) 관련 논문:')를 쓴다. 서비스 형식이 확정되면 그 형식으로 다시 만든다.",
)

# --- 질문 템플릿 (분할마다 따로: 같은 문장 틀이 두 분할에 나오지 않는다) ----------

TEMPLATES: dict[str, tuple[str, ...]] = {
    "effect": (
        "{A}의 {E} 효과 근거를 알려 줘.",
        "{A_이} {E}에 도움이 되는지 근거로 설명해 줘.",
        "{E} 목적으로 {A_을} 쓰려는데 근거가 있어?",
        "{A} {E} 관련 연구 결과를 정리해 줘.",
        "{A_은} {E} 쪽으로 어떤 근거가 있어?",
        "{E} 기획에 {A_을} 넣으려고 해. 받은 근거로 설명해 줘.",
    ),
    "general": (
        "{A_은} 어떤 근거가 있는 성분이야?",
        "{A} 관련 논문 근거를 정리해 줘.",
        "{A}에 대해 근거 위주로 설명해 줘.",
        "{A_을} 제품에 넣으려는데 알려진 근거가 있어?",
    ),
}


# --- 제외 · 표시 규칙 (민지 확인, 2026-12-26) -----------------------------------


@dataclass(frozen=True)
class Rules:
    excluded_papers: dict[str, str]  # 논문 → 빼는 이유
    doaj_allowed: dict[str, str]  # 학술지 단위(DOAJ)로 적혀 있지만 논문에서 확인한 논문 → 근거
    sebum: dict[str, str]  # evidence_id → "pore" | "acne" (효능은 피지, 원문 결과는 모공 · 여드름)


_DOAJ_PAPER_NOT_CONFIRMED = "학술지 단위(DOAJ)로만 확인, 논문에서 CC BY 확인 안 됨(민지 12/26)"
_PORE = (
    "EV-93246cd59b40 EV-6e18eb00f4b2 EV-13b8ac806322 EV-c12d84c82c89 EV-6434adb00ae4 "
    "EV-4505d137d5d6 EV-2fcb217391a1 EV-87140982a23a"
).split()
_ACNE = (
    "EV-f5ebd5e76bed EV-e40731cca684 EV-8475df6d6eae EV-b378d44c564c EV-96c60c92908f "
    "EV-067b73bb0b80 EV-59fec3d8ee7a EV-b8f44ba906f1 EV-ac5732e4f855 EV-52e37f16a369 "
    "EV-e65288e1c365 EV-1f785664a4c4 EV-dd8c436d0631 EV-78a8cfc93c84 EV-4cdcc71d1669 "
    "EV-5fb8b4f201ea EV-9277210b4f90 EV-629be0c3ee2f EV-cbd16f19934c EV-bb7ce7192049 "
    "EV-625f65425125 EV-d2b5c1fa7fe4 EV-f3f40fede4cf EV-1104f8c09e68 EV-1f82fd94c259 "
    "EV-4e1f60f2cbf0 EV-8258fd03302b EV-d9ca5e9c59ce EV-4421743620cf EV-5d1bfb33ef06 "
    "EV-fc1f27445f12 EV-afb2f7ce8abc EV-a0e200996724 EV-36d2487d1c95 EV-d306abbe303b"
).split()

DEFAULT_RULES = Rules(
    excluded_papers={
        "PMC12571181": "라이선스 버전 확인 필요(민지 12/26)",
        "DOI611e428b4b3c": _DOAJ_PAPER_NOT_CONFIRMED,
        "DOI2ea99141d4b0": _DOAJ_PAPER_NOT_CONFIRMED,
        "DOI0cf47376c9b0": _DOAJ_PAPER_NOT_CONFIRMED,
        "DOI0e1663b842d9": _DOAJ_PAPER_NOT_CONFIRMED,
        "DOIaba59301a2c8": _DOAJ_PAPER_NOT_CONFIRMED,
        "DOI4ce82a908379": _DOAJ_PAPER_NOT_CONFIRMED,
        "DOI8b9e3431387d": _DOAJ_PAPER_NOT_CONFIRMED,
    },
    doaj_allowed={
        p: "민지 확인 2026-12-26: 논문 페이지 · PDF에서 CC BY 4.0 확인(원본 CSV는 DOAJ로 적힘)"
        for p in ("DOI91c2d2625e86", "DOI98f802c32a75", "DOI972696a1638f", "DOI7fffc6e9315d")
    },
    sebum={**{e: "pore" for e in _PORE}, **{e: "acne" for e in _ACNE}},
)


class LoaderError(Exception):
    """입력 · 규칙 · 누수 검사에 실패하면 멈춘다."""


# --- 자료 모양 ---------------------------------------------------------------


@dataclass(frozen=True)
class Paper:
    paper_id: str
    year: str
    authors: str
    url: str
    license: str
    version: str
    license_url: str
    checked_where: str


@dataclass(frozen=True)
class IngredientInfo:
    ingredient_id: str
    name: str
    inci: str
    effects: tuple[str, ...]
    functional: str
    source_id: str
    aliases: tuple[str, ...] = ()  # 별칭 · 대한화장품협회 이름(방해 근거 이름 검사용)


@dataclass(frozen=True)
class Label:
    subject: str
    direction: str
    condition: str


@dataclass(frozen=True)
class Sentence:
    evidence_id: str
    ingredient_id: str
    split: str
    effects: tuple[str, ...]
    labels: dict[str, Label]
    service_fact: dict[str, Any]
    paper: Paper
    sebum: str | None

    @property
    def fact_id(self) -> str:
        return self.service_fact["fact_id"]

    def flags(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        mixed = sorted({lab.direction for lab in self.labels.values()} & set(CAUTION_DIRECTIONS))
        if mixed:
            out["direction_caution"] = mixed
        subjects = sorted({lab.subject for lab in self.labels.values()})
        if not any(HUMAN_SUBJECT in s for s in subjects):
            out["subject_caution"] = subjects
        if self.sebum:
            out["sebum_reframe"] = self.sebum
        return out


# --- 읽기 --------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def check_inputs(data_dir: Path, expected: dict[str, str] | None) -> dict[str, dict[str, Any]]:
    """입력 파일 sha256을 확인한다. expected=None이면 기록만 한다(고정하지 않음)."""
    found = {}
    for key, name in INPUTS.items():
        path = data_dir / name
        if not path.exists():
            raise LoaderError(f"입력 파일이 없습니다: {path}")
        digest = sha256_file(path)
        if expected is not None and expected.get(key) != digest:
            raise LoaderError(
                f"{name}의 sha256이 고정값과 다릅니다({digest[:12]}…). "
                "새 파일이면 EXPECTED_SHA256을 고치고 이유를 기록하세요."
            )
        found[key] = {"file": name, "sha256": digest}
    return found


_PG_ITEM = re.compile(r'"((?:[^"\\]|\\.)*)"|([^,{}"]+)')


def parse_effects(raw: str) -> tuple[str, ...]:
    """PostgreSQL 배열 글자 '{"미백","장벽"}' → ("미백", "장벽"). 순서를 지킨다.

    따옴표 안의 쉼표는 나누지 않는다('{"1,10-데칸디올"}' → 한 항목).
    """
    raw = raw.strip()
    if not raw or raw == "{}":
        return ()
    if not (raw.startswith("{") and raw.endswith("}")):
        raise LoaderError(f"배열 모양이 이상합니다: {raw!r}")
    items = []
    for quoted, bare in _PG_ITEM.findall(raw[1:-1]):
        text = (quoted.replace('\\"', '"') if quoted else bare).strip()
        if text:
            items.append(text)
    return tuple(items)


def norm_sentence(text: str) -> str:
    """연결용 문장 키. 공백과 끝 마침표만 맞춘다.

    대소문자도 그대로 둔다(1 mM과 1 mm처럼 단위가 합쳐지지 않게). 숫자 · 부호도 그대로다.
    """
    return " ".join(text.split()).rstrip(".")


def load_papers(rows: list[dict[str, str]]) -> dict[str, Paper]:
    papers = {}
    for r in rows:
        pid = r["paper_id"]
        if pid in papers:
            raise LoaderError(f"라이선스 표에 논문이 두 번 있습니다: {pid}")
        papers[pid] = Paper(
            pid, r["연도"], r["저자"], r["원문 URL"], r["라이선스"], r["버전"],
            r["라이선스 링크"], r["확인한 곳"],
        )  # fmt: skip
    return papers


def load_ingredients(rows: list[dict[str, str]]) -> dict[str, IngredientInfo]:
    out: dict[str, IngredientInfo] = {}
    for r in rows:
        ing_id = r["ingredient_id"]
        if ing_id in out:
            raise LoaderError(f"성분 표에 같은 ID가 두 번 있습니다: {ing_id}")
        aliases = parse_effects(r.get("aliases", "")) + parse_effects(r.get("kcia_names", ""))
        out[ing_id] = IngredientInfo(
            ing_id, r["name_ko"], r["inci_name"], parse_effects(r["effect_codes"]),
            r["kr_functional"].strip(), r["source_id"].strip(), aliases,
        )  # fmt: skip
    return out


# --- 문장 고르기 (제외 · 보류 · 표시) ------------------------------------------


def _check_paper_rules(papers: dict[str, Paper], rules: Rules) -> None:
    for pid in list(rules.excluded_papers) + list(rules.doaj_allowed):
        if pid not in papers:
            raise LoaderError(f"규칙에 있는 논문이 라이선스 표에 없습니다: {pid}")
    both = set(rules.excluded_papers) & set(rules.doaj_allowed)
    if both:
        raise LoaderError(f"제외와 허용 목록에 함께 있는 논문: {sorted(both)}")


def _license_problem(paper: Paper, rules: Rules) -> str | None:
    """쓸 수 없는 라이선스면 이유. 제외 목록에 없는데 걸리면 멈춘다(사람이 판단해야 함)."""
    if "DOAJ" in paper.checked_where and paper.paper_id not in rules.doaj_allowed:
        return "학술지 단위(DOAJ)로만 확인"
    if not paper.license.startswith("CC BY ") or not paper.license_url:
        return f"라이선스 확인 필요({paper.license})"
    return None


def select_sentences(
    evidence: list[dict[str, Any]],
    neo4j: list[dict[str, str]],
    papers: dict[str, Paper],
    ingredients: dict[str, IngredientInfo],
    rules: Rules,
    keep_evidence_ids: set[str] | None = None,
) -> tuple[list[Sentence], dict[str, Any]]:
    """제외(규칙) → 보류(자료 문제) 순서로 거른다. 보류 · 제외 모두 이유를 남긴다."""
    _check_paper_rules(papers, rules)
    labels: dict[tuple[str, str, str, str], set[Label]] = defaultdict(set)
    raw_variants: dict[tuple[str, str, str, str], set[str]] = defaultdict(set)
    for r in neo4j:
        key = (r["ingredient_id"], r["paper_id"], norm_sentence(r["sentence"]), r["effect_code"])
        labels[key].add(Label(r["test_subject"], r["result_direction"], r["test_condition"]))
        raw_variants[key].add(r["sentence"])

    by_id = {}
    for row in evidence:
        eid = row["fact"]["fact_id"]
        if eid in by_id:
            raise LoaderError(f"evidence_id가 두 번 나옵니다: {eid}")
        by_id[eid] = row
    for eid, kind in rules.sebum.items():
        if eid not in by_id:
            raise LoaderError(f"피지 목록에 있는데 파일에 없는 문장: {eid}")
        if "피지" not in by_id[eid]["effects"] or kind not in ("pore", "acne"):
            raise LoaderError(f"피지 목록 문장의 효능 · 종류가 맞지 않습니다: {eid}")

    excluded: dict[str, list[str]] = defaultdict(list)
    held: dict[str, list[str]] = defaultdict(list)
    service_ids: dict[str, str] = {}
    out: list[Sentence] = []
    for row in evidence:
        eid, fact, svc = row["fact"]["fact_id"], row["fact"], row["service_fact"]
        if row.get("fold") not in FOLD_SPLIT:
            raise LoaderError(f"fold 값이 이상합니다: {eid}")
        if svc.get("source_ids") != fact.get("source_ids") or len(fact["source_ids"]) != 1:
            raise LoaderError(f"fact와 service_fact의 출처가 다릅니다: {eid}")
        sid = svc["fact_id"]
        if sid in service_ids:
            raise LoaderError(f"service_fact.fact_id가 두 문장에 쓰였습니다: {sid}")
        service_ids[sid] = eid
        pid = fact["source_ids"][0]
        if row.get("service_deferred"):
            excluded["보류 표시(service_deferred)"].append(eid)
            continue
        if pid in rules.excluded_papers:
            excluded[rules.excluded_papers[pid]].append(eid)
            continue
        if pid not in papers:
            held["출처 표에 없는 논문"].append(eid)
            continue
        problem = _license_problem(papers[pid], rules)
        if problem:
            raise LoaderError(f"{pid}: {problem}. 제외 규칙에 넣을지 사람이 판단하세요.")
        ing = ingredients.get(row["ingredient_id"])
        if ing is None or not ing.source_id:
            held["성분 표에 없음"].append(eid)
            continue
        if keep_evidence_ids is not None and eid not in keep_evidence_ids:
            held["검수 미통과"].append(eid)
            continue
        found: dict[str, Label] = {}
        reason = None
        for effect in row["effects"]:
            key = (row["ingredient_id"], pid, norm_sentence(fact["value"]), effect)
            cands = labels.get(key, set())
            if not cands:
                reason = "Neo4j 값 없음"
            elif len(cands) > 1:
                reason = "Neo4j 값 엇갈림"
            elif not next(iter(cands)).direction:
                reason = "결과 방향 빈칸"
            else:
                found[effect] = next(iter(cands))
            if reason:
                break
        if reason or not row["effects"]:
            held[reason or "효능 없음"].append(eid)
            continue
        out.append(
            Sentence(
                eid,
                row["ingredient_id"],
                FOLD_SPLIT[row["fold"]],
                tuple(row["effects"]),
                found,
                svc,
                papers[pid],
                rules.sebum.get(eid),
            )  # fmt: skip
        )
    report = {
        "rows": len(evidence),
        "excluded": {k: sorted(v) for k, v in sorted(excluded.items())},
        "held": {k: sorted(v) for k, v in sorted(held.items())},
        "used": len(out),
        "used_by_split": dict(Counter(s.split for s in out)),
        # 공백 · 끝 마침표만 다른 원문이 한 키로 합쳐진 수(내용 차이는 아님, 참고용)
        "neo4j_keys_with_raw_variants": sum(len(v) > 1 for v in raw_variants.values()),
    }
    return out, report


# --- 문항 만들기 --------------------------------------------------------------


def _names(prefix: str, name: str) -> dict[str, str]:
    return {
        prefix: name,
        f"{prefix}_은": gold.josa(name, "은/는"),
        f"{prefix}_이": gold.josa(name, "이/가"),
        f"{prefix}_을": gold.josa(name, "을/를"),
    }


def assign_templates(rng: random.Random) -> dict[str, dict[str, list[tuple[str, str]]]]:
    """템플릿을 분할에 먼저 배정한다(test 1 · valid 1 · 나머지 train)."""
    out: dict[str, dict[str, list[tuple[str, str]]]] = {s: {} for s in SPLITS}
    for group, texts in TEMPLATES.items():
        order = list(range(len(texts)))
        rng.shuffle(order)
        cut = {"test": order[:1], "valid": order[1:2], "train": order[2:]}
        for split, idx in cut.items():
            out[split][group] = [(f"real-{group}-{k + 1}", texts[k]) for k in sorted(idx)]
    return out


def profile_fact(ing: IngredientInfo) -> dict[str, Any]:
    effects = f"({'·'.join(ing.effects)})" if ing.effects else ""
    return {
        "fact_id": f"ingredient:{ing.ingredient_id}",
        "kind": PROFILE_KIND,
        "value": ing.name + effects,
        "source_ids": [ing.source_id],
    }


def functional_fact(ing: IngredientInfo) -> dict[str, Any] | None:
    if not ing.functional:
        return None
    return {
        "fact_id": f"functional:{ing.ingredient_id}",
        "kind": FUNCTIONAL_KIND,
        "value": f"{ing.name} 식약처 기능성화장품 고시 함량: {ing.functional}",
        "source_ids": [FUNCTIONAL_SOURCE_ID],
    }


def mentions(text: str, ing: IngredientInfo) -> bool:
    """문장에 그 성분 이름(한글 · INCI)이 나오는지. 나오면 다른 성분 근거로 쓰지 않는다."""
    low = text.casefold()
    names = [ing.name, ing.inci, *ing.aliases]
    return any(n and len(n) >= 3 and n.casefold() in low for n in names)


@dataclass
class Item:
    behavior: str
    question_ingredient: str
    question: str
    template_id: str
    question_effect: str | None
    blocks: list[tuple[str, list[Sentence]]]  # (성분, 그 성분의 논문 문장) — 받은 순서
    roles: dict[str, str] = field(default_factory=dict)  # evidence_id → target | other


class SplitBuilder:
    """한 분할 안의 문장만으로 문항을 만든다(방해 근거도 같은 분할 안에서만 고른다)."""

    def __init__(
        self,
        split: str,
        sentences: list[Sentence],
        ingredients: dict[str, IngredientInfo],
        templates: dict[str, list[tuple[str, str]]],
        rng: random.Random,
        cap: int,
    ):
        self.split, self.rng, self.cap = split, rng, cap
        self.ingredients, self.templates = ingredients, templates
        self.by_ing: dict[str, list[Sentence]] = defaultdict(list)
        for s in sentences:
            self.by_ing[s.ingredient_id].append(s)
        for items in self.by_ing.values():  # 서비스처럼 최근 연도 먼저, 같으면 ID 순서
            items.sort(key=lambda s: (-int(s.paper.year or 0), s.evidence_id))
        self.ing_ids = sorted(self.by_ing)
        self.used_target: set[str] = set()
        self.question_count: Counter[str] = Counter()
        self.role_use: dict[str, Counter[str]] = {"target": Counter(), "other": Counter()}
        self.shortfall: dict[str, int] = {}

    # 질문
    def _question(self, ing_id: str, effects: Iterable[str]) -> tuple[str, str, str | None]:
        name = self.ingredients[ing_id].name
        effects = sorted(set(effects))
        if effects and self.rng.random() < EFFECT_TEMPLATE_RATE:
            tid, text = self.rng.choice(self.templates["effect"])
            effect = self.rng.choice(effects)
            return text.format(**_names("A", name), E=effect), tid, effect
        tid, text = self.rng.choice(self.templates["general"])
        return text.format(**_names("A", name)), tid, None

    # 목표 문장: 질문 성분 · 한 효능의 아직 안 쓴 문장 1~2개
    def _pick_target(self) -> tuple[str, str, list[Sentence]] | None:
        cands = [
            i
            for i in self.ing_ids
            if self.question_count[i] < self.cap
            and any(s.evidence_id not in self.used_target for s in self.by_ing[i])
        ]
        if not cands:
            return None
        ing_id = self.rng.choice(cands)
        free = [s for s in self.by_ing[ing_id] if s.evidence_id not in self.used_target]
        effect = self.rng.choice(sorted({e for s in free for e in s.effects}))
        pool = [s for s in free if effect in s.effects]
        k = self.rng.choices(list(TARGET_K_WEIGHTS), weights=list(TARGET_K_WEIGHTS.values()))[0]
        chosen = self.rng.sample(pool, min(k, len(pool), MAX_PAPER_FACTS))
        chosen.sort(key=lambda s: self.by_ing[ing_id].index(s))
        for s in chosen:
            self.used_target.add(s.evidence_id)
            self.role_use["target"][s.evidence_id] += 1
        return ing_id, effect, chosen

    # 다른 성분 문장: 질문 성분 이름이 안 나오는 문장 중 덜 쓴 것부터
    def _pick_other(self, ing_id: str) -> tuple[str, list[Sentence]] | None:
        target = self.ingredients[ing_id]
        others = [i for i in self.ing_ids if i != ing_id]
        self.rng.shuffle(others)
        for other in others:
            pool = [s for s in self.by_ing[other] if not mentions(s.service_fact["value"], target)]
            if not pool:
                continue
            self.rng.shuffle(pool)
            pool.sort(key=lambda s: self.role_use["other"][s.evidence_id])
            chosen = pool[: min(self.rng.choice(OTHER_K), MAX_PAPER_FACTS)]
            chosen.sort(key=lambda s: self.by_ing[other].index(s))
            for s in chosen:
                self.role_use["other"][s.evidence_id] += 1
            return other, chosen
        return None

    def make(self, behavior: str) -> Item | None:
        if behavior == "consult_insufficient":
            cands = [i for i in self.ing_ids if self.question_count[i] < self.cap]
            if not cands:
                return None
            ing_id = self.rng.choice(cands)
            other = self._pick_other(ing_id)
            if other is None:
                return None
            effects = {e for s in self.by_ing[ing_id] for e in s.effects}
            q, tid, eff = self._question(ing_id, effects)
            self.question_count[ing_id] += 1
            item = Item(behavior, ing_id, q, tid, eff, [other])
        else:
            picked = self._pick_target()
            if picked is None:
                return None
            ing_id, effect, target = picked
            blocks = [(ing_id, target)]
            if behavior == "consult_distractor":
                other = self._pick_other(ing_id)
                if other is None:  # 고른 목표 문장을 되돌린다(못 만든 문항이 문장을 쓰지 않게)
                    for s in target:
                        self.used_target.discard(s.evidence_id)
                        self.role_use["target"][s.evidence_id] -= 1
                    return None
                blocks.append(other)
                self.rng.shuffle(
                    blocks
                )  # 서비스는 질문 성분 순서대로 묶는다: 어느 쪽이 먼저든 된다
            q, tid, eff = self._question(ing_id, [effect])
            self.question_count[ing_id] += 1
            item = Item(behavior, ing_id, q, tid, eff, blocks)
        for ing, sents in item.blocks:
            for s in sents:
                item.roles[s.evidence_id] = "target" if ing == item.question_ingredient else "other"
        return item

    def build(self, counts: dict[str, int]) -> list[Item]:
        items = []
        for behavior in BEHAVIORS:
            for _ in range(counts.get(behavior, 0)):
                item = None
                for _try in range(RETRIES):  # 고른 성분으로 못 만들면 다른 성분으로 다시
                    item = self.make(behavior)
                    if item is not None:
                        break
                if item is None:
                    self.shortfall[behavior] = self.shortfall.get(behavior, 0) + 1
                    continue
                items.append(item)
        return items


def item_facts(item: Item, ingredients: dict[str, IngredientInfo]) -> list[dict[str, Any]]:
    """서비스 find_evidence와 같은 순서: 성분마다 소개 → 기능성 고시 → 논문 문장."""
    facts = []
    for ing_id, sents in item.blocks:
        ing = ingredients[ing_id]
        facts.append(profile_fact(ing))
        func = functional_fact(ing)
        if func:
            facts.append(func)
        facts.extend(dict(s.service_fact) for s in sents)
    return facts


def evidence_entry(s: Sentence, role: str) -> dict[str, Any]:
    p = s.paper
    return {
        "fact_id": s.fact_id,
        "evidence_id": s.evidence_id,
        "ingredient_id": s.ingredient_id,
        "role": role,
        "effects": list(s.effects),
        "labels": {
            e: {"subject": lab.subject, "direction": lab.direction, "condition": lab.condition}
            for e, lab in s.labels.items()
        },
        "flags": s.flags(),
        "paper": {
            "paper_id": p.paper_id,
            "year": p.year,
            "authors": p.authors,
            "url": p.url,
            "license": p.license,
            "license_version": p.version,
            "license_url": p.license_url,
            "license_checked": p.checked_where,
        },
        "translation_status": PENDING,
    }


def to_record(
    item: Item,
    split: str,
    number: int,
    ingredients: dict[str, IngredientInfo],
    sentences: dict[str, Sentence],
    prompt_version: str,
) -> dict[str, Any]:
    facts = item_facts(item, ingredients)
    items = adapt_facts({"items": facts})  # 서비스와 같은 검사(ID 중복 · 공백 등)
    messages = build_messages(TASK, item.question, context={}, facts=items,
                              prompt_version=prompt_version)  # fmt: skip
    q_ing = item.question_ingredient
    own = [f["fact_id"] for f in facts if _fact_ingredient(f) == q_ing]
    targets = [sentences[e].fact_id for e, r in item.roles.items() if r == "target"]
    status = INSUFFICIENT if item.behavior == "consult_insufficient" else OK
    evidence = [evidence_entry(sentences[e], r) for e, r in item.roles.items()]
    target_flags = {
        ev["fact_id"]: ev["flags"] for ev in evidence if ev["role"] == "target" and ev["flags"]
    }
    return {
        "id": f"{DATA_VERSION}-{split}-{number:05d}",
        "data_version": DATA_VERSION,
        "task": TASK,
        "behavior": item.behavior,
        "template_id": item.template_id,
        "split": split,
        "prompt_version": prompt_version,
        "messages": messages,  # system · user만. 정답은 아직 없다
        "gold": None,
        "gold_status": GOLD_STATUS_DRAFT,
        "review_status": PENDING,
        "translation_status": PENDING,
        "draft_only": True,
        "internal_check_only": split != "train",
        "meta": {
            "question": item.question,
            "question_effect": item.question_effect,
            "context": None,
            "facts": {"items": facts},
            "ingredient_ids": [ing for ing, _ in item.blocks]
            if item.behavior != "consult_insufficient"
            else [q_ing] + [ing for ing, _ in item.blocks],
            "question_ingredient": q_ing,
            "expected": {
                "status": status,
                # 꼭 써야 할 근거(질문 성분 논문 문장)와 써도 되는 근거(질문 성분 블록 전체)
                "used_fact_ids": targets if status == OK else [],
                "allowed_fact_ids": own if status == OK else [],
            },
            "evidence": evidence,
            "needs_conditions": bool(target_flags),  # 조건 · 한계 설명이 필요한 ok 하위 유형
            "target_flags": target_flags,
        },
    }


def _fact_ingredient(fact: dict[str, Any]) -> str:
    """fact_id에서 성분 ID를 꺼낸다(ingredient:ING / functional:ING / paper:ING:…)."""
    return fact["fact_id"].split(":")[1]


# --- 검사 ---------------------------------------------------------------------


def _check_facts(
    rec: dict[str, Any],
    by_fact: dict[str, Sentence],
    ingredients: dict[str, IngredientInfo],
) -> list[str]:
    """실제 facts가 원본(문장 · 성분 표)과 같고, meta · messages와 맞는지 본다."""
    rid, meta = rec["id"], rec["meta"]
    facts = meta["facts"]["items"]
    problems = []
    papers = []
    for f in facts:
        ing = ingredients.get(_fact_ingredient(f))
        if f["kind"] == PAPER_KIND:
            s = by_fact.get(f["fact_id"])
            if s is None or f != s.service_fact or s.ingredient_id != _fact_ingredient(f):
                problems.append(f"{rid}: 논문 근거가 원본과 다름 {f['fact_id']}")
            papers.append(f["fact_id"])
        elif f["kind"] == PROFILE_KIND:
            if ing is None or f != profile_fact(ing):
                problems.append(f"{rid}: 성분 소개가 성분 표와 다름 {f['fact_id']}")
        elif f["kind"] == FUNCTIONAL_KIND:
            if ing is None or f != functional_fact(ing):
                problems.append(f"{rid}: 기능성 고시가 성분 표와 다름 {f['fact_id']}")
        else:
            problems.append(f"{rid}: 알 수 없는 근거 종류 {f['kind']}")
    if sorted(papers) != sorted(ev["fact_id"] for ev in meta["evidence"]):
        problems.append(f"{rid}: evidence와 논문 근거 목록이 다름")
    fact_ings = {_fact_ingredient(f) for f in facts}
    if not fact_ings <= set(meta["ingredient_ids"]) or meta["question_ingredient"] not in set(
        meta["ingredient_ids"]
    ):
        problems.append(f"{rid}: ingredient_ids와 근거 성분이 맞지 않음")
    exp, ids = meta["expected"], {f["fact_id"] for f in facts}
    if not set(exp["used_fact_ids"]) <= set(exp["allowed_fact_ids"]) <= ids:
        problems.append(f"{rid}: used ⊆ allowed ⊆ 받은 근거가 아님")
    expected_messages = build_messages(
        TASK, meta["question"], context={}, facts=adapt_facts(meta["facts"]),
        prompt_version=rec["prompt_version"],
    )  # fmt: skip
    if rec["messages"] != expected_messages:
        problems.append(f"{rid}: messages가 질문 · 근거 · 프롬프트 버전으로 만든 것과 다름")
    return problems


def check_records(
    records: dict[str, list[dict[str, Any]]],
    sentences: list[Sentence],
    report: dict[str, Any],
    templates: dict[str, dict[str, list[tuple[str, str]]]],
    ingredients: dict[str, IngredientInfo],
) -> dict[str, Any]:
    """누수 · 제외 · ID · 원본 일치 검사. 하나라도 실패하면 멈춘다."""
    problems: list[str] = []
    by_fact = {s.fact_id: s for s in sentences}
    split_of_ing: dict[str, set[str]] = defaultdict(set)
    split_of_paper: dict[str, set[str]] = defaultdict(set)
    for s in sentences:
        split_of_ing[s.ingredient_id].add(s.split)
        split_of_paper[s.paper.paper_id].add(s.split)
    problems += [f"성분이 여러 분할에 있음: {i}" for i, v in split_of_ing.items() if len(v) > 1]
    problems += [f"논문이 여러 분할에 있음: {p}" for p, v in split_of_paper.items() if len(v) > 1]

    tids = {s: {t for grp in templates[s].values() for t, _ in grp} for s in SPLITS}
    for a in SPLITS:
        for b in SPLITS:
            if a < b and tids[a] & tids[b]:
                problems.append(f"템플릿이 {a} · {b}에 함께 있음")

    removed = {e for ids in report["excluded"].values() for e in ids}
    removed |= {e for ids in report["held"].values() for e in ids}
    by_eid = {s.evidence_id: s for s in sentences}
    value_of: dict[str, str] = {}
    target_seen: Counter[str] = Counter()
    for split, recs in records.items():
        for rec in recs:
            if rec["split"] != split:
                problems.append(f"{rec['id']}: 문항 split {rec['split']} != {split}")
            problems += _check_facts(rec, by_fact, ingredients)
            ids = [f["fact_id"] for f in rec["meta"]["facts"]["items"]]
            if len(ids) != len(set(ids)):
                problems.append(f"{rec['id']}: 문항 안 fact_id 중복")
            for f in rec["meta"]["facts"]["items"]:
                if value_of.setdefault(f["fact_id"], f["value"]) != f["value"]:
                    problems.append(f"{f['fact_id']}: 같은 ID에 다른 내용")
            for ing in rec["meta"]["ingredient_ids"]:
                if split_of_ing.get(ing, {split}) != {split}:
                    problems.append(f"{rec['id']}: 다른 분할 성분 {ing}")
            for ev in rec["meta"]["evidence"]:
                eid = ev["evidence_id"]
                if eid in removed:
                    problems.append(f"{rec['id']}: 제외 · 보류 문장 {eid}")
                if eid not in by_eid:
                    problems.append(f"{rec['id']}: 모르는 문장 {eid}")
                    continue
                if by_eid[eid].split != split:
                    problems.append(f"{rec['id']}: 다른 분할 문장 {eid}")
                if ev["role"] == "target":
                    target_seen[eid] += 1
            if rec["template_id"] not in tids[split]:
                problems.append(f"{rec['id']}: 다른 분할 템플릿")
    problems += [f"목표 문장 중복: {e}" for e, n in target_seen.items() if n > 1]
    if problems:
        raise LoaderError("검사 실패:\n" + "\n".join(problems[:30]))
    return {
        "ingredient_split_disjoint": True,
        "paper_split_disjoint": True,
        "template_split_disjoint": True,
        "no_removed_sentences": True,
        "service_id_content_consistent": True,
        "target_used_once": True,
        "facts_match_sources": True,
        "messages_match_meta": True,
    }


# --- 정리 · 내보내기 ------------------------------------------------------------


def summarize(
    records: dict[str, list[dict[str, Any]]], builders: dict[str, SplitBuilder]
) -> dict[str, Any]:
    out = {}
    for split, recs in records.items():
        b = builders[split]
        evs = [ev for r in recs for ev in r["meta"]["evidence"]]
        flags: Counter[str] = Counter()
        for ev in evs:
            if ev["role"] == "target":
                flags.update(ev["flags"].keys())
        other_use = b.role_use["other"]
        out[split] = {
            "records": len(recs),
            "by_behavior": dict(Counter(r["behavior"] for r in recs)),
            "needs_conditions": sum(r["meta"]["needs_conditions"] for r in recs),
            "question_ingredients": len({r["meta"]["question_ingredient"] for r in recs}),
            "max_per_question_ingredient": max(b.question_count.values(), default=0),
            "papers_in_records": len({ev["paper"]["paper_id"] for ev in evs}),
            "available_sentences": sum(len(v) for v in b.by_ing.values()),
            "targets_used": len(b.used_target),
            "other_sentence_uses": {
                "distinct": len(other_use),
                "max": max(other_use.values(), default=0),
            },
            "target_flags": dict(flags),
            "templates": sorted({r["template_id"] for r in recs}),
            "shortfall": b.shortfall,
        }
    return out


def code_hashes() -> dict[str, str]:
    return {name: sha256_file(CODE_DIR / name) for name in SOURCE_FILES}


def build(
    data_dir: Path = DATA_DIR,
    *,
    expected: dict[str, str] | None = EXPECTED_SHA256,
    rules: Rules = DEFAULT_RULES,
    counts: dict[str, dict[str, int]] = COUNTS,
    seed: int = SEED,
    cap: int = CAP_PER_INGREDIENT,
    prompt_version: str = PROMPT_VERSION,
    keep_evidence_ids: set[str] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    inputs = check_inputs(data_dir, expected)
    evidence = read_jsonl(data_dir / INPUTS["evidence"])
    neo4j = read_csv(data_dir / INPUTS["neo4j"])
    papers = load_papers(read_csv(data_dir / INPUTS["licenses"]))
    ingredients = load_ingredients(read_csv(data_dir / INPUTS["ingredients"]))
    for key, n in (("evidence", evidence), ("neo4j", neo4j)):
        inputs[key]["rows"] = len(n)
    inputs["licenses"]["rows"], inputs["ingredients"]["rows"] = len(papers), len(ingredients)

    sentences, report = select_sentences(
        evidence, neo4j, papers, ingredients, rules, keep_evidence_ids
    )
    rng = random.Random(seed)
    templates = assign_templates(rng)
    builders, records = {}, {}
    by_eid = {s.evidence_id: s for s in sentences}
    for split in SPLITS:
        b = SplitBuilder(
            split, [s for s in sentences if s.split == split], ingredients, templates[split],
            random.Random(f"{seed}-{split}"), cap,
        )  # fmt: skip
        builders[split] = b
        items = b.build(counts[split])
        records[split] = [
            to_record(it, split, n + 1, ingredients, by_eid, prompt_version)
            for n, it in enumerate(items)
        ]
    checks = check_records(records, sentences, report, templates, ingredients)
    manifest = {
        "data_version": DATA_VERSION,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "draft_only": True,
        "gold": "null — 정답 방식 미정(12/27 멘토링)",
        "prompt_version": prompt_version,
        "seed": seed,
        "inputs": inputs,
        "inputs_pinned": expected is not None,
        "code_sha256": code_hashes(),
        "rules": {
            "excluded_papers": rules.excluded_papers,
            "doaj_allowed": rules.doaj_allowed,
            "sebum_reframe": dict(Counter(rules.sebum.values())),
            "neo4j_exclude_reason_used": False,  # 같은 문장의 다른 성분 이야기라 쓰지 않음(민지)
            "counts": counts,
            "cap_per_ingredient": cap,
            "max_paper_facts": MAX_PAPER_FACTS,
            "target_k_weights": TARGET_K_WEIGHTS,
            "ratio_note": "train 2:1:1(합성과 같음), 실제:합성 1:1은 시작값",
        },
        "selection": report,
        "splits": summarize(records, builders),
        "checks": checks,
        "token_check": "not run",
        "attribution_notice_after_review": ATTRIBUTION_NOTICE,
        "known_differences": list(KNOWN_DIFFERENCES),
        "expected_semantics": EXPECTED_SEMANTICS,
        "limits": [
            "초안: gold=null, 번역 · 검수 pending. 학습에는 export_training을 통과한 것만 쓴다.",
            "valid · test는 내부 점검용이며 공식 고정 Test가 아니다.",
            "distractor · insufficient는 문항 후보다. 정답 검수에서 질문과 문장의 관련성을 본다.",
        ],
    }
    return records, manifest


def token_lengths(records: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """프롬프트 토큰 길이(정답이 아직 없으므로 프롬프트만). transformers가 있어야 한다."""
    from transformers import AutoTokenizer

    from sllm.backends import REVISIONS
    from sllm.train_data import TOKENIZER_MODEL

    revision = REVISIONS[TOKENIZER_MODEL]
    tok = AutoTokenizer.from_pretrained(TOKENIZER_MODEL, revision=revision)
    out = {}
    for split, recs in records.items():
        lens = []
        for r in recs:  # compare_prompts.hf_token_counter와 같은 방식(생각 끔)
            prompt = tok.apply_chat_template(
                r["messages"], tokenize=False, add_generation_prompt=True, enable_thinking=False
            )
            lens.append(len(tok(prompt)["input_ids"]))
        out[split] = {"max": max(lens, default=0), "mean": round(sum(lens) / max(len(lens), 1), 1)}
    return {
        "model": TOKENIZER_MODEL,
        "revision": revision,
        "chat_template_sha256": hashlib.sha256(tok.chat_template.encode()).hexdigest(),
        "prompt_tokens": out,
        "note": "정답이 없어 프롬프트만 잼. 정답 · EOS 포함 전체 길이는 export_training에서 잰다",
    }


def training_ready(record: dict[str, Any]) -> bool:
    """승인 표시가 모두 끝났는지(정답 승인 · 근거 검수 통과 · 번역 검수 완료)."""
    return (
        record.get("gold") is not None
        and record.get("gold_status") == GOLD_STATUS_APPROVED
        and record.get("review_status") == REVIEW_PASS
        and record.get("translation_status") == TRANSLATION_DONE
        and all(
            ev.get("translation_status") == TRANSLATION_DONE
            for ev in record.get("meta", {}).get("evidence", [])
        )
    )


def gold_problems(record: dict[str, Any]) -> list[str]:
    """승인된 정답이 서비스 검사기와 기대값을 통과하는지 본다(비면 통과)."""
    gold_text, meta = record.get("gold"), record["meta"]
    if not isinstance(gold_text, str) or not gold_text.strip():
        return ["정답이 비어 있음"]
    if len(record["messages"]) != 2 or record["messages"][-1]["role"] != "user":
        return ["messages에 이미 정답(assistant)이 있음"]
    ids = [f["fact_id"] for f in adapt_facts(meta["facts"])]
    data, code, problems = parse_citations(gold_text, ids)
    if code:
        return [f"{code}: {problems}"]
    exp, cited = meta["expected"], set(data["used_fact_ids"])
    out = []
    if data["status"] != exp["status"]:
        out.append(f"status {data['status']} != {exp['status']}")
    if exp["status"] == OK:
        if not set(exp["used_fact_ids"]) <= cited:
            out.append("꼭 인용할 근거(used_fact_ids)를 모두 인용하지 않음")
        if not cited <= set(exp["allowed_fact_ids"]):
            out.append("인용해도 되는 근거(allowed_fact_ids) 밖을 인용함")
    elif cited:
        out.append("근거 부족 정답에 인용이 있음")
    return out


def export_training(
    records: Iterable[dict[str, Any]], tokenizer: Any = None
) -> list[dict[str, Any]]:
    """학습용 내보내기: 승인이 모두 끝난 문항만. 승인됐는데 정답이 검사에 걸리면 멈춘다.

    tokenizer를 넘기면 train_data.measure_lengths로 정답 · EOS까지 포함한 전체 길이도 검사한다.
    """
    out, problems = [], []
    for r in records:
        if not training_ready(r):
            continue
        found = gold_problems(r)
        if found:
            problems += [f"{r['id']}: {p}" for p in found]
            continue
        rec = json.loads(json.dumps(r))
        rec["messages"].append({"role": "assistant", "content": rec["gold"]})
        rec["draft_only"] = False
        rec["attribution_notice"] = ATTRIBUTION_NOTICE
        out.append(rec)
    if problems:
        raise LoaderError("내보내기 실패:\n" + "\n".join(problems[:30]))
    if tokenizer is not None and out:
        from sllm.train_data import measure_lengths

        measure_lengths(out, tokenizer)
    return out


def write(out_dir: Path, records: dict[str, list[dict[str, Any]]], manifest: dict[str, Any],
          force: bool = False) -> None:  # fmt: skip
    if out_dir.exists() and any(out_dir.iterdir()) and not force:
        raise LoaderError(f"{out_dir}에 이미 결과가 있습니다(덮어쓰려면 --force)")
    out_dir.mkdir(parents=True, exist_ok=True)
    for split, recs in records.items():
        with (out_dir / f"{split}.jsonl").open("w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="실제 근거 로더 real-v0.1 (초안)")
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--prompt-version", default=PROMPT_VERSION)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--check-tokens", action="store_true")
    args = ap.parse_args(argv)
    records, manifest = build(args.data_dir, seed=args.seed, prompt_version=args.prompt_version)
    if args.check_tokens:
        manifest["token_check"] = token_lengths(records)
    write(args.out, records, manifest, force=args.force)
    for split, info in manifest["splits"].items():
        print(split, info["records"], info["by_behavior"], "short:", info["shortfall"])
    print("used", manifest["selection"]["used"], "held", manifest["selection"]["held"].keys())
    print("→", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
