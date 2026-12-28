"""입력 길이 스트레스 실험 — 학습 전 모델이 입력이 길어지면 언제 깨지는지 (len-stress-v1).

멘토링(12/27) 지시: 베이스로 추론해서 입력이 얼마나 길어지면 답이 깨지는지 보고 토큰 제한을
정해 RAG 담당에게 빨리 전달한다.

무엇을 하나
- base_real.sample_ids의 고정 24문항(train · valid만, ok 12 · distractor 6 · insufficient 6)을
  쓴다. test 분할은 읽지 않는다.
- 문항마다 질문 · 원래 근거는 그대로 두고, 다른 성분의 논문 근거(채움)를 뒤에 덧붙여 프롬프트
  길이를 L0(원래) / L1 ≈1,000 / L2 ≈2,000 / L3 ≈3,000 / L4 ≈4,000토큰으로 맞춘다. 채움은 중첩
  (L2 채움 ⊃ L1 채움)이라 같은 문항에서 길이만 다르다. 목표를 넘지 않는 가장 많은 개수를 쓴다.
- 채움은 "받았지만 질문과 무관"한 근거다. 기대값(status · 꼭 인용할 근거 · 인용 가능 근거)은
  그대로이고, 채움을 인용하면 '채움 근거 인용'으로 센다.
- 보조: L4P = L4와 같은 채움을 앞에, 원래 근거를 맨 뒤에 둔 위치 변형(뒤쪽 근거를 놓치는지).
- 판정 기준(CRITERIA)은 실행 전에 고정한다. 결과를 보고 바꾸지 않는다.

해석 (Codex S17)
- 순수한 "길이 효과"가 아니라 **무관한 근거가 늘어날 때의 견고성**이다(근거 내용 · 개수도 바뀜).
  같은 성분의 관련 논문 추가는 별도 후속 실험이다.
- 판정은 같은 문항의 L0와 문항 단위로 짝지어 본다(L0에 없던 새 실패만 센다). L0 자체가 기준에
  못 미치면 판정을 보류한다. 중간 구간이 실패하면 더 긴 구간이 통과해도 "그 길이까지"라 하지 않는다.
- 채움 근거 인용 2건 허용 등은 **임시 진단 기준**이지 서비스 안전 기준이 아니다.
- 시간은 생성 시간과 전체 호출 시간(토큰화 · 검사 포함)을 나눠 잰다. max_time은 강제 종료가
  아니어서 실제 경과 시간을 기록한다.

한계(결과에 함께 적는다)
- 학습 전 모델 · 이 채움 방식(다른 성분 논문을 뒤에) · 24문항 기준이다. 학습 뒤에는 다시 잰다.
- 자동 지표는 정답 없는 임시 기대값 비교다. 시간은 장비마다 다르다.

사용 예
    uv run python -m sllm.length_stress build \
        --data-dir outputs/sllm/real_evidence/real-v0.1_prompt-v4 \
        --out outputs/sllm/length_stress/v1
    uv run python -m sllm.length_stress run --variants DIR/variants.jsonl --out OUT --backend mock
    uv run python -m sllm.length_stress score --variants DIR/variants.jsonl --out OUT
    uv run python -m sllm.length_stress bundle --variants-dir DIR --out BUNDLE_DIR
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path
from statistics import mean, median
from typing import Any

from sllm import base_real as br
from sllm.backends import HFBackend, HFConfig, resolve_revision
from sllm.compare_prompts import cited_ids, digest, file_sha256, hf_token_counter
from sllm.generate import run
from sllm.prompts import messages_digest
from sllm.schema import SllmError

STRESS_VERSION = "len-stress-v1"
STRESS_MODEL = br.DIAG_MODEL
BINS: tuple[tuple[str, int | None], ...] = (
    ("L0", None),
    ("L1", 1000),
    ("L2", 2000),
    ("L3", 3000),
    ("L4", 4000),
)
POSITION_BIN = "L4P"  # L4 채움을 앞에, 원래 근거를 뒤에(보조)
POSITION_OF = "L4"
BIN_ORDER = [name for name, _ in BINS] + [POSITION_BIN]
MAX_TIME = 60.0  # 실제 걸린 시간을 재려고 15초보다 넉넉히. 15초 안 비율은 따로 센다
SERVICE_SEC = 15.0
# 실행 전에 고정한 임시 진단 기준(구간 L을 같은 문항의 L0와 문항 단위로 비교, Codex S17)
CRITERIA = {
    "l0_ok_rate_min": 0.75,  # L0 통과율이 이보다 낮으면 판정 보류
    "l0_status_rate_min": 0.5,  # L0 status 임시 기대값 일치율이 이보다 낮으면 판정 보류
    "l0_not_finished_max": 0,  # L0 응답이 끊김 · 시간 종료면 판정 보류(기록 미완과 별개)
    "new_fail_max": 2,  # L0에선 통과, L에선 실패(형식 · 시간 종료 · 빈 출력 · 호출 오류 포함)
    "new_unknown_cited_max": 0,  # L0엔 없던 받지 않은 ID 인용
    "new_not_finished_max": 0,  # L0엔 정상 종료, L에선 끊김 · 시간 종료 · 알 수 없음
    "new_status_worse_max": 2,  # L0엔 status 일치, L에선 불일치
    "new_used_missing_max": 2,  # L0엔 꼭 인용할 근거 모두 인용, L에선 빠짐
    "filler_cited_max": 2,  # 채움 근거를 인용한 문항(임시 진단 기준)
    "call_p95_sec_max": SERVICE_SEC,  # 시간 기준: 전체 호출 p95(장비 기준, 품질과 따로)
}
CODE_FILES = ("length_stress.py", *br.CODE_FILES)
BUNDLE_FILES = ("__init__.py", *CODE_FILES)


class StressError(br.DiagError):
    """실험을 멈춰야 하는 문제(입력 · 설정 · 기록 불일치)."""


# --- 변형 만들기 -------------------------------------------------------------------


def _ingredient(fact_id: str) -> str | None:
    parts = fact_id.split(":")
    return (
        parts[1] if len(parts) > 1 and parts[0] in ("ingredient", "functional", "paper") else None
    )


def item_ingredients(item: dict[str, Any]) -> set[str]:
    """질문 성분 + 근거 성분 + 받은 근거 ID의 성분(채움에서 뺄 성분)."""
    out = {item["question_ingredient"]}
    out |= {ev["ingredient_id"] for ev in item["evidence"]}
    out |= {i for f in item["facts"]["items"] if (i := _ingredient(f["fact_id"]))}
    return out


def item_names(item: dict[str, Any], table_names: dict[str, set[str]] | None = None) -> set[str]:
    """그 문항 성분들의 이름(3글자 이상, 소문자화). 채움 문장에 나오면 뺀다.

    table_names(성분 표: 한글명 · INCI · 별칭 · 대한화장품협회 이름)가 있으면 질문 성분 ·
    방해 성분까지 표에서 찾는다(근거 부족 문항은 질문 성분 근거가 문항에 없다, Codex S18).
    받은 근거 앞머리(한글명 · 괄호 속 INCI)도 함께 쓴다.
    """
    names = set()
    for ing in item_ingredients(item):
        names |= (table_names or {}).get(ing, set())
    for f in item["facts"]["items"]:
        head = f["value"].split("관련 논문:", 1)[0] if f["kind"] == "literature" else f["value"]
        head = head.split(" 식약처 기능성화장품", 1)[0]
        korean = head.split("(", 1)[0].strip()
        names.add(korean)
        names |= {x.strip() for x in br._NAME_PAREN.findall(head)}
    return {n.casefold() for n in names if len(n) >= 3}


def table_name_sets(ingredients: dict[str, Any]) -> dict[str, set[str]]:
    """load_ingredients 결과 → 성분 ID별 이름 묶음(real_evidence.mentions와 같은 규칙)."""
    return {
        ing_id: {n.casefold() for n in (ing.name, ing.inci, *ing.aliases) if n and len(n) >= 3}
        for ing_id, ing in ingredients.items()
    }


def mentions_any(text: str, names: set[str]) -> bool:
    low = text.casefold()
    return any(n in low for n in names)


def filler_pool(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """train · valid 문항의 논문 근거(같은 fact_id는 한 번)."""
    pool: dict[str, dict[str, Any]] = {}
    for it in items:
        for f in it["facts"]["items"]:
            if f["kind"] == "literature" and f["fact_id"] not in pool:
                pool[f["fact_id"]] = f
    return list(pool.values())


def filler_order(
    item: dict[str, Any],
    pool: list[dict[str, Any]],
    table_names: dict[str, set[str]] | None = None,
) -> list[dict[str, Any]]:
    """이 문항에 붙일 채움 순서(관련 성분 · 그 이름이 나오는 문장 제외, 해시 순으로 고정)."""
    skip = item_ingredients(item)
    names = item_names(item, table_names)
    own = {f["fact_id"] for f in item["facts"]["items"]}
    cand = [
        f
        for f in pool
        if f["fact_id"] not in own
        and _ingredient(f["fact_id"]) not in skip
        and not mentions_any(f["value"], names)
    ]

    def key(f: dict[str, Any]) -> str:
        raw = f"{STRESS_VERSION}|{item['item_id']}|{f['fact_id']}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    return sorted(cand, key=key)


def _with_facts(
    item: dict[str, Any], extra: list[dict[str, Any]], front: bool = False
) -> dict[str, Any]:
    v = copy.deepcopy(item)
    own, fill = item["facts"]["items"], copy.deepcopy(extra)
    v["facts"]["items"] = fill + own if front else own + fill
    v["messages_sha"] = messages_digest(br._messages(v))
    return v


def _variant(item, fill, name, target, tokens, *, front: bool) -> dict[str, Any]:
    v = _with_facts(item, fill, front=front)
    v.update(
        {
            "item_id": f"{item['item_id']}@{name}",
            "base_item_id": item["item_id"],
            "bin": name,
            "target_tokens": target,
            "prompt_tokens": tokens,
            "filler_ids": [f["fact_id"] for f in fill],
            "filler_position": "front" if front else "end",
        }
    )
    return v


def build_variants(
    items: list[dict[str, Any]],
    count_tokens,
    *,
    bins: tuple[tuple[str, int | None], ...] = BINS,
    ids: list[str] | None = None,
    position: bool = True,
    table_names: dict[str, set[str]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """고정 문항마다 길이 변형을 만든다. count_tokens(messages) = 프롬프트 토큰 수.

    목표를 넘지 않는 가장 많은 채움 개수를 쓰고, 앞 구간보다 채움이 늘지 않거나 원래가 이미
    목표보다 길면 그 구간은 건너뛴다(건너뛴 이유를 기록).
    """
    by_id = {it["item_id"]: it for it in items}
    ids = ids if ids is not None else br.sample_ids(items)
    if table_names is not None:  # 이름을 못 찾은 성분이 있으면 '무관'으로 확정하지 않는다(S18)
        missing = sorted(
            {i for b in ids for i in item_ingredients(by_id[b]) if not table_names.get(i)}
        )
        if missing:
            raise StressError(f"성분 표에서 이름을 찾지 못한 성분: {missing[:10]}")
    pool = filler_pool(items)
    variants, skipped = [], []
    for base_id in ids:
        item = by_id[base_id]
        order = filler_order(item, pool, table_names)
        base_tokens = count_tokens(br._messages(item))
        n_prev = 0
        for name, target in bins:
            if target is None:
                n = 0
                tokens = base_tokens
            else:
                if base_tokens > target:
                    skipped.append(
                        {"item_id": base_id, "bin": name, "reason": "원래가 목표보다 김"}
                    )
                    continue
                n, tokens = n_prev, None
                while n < len(order):
                    t = count_tokens(br._messages(_with_facts(item, order[: n + 1])))
                    if t > target:
                        break
                    n, tokens = n + 1, t
                if n == n_prev:
                    reason = (
                        "채움 근거 부족" if n >= len(order) else "근거 1개를 더하면 목표를 넘음"
                    )
                    skipped.append({"item_id": base_id, "bin": name, "reason": reason})
                    continue
            variants.append(_variant(item, order[:n], name, target, tokens, front=False))
            n_prev = n
            if name == POSITION_OF and position:
                pv = _variant(item, order[:n], POSITION_BIN, target, None, front=True)
                pv["prompt_tokens"] = count_tokens(br._messages(pv))
                variants.append(pv)
    info = {
        "stress_version": STRESS_VERSION,
        "bins": [list(b) for b in bins],
        "base_items": ids,
        "pool_size": len(pool),
        "variants": len(variants),
        "skipped": skipped,
        "per_bin": dict(Counter(v["bin"] for v in variants)),
        "name_check": "채움 문장에 그 문항 성분(질문 · 방해 · 받은 근거)의 이름이 나오면 뺀다. "
        + (
            "성분 표의 한글명 · INCI · 별칭 · 대한화장품협회 이름(3글자 이상) + 근거 앞머리"
            if table_names is not None
            else "근거 앞머리의 한글명 · INCI만(성분 표 없음)"
        ),
        "names_missing_in_table": sorted(  # build_variants 앞에서 막으므로 보통 비어 있다
            {i for b in ids for i in item_ingredients(by_id[b])} - set(table_names)
        )
        if table_names is not None
        else None,
    }
    return variants, info


def check_variants(variants: list[dict[str, Any]]) -> None:
    """메시지 해시 · 채움 위치 · 기대값과 채움이 겹치지 않는지 확인한다."""
    ids = [v["item_id"] for v in variants]
    if len(ids) != len(set(ids)):
        raise StressError("변형 ID가 겹칩니다")
    if any(v["split"] in br.RESERVED_SPLITS for v in variants):
        raise StressError("보존 분할(test) 문항이 들어 있습니다")
    for v in variants:
        if messages_digest(br._messages(v)) != v["messages_sha"]:
            raise StressError(f"{v['item_id']}: 메시지 해시가 근거와 다릅니다")
        fact_ids = [f["fact_id"] for f in v["facts"]["items"]]
        n = len(v["filler_ids"])
        front = v.get("filler_position") == "front"
        if front != (v["bin"] == POSITION_BIN):
            raise StressError(f"{v['item_id']}: 채움 위치가 구간과 맞지 않습니다")
        place = fact_ids[:n] if front else fact_ids[len(fact_ids) - n :]
        if n and place != v["filler_ids"]:
            raise StressError(f"{v['item_id']}: 채움 근거 위치가 기록과 다릅니다")
        exp = v["expected"]
        if set(v["filler_ids"]) & (set(exp["allowed_fact_ids"]) | set(exp["used_fact_ids"])):
            raise StressError(f"{v['item_id']}: 채움 근거가 기대값에 들어 있습니다")
        if v["bin"] == "L0" and n:
            raise StressError(f"{v['item_id']}: L0에 채움이 있습니다")


def write_variants(out_dir: Path, variants: list[dict[str, Any]], info: dict[str, Any]) -> Path:
    check_variants(variants)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "variants.jsonl"
    with path.open("w", encoding="utf-8") as f:
        for v in variants:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
    info = {**info, "variants_sha256": file_sha256(path)}
    (out_dir / "build_info.json").write_text(
        json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return path


def load_variants(path: Path) -> list[dict[str, Any]]:
    variants = br._read_jsonl(path)
    check_variants(variants)
    return variants


# --- 실행 ------------------------------------------------------------------------


def plan_calls(variants: list[dict[str, Any]]) -> list[dict[str, str]]:
    """문항별로 L0 → L4 → L4P 순서(처음 몇 건만 돌려도 한 문항의 길이별 시간이 보이게)."""
    order = {name: k for k, name in enumerate(BIN_ORDER)}
    ranked = sorted(variants, key=lambda v: (br._sha_order(v["base_item_id"]), order[v["bin"]]))
    return [{"item_id": v["item_id"], "setting": "greedy"} for v in ranked]


def code_sha256() -> dict[str, str]:
    here = Path(__file__).resolve().parent
    return {name: file_sha256(here / name) for name in CODE_FILES}


def make_config(
    variants_path: Path, variants: list[dict[str, Any]], backend: Any
) -> dict[str, Any]:
    cfg = getattr(backend, "config", None)
    return {
        "stress_version": STRESS_VERSION,
        "variants_sha256": file_sha256(variants_path),
        "items_sha256": digest(variants),
        "code_sha256": code_sha256(),
        "repair": False,
        "thinking": False,
        "run_settings": ["greedy"],
        "backend": {
            "backend": getattr(backend, "name", str(backend)),
            "model": getattr(cfg, "model", None),
            "revision": getattr(cfg, "revision", None),
            "device": getattr(cfg, "device", None),
            "dtype": getattr(cfg, "dtype", None),
            "max_new_tokens": getattr(cfg, "max_new_tokens", None),
            "max_input_tokens": getattr(cfg, "max_input_tokens", None),
            "max_time": getattr(cfg, "max_time", None),
            "decoding": getattr(cfg, "decoding", None),
        },
        "criteria": CRITERIA,
        "bins": [list(b) for b in BINS],
        "position_bin": [POSITION_BIN, POSITION_OF],
        "plan_sha256": digest(plan_calls(variants)),
    }


class GpuProbe:
    """호출마다 GPU 메모리 최고치(MiB). CUDA가 없으면 아무것도 재지 않는다."""

    def __init__(self) -> None:
        try:
            import torch  # mock 실행은 torch 없이 돈다
        except ImportError:
            torch = None
        self.torch = torch if torch is not None and torch.cuda.is_available() else None
        self.name = self.torch.cuda.get_device_name(0) if self.torch else None

    def start(self) -> None:
        if self.torch:
            self.torch.cuda.reset_peak_memory_stats()

    def stop(self) -> dict[str, float | None]:
        if not self.torch:
            return {"gpu_peak_alloc_mib": None, "gpu_peak_reserved_mib": None}
        mib = 2**20
        return {
            "gpu_peak_alloc_mib": round(self.torch.cuda.max_memory_allocated() / mib, 1),
            "gpu_peak_reserved_mib": round(self.torch.cuda.max_memory_reserved() / mib, 1),
        }


def run_stress(
    variants: list[dict[str, Any]],
    out_dir: Path,
    backend: Any,
    config: dict[str, Any],
    *,
    counter=None,
    probe: GpuProbe | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    plan = plan_calls(variants)
    if digest(plan) != config["plan_sha256"]:
        raise StressError("호출 계획이 config와 다릅니다")
    config_sha = br.check_config(out_dir, config)
    log = out_dir / "runs.jsonl"
    allowed = {(c["item_id"], c["setting"]) for c in plan}
    done = {r["item_id"] for r in br.read_log(log, config_sha, allowed)}
    by_id = {v["item_id"]: v for v in variants}
    todo = [c for c in plan if c["item_id"] not in done]
    if limit is not None:
        todo = todo[:limit]
    probe = probe or GpuProbe()
    n_fail = 0
    try:
        if todo and hasattr(backend, "preload"):
            start = time.perf_counter()
            load_sec = backend.preload()
            line = {
                "load_sec": load_sec,
                "wall_sec": time.perf_counter() - start,
                "gpu": probe.name,
                "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            }
            # 준비 호출 1번(기록하지 않음): 첫 호출의 초기화 시간이 측정에 섞이지 않게
            warm = by_id[todo[0]["item_id"]]
            start = time.perf_counter()
            try:
                run(br.TASK, warm["question"], facts=warm["facts"], backend=backend,
                    prompt_version=warm["prompt_version"], repair=False)  # fmt: skip
            except SllmError:
                pass
            line["warmup_sec"] = round(time.perf_counter() - start, 3)
            with (out_dir / "loads.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        for call in todo:
            v = by_id[call["item_id"]]
            err = None
            probe.start()
            start = time.perf_counter()
            try:
                rec = run(
                    br.TASK,
                    v["question"],
                    facts=v["facts"],
                    backend=backend,
                    prompt_version=v["prompt_version"],
                    repair=False,
                )
            except SllmError as exc:
                if exc.run is None:
                    raise StressError(f"{v['item_id']}: 입력 검사 실패 {exc.code}") from None
                err, rec = exc, exc.run
                n_fail += 1
            call_sec = round(time.perf_counter() - start, 3)
            gpu = probe.stop()
            row = br._row(v, "greedy", rec, err, config_sha, counter)
            row.update(
                {
                    "base_item_id": v["base_item_id"],
                    "bin": v["bin"],
                    "prompt_tokens_built": v["prompt_tokens"],
                    "call_sec": call_sec,  # run() 전체(토큰화 · 생성 · 검사). 실제 경과 시간
                    "gpu": probe.name,
                    **gpu,
                }
            )
            with log.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
    finally:  # 중단돼도 결과를 본 문항 · 채움 논문을 남긴다
        seen = {r["item_id"] for r in br.read_log(log, config_sha, allowed)}
        br.write_exposure(out_dir, [by_id[i] for i in sorted(seen)])
    return {
        "planned": len(plan),
        "done_before": len(done),
        "ran": len(todo),
        "failed": n_fail,
        "remaining": len(plan) - len(done) - len(todo),
    }


# --- 채점 ------------------------------------------------------------------------


def judge_row(row: dict[str, Any], v: dict[str, Any]) -> dict[str, Any]:
    j = br.judge(row, v)
    filler = set(v["filler_ids"])
    cited = set(cited_ids(row["raw_text"] or ""))
    j["filler_cited"] = sorted(cited & filler)
    j["outside_allowed_original"] = [c for c in j["outside_allowed"] if c not in filler]
    j["ok"] = bool(row["ok"])  # 형식 실패 · 시간 종료 · 빈 출력 · 호출 오류는 모두 실패
    j["finished"] = row["finish_reason"] == "stop"
    return j


def _secs(values: list[float]) -> dict[str, Any] | None:
    if not values:
        return None
    return {
        "p50": round(median(values), 3),
        "p95": br._pct(values, 0.95),
        "max": round(max(values), 3),
        f"within_{SERVICE_SEC:g}s": sum(x <= SERVICE_SEC for x in values),
        "n": len(values),
    }


def bin_stats(rows: list[dict[str, Any]], judged: list[dict[str, Any]]) -> dict[str, Any]:
    t_in = [r["tokens_in"] or r["prompt_tokens_built"] for r in rows]
    t_in = sorted(t for t in t_in if t is not None)
    gpu = [r["gpu_peak_alloc_mib"] for r in rows if r.get("gpu_peak_alloc_mib") is not None]
    return {
        "n": len(rows),
        "ok": sum(j["ok"] for j in judged),
        "unknown_cited": sum(bool(j["unknown_cited"]) for j in judged),
        "filler_cited": sum(bool(j["filler_cited"]) for j in judged),
        "outside_allowed_original": sum(bool(j["outside_allowed_original"]) for j in judged),
        "all_used_cited": sum(j["all_used_cited"] for j in judged if j["used_total"]),
        "need_used": sum(1 for j in judged if j["used_total"]),
        "status_match_provisional": sum(j["status_match_provisional"] for j in judged),
        "not_finished": sum(not j["finished"] for j in judged),
        "finish": dict(Counter(str(r["finish_reason"]) for r in rows)),
        "error_codes": dict(Counter(r["error_code"] for r in rows if r["error_code"])),
        "tokens_in": {"min": t_in[0], "median": median(t_in), "max": t_in[-1]} if t_in else None,
        "generate_sec": _secs([r["generate_sec"] for r in rows if r["generate_sec"] is not None]),
        "call_sec": _secs([r["call_sec"] for r in rows if r.get("call_sec") is not None]),
        "gpu_peak_alloc_mib_max": max(gpu) if gpu else None,
    }


def paired_changes(pairs: list[tuple[str, dict[str, Any], dict[str, Any]]]) -> dict[str, list]:
    """(base_id, L0 판정, L 판정) 짝에서 L0에 없던 새 문제만 문항 ID로 모은다."""
    out: dict[str, list[str]] = {
        "new_fail": [],
        "new_unknown_cited": [],
        "new_not_finished": [],
        "new_status_worse": [],
        "new_used_missing": [],
        "filler_cited": [],
    }
    for base_id, j0, j in pairs:
        if j0["ok"] and not j["ok"]:
            out["new_fail"].append(base_id)
        if j["unknown_cited"] and not j0["unknown_cited"]:
            out["new_unknown_cited"].append(base_id)
        if j0["finished"] and not j["finished"]:
            out["new_not_finished"].append(base_id)
        if j0["status_match_provisional"] and not j["status_match_provisional"]:
            out["new_status_worse"].append(base_id)
        if j["used_total"] and j0["all_used_cited"] and not j["all_used_cited"]:
            out["new_used_missing"].append(base_id)
        if j["filler_cited"]:
            out["filler_cited"].append(base_id)
    return out


def l0_gate(l0: dict[str, Any], criteria: dict[str, Any] = CRITERIA) -> bool:
    """L0 자체가 너무 나쁘면 비교 판정을 보류한다."""
    n = l0["n"]
    return bool(n) and (
        l0["ok"] / n >= criteria["l0_ok_rate_min"]
        and l0["status_match_provisional"] / n >= criteria["l0_status_rate_min"]
        and l0["not_finished"] <= criteria["l0_not_finished_max"]
    )


def verdict(
    changes: dict[str, list],
    cur: dict[str, Any],
    l0: dict[str, Any],
    criteria: dict[str, Any] = CRITERIA,
) -> dict[str, Any]:
    """문항 단위 새 문제 수로 품질을, 전체 호출 p95로 시간을 따로 판정한다.

    기준은 실행 때 config에 저장된 값을 넘긴다(채점 때 코드의 현재 값을 다시 읽지 않게).
    """
    c = criteria
    checks = {
        "new_fail": len(changes["new_fail"]) <= c["new_fail_max"],
        "new_unknown_cited": len(changes["new_unknown_cited"]) <= c["new_unknown_cited_max"],
        "new_not_finished": len(changes["new_not_finished"]) <= c["new_not_finished_max"],
        "new_status_worse": len(changes["new_status_worse"]) <= c["new_status_worse_max"],
        "new_used_missing": len(changes["new_used_missing"]) <= c["new_used_missing_max"],
        "filler_cited": len(changes["filler_cited"]) <= c["filler_cited_max"],
    }
    p95 = (cur["call_sec"] or {}).get("p95")
    gate = l0_gate(l0, c)
    return {
        "l0_gate": gate,
        "quality_pass": gate and all(checks.values()),
        "quality_checks": checks,
        "time_pass": p95 is not None and p95 <= c["call_p95_sec_max"],
        "call_p95_sec": p95,
        "generate_p95_sec": (cur["generate_sec"] or {}).get("p95"),
        "ok_drop_net": l0["ok"] - cur["ok"],
    }


def per_fact_tokens(variants: list[dict[str, Any]]) -> float | None:
    """채움 근거 1개가 더하는 프롬프트 토큰(설명용 평균, 같은 문항 L0 대비)."""
    base = {v["base_item_id"]: v["prompt_tokens"] for v in variants if v["bin"] == "L0"}
    vals = [
        (v["prompt_tokens"] - base[v["base_item_id"]]) / len(v["filler_ids"])
        for v in variants
        if v["filler_ids"] and v["base_item_id"] in base and v["bin"] != POSITION_BIN
    ]
    return round(mean(vals), 1) if vals else None


def chain_pass(out: dict[str, Any], key: str) -> tuple[str | None, str | None]:
    """L1부터 차례로 모두 통과한 가장 긴 구간과 멈춘 이유(미달 · 미완 · 끝까지 통과=None)."""
    passed = None
    for name, _ in BINS[1:]:
        b = out["bins"].get(name)
        if not b or not b["planned"]:
            continue  # 만들어진 문항이 없는 구간은 건너뜀
        if "verdict" not in b:
            return passed, f"{name} 미완"
        if b["verdict"][key] is None:
            return passed, f"{name} 보류"
        if not b["verdict"][key]:
            return passed, f"{name} 미달"
        passed = name
    return passed, None


def one_line(out: dict[str, Any]) -> str:
    b0 = out["bins"].get("L0", {})
    l0 = b0.get("stats")
    head = f"학습 전 {out['model']}를 고정 진단 문항 최대 {out['n_base']}건으로 시험"
    if not l0 or b0["done"] < b0["planned"] or not l0_gate(l0, out["criteria"]):
        why = "기록이 덜 끝나" if not l0 or b0["done"] < b0["planned"] else "결과가 기준에 못 미쳐"
        return f"{head}했으나 L0(원래 길이) {why} 판정을 보류합니다."
    q = chain_pass(out, "quality_pass")
    t = chain_pass(out, "time_pass")
    gpu = ", ".join(out["gpus"]) or "장비 미상"
    mixed = len(out["gpus"]) > 1

    def upto(res: tuple[str | None, str | None]) -> str:
        name, stop = res
        tail = f"[{stop}에서 멈춤]" if stop else ""
        if name is None:
            return f"충족한 구간 없음{tail}"
        b = out["bins"][name]
        fc = b["filler_count"]
        return (
            f"입력 약 {b['stats']['tokens_in']['max']:,}토큰까지 충족"
            f"({name}, 무관한 논문 근거 {fc['min']}~{fc['max']}개 추가){tail}"
        )

    if mixed:
        time_part = f"시간: 장비가 섞여({gpu}) 판정 보류"
    else:
        time_part = f"시간(전체 호출 p95 ≤ {SERVICE_SEC:g}초, {gpu}): {upto(t)}"
    return (
        f"{head}했습니다. 무관한 논문 근거를 추가한 조건에서 사전 진단 기준(품질): {upto(q)} / "
        f"{time_part}. "
        "서비스의 잠정 입력 상한 후보이며, 학습 후 · 실제 서빙 환경에서 재확인이 필요합니다."
    )


def score(out_dir: Path, variants: list[dict[str, Any]]) -> dict[str, Any]:
    body = json.loads((out_dir / "config.json").read_text(encoding="utf-8"))
    config = body["config"]
    if config["items_sha256"] != digest(variants):
        raise StressError("변형 문항이 실행 때와 다릅니다(같은 variants.jsonl로 채점하세요)")
    plan = plan_calls(variants)
    if digest(plan) != config["plan_sha256"]:
        raise StressError("호출 계획이 config와 다릅니다")
    allowed = {(c["item_id"], c["setting"]) for c in plan}
    rows = br.read_log(out_dir / "runs.jsonl", body["config_sha256"], allowed)
    by_id = {v["item_id"]: v for v in variants}
    judged = {r["item_id"]: judge_row(r, by_id[r["item_id"]]) for r in rows}
    row_by = {r["item_id"]: r for r in rows}
    l0_ids = {r["base_item_id"]: r["item_id"] for r in rows if r["bin"] == "L0"}
    out: dict[str, Any] = {
        "stress_version": STRESS_VERSION,
        "config_sha256": body["config_sha256"],
        "model": config["backend"]["model"] or config["backend"]["backend"],
        "gpus": sorted({r["gpu"] for r in rows if r.get("gpu")}),
        "planned": len(plan),
        "done": len(rows),
        "n_base": len({v["base_item_id"] for v in variants}),
        "criteria": config["criteria"],  # 실행 때 저장한 기준
        "per_fact_tokens_explain_only": per_fact_tokens(variants),
        "caveats": [
            "순수한 길이 효과가 아니라 무관한 근거(다른 성분 논문)가 늘어날 때의 견고성이다. "
            "같은 성분 관련 논문 추가는 별도 실험",
            "학습 전 모델 · 고정 진단 문항 기준이다. 학습 뒤 · 실제 서빙 환경에서 다시 잰다",
            "판정은 같은 문항의 L0와 문항 단위로 짝지어 L0에 없던 새 문제만 센다. "
            "구간마다 문항 수가 다를 수 있다",
            "기준(채움 인용 2건 허용 등)은 임시 진단 기준이지 서비스 안전 기준이 아니다",
            "문항 수가 적다(종류별 6건이면 1건 = 16.7%). p95도 작은 표본 값이다. "
            "건수와 개별 실패 사례를 먼저 본다",
            "status · 인용 일치는 검수 전 expected와의 임시 기대값 비교다",
            "시간: 생성 시간과 전체 호출 시간(run 전체)을 나눴다. 장비마다 다르다",
            "RAG 예산은 고정 숫자(규칙 · 질문 토큰, 근거 1개 토큰)를 빼서 정하지 말고 "
            "완성 메시지 전체를 토큰화해 제한한다. 근거 1개 토큰은 설명용 평균이다",
            "채움 문장의 성분 이름 검사는 build 때 성분 표(한글명 · INCI · 별칭 · 대한화장품협회 "
            "이름)로 했다(build_info.json)",
        ],
        "bins": {},
    }
    if len(out["gpus"]) > 1:
        out["caveats"].append(f"장비가 섞였다: {out['gpus']} — 시간 판정 보류(품질 표만 쓴다)")
    scorer = code_sha256()["length_stress.py"]
    out["scorer_code_sha256"] = scorer  # 채점 코드 버전(기준은 config 값을 쓴다)
    if scorer != config["code_sha256"]["length_stress.py"]:
        out["caveats"].append(
            "채점 코드가 실행 때와 다르다. 판정 기준은 실행 때 config 값을 그대로 썼다"
            "(채점 오류 수정과 사후 기준 변경을 구분)"
        )
    targets = dict(BINS)
    targets[POSITION_BIN] = targets[POSITION_OF]
    for name in BIN_ORDER:
        vs = [v for v in variants if v["bin"] == name]
        done = [v for v in vs if v["item_id"] in row_by]
        entry: dict[str, Any] = {
            "target_tokens": targets[name],
            "planned": len(vs),
            "done": len(done),
            "base_item_ids": [v["base_item_id"] for v in vs],
            "filler_count": {
                "min": min((len(v["filler_ids"]) for v in vs), default=0),
                "max": max((len(v["filler_ids"]) for v in vs), default=0),
            },
        }
        if done:
            entry["stats"] = bin_stats(
                [row_by[v["item_id"]] for v in done], [judged[v["item_id"]] for v in done]
            )
        if name != "L0" and done:
            paired = [v for v in done if v["base_item_id"] in l0_ids]
            l0_rows = [row_by[l0_ids[v["base_item_id"]]] for v in paired]
            l0 = bin_stats(l0_rows, [judged[r["item_id"]] for r in l0_rows])
            pairs = [
                (v["base_item_id"], judged[l0_ids[v["base_item_id"]]], judged[v["item_id"]])
                for v in paired
            ]
            changes = paired_changes(pairs)
            same = sum(
                row_by[v["item_id"]]["raw_text"] == row_by[l0_ids[v["base_item_id"]]]["raw_text"]
                for v in paired
            )
            entry["l0_same_items"] = l0
            entry["changes_vs_l0"] = changes
            entry["same_answer_as_l0"] = f"{same}/{len(paired)}"
            if len(done) == len(vs) and len(paired) == len(done):
                cur = bin_stats([row_by[v["item_id"]] for v in paired],
                                [judged[v["item_id"]] for v in paired])  # fmt: skip
                entry["verdict"] = verdict(changes, cur, l0, config["criteria"])
                if len(out["gpus"]) > 1:  # 장비가 섞이면 표 · JSON의 시간 판정도 보류
                    entry["verdict"]["time_pass"] = None
                    entry["verdict"]["time_status"] = "장비 혼합 — 판정 보류"
            else:
                entry["verdict_status"] = "판정 안 함(구간 또는 짝 L0가 덜 끝남)"
        out["bins"][name] = entry
    out["one_line"] = one_line(out)
    (out_dir / "summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / "summary.md").write_text(summary_md(out), encoding="utf-8")
    br.write_exposure(out_dir, [by_id[r["item_id"]] for r in rows])
    return out


def summary_md(out: dict[str, Any]) -> str:
    lines = [
        f"# 무관한 근거 추가 견고성(입력 길이) {out['stress_version']}",
        "",
        f"**한 줄:** {out['one_line']}",
        "",
        f"- 모델: {out['model']} · 장비: {', '.join(out['gpus']) or '미상'} · "
        f"완료 {out['done']}/{out['planned']}",
        f"- 채움 근거 1개 ≈ {out['per_fact_tokens_explain_only']}토큰(설명용 평균)",
        f"- 임시 진단 기준(실행 전 고정): {json.dumps(out['criteria'], ensure_ascii=False)}",
        "",
        "| 구간 | 목표 | 완료 | 입력 토큰 최소/중앙/최대 | 통과 | 새 실패 | 새 없는 ID | "
        "새 미종료 | 새 status 악화 | 새 필수 인용 누락 | 채움 인용 | L0와 같은 답 | "
        "생성 p95초 | 호출 p95초 | GPU MiB | 품질 | 시간 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, b in out["bins"].items():
        s = b.get("stats")
        if not s:
            lines.append(f"| {name} | {b['target_tokens']} | 0/{b['planned']} |" + " |" * 14)
            continue
        t = s["tokens_in"] or {}
        ch = b.get("changes_vs_l0")
        vd = b.get("verdict")

        def n(key: str, ch=ch) -> str:
            return str(len(ch[key])) if ch else "-"

        if vd:
            q = "보류" if not vd["l0_gate"] else ("통과" if vd["quality_pass"] else "미달")
            tm = "보류" if vd["time_pass"] is None else ("통과" if vd["time_pass"] else "미달")
        else:
            q, tm = ("기준", "-") if name == "L0" else ("-", "-")
        lines.append(
            f"| {name} | {b['target_tokens'] or '원래'} | {b['done']}/{b['planned']} | "
            f"{t.get('min')}/{t.get('median')}/{t.get('max')} | {s['ok']}/{s['n']} | "
            f"{n('new_fail')} | {n('new_unknown_cited')} | {n('new_not_finished')} | "
            f"{n('new_status_worse')} | {n('new_used_missing')} | {s['filler_cited']} | "
            f"{b.get('same_answer_as_l0', '-')} | {(s['generate_sec'] or {}).get('p95')} | "
            f"{(s['call_sec'] or {}).get('p95')} | {s['gpu_peak_alloc_mib_max']} | {q} | {tm} |"
        )
    lines += ["", "## 구간별 새 문제 문항(L0 대비)"]
    for name, b in out["bins"].items():
        ch = b.get("changes_vs_l0")
        if ch and any(ch.values()):
            lines.append(f"- {name}: " + json.dumps({k: v for k, v in ch.items() if v},
                                                    ensure_ascii=False))  # fmt: skip
    lines += [
        "",
        f"- {POSITION_BIN}은 {POSITION_OF}와 같은 채움을 앞에, 원래 근거를 맨 뒤에 둔 보조 "
        "위치 변형이다(한 줄 판정 사슬에는 넣지 않는다).",
        "",
        "## 주의",
        *[f"- {c}" for c in out["caveats"]],
        "",
    ]
    return "\n".join(lines)


# --- Colab 묶음 -------------------------------------------------------------------

COLAB_CELLS = """# Colab 셀 — 입력 길이 스트레스 len-stress-v1

> 4B: T4 GPU · float16. 8B: float16 약 16GB라 T4(15GB)에 안 맞음 → 아래 8B 칸(L4 · A100)

> 데이터는 팀 안에서만 쓰는 자료다. Drive에 저장하지 말고, 끝나면 런타임을 연결 해제 · 삭제한다.

## 1. 묶음 풀기 · 해시 확인
```python
from google.colab import files
up = files.upload()  # length_stress_bundle.zip
import zipfile, hashlib, json, pathlib
zipfile.ZipFile('length_stress_bundle.zip').extractall('.')
m = json.load(open('MANIFEST.json'))
for name, sha in m['files'].items():
    assert hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest() == sha, name
print('ok', len(m['files']))
```

## 2. 설치 · mock 확인
```python
!pip -q install transformers==5.27.1
V = '--variants data/variants.jsonl'
!python -m sllm.length_stress run $V --out res_mock --backend mock --limit 5
```

## 3. 모델 파일만 내려받기
```python
from huggingface_hub import snapshot_download
print(snapshot_download('{model}', revision='{revision}'))
```

## 4. 처음 5건(한 문항의 L0~L4)으로 시간 재기 → 전체
```python
HF = '--backend hf --model {model} --device cuda --dtype float16'
!python -m sllm.length_stress run $V --out res $HF --limit 5
!python -m sllm.length_stress run $V --out res $HF
```

## 5. 채점 · 내려받기
```python
!python -m sllm.length_stress score $V --out res
!cd res && zip -q -r ../length_stress_res.zip .
files.download('length_stress_res.zip')
```

## (8B) 런타임을 L4 또는 A100으로 바꾼 뒤 1~2번을 다시 하고
```python
from huggingface_hub import snapshot_download
print(snapshot_download('Qwen/Qwen3-8B', revision='{revision_8b}'))
HF8 = '--backend hf --model Qwen/Qwen3-8B --device cuda --dtype bfloat16'
!python -m sllm.length_stress run $V --out res_8b $HF8 --limit 5
!python -m sllm.length_stress run $V --out res_8b $HF8
!python -m sllm.length_stress score $V --out res_8b
!cd res_8b && zip -q -r ../length_stress_res_8b.zip .
files.download('length_stress_res_8b.zip')
```
"""


def make_bundle(variants_dir: Path, out_dir: Path, model: str = STRESS_MODEL) -> Path:
    """sllm 코드 + variants.jsonl(train · valid 문항만) + MANIFEST + Colab 셀."""
    vpath = variants_dir / "variants.jsonl"
    variants = load_variants(vpath)
    here = Path(__file__).resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "length_stress_bundle.zip"
    files: dict[str, str] = {}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in BUNDLE_FILES:
            arc = f"sllm/{name}"
            z.write(here / name, arc)
            files[arc] = file_sha256(here / name)
        z.write(vpath, "data/variants.jsonl")
        files["data/variants.jsonl"] = file_sha256(vpath)
        manifest = {
            "stress_version": STRESS_VERSION,
            "variants": len(variants),
            "files": files,
            "made_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }
        z.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    cells = (
        COLAB_CELLS.replace("{model}", model)
        .replace("{revision}", resolve_revision(model))
        .replace("{revision_8b}", resolve_revision("Qwen/Qwen3-8B"))
    )
    (out_dir / "colab_cells.md").write_text(cells, encoding="utf-8")
    (out_dir / "length_stress_bundle.zip.sha256").write_text(
        file_sha256(path) + "\n", encoding="utf-8"
    )
    return path


# --- CLI -------------------------------------------------------------------------


def tokenizer_counter():
    """고정 revision 토크나이저(train_data.load_tokenizer)로 프롬프트 토큰을 센다."""
    from sllm.train_data import load_tokenizer  # build에서만 필요

    tok, info = load_tokenizer()

    def count(messages: list[dict[str, str]]) -> int:
        prompt = tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        return len(tok(prompt)["input_ids"])

    return count, info


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=f"입력 길이 스트레스 {STRESS_VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_build = sub.add_parser("build")
    p_build.add_argument("--data-dir", type=Path, required=True)
    p_build.add_argument("--out", type=Path, required=True)
    p_build.add_argument(
        "--ingredients",
        type=Path,
        required=True,
        help="성분 표 CSV(real-v0.1과 같은 ingredients_v12)",
    )
    for name in ("run", "score"):
        p = sub.add_parser(name)
        p.add_argument("--variants", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True)
        if name == "run":
            p.add_argument("--limit", type=int)
            p.add_argument("--backend", default="mock", choices=["mock", "hf"])
            p.add_argument("--model", default=STRESS_MODEL)
            p.add_argument("--revision", default="")
            p.add_argument("--device", default="cpu")
            p.add_argument("--dtype", default="float32")
            p.add_argument("--max-new-tokens", type=int, default=512)
            p.add_argument("--max-time", type=float, default=MAX_TIME)
    p_bundle = sub.add_parser("bundle")
    p_bundle.add_argument("--variants-dir", type=Path, required=True)
    p_bundle.add_argument("--out", type=Path, required=True)
    p_bundle.add_argument("--model", default=STRESS_MODEL)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "build":
            items = br.load_items(args.data_dir)
            count, tok_info = tokenizer_counter()
            from sllm import real_evidence as re_  # build에서만 필요(묶음에는 넣지 않음)

            table = table_name_sets(re_.load_ingredients(re_.read_csv(args.ingredients)))
            variants, info = build_variants(items, count, table_names=table)
            info["ingredients_table"] = {
                "file": args.ingredients.name,
                "sha256": file_sha256(args.ingredients),
                "rows": len(table),
            }
            info["tokenizer"] = tok_info
            info["data_sha256"] = {
                s: file_sha256(args.data_dir / f"{s}.jsonl") for s in br.DEFAULT_SPLITS
            }
            print(write_variants(args.out, variants, info))
            print(json.dumps(info["per_bin"], ensure_ascii=False))
            return 0
        if args.cmd == "bundle":
            print(make_bundle(args.variants_dir, args.out, args.model))
            return 0
        variants = load_variants(args.variants)
        if args.cmd == "run":
            if args.backend == "mock":
                backend, counter = "mock", None
            else:
                backend = HFBackend(
                    HFConfig(
                        model=args.model,
                        revision=resolve_revision(args.model, args.revision or None),
                        device=args.device,
                        dtype=args.dtype,
                        max_new_tokens=args.max_new_tokens,
                        max_time=args.max_time,
                    )
                )
                counter = hf_token_counter(backend)
            config = make_config(args.variants, variants, backend)
            res = run_stress(variants, args.out, backend, config, counter=counter, limit=args.limit)
            print(json.dumps(res, ensure_ascii=False))
        elif args.cmd == "score":
            s = score(args.out, variants)
            print(s["one_line"])
    except br.DiagError as exc:
        print(f"멈춤: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
