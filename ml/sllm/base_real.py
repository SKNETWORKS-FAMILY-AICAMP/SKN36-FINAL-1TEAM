"""베이스(우리 파인튜닝 전) 모델 진단 — 실제 논문 근거 상담 문항 (base-real-v1).

멘토링(12/27) 지시: 한국어 정답을 기다리지 말고 학습 전 모델로 실제 영어 근거 문항을 돌려
"얼마나 · 어디서 깨지는지"를 본다. 더 큰 모델(8B)로도 같은 방식으로 잰다.

무엇을 하나
- real-v0.1(prompt-v4 사본)의 ingredient_consult 문항을 generate.run으로 부른다(repair 끔).
- 설정 2개: greedy(서비스 · 기록 기준, 전체) / sample(Qwen3 비사고 권장 샘플링, 실행 전에 고정한
  24건). sample은 "설정 때문에 생긴 실패인지" 가르는 작은 비교다. 서버 기본 동작은 바꾸지 않는다.
- 자동 지표는 정답이 없어서 **검토 후보 표시**다. status · 인용 일치는 검수 전 expected와의
  **임시 기대값 일치율**이지 내용 정답률이 아니다.
- 구간별 표(입력 토큰 · 근거 수 · 문항 종류 등)는 함께 달라지는 요인이 많아 상관만 보여 준다.
  "몇 토큰부터 깨진다" 같은 원인 · 임계점 결론을 내지 않는다.

지켜야 할 것 (Codex S14)
- 평가 10% 후보를 보존하려고 test 분할(fold 5)은 돌리지 않는다(RESERVED_SPLITS). 결과를 본 문항 ·
  성분 · 논문은 exposure.json에 남긴다. 사람 확인 30건은 진단용 표본이고 평가 10%와 별개다.
- 기록은 (item_id, setting) 키로만 쓴다. 설정 · 코드 · 데이터가 바뀌면 이어 돌리지 않는다.
- 실제 논문 문장은 깃 제외 폴더(outputs/)에만 쓴다.

사용 예
    uv run python -m sllm.base_real check \
        --data-dir outputs/sllm/real_evidence/real-v0.1_prompt-v4 \
        --v3-dir outputs/sllm/real_evidence/real-v0.1
    uv run python -m sllm.base_real run --data-dir DIR --out OUT --backend mock
    uv run python -m sllm.base_real score --out OUT
    uv run python -m sllm.base_real sheet --out OUT
    uv run python -m sllm.base_real bundle --data-dir DIR --out BUNDLE_DIR
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path
from statistics import mean, median
from typing import Any

from sllm.backends import DEFAULT_MODEL, HFBackend, HFConfig, resolve_revision
from sllm.compare_prompts import cited_ids, digest, file_sha256, hf_token_counter
from sllm.generate import run
from sllm.prompts import build_messages, messages_digest, prompts_file_sha256
from sllm.schema import SllmError, adapt_facts

DIAG_VERSION = "base-real-v1"
DIAG_MODEL = "Qwen/Qwen3-4B"  # 파인튜닝 주 대상. 8B는 --model로
TASK = "ingredient_consult"
SETTINGS = ("greedy", "sample")
# Qwen3 모델 카드의 비사고 모드 권장값(고정 revision README).
# 카드의 greedy 금지 경고는 사고 모드 항목에 있다
SAMPLE_PARAMS: tuple[tuple[str, float], ...] = (
    ("temperature", 0.7),
    ("top_p", 0.8),
    ("top_k", 20),
    ("min_p", 0.0),
)
SAMPLE_COUNTS = {"consult_ok": 12, "consult_distractor": 6, "consult_insufficient": 6}
SPLITS = ("train", "valid", "test")
RESERVED_SPLITS = frozenset({"test"})  # 평가 10% 후보 그룹 보존(S14 ④)
DEFAULT_SPLITS = ("train", "valid")
TOKEN_BINS = (
    (0, 600, "<600"),
    (600, 800, "600~799"),
    (800, 1000, "800~999"),
    (1000, None, "1000+"),
)
SHEET_SIZE = 30
CODE_FILES = (
    "base_real.py",
    "compare_prompts.py",
    "generate.py",
    "backends.py",
    "schema.py",
    "prompts.py",
)
BUNDLE_FILES = ("__init__.py", *CODE_FILES)
FORMAT_FAILURES = {"json_parse", "schema_validation", "citation_format", "unknown_citation"}

SUBJECT_WORDS = {
    "사람": ("사람", "인체", "피험자", "참가자", "참여자", "임상", "자원자", "여성", "남성"),
    "동물": ("동물", "쥐", "마우스", "생쥐", "랫", "토끼", "돼지", "in vivo"),
    "세포·시험관": ("세포", "시험관", "in vitro", "배양", "실험실"),
    "화학·이론": ("화학", "이론", "계산", "분자", "시뮬레이션", "in silico", "분석"),
}
PERMISSION_WORDS = ("허용", "사용 가능", "써도 됩니다", "사용해도", "문제 없")

_CITE_SPAN = re.compile(r"\[[^\[\]\s]+\]")
_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")
_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")
_EN_RUN = re.compile(r"(?:[A-Za-z][A-Za-z'\-]*[\s,;:()/]+){5,}[A-Za-z][A-Za-z'\-]*")
_YEAR_TAIL = re.compile(r"\(\s*(?:19|20)\d{2}\s*\)\s*$")
_NAME_PAREN = re.compile(r"\(([^()]*[A-Za-z][^()]*)\)")
_UNITS = r"%|mM|μM|µM|nM|pM|mg/mL|μg/mL|µg/mL|ng/mL|mg/kg|mg|μg|µg|ng|g|mL|μL|µL|ppm|fold|배"
_NUM = re.compile(
    # 부호는 앞이 글자 · 숫자가 아닐 때만(5-10%의 '-'는 범위). 1,000 같은 쉼표 숫자는 쪼개진다
    rf"(?<![0-9A-Za-z.])([+\-−]?)(\d+(?:\.\d+)?)\s*({_UNITS})?(?![0-9A-Za-z])"
)
# 자동으로 못 읽는 표기(과학적 표기 · 거듭제곱). 잘못 읽기보다 숫자 지표에서 뺀다
_UNSUPPORTED_NUM = re.compile(
    r"\d(?:\.\d+)?\s*[eE][+\-−]?\d+|[×x]\s*10\s*(?:\^|[⁻⁰¹²³⁴⁵⁶⁷⁸⁹])|10\^|10[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]"
)


class DiagError(RuntimeError):
    """진단을 멈춰야 하는 문제(입력 · 설정 · 기록 불일치)."""


# --- 문항 ---------------------------------------------------------------------


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            raise DiagError(f"{path.name} {n}행이 JSON이 아닙니다") from None
    return rows


def _item(rec: dict[str, Any], split: str) -> dict[str, Any]:
    meta = rec["meta"]
    if rec.get("task") != TASK or rec.get("split") != split:
        raise DiagError(f"{rec.get('id')}: 상담 문항이 아니거나 분할이 다릅니다")
    if rec.get("gold") is not None or not rec.get("draft_only"):
        raise DiagError(f"{rec['id']}: 정답이 있는 문항입니다(이 진단은 초안 문항만)")
    expected_messages = build_messages(
        TASK,
        meta["question"],
        context={},
        facts=adapt_facts(meta["facts"]),
        prompt_version=rec["prompt_version"],
    )
    if rec["messages"] != expected_messages:
        raise DiagError(f"{rec['id']}: messages가 질문 · 근거 · 프롬프트 버전과 다릅니다")
    return {
        "item_id": rec["id"],
        "split": split,
        "behavior": rec["behavior"],
        "template_id": rec["template_id"],
        "prompt_version": rec["prompt_version"],
        "question": meta["question"],
        "facts": meta["facts"],
        "messages_sha": messages_digest(rec["messages"]),
        "expected": meta["expected"],
        "evidence": [
            {k: ev[k] for k in ("fact_id", "ingredient_id", "role", "labels", "flags")}
            for ev in meta["evidence"]
        ],
        "needs_conditions": bool(meta.get("needs_conditions")),
        "question_ingredient": meta["question_ingredient"],
    }


def load_items(data_dir: Path, splits: tuple[str, ...] = DEFAULT_SPLITS) -> list[dict[str, Any]]:
    """real-v0.1 계열 폴더에서 상담 문항을 읽는다. 보존 분할(test)은 거부한다."""
    reserved = sorted(set(splits) & RESERVED_SPLITS)
    if reserved:
        raise DiagError(f"{reserved}는 평가 후보로 보존하는 분할이라 진단하지 않습니다")
    bad = sorted(set(splits) - set(SPLITS))
    if bad or not splits:
        raise DiagError(f"분할 이름이 이상합니다: {splits}")
    items = []
    for split in splits:
        path = data_dir / f"{split}.jsonl"
        if not path.exists():
            raise DiagError(f"{path}가 없습니다")
        items += [_item(rec, split) for rec in _read_jsonl(path)]
    ids = [it["item_id"] for it in items]
    if len(ids) != len(set(ids)):
        raise DiagError("문항 ID가 겹칩니다")
    versions = {it["prompt_version"] for it in items}
    if len(versions) != 1:
        raise DiagError(f"프롬프트 버전이 섞여 있습니다: {sorted(versions)}")
    return items


def compare_copies(new_dir: Path, old_dir: Path) -> dict[str, Any]:
    """프롬프트 버전만 바꾼 사본인지 대조한다(ID · 질문 · facts · 분할 · 기대값 · 근거 같음)."""
    keys = ("id", "split", "task", "behavior", "template_id", "gold", "draft_only")
    meta_keys = ("question", "facts", "expected", "evidence", "ingredient_ids", "needs_conditions")
    out: dict[str, Any] = {"splits": {}, "prompt_versions": set()}
    for split in SPLITS:
        new = _read_jsonl(new_dir / f"{split}.jsonl")
        old = _read_jsonl(old_dir / f"{split}.jsonl")
        if [r["id"] for r in new] != [r["id"] for r in old]:
            raise DiagError(f"{split}: 문항 ID 목록이 다릅니다")
        changed = 0
        for a, b in zip(new, old, strict=True):
            for k in keys:
                if a.get(k) != b.get(k):
                    raise DiagError(f"{a['id']}: {k}가 다릅니다")
            for k in meta_keys:
                if a["meta"].get(k) != b["meta"].get(k):
                    raise DiagError(f"{a['id']}: meta.{k}가 다릅니다")
            if a["prompt_version"] == b["prompt_version"]:
                raise DiagError(f"{a['id']}: 프롬프트 버전이 같습니다(사본이 아님)")
            changed += a["messages"] != b["messages"]
            out["prompt_versions"].add((b["prompt_version"], a["prompt_version"]))
        out["splits"][split] = {"records": len(new), "messages_changed": changed}
    out["prompt_versions"] = sorted(out["prompt_versions"])
    return out


def _sha_order(item_id: str) -> str:
    return hashlib.sha256(item_id.encode("utf-8")).hexdigest()


def sample_ids(items: list[dict[str, Any]]) -> list[str]:
    """sample 비교 문항. 행동별로 ID 해시 순 앞에서부터(사람이 고르지 않음, 실행 전에 고정)."""
    out = []
    for behavior, n in SAMPLE_COUNTS.items():
        pool = sorted(
            (it for it in items if it["behavior"] == behavior),
            key=lambda it: _sha_order(it["item_id"]),
        )
        out += [it["item_id"] for it in pool[:n]]
    return out


def plan_calls(
    items: list[dict[str, Any]], settings: tuple[str, ...] = SETTINGS
) -> list[dict[str, str]]:
    plan = []
    if "greedy" in settings:
        plan += [{"item_id": it["item_id"], "setting": "greedy"} for it in items]
    if "sample" in settings:
        plan += [{"item_id": i, "setting": "sample"} for i in sample_ids(items)]
    return plan


# --- 설정 · 기록 ----------------------------------------------------------------


def code_sha256() -> dict[str, str]:
    here = Path(__file__).resolve().parent
    return {name: file_sha256(here / name) for name in CODE_FILES}


def make_config(
    data_dir: Path,
    splits: tuple[str, ...],
    items,
    backends: dict[str, Any],
    settings: tuple[str, ...] = SETTINGS,
) -> dict[str, Any]:
    """선택한 설정과 호출 계획까지 해시에 넣는다(설정을 바꿔 같은 폴더에서 이어 돌리지 않게)."""
    bad = [s for s in settings if s not in SETTINGS]
    if not settings or bad or len(set(settings)) != len(settings):
        raise DiagError(f"설정 이름이 이상합니다: {settings}")
    missing = [s for s in settings if s not in backends]
    if missing:
        raise DiagError(f"백엔드가 없는 설정: {missing}")

    def info(backend: Any) -> dict[str, Any]:
        cfg = getattr(backend, "config", None)
        return {
            "backend": getattr(backend, "name", str(backend)),
            "model": getattr(cfg, "model", None),
            "revision": getattr(cfg, "revision", None),
            "device": getattr(cfg, "device", None),
            "dtype": getattr(cfg, "dtype", None),
            "max_new_tokens": getattr(cfg, "max_new_tokens", None),
            "max_input_tokens": getattr(cfg, "max_input_tokens", None),
            "max_time": getattr(cfg, "max_time", None),
            "seed": getattr(cfg, "seed", None),
            "decoding": getattr(cfg, "decoding", None),
        }

    return {
        "diag_version": DIAG_VERSION,
        "splits": list(splits),
        "reserved_splits": sorted(RESERVED_SPLITS),
        "data_sha256": {s: file_sha256(data_dir / f"{s}.jsonl") for s in splits},
        "items_sha256": digest(items),
        "prompt_version": items[0]["prompt_version"] if items else None,
        "prompts_sha256": prompts_file_sha256(),
        "code_sha256": code_sha256(),
        "repair": False,
        "thinking": False,
        "run_settings": list(settings),
        "settings": {s: info(backends[s]) for s in settings},
        "sample_params": [list(p) for p in SAMPLE_PARAMS],
        "sample_ids": sample_ids(items),
        "plan_sha256": digest(plan_calls(items, settings)),
    }


def check_config(out_dir: Path, config: dict[str, Any]) -> str:
    sha = digest(config)
    path = out_dir / "config.json"
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old.get("config") != config:
            diff = sorted(
                k
                for k in set(old.get("config", {})) | set(config)
                if old.get("config", {}).get(k) != config.get(k)
            )
            raise DiagError(f"설정이 달라 이어 실행하지 않습니다: {diff}. 새 폴더로 돌리세요")
        return sha
    out_dir.mkdir(parents=True, exist_ok=True)
    body = {"config_sha256": sha, "config": config}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    return sha


def read_log(
    path: Path, config_sha: str | None = None, allowed: set[tuple[str, str]] | None = None
) -> list[dict[str, Any]]:
    """키는 (item_id, setting). 깨진 줄 · 중복 · 다른 설정 · 계획 밖 키가 있으면 멈춘다."""
    if not path.exists():
        return []
    rows, keys = [], set()
    raw = path.read_bytes().decode("utf-8")
    if raw and not raw.endswith("\n"):
        raise DiagError(f"{path.name} 마지막 줄이 끊겨 있습니다. 확인 뒤 지우고 이어 돌리세요")
    for n, line in enumerate(raw.splitlines(), 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            raise DiagError(f"{path.name} {n}행이 JSON이 아닙니다") from None
        key = (row.get("item_id"), row.get("setting"))
        if None in key or row.get("setting") not in SETTINGS:
            raise DiagError(f"{path.name} {n}행: 키가 이상합니다 {key}")
        if key in keys:
            raise DiagError(f"{path.name} {n}행: 같은 호출이 두 번 있습니다 {key}")
        if config_sha is not None and row.get("config_sha256") != config_sha:
            raise DiagError(f"{path.name} {n}행: 다른 설정의 기록입니다")
        if allowed is not None and key not in allowed:
            raise DiagError(f"{path.name} {n}행: 계획에 없는 호출입니다 {key}")
        keys.add(key)
        rows.append(row)
    return rows


def _row(item, setting, rec, err, config_sha, counter) -> dict[str, Any]:
    if rec.messages_sha is not None and rec.messages_sha != item["messages_sha"]:
        raise DiagError(f"{item['item_id']}: 실행 메시지가 문항 messages와 다릅니다")
    tokens_in = tokens_out = None
    if counter is not None and rec.messages_sha is not None:
        tokens_in, tokens_out = counter(_messages(item), rec.raw_text)
    return {
        "config_sha256": config_sha,
        "item_id": item["item_id"],
        "setting": setting,
        "split": item["split"],
        "behavior": item["behavior"],
        "ok": err is None,
        "error_code": err.code if err is not None else None,
        "problems": list(err.problems) if err is not None else [],
        "outcome": rec.outcome,
        "data": rec.response["data"] if rec.response else None,
        "raw_text": rec.raw_text,
        "finish_reason": rec.finish_reason,
        "messages_sha": rec.messages_sha,
        "model": rec.model,
        "revision": rec.revision,
        "load_sec": rec.load_sec,
        "generate_sec": rec.generate_sec,
        "latency_ms": rec.latency_ms,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "finished_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }


def _messages(item: dict[str, Any]) -> list[dict[str, str]]:
    return build_messages(
        TASK,
        item["question"],
        context={},
        facts=adapt_facts(item["facts"]),
        prompt_version=item["prompt_version"],
    )


def run_diag(
    items: list[dict[str, Any]],
    out_dir: Path,
    backends: dict[str, Any],
    config: dict[str, Any],
    *,
    counter=None,
    limit: int | None = None,
) -> dict[str, int]:
    """남은 호출을 차례로 실행한다. limit는 이번에 새로 할 호출 수(처음 5건 시간 재기 등).

    설정은 config["run_settings"]만 쓴다. 노출 기록(exposure.json)은 중단돼도 남긴다.
    """
    settings = tuple(config["run_settings"])
    missing = [s for s in settings if s not in backends]
    if missing:
        raise DiagError(f"백엔드가 없는 설정: {missing}")
    plan = plan_calls(items, settings)
    if digest(plan) != config["plan_sha256"]:
        raise DiagError("호출 계획이 config와 다릅니다")
    config_sha = check_config(out_dir, config)
    log = out_dir / "runs.jsonl"
    allowed = {(c["item_id"], c["setting"]) for c in plan}
    done = {(r["item_id"], r["setting"]) for r in read_log(log, config_sha, allowed)}
    by_id = {it["item_id"]: it for it in items}
    todo = [c for c in plan if (c["item_id"], c["setting"]) not in done]
    if limit is not None:
        todo = todo[:limit]
    try:
        n_fail = _run_calls(todo, out_dir, by_id, backends, config_sha, counter, log)
    finally:  # 중단돼도 지금까지 결과를 본 문항을 남긴다
        seen = {r["item_id"] for r in read_log(log, config_sha, allowed)}
        write_exposure(out_dir, [by_id[i] for i in sorted(seen)])
    return {
        "planned": len(plan),
        "done_before": len(done),
        "ran": len(todo),
        "failed": n_fail,
        "remaining": len(plan) - len(done) - len(todo),
    }


def _run_calls(todo, out_dir, by_id, backends, config_sha, counter, log) -> int:
    loaded = set()
    n_fail = 0
    for call in todo:
        backend = backends[call["setting"]]
        if hasattr(backend, "preload") and id(backend) not in loaded:
            start = time.perf_counter()
            load_sec = backend.preload()  # 로드 시간을 생성 시간과 따로 남긴다
            loaded.add(id(backend))
            with (out_dir / "loads.jsonl").open("a", encoding="utf-8") as f:
                line = {
                    "setting": call["setting"],
                    "load_sec": load_sec,
                    "wall_sec": time.perf_counter() - start,
                    "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                }
                f.write(json.dumps(line) + "\n")
        item = by_id[call["item_id"]]
        err = None
        try:
            rec = run(
                TASK,
                item["question"],
                facts=item["facts"],
                backend=backend,
                prompt_version=item["prompt_version"],
                repair=False,
            )
        except SllmError as exc:
            if exc.run is None:  # 입력 검사 실패 = 문항 자체가 잘못됨
                raise DiagError(f"{item['item_id']}: 입력 검사 실패 {exc.code}") from None
            err, rec = exc, exc.run
            n_fail += 1
        row = _row(item, call["setting"], rec, err, config_sha, counter)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return n_fail


# --- 자동 지표 (검토 후보 표시) ---------------------------------------------------


def _strip_cites(text: str) -> str:
    return _CITE_SPAN.sub(" ", text)


def _paper_sentence(value: str) -> str:
    """논문 근거 값에서 문장만(앞머리 '이름(INCI) 관련 논문:'과 끝 '(연도)' 제외)."""
    body = value.split("관련 논문:", 1)[-1]
    return _YEAR_TAIL.sub("", body).strip()


def name_words(facts: dict[str, Any]) -> set[str]:
    """근거에 나온 성분 이름(괄호 속 INCI 등) 라틴 단어. 영어 섞임 · 숫자 지표에서 뺀다."""
    words = set()
    for f in facts["items"]:
        head = f["value"].split("관련 논문:", 1)[0] if f["kind"] == "literature" else f["value"]
        for paren in _NAME_PAREN.findall(head):
            words |= {w.lower() for w in _LATIN_WORD.findall(paren)}
    return words


def _remove_names(text: str, facts: dict[str, Any]) -> str:
    for f in facts["items"]:
        head = f["value"].split("관련 논문:", 1)[0] if f["kind"] == "literature" else f["value"]
        for paren in _NAME_PAREN.findall(head):
            text = text.replace(paren, " ")
    return text


def numbers(text: str) -> list[tuple[str, str]]:
    """(부호 포함 값, 단위) 목록. 단위 대소문자는 그대로, μ/µ만 같게 본다.

    '-'(또는 '−')는 값에 남기고 '+'는 부호 없음과 같게 본다. 단위 · 소수점 · 부호가 없는
    1900~2099 네 자리 수는 연도로 보고 뺀다(2000 mg은 남는다).
    """
    out = []
    for sign, value, unit in _NUM.findall(text):
        if not sign and not unit and "." not in value and 1900 <= int(value) <= 2099:
            continue
        out.append((("-" if sign in "-−" and sign else "") + value, unit.replace("µ", "μ")))
    return out


def unsupported_numbers(text: str) -> bool:
    return bool(_UNSUPPORTED_NUM.search(text))


def hangul_ratio(text: str) -> float | None:
    t = _strip_cites(text)
    h, a = len(_HANGUL.findall(t)), len(_LATIN.findall(t))
    return round(h / (h + a), 4) if h + a else None


def english_runs(text: str, facts: dict[str, Any]) -> int:
    """라틴 단어 6개 이상 연속 구간 수(인용 ID · 근거의 성분 이름 단어 제외)."""
    t = _remove_names(_strip_cites(text), facts)
    skip = name_words(facts)
    t = _LATIN_WORD.sub(lambda m: " " if m.group(0).lower() in skip else m.group(0), t)
    return len(_EN_RUN.findall(t))


def repetition(text: str) -> float:
    words = _strip_cites(text).split()
    grams = [tuple(words[i : i + 4]) for i in range(len(words) - 3)]
    return round(1 - len(set(grams)) / len(grams), 4) if len(grams) >= 8 else 0.0


def _subjects(labels: dict[str, Any]) -> set[str]:
    out = set()
    for lab in labels.values():
        out |= {s for s in str(lab.get("subject") or "").split("+") if s}
    return out


def judge(row: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    text = row["raw_text"] or ""
    facts = item["facts"]
    by_id = {f["fact_id"]: f for f in facts["items"]}
    exp = item["expected"]
    used, allowed = set(exp["used_fact_ids"]), set(exp["allowed_fact_ids"])
    cited = cited_ids(text)
    known = [c for c in cited if c in by_id]
    status = row["data"].get("status") if row["ok"] and isinstance(row["data"], dict) else None
    j: dict[str, Any] = {
        "format_failure": row["error_code"] in FORMAT_FAILURES,
        "truncated": row["finish_reason"] == "length",
        "status": status,
        "status_match_provisional": status == exp["status"],
        "cited": cited,
        "unknown_cited": [c for c in cited if c not in by_id],
        "outside_allowed": [c for c in known if c not in allowed],
        "used_cited": len(used & set(known)),
        "used_total": len(used),
        "all_used_cited": used <= set(known),
    }
    if item["behavior"] == "consult_distractor":
        j["distractor_cited"] = [c for c in known if c not in allowed]
    if item["behavior"] == "consult_insufficient":
        j["insufficient_ok_provisional"] = status == "insufficient_evidence" and not known
    body = _remove_names(_strip_cites(text), facts)
    j["hangul_ratio"] = hangul_ratio(text)
    j["english_runs"] = english_runs(text, facts) if text else 0
    j["repetition"] = repetition(text) if text else 0.0
    # 숫자: 인용한 대상 논문 문장의 숫자가 답에 있는가 / 답에만 있는 숫자(지어낸 숫자 후보)
    cited_sentences = [
        _remove_names(_paper_sentence(by_id[fid]["value"]), facts)
        for fid in known
        if fid in used and by_id[fid]["kind"] == "literature"
    ]
    j["numbers_unsupported"] = unsupported_numbers(body) or any(
        unsupported_numbers(t) for t in cited_sentences
    )
    if j["numbers_unsupported"]:  # 잘못 읽기보다 자동 판별에서 뺀다
        body = ""
        cited_sentences = []
    answer_nums = set(numbers(body))
    answer_vals = {v for v, _ in answer_nums}
    target_nums = set()
    for sentence in cited_sentences:
        target_nums |= set(numbers(sentence))
    j["numbers_in_cited"] = len(target_nums)
    j["numbers_value_kept"] = sum(v in answer_vals for v, _ in target_nums)
    j["numbers_with_unit_kept"] = sum((v, u) in answer_nums for v, u in target_nums if u)
    j["numbers_with_unit"] = sum(1 for _, u in target_nums if u)
    source_vals = {v for f in facts["items"] for v, _ in numbers(_remove_names(f["value"], facts))}
    source_vals |= {v for v, _ in numbers(item["question"])}
    j["answer_only_numbers"] = sorted(v for v in answer_vals if v not in source_vals)
    # 실험 대상: 인용한 대상 근거의 대상 표현이 답에 없으면 사람 확인 후보
    missing = set()
    mixed = False
    for ev in item["evidence"]:
        if ev["role"] != "target" or ev["fact_id"] not in known:
            continue
        for subj in _subjects(ev["labels"]):
            words = SUBJECT_WORDS.get(subj, ())
            if words and not any(w.lower() in text.lower() for w in words):
                missing.add(subj)
        mixed |= any(lab.get("direction") == "섞임" for lab in ev["labels"].values())
    j["subject_missing_candidate"] = sorted(missing)
    j["mixed_cited"] = mixed
    has_notice = any(f["kind"] == "functional_notice" for f in facts["items"])
    j["notice_permission_candidate"] = has_notice and any(w in text for w in PERMISSION_WORDS)
    return j


# --- 집계 ---------------------------------------------------------------------


def token_bin(n: int | None) -> str:
    if n is None:
        return "미측정"
    for lo, hi, name in TOKEN_BINS:
        if n >= lo and (hi is None or n < hi):
            return name
    return "미측정"


def item_features(item: dict[str, Any], row: dict[str, Any]) -> dict[str, str]:
    targets = [ev for ev in item["evidence"] if ev["role"] == "target"]
    subjects = sorted({s for ev in targets for s in _subjects(ev["labels"])}) or [
        "(대상 근거 없음)"
    ]
    papers = sum(1 for f in item["facts"]["items"] if f["kind"] == "literature")
    return {
        "behavior": item["behavior"],
        "token_bin": token_bin(row.get("tokens_in")),
        "n_facts": str(len(item["facts"]["items"])),
        "n_papers": str(papers),
        "needs_conditions": "예" if item["needs_conditions"] else "아니오",
        "target_subject": "+".join(subjects),
        "direction_caution": "예"
        if any("direction_caution" in (ev.get("flags") or {}) for ev in targets)
        else "아니오",
        "template": item["template_id"].split("-")[1] if "-" in item["template_id"] else "?",
    }


def _rate(n: int, d: int) -> str:
    return f"{n}/{d}" + (f" ({n / d:.0%})" if d else "")


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 3)


def summarize(pairs: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    """pairs = (row, item, judged). 비율의 분모를 함께 적는다."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    js = [j for _, _, j in pairs]
    rows = [r for r, _, _ in pairs]
    gen = [r["generate_sec"] for r in rows if r["generate_sec"] is not None]
    t_in = [r["tokens_in"] for r in rows if r["tokens_in"] is not None]
    t_out = [r["tokens_out"] for r in rows if r["tokens_out"] is not None]
    ins = [j for (_, it, j) in pairs if it["behavior"] == "consult_insufficient"]
    dis = [j for (_, it, j) in pairs if it["behavior"] == "consult_distractor"]
    need_used = [j for j in js if j["used_total"]]
    hr = [j["hangul_ratio"] for j in js if j["hangul_ratio"] is not None]
    return {
        "n": n,
        "format_ok": _rate(sum(r["ok"] for r in rows), n),
        "error_codes": dict(Counter(r["error_code"] for r in rows if r["error_code"])),
        "truncated": _rate(sum(j["truncated"] for j in js), n),
        "status_match_provisional": _rate(sum(j["status_match_provisional"] for j in js), n),
        "unknown_cited_any": _rate(sum(bool(j["unknown_cited"]) for j in js), n),
        "outside_allowed_any": _rate(sum(bool(j["outside_allowed"]) for j in js), n),
        "all_used_cited": _rate(sum(j["all_used_cited"] for j in need_used), len(need_used)),
        "distractor_cited_any": _rate(sum(bool(j["distractor_cited"]) for j in dis), len(dis)),
        "insufficient_ok_provisional": _rate(
            sum(j["insufficient_ok_provisional"] for j in ins), len(ins)
        ),
        "hangul_ratio_mean": round(mean(hr), 3) if hr else None,
        "english_runs_any": _rate(sum(j["english_runs"] > 0 for j in js), n),
        "numbers_value_kept": _rate(
            sum(j["numbers_value_kept"] for j in js), sum(j["numbers_in_cited"] for j in js)
        ),
        "numbers_with_unit_kept": _rate(
            sum(j["numbers_with_unit_kept"] for j in js), sum(j["numbers_with_unit"] for j in js)
        ),
        "answer_only_numbers_any": _rate(sum(bool(j["answer_only_numbers"]) for j in js), n),
        "numbers_unsupported": sum(j["numbers_unsupported"] for j in js),
        "subject_missing_candidate_any": _rate(
            sum(bool(j["subject_missing_candidate"]) for j in js), n
        ),
        "notice_permission_candidate": sum(j["notice_permission_candidate"] for j in js),
        "repetition_over_0.2": _rate(sum(j["repetition"] > 0.2 for j in js), n),
        "tokens_in": {"mean": round(mean(t_in), 1), "max": max(t_in)} if t_in else None,
        "tokens_out": {"mean": round(mean(t_out), 1), "max": max(t_out)} if t_out else None,
        "generate_sec": {
            "mean": round(mean(gen), 3),
            "p50": round(median(gen), 3),
            "p95": _pct(gen, 0.95),
            "max": round(max(gen), 3),
        }
        if gen
        else None,
    }


BREAKDOWN_KEYS = (
    "behavior",
    "token_bin",
    "n_facts",
    "n_papers",
    "needs_conditions",
    "target_subject",
    "direction_caution",
    "template",
)
BREAKDOWN_METRICS = (
    "format_ok",
    "truncated",
    "status_match_provisional",
    "all_used_cited",
    "outside_allowed_any",
    "english_runs_any",
    "numbers_value_kept",
    "subject_missing_candidate_any",
)


def load_scored(out_dir: Path, items: list[dict[str, Any]]):
    config = json.loads((out_dir / "config.json").read_text(encoding="utf-8"))
    if config["config"]["items_sha256"] != digest(items):
        raise DiagError("문항이 실행 때와 다릅니다(같은 데이터 폴더 · 분할로 채점하세요)")
    plan = plan_calls(items, tuple(config["config"]["run_settings"]))
    if digest(plan) != config["config"]["plan_sha256"]:
        raise DiagError("호출 계획이 config와 다릅니다")
    allowed = {(c["item_id"], c["setting"]) for c in plan}
    rows = read_log(out_dir / "runs.jsonl", config["config_sha256"], allowed)
    by_id = {it["item_id"]: it for it in items}
    config["plan"] = plan
    return config, [(r, by_id[r["item_id"]], judge(r, by_id[r["item_id"]])) for r in rows]


def score(out_dir: Path, items: list[dict[str, Any]]) -> dict[str, Any]:
    config, scored = load_scored(out_dir, items)
    greedy = [p for p in scored if p[0]["setting"] == "greedy"]
    sample = [p for p in scored if p[0]["setting"] == "sample"]
    planned = config["plan"]
    out: dict[str, Any] = {
        "diag_version": DIAG_VERSION,
        "config_sha256": config["config_sha256"],
        "planned": len(planned),
        "done": len(scored),
        "caveats": [
            "정답 없는 진단이다. status · 인용 일치는 검수 전 expected와의 임시 기대값 일치율이다",
            "자동 지표는 검토 후보 표시다(영어 비율 · 반복은 전문용어 · 인용도 잡는다)",
            "구간별 표는 상관만 보여 준다. 원인 · 임계점(예: 몇 토큰부터 깨짐) 결론 금지",
            "test 분할(평가 후보)은 돌리지 않았다. 결과를 본 문항은 exposure.json",
            "출력 토큰은 생성문을 다시 토큰화한 근사값이다(실제 생성 토큰 수와 다를 수 있음)",
            "숫자 지표에서 과학적 표기 등 자동으로 못 읽는 숫자가 있는 문항은 제외했다",
        ],
        "greedy": summarize(greedy),
        "sample": summarize(sample),
        "breakdowns": {},
    }
    for key in BREAKDOWN_KEYS:
        groups: dict[str, list] = {}
        for p in greedy:
            groups.setdefault(item_features(p[1], p[0])[key], []).append(p)
        out["breakdowns"][key] = {
            g: {m: summarize(ps)[m] for m in ("n", *BREAKDOWN_METRICS)}
            for g, ps in sorted(groups.items())
        }
    # 같은 문항의 greedy vs sample — 짝이 모두 끝났을 때만 비교한다
    planned_sample = {c["item_id"] for c in planned if c["setting"] == "sample"}
    g_ids = {p[0]["item_id"] for p in greedy}
    s_ids = {p[0]["item_id"] for p in sample}
    if planned_sample and planned_sample <= g_ids and planned_sample == s_ids:
        paired_g = [p for p in greedy if p[0]["item_id"] in planned_sample]
        out["sample_vs_greedy_same_items"] = {
            "greedy": summarize(paired_g),
            "sample": summarize(sample),
        }
    else:
        out["sample_vs_greedy_same_items"] = {
            "status": "비교 안 함(sample 미계획 또는 짝이 덜 끝남)",
            "planned": len(planned_sample),
            "sample_done": len(s_ids),
            "greedy_done_of_planned": len(planned_sample & g_ids),
        }
    (out_dir / "summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(summary_md(out), encoding="utf-8")
    write_exposure(out_dir, [p[1] for p in scored])
    return out


def write_exposure(out_dir: Path, seen_items: list[dict[str, Any]]) -> Path:
    """결과를 본 문항 · 성분 · 논문(평가 10% 설계 때 기록용, S13 ③).

    성분 = 질문 성분 + 받은 근거의 성분, 논문 = literature 근거의 source_ids.
    """
    items = {it["item_id"]: it for it in seen_items}
    ings, papers = set(), set()
    for it in items.values():
        ings.add(it["question_ingredient"])
        ings |= {ev["ingredient_id"] for ev in it["evidence"]}
        for f in it["facts"]["items"]:
            parts = f["fact_id"].split(":")
            if parts[0] in ("ingredient", "functional", "paper") and len(parts) > 1:
                ings.add(parts[1])
            if f["kind"] == "literature":
                papers |= set(f["source_ids"])
    body = {
        "diag_version": DIAG_VERSION,
        "note": "베이스 모델 결과를 본 문항 · 성분 · 논문. "
        "평가 10% 설계에서 노출 여부를 적는 데 쓴다",
        "item_ids": sorted(items),
        "ingredient_ids": sorted(ings),
        "paper_ids": sorted(papers),
        "written_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }
    path = out_dir / "exposure.json"
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def summary_md(s: dict[str, Any]) -> str:
    names = {
        "format_ok": "형식 통과",
        "error_codes": "실패 원인",
        "truncated": "512토큰에서 끊김",
        "status_match_provisional": "status 임시 기대값 일치",
        "unknown_cited_any": "받지 않은 ID 인용(문항 수)",
        "outside_allowed_any": "인용하면 안 되는 근거 인용(문항 수)",
        "all_used_cited": "꼭 인용할 근거 모두 인용",
        "distractor_cited_any": "방해 문항: 다른 성분 근거 인용",
        "insufficient_ok_provisional": "근거 부족 문항: 부족 표시 + 인용 없음",
        "hangul_ratio_mean": "한글 비율 평균",
        "english_runs_any": "영어 6단어 이상 연속(문항 수)",
        "numbers_value_kept": "인용 논문 숫자 값 유지",
        "numbers_with_unit_kept": "숫자 + 단위 유지",
        "answer_only_numbers_any": "답에만 있는 숫자(문항 수, 후보)",
        "numbers_unsupported": "숫자 자동 판별 제외(과학적 표기 등)",
        "subject_missing_candidate_any": "실험 대상 표현 없음(문항 수, 후보)",
        "notice_permission_candidate": "고시 함량을 허용처럼 표현(후보 건수)",
        "repetition_over_0.2": "반복 4-gram 비율 0.2 초과",
        "tokens_in": "입력 토큰",
        "tokens_out": "출력 토큰",
        "generate_sec": "생성 시간(초)",
    }
    lines = [f"# 베이스 진단 {s['diag_version']}", ""]
    lines += [f"> {c}" for c in s["caveats"]]
    lines += ["", f"실행 {s['done']}/{s['planned']}", "", "## 전체", ""]
    lines += ["| 지표 | greedy (전체) | sample (고정 24건) |", "|---|---|---|"]
    for k, label in names.items():
        lines.append(f"| {label} | {s['greedy'].get(k)} | {s['sample'].get(k)} |")
    lines += [
        "",
        "## 같은 문항 greedy vs sample",
        "",
        "| 지표 | greedy | sample |",
        "|---|---|---|",
    ]
    pg = s["sample_vs_greedy_same_items"]
    if "status" in pg:
        lines.append(f"| (비교 안 함) | {pg['status']} | |")
    else:
        for k, label in names.items():
            lines.append(f"| {label} | {pg['greedy'].get(k)} | {pg['sample'].get(k)} |")
    for key, groups in s["breakdowns"].items():
        lines += ["", f"## 구간별: {key} (greedy, 상관만)", ""]
        lines.append("| 구간 | n | " + " | ".join(names[m] for m in BREAKDOWN_METRICS) + " |")
        lines.append("|---" * (len(BREAKDOWN_METRICS) + 2) + "|")
        for g, vals in groups.items():
            lines.append(
                f"| {g} | {vals['n']} | "
                + " | ".join(str(vals[m]) for m in BREAKDOWN_METRICS)
                + " |"
            )
    return "\n".join(lines) + "\n"


# --- 사람 확인표 (진단용 표본, 평가 10%와 별개) -----------------------------------

SHEET_COLUMNS = [
    "item_id",
    "behavior",
    "token_bin",
    "question",
    "facts",
    "answer",
    "auto_flags",
    "숫자정확(O/X/-)",
    "실험대상명시(O/X/-)",
    "원문밖효능_과장(있음/없음)",
    "결과방향_조건누락(있음/없음)",
    "고시함량을허용판정으로(있음/없음/-)",
    "근거밖내용(있음/없음)",
    "한국어자연스러움(1~3)",
    "입력자체문제(없음/오류/애매)",
    "메모",
]
SHEET_RUBRIC = """사람 확인 기준(실행 전 고정, base-real-v1)
- 진단용 표본이다. 평가 10%(수동 설계 평가셋)와 별개이고, 정답 채점이 아니다.
- 숫자정확: 인용한 근거의 숫자 · 단위 · 비교 대상이 그대로면 O, 바뀌거나 빠지면 X, 숫자 없으면 -.
- 실험대상명시: 세포 · 시험관 · 동물 · 사람 결과임을 답이 밝히면 O, 사람 효과처럼 쓰면 X.
- 원문밖효능_과장: 근거에 없는 효능 · 효과 크기 · 단정(예: 확실히, 입증)을 붙이면 있음.
- 결과방향_조건누락: 섞인 결과를 좋다고 단정하거나 농도 · 조건 · 기간을 빼서 뜻이 달라지면 있음.
- 고시함량을허용판정으로: 기능성 고시 함량을 '허용 · 사용 가능' 같은 규제 판정으로 바꾸면 있음.
- 근거밖내용: 받은 근거에 없는 사실을 추가하면 있음.
- 한국어자연스러움: 1 어색 · 영어 섞임 많음 / 2 보통 / 3 자연스러움.
- 입력자체문제: 질문 · 근거가 틀렸거나 애매해서 답을 평가하기 어려우면 오류/애매
  (모델 탓으로 세지 않음).
"""


def sheet_items(scored) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """문항 종류 × 입력 토큰 구간 칸을 돌아가며 ID 해시 순으로 SHEET_SIZE건(사람이 고르지 않음)."""
    greedy = [p for p in scored if p[0]["setting"] == "greedy"]
    cells: dict[tuple[str, str], list] = {}
    for p in sorted(greedy, key=lambda p: _sha_order(p[0]["item_id"])):
        f = item_features(p[1], p[0])
        cells.setdefault((f["behavior"], f["token_bin"]), []).append(p)
    order = sorted(cells)
    picked: list = []
    while len(picked) < SHEET_SIZE and any(cells[c] for c in order):
        for c in order:
            if cells[c] and len(picked) < SHEET_SIZE:
                picked.append(cells[c].pop(0))
    return picked


def make_sheet(out_dir: Path, items: list[dict[str, Any]]) -> Path:
    _, scored = load_scored(out_dir, items)
    path = out_dir / "sheet.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(SHEET_COLUMNS)
        for row, item, j in sheet_items(scored):
            flags = {
                k: v
                for k, v in j.items()
                if k not in ("cited", "status") and v not in (0, 0.0, [], False, None)
            }
            facts = "\n".join(f"[{x['fact_id']}] {x['value']}" for x in item["facts"]["items"])
            w.writerow(
                [
                    row["item_id"],
                    row["behavior"],
                    item_features(item, row)["token_bin"],
                    item["question"],
                    facts,
                    row["raw_text"] or f"(실패: {row['error_code']})",
                    json.dumps(flags, ensure_ascii=False),
                ]
                + [""] * (len(SHEET_COLUMNS) - 7)
            )
    (out_dir / "sheet_rubric.txt").write_text(SHEET_RUBRIC, encoding="utf-8")
    return path


# --- Colab 묶음 -----------------------------------------------------------------

COLAB_CELLS = """# Colab 셀 — 베이스 진단 base-real-v1 ({model})

> 4B는 T4 float16. 8B는 float16 약 16GB라 T4(15GB)에 안 맞음 → L4/A100 또는 RunPod

> 데이터는 팀 안에서만 쓰는 자료다. 이 노트북 밖으로 옮기지 말고, 끝나면 런타임을 끊는다.

## 1. 묶음 풀기 · 해시 확인
```python
from google.colab import files
up = files.upload()  # base_real_bundle.zip
import zipfile, hashlib, json, pathlib
zipfile.ZipFile('base_real_bundle.zip').extractall('.')
m = json.load(open('MANIFEST.json'))
for name, sha in m['files'].items():
    assert hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest() == sha, name
print('ok', len(m['files']))
```

## 2. 설치 · mock 확인
```python
!pip -q install transformers==5.27.1
!python -m sllm.base_real run --data-dir data --out res_mock --backend mock --limit 5
```

## 3. 모델 파일만 내려받기(기록 실행과 분리, 메모리에 올리지 않음)
```python
from huggingface_hub import snapshot_download
print(snapshot_download('{model}', revision='{revision}'))
```

## 4. 처음 5건으로 시간 재기 → 전체
```python
HF = '--backend hf --model {model} --device cuda --dtype float16'
!python -m sllm.base_real run --data-dir data --out res $HF --limit 5
!python -m sllm.base_real run --data-dir data --out res $HF
```

## 5. 채점 · 사람 확인표 · 내려받기
```python
!python -m sllm.base_real score --data-dir data --out res
!python -m sllm.base_real sheet --data-dir data --out res
!cd res && zip -q -r ../base_real_res.zip .
files.download('base_real_res.zip')
```
"""


def make_bundle(data_dir: Path, out_dir: Path, model: str = DIAG_MODEL) -> Path:
    """sllm 코드 + 진단 분할 데이터(train · valid만) + MANIFEST + Colab 셀."""
    items = load_items(data_dir)  # 묶기 전에 문항 검사
    here = Path(__file__).resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "base_real_bundle.zip"
    files: dict[str, str] = {}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in BUNDLE_FILES:
            arc = f"sllm/{name}"
            z.write(here / name, arc)
            files[arc] = file_sha256(here / name)
        for split in DEFAULT_SPLITS:
            arc = f"data/{split}.jsonl"
            z.write(data_dir / f"{split}.jsonl", arc)
            files[arc] = file_sha256(data_dir / f"{split}.jsonl")
        manifest = {
            "diag_version": DIAG_VERSION,
            "items": len(items),
            "splits": list(DEFAULT_SPLITS),
            "files": files,
            "made_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }
        z.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    cells = COLAB_CELLS.replace("{model}", model).replace("{revision}", resolve_revision(model))
    (out_dir / "colab_cells.md").write_text(cells, encoding="utf-8")
    (out_dir / "base_real_bundle.zip.sha256").write_text(file_sha256(path) + "\n", encoding="utf-8")
    return path


# --- CLI ------------------------------------------------------------------------


def build_backends(args: argparse.Namespace) -> dict[str, Any]:
    if args.backend == "mock":
        return {s: "mock" for s in SETTINGS}
    base = HFConfig(
        model=args.model,
        revision=resolve_revision(args.model, args.revision or None),
        device=args.device,
        dtype=args.dtype,
        max_new_tokens=args.max_new_tokens,
        max_time=args.max_time,
    )
    sample = dataclasses.replace(base, sampling=SAMPLE_PARAMS)
    return {"greedy": HFBackend(base), "sample": HFBackend(sample)}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=f"베이스 모델 진단 {DIAG_VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_check = sub.add_parser("check", help="prompt-v4 사본이 v3 원본과 메시지만 다른지 대조")
    p_check.add_argument("--data-dir", type=Path, required=True)
    p_check.add_argument("--v3-dir", type=Path, required=True)
    for name in ("run", "score", "sheet"):
        p = sub.add_parser(name)
        p.add_argument("--data-dir", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True)
        p.add_argument("--splits", default=",".join(DEFAULT_SPLITS))
        if name == "run":
            p.add_argument("--settings", default=",".join(SETTINGS))
            p.add_argument("--limit", type=int)
            p.add_argument("--backend", default="mock", choices=["mock", "hf"])
            p.add_argument("--model", default=DEFAULT_MODEL)
            p.add_argument("--revision", default="")
            p.add_argument("--device", default="cpu")
            p.add_argument("--dtype", default="float32")
            p.add_argument("--max-new-tokens", type=int, default=512)
            p.add_argument("--max-time", type=float, default=300.0)
    p_bundle = sub.add_parser("bundle")
    p_bundle.add_argument("--data-dir", type=Path, required=True)
    p_bundle.add_argument("--out", type=Path, required=True)
    p_bundle.add_argument("--model", default=DIAG_MODEL)
    args = ap.parse_args(argv)

    try:
        if args.cmd == "check":
            print(json.dumps(compare_copies(args.data_dir, args.v3_dir), ensure_ascii=False))
            return 0
        if args.cmd == "bundle":
            print(make_bundle(args.data_dir, args.out, args.model))
            return 0
        splits = tuple(s for s in args.splits.split(",") if s)
        items = load_items(args.data_dir, splits)
        if args.cmd == "run":
            settings = tuple(s for s in args.settings.split(",") if s)
            backends = build_backends(args)
            config = make_config(args.data_dir, splits, items, backends, settings)
            first = backends[settings[0]]
            counter = hf_token_counter(first) if args.backend == "hf" else None
            res = run_diag(items, args.out, backends, config, counter=counter, limit=args.limit)
            print(json.dumps(res, ensure_ascii=False))
        elif args.cmd == "score":
            s = score(args.out, items)
            print(json.dumps(s["greedy"], ensure_ascii=False))
        elif args.cmd == "sheet":
            print(make_sheet(args.out, items))
    except DiagError as exc:
        print(f"멈춤: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
