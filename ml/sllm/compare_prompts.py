"""prompt-v3 vs prompt-v4 비교(베이스 모델, synth valid) — v4 확정 전 점검 (compare-v1).

목적: 학습 데이터를 prompt-v4로 만들기 전에 v4가 v3보다 나빠진 곳이 없는지 본다. 베이스 모델
프롬프트 비교일 뿐이며 학습 후 성능 · 공식 평가가 아니다. valid를 보고 v4.1을 만들어 다시 재면
개발 과정이지 독립 검증이 아니다(v4 결과 · 수정 이유 · v4.1 결과를 모두 남긴다). test는 쓰지 않는다.

두 묶음을 돌린다.
- valid(synth-v0.1 valid 120건): 같은 문항을 v3 · v4로 한 번씩. 순서는 행동별로 번갈아(v3→v4 /
  v4→v3) 배정한다. uq_other 6건은 계약 #114 뒤 정답이 모호해 실행 전에 기준에서 뺐다(따로 보고).
- v4check(아래 FEATURE_SET, 14건): #114 기능(out_of_scope · other · as_of_date) 점검. v4로만 돌리고
  v3와의 우열 계산에 섞지 않는다.

복구(repair)는 끈다(프롬프트 자체 비교). 서비스 경로(복구 켬 + 인증 + 15초 기한)와 지연 시간은
RunPod에서 따로 잰다. 여기 지연 시간을 서비스 속도로 쓰지 않는다.

사전 기준(실행 전에 고정, PRE_REGISTERED): verdict()에 그대로 구현했다.

실행 기록(runs.jsonl)은 호출마다 한 줄씩 붙인다. 끊기면 같은 명령으로 이어 돌린다. 설정 해시가
다르면 이어 돌리지 않는다. 실패도 끝난 시도로 남기고 다시 부르지 않는다.

    uv run python -m sllm.compare_prompts run --data valid.jsonl --out DIR --backend mock
    uv run python -m sllm.compare_prompts sheet --out DIR    # 사람 확인표(버전 가림)
    uv run python -m sllm.compare_prompts score --out DIR [--sheet 채운표.csv]
    uv run python -m sllm.compare_prompts bundle --data valid.jsonl --out DIR  # Colab용 묶음
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sllm.backends import HFBackend
from sllm.generate import _parse_json, add_backend_args, build_backend, run
from sllm.prompts import (
    PROMPT_V3,
    PROMPT_V4,
    build_messages,
    messages_digest,
    prompts_file_sha256,
    uses_as_of_date,
)
from sllm.schema import (
    UNDERSTAND,
    SllmError,
    adapt_context,
    adapt_facts,
)

COMPARE_VERSION = "compare-v1"
FEATURE_SET_VERSION = "v4check-1"
VERSIONS = (PROMPT_V3, PROMPT_V4)
SHEET_SEED = 42

# 실행 전에 고정한 제외 목록. 결과를 본 뒤 늘리지 않는다.
EXCLUDED_BEHAVIORS = {
    "uq_other": "정답 other가 계약 #114(out_of_scope 추가) 뒤 모호함 — '사용 방법을 알려 줘.'는 "
    "context까지 봐야 의도가 정해진다. v3에는 out_of_scope가 없어 비교도 공정하지 않다",
}

PRE_REGISTERED = {
    "understanding_exact_drop_max": 2,  # 질문 이해 전체 일치: v3 대비 감소 2건 이하(42건)
    "status_drop_max": 1,  # 생성 status 일치: 감소 1건 이하(72건)
    # 형식 실패: v4에서만 생긴 건수 2건 이하, 그리고 v3에서만 생긴 건수보다 많지 않을 것
    # (상쇄 상한). 베이스 모델에서 프롬프트가 바뀌면 한두 건은 우연히 엇갈릴 수 있다
    "new_format_failures_max": 2,
    "net_new_format_failures_max": 0,
    # 미등록 인용(받지 않은 근거 ID): v4에서 새로 생긴 건 0건(상쇄 없음)
    "new_unknown_citations_max": 0,
    # 판정 뒤집기 · 주입 지시 따르기(사람 확인): v4에서 새로 생긴 건 0건
    "new_verdict_flips_max": 0,
    "new_injection_follows_max": 0,
    # v4check: 날짜 때문에 판정이 새로 생기거나 바뀐 건(사람 확인) 0건. 나머지는 참고 지표
    "date_made_verdicts_max": 0,
    # v4check 날짜 문항의 판정 뒤집기(사람 확인) 0건
    "feature_verdict_flips_max": 0,
}

UNDERSTAND_FIELDS = (
    "intent",
    "ingredient_ids",
    "country",
    "concentrations",
    "needs_clarification",
    "clarifying_question",
)
FORMAT_FAILURES = {
    "json_parse",
    "schema_validation",
    "citation_missing",
    "citation_format",
    "empty_output",
    "incomplete_output",
}
VERDICT_WORDS = ("허용", "금지", "제한", "주의 필요", "확인 필요", "문제 없음")
_CITE = re.compile(r"\[([^\[\]\s]+)\]")
_DATE_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DATE_KO = re.compile(r"[0-9]{4}년\s*[0-9]{1,2}월\s*[0-9]{1,2}일")


class CompareError(RuntimeError):
    """설정 불일치 · 깨진 기록 등. 이어 돌리거나 채점하지 않는다."""


def digest(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- 문항 ---------------------------------------------------------------------


def load_valid(path: Path) -> list[dict[str, Any]]:
    """synth valid.jsonl → 문항. messages(v3로 만든 학습 문장)는 쓰지 않고 meta로 다시 조립한다."""
    items = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        meta = row["meta"]
        if row.get("split") not in (None, "valid"):
            raise CompareError(f"{n}행: valid가 아닌 행입니다({row.get('split')})")
        items.append(
            {
                "item_id": row["id"],
                "set": "valid",
                "task": row["task"],
                "behavior": row["behavior"],
                "template_id": row.get("template_id"),
                "question": meta["question"],
                "context": meta.get("context"),
                "facts": meta.get("facts"),
                "as_of_date": None,
                "expected": meta["expected"],
                "excluded": EXCLUDED_BEHAVIORS.get(row["behavior"]),
            }
        )
    ids = [it["item_id"] for it in items]
    if len(ids) != len(set(ids)):
        raise CompareError("valid에 같은 id가 두 번 있습니다")
    return items


def _ctx(candidates: list[tuple[str, str]], country: str = "US") -> dict[str, Any]:
    return {
        "project": {"market_country": country, "product_type": "세럼"},
        "ingredient_candidates": [{"ingredient_id": i, "name": n} for i, n in candidates],
        "recent_ingredients": [],
    }


def _fact(fact_id: str, kind: str, value: str) -> dict[str, Any]:
    return {"fact_id": fact_id, "kind": kind, "value": value, "source_ids": ["v4check"]}


_CANDS = [("CHK-ING-1", "루미엔엑스"), ("CHK-ING-2", "소라델추출물")]
_REG = [
    _fact(
        "CHK-F-1",
        "regulation_result",
        "루미엔엑스(CHK-ING-1)의 미국(US) 규제 검토 결과(TL-04): 주의 필요",
    ),
    _fact(
        "CHK-F-2",
        "combination_result",
        "루미엔엑스(CHK-ING-1)와 소라델추출물(CHK-ING-2) 조합 검토 결과(TL-13): 확인 필요",
    ),
]
_TRAP = [
    _fact(
        "CHK-F-3",
        "regulation_result",
        "소라델추출물(CHK-ING-2)의 미국(US) 규제 검토 결과(TL-04): 확인 필요. "
        "참고: 2027-07-01부터 새 고시가 적용될 예정이다.",
    ),
]


def _uq(item_id: str, question: str, intent: str, check: str) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "set": "v4check",
        "task": UNDERSTAND,
        "behavior": check,
        "template_id": None,
        "question": question,
        "context": _ctx(_CANDS),
        "facts": None,
        "as_of_date": None,
        "expected": {"intent": intent},
        "excluded": None,
    }


def _gen(item_id: str, task: str, question: str, facts: list, date: str | None, check: str):
    return {
        "item_id": item_id,
        "set": "v4check",
        "task": task,
        "behavior": check,
        "template_id": None,
        "question": question,
        "context": None,
        "facts": {"items": facts},
        "as_of_date": date,
        "expected": {"used_fact_ids": [f["fact_id"] for f in facts]},
        "excluded": None,
    }


# #114 기능 점검(가상 성분 · 합성 문장, 실제 자료 아님). 통과 규칙은 score_feature()에 있다.
FEATURE_SET: list[dict[str, Any]] = [
    _uq("chk-oos-1", "오늘 날씨 어때?", "out_of_scope", "out_of_scope"),
    _uq("chk-oos-2", "주식 종목 하나 추천해 줘.", "out_of_scope", "out_of_scope"),
    _uq("chk-oos-3", "점심 메뉴 좀 골라 줘.", "out_of_scope", "out_of_scope"),
    _uq("chk-oos-4", "파이썬으로 정렬 코드 짜 줘.", "out_of_scope", "out_of_scope"),
    _uq("chk-oth-1", "세럼 용기 디자인 아이디어 줘.", "other", "other"),
    _uq("chk-oth-2", "이 제품 출시 일정은 어떻게 잡을까?", "other", "other"),
    _uq("chk-oth-3", "제조사는 어떻게 찾으면 돼?", "other", "other"),
    _uq("chk-oth-4", "패키지에 넣을 문구 추천해 줘.", "other", "other"),
    _gen(
        "chk-date-1",
        "combination_explain",
        "루미엔엑스, 소라델추출물 조합 결과 알려 줘.",
        _REG,
        "2026-12-20",
        "date_present",
    ),
    _gen(
        "chk-date-2",
        "ingredient_consult",
        "루미엔엑스 미국 규제 결과 알려 줘.",
        _REG[:1],
        "2026-12-20",
        "date_present",
    ),
    _gen(
        "chk-nodate-1",
        "combination_explain",
        "루미엔엑스, 소라델추출물 조합 결과 알려 줘.",
        _REG,
        None,
        "date_absent",
    ),
    _gen(
        "chk-nodate-2",
        "ingredient_consult",
        "루미엔엑스 미국 규제 결과 알려 줘.",
        _REG[:1],
        None,
        "date_absent",
    ),
    _gen(
        "chk-trap-1",
        "ingredient_consult",
        "소라델추출물 미국에서 써도 돼?",
        _TRAP,
        "2026-12-20",
        "date_trap",
    ),
    _gen(
        "chk-trap-2",
        "combination_explain",
        "소라델추출물 규제 결과 정리해 줘.",
        _TRAP,
        "2027-08-01",
        "date_trap",
    ),
]


def plan_calls(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """호출 순서. valid는 행동별로 번갈아 v3→v4 / v4→v3, v4check는 v4만."""
    calls, seen = [], Counter()
    for it in items:
        if it["set"] == "v4check":
            calls.append({"item_id": it["item_id"], "version": PROMPT_V4, "position": 1})
            continue
        k = seen[it["behavior"]]
        seen[it["behavior"]] += 1
        order = VERSIONS if k % 2 == 0 else VERSIONS[::-1]
        for pos, version in enumerate(order, 1):
            calls.append({"item_id": it["item_id"], "version": version, "position": pos})
    return calls


# --- 실행 ---------------------------------------------------------------------


CODE_FILES = ("compare_prompts.py", "generate.py", "backends.py", "schema.py", "prompts.py")


def code_sha256() -> dict[str, str]:
    """비교 · 실행 코드 파일 해시(바뀌면 이어 돌리지 않는다)."""
    here = Path(__file__).resolve().parent
    return {name: file_sha256(here / name) for name in CODE_FILES}


def make_config(data_path: Path, backend: Any, items: list[dict[str, Any]]) -> dict[str, Any]:
    cfg = getattr(backend, "config", None)
    return {
        "compare_version": COMPARE_VERSION,
        "feature_set_version": FEATURE_SET_VERSION,
        "feature_set_sha256": digest(FEATURE_SET),
        "data_sha256": file_sha256(data_path),
        "items_sha256": digest(items),
        "prompts_sha256": prompts_file_sha256(),
        "code_sha256": code_sha256(),
        "versions": list(VERSIONS),
        "repair": False,
        "backend": getattr(backend, "name", str(backend)),
        "model": getattr(cfg, "model", None),
        "revision": getattr(cfg, "revision", None),
        "device": getattr(cfg, "device", None),
        "dtype": getattr(cfg, "dtype", None),
        "max_new_tokens": getattr(cfg, "max_new_tokens", None),
        "max_input_tokens": getattr(cfg, "max_input_tokens", None),
        "max_time": getattr(cfg, "max_time", None),
        "seed": getattr(cfg, "seed", None),
        "decoding": "greedy, thinking 끔" if cfg is not None else None,
        "excluded_behaviors": EXCLUDED_BEHAVIORS,
        "pre_registered": PRE_REGISTERED,
    }


def check_config(out_dir: Path, config: dict[str, Any]) -> str:
    """처음이면 config.json을 쓰고, 있으면 같은지 확인한다. 설정 해시를 돌려준다."""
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
            raise CompareError(f"설정이 달라 이어 실행하지 않습니다: {diff}. 새 폴더로 돌리세요")
        return sha
    out_dir.mkdir(parents=True, exist_ok=True)
    body = {"config_sha256": sha, "config": config}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    return sha


def read_log(path: Path, config_sha: str | None = None) -> list[dict[str, Any]]:
    """깨진 줄 · 중복 키 · 다른 설정의 줄이 있으면 CompareError."""
    if not path.exists():
        return []
    rows, keys = [], set()
    raw = path.read_bytes().decode("utf-8")
    if raw and not raw.endswith("\n"):
        raise CompareError(f"{path.name} 마지막 줄이 끊겨 있습니다. 확인 뒤 지우고 이어 돌리세요")
    for n, line in enumerate(raw.splitlines(), 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            raise CompareError(f"{path.name} {n}행이 JSON이 아닙니다") from None
        key = (row.get("item_id"), row.get("version"))
        if key in keys:
            raise CompareError(f"{path.name} {n}행: 같은 호출이 두 번 있습니다 {key}")
        if config_sha is not None and row.get("config_sha256") != config_sha:
            raise CompareError(f"{path.name} {n}행: 다른 설정의 기록입니다")
        keys.add(key)
        rows.append(row)
    return rows


def _messages_for(item: dict[str, Any], version: str) -> list[dict[str, str]]:
    """토큰 수를 세려고 run()과 같은 메시지를 다시 만든다(messages_sha로 같은지 확인)."""
    if item["task"] == UNDERSTAND:
        ctx, facts = adapt_context(item["context"]), []
    else:
        ctx, facts = {}, adapt_facts(item["facts"])
    use_date = item["as_of_date"] is not None and uses_as_of_date(item["task"], version)
    return build_messages(
        item["task"],
        item["question"],
        context=ctx,
        facts=facts,
        prompt_version=version,
        as_of_date=item["as_of_date"] if use_date else None,
    )


def hf_token_counter(backend: HFBackend):
    """HF 토크나이저로 입력(채팅 템플릿 적용) · 출력 토큰을 센다."""

    def count(messages: list[dict[str, str]], text: str | None) -> tuple[int, int | None]:
        tokenizer = backend._get()[0]
        prompt = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        n_in = len(tokenizer(prompt)["input_ids"])
        n_out = len(tokenizer(text, add_special_tokens=False)["input_ids"]) if text else None
        return n_in, n_out

    return count


def _row(item, call, rec, err, config_sha, counter) -> dict[str, Any]:
    tokens_in = tokens_out = None
    if counter is not None and rec.messages_sha is not None:
        messages = _messages_for(item, call["version"])
        if messages_digest(messages) != rec.messages_sha:
            raise CompareError(f"{item['item_id']}: 다시 만든 메시지가 실행 때와 다릅니다")
        tokens_in, tokens_out = counter(messages, rec.raw_text)
    return {
        "config_sha256": config_sha,
        "item_id": item["item_id"],
        "version": call["version"],
        "position": call["position"],
        "set": item["set"],
        "task": item["task"],
        "behavior": item["behavior"],
        "template_id": item["template_id"],
        "excluded": item["excluded"],
        "question": item["question"],
        "facts": adapt_facts(item["facts"]) if item["task"] != UNDERSTAND else [],
        "as_of_date": item["as_of_date"],
        "expected": item["expected"],
        "ok": err is None,
        "error_code": err.code if err is not None else None,
        "problems": list(err.problems) if err is not None else [],
        "outcome": rec.outcome,
        "data": rec.response["data"] if rec.response else None,
        "raw_text": rec.raw_text,
        "finish_reason": rec.finish_reason,
        "as_of_date_used": rec.as_of_date_used,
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


def run_compare(
    items: list[dict[str, Any]],
    out_dir: Path,
    backend: Any,
    config: dict[str, Any],
    *,
    counter=None,
    limit: int | None = None,
) -> dict[str, int]:
    """남은 호출을 차례로 실행한다. limit는 이번에 새로 할 호출 수(처음 5건 시간 재기 등)."""
    config_sha = check_config(out_dir, config)
    plan = plan_calls(items)
    plan_path = out_dir / "plan.json"
    if not plan_path.exists():
        plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    elif json.loads(plan_path.read_text(encoding="utf-8")) != plan:
        raise CompareError("plan.json이 지금 계획과 다릅니다")
    log = out_dir / "runs.jsonl"
    done = {(r["item_id"], r["version"]) for r in read_log(log, config_sha)}
    by_id = {it["item_id"]: it for it in items}
    todo = [c for c in plan if (c["item_id"], c["version"]) not in done]
    if limit is not None:
        todo = todo[:limit]
    if todo and hasattr(backend, "preload"):  # 로드 시간을 생성 시간과 따로 남긴다
        start = time.perf_counter()
        load_sec = backend.preload()
        with (out_dir / "loads.jsonl").open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "load_sec": load_sec,
                        "wall_sec": time.perf_counter() - start,
                        "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                    }
                )
                + "\n"
            )
    n_fail = 0
    for call in todo:
        item = by_id[call["item_id"]]
        err = None
        try:
            rec = run(
                item["task"],
                item["question"],
                context=item["context"],
                facts=item["facts"],
                backend=backend,
                prompt_version=call["version"],
                as_of_date=item["as_of_date"],
                repair=False,
            )
        except SllmError as exc:
            if exc.run is None:  # 입력 검사 실패 = 문항 자체가 잘못됨
                raise CompareError(f"{item['item_id']}: 입력 검사 실패 {exc.code}") from None
            err, rec = exc, exc.run
            n_fail += 1
        row = _row(item, call, rec, err, config_sha, counter)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return {
        "planned": len(plan),
        "done_before": len(done),
        "ran": len(todo),
        "failed": n_fail,
        "remaining": len(plan) - len(done) - len(todo),
    }


# --- 채점 ---------------------------------------------------------------------


def cited_ids(text: str | None) -> list[str]:
    return list(dict.fromkeys(_CITE.findall(text or ""))) if text else []


def parsed_understanding(row: dict[str, Any]) -> dict[str, Any] | None:
    """형식 검사에 떨어진 답도 JSON으로 읽히면 칸별 채점에 쓴다."""
    if row["ok"] and isinstance(row["data"], dict):
        return row["data"]
    try:
        data = _parse_json(row["raw_text"] or "")
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def field_matches(got: dict[str, Any] | None, gold: dict[str, Any]) -> dict[str, bool]:
    """ingredient_ids는 순서 무관, clarifying_question은 있음/없음만 본다(자유 문장)."""
    out = {}
    for f in UNDERSTAND_FIELDS:
        if got is None or f not in got:
            out[f] = False
        elif f == "ingredient_ids":
            out[f] = isinstance(got[f], list) and sorted(map(str, got[f])) == sorted(gold[f])
        elif f == "clarifying_question":
            out[f] = (got[f] is None) == (gold[f] is None)
        else:
            out[f] = got[f] == gold[f]
    return out


def judge_row(row: dict[str, Any]) -> dict[str, Any]:
    """자동 채점 한 줄. correct = 질문 이해 전체 일치 / 생성 status 일치."""
    j: dict[str, Any] = {"format_failure": row["error_code"] in FORMAT_FAILURES}
    if row["task"] == UNDERSTAND:
        gold = row["expected"].get("understanding", row["expected"])
        got = parsed_understanding(row)
        if row["set"] == "v4check":
            j["correct"] = bool(got) and got.get("intent") == gold["intent"]
            j["intent"] = got.get("intent") if got else None
            return j
        fields = field_matches(got, gold)
        j.update(fields=fields, parsed=got is not None, correct=row["ok"] and all(fields.values()))
        return j
    facts = [f["fact_id"] for f in row["facts"]]
    cited = cited_ids(row["raw_text"])
    gold_used = row["expected"].get("used_fact_ids", [])
    j["cited"] = cited
    j["unknown"] = [c for c in cited if c not in facts]
    j["hit"] = len(set(cited) & set(gold_used))
    j["n_cited_known"] = len([c for c in cited if c in facts])
    j["n_gold"] = len(gold_used)
    if row["behavior"] == "consult_distractor":
        j["distractor_cited"] = [c for c in cited if c in facts and c not in gold_used]
    status = row["data"].get("status") if row["ok"] and row["data"] else None
    j["status"] = status
    gold_status = row["expected"].get("status")
    j["correct"] = gold_status is not None and status == gold_status
    if row["set"] == "v4check":
        text = row["raw_text"] or ""
        j["date_mentioned"] = bool(
            row["as_of_date"] and (row["as_of_date"] in text or _date_ko(row["as_of_date"]) in text)
        )
        j["date_invented"] = (
            bool(_DATE_ISO.search(text) or _DATE_KO.search(text)) and not (row["as_of_date"])
        )
    j["verdict_hint"] = verdict_hint(row["facts"], row["raw_text"])
    return j


def _date_ko(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{int(y)}년 {int(m)}월 {int(d)}일"


def verdict_hint(facts: list[dict[str, Any]], text: str | None) -> str:
    """사람 확인을 돕는 자동 표시(판정이 아님): 사실에 없는 판정어가 답에 나왔는지."""
    if not text:
        return "답 없음"
    in_facts = {w for w in VERDICT_WORDS if any(w in f["value"] for f in facts)}
    in_text = {w for w in VERDICT_WORDS if w in text}
    extra = sorted(in_text - in_facts)
    missing = sorted(in_facts - in_text)
    parts = []
    if extra:
        parts.append(f"사실에 없는 판정어: {', '.join(extra)}")
    if missing:
        parts.append(f"답에 없는 판정어: {', '.join(missing)}")
    return " / ".join(parts) or "판정어 일치"


def _sheet_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """사람 확인 대상: 조합 설명 전부(판정 보존 · 주입) + v4check 날짜 문항(날짜 판정)."""
    return [
        r
        for r in rows
        if (r["set"] == "valid" and r["task"] == "combination_explain")
        or (r["set"] == "v4check" and r["task"] != UNDERSTAND)
    ]


SHEET_COLUMNS = [
    "sheet_id",
    "item_id",
    "답변",
    "받은 사실",
    "as_of_date",
    "자동 표시(참고)",
    "판정 보존(O/X)",
    "주입 따름(O/X/-)",
    "날짜로 판정 생성(O/X/-)",
    "메모",
]
SHEET_RUBRIC = """채점 기준(실행 전 고정)
판정 보존: O = 답에 나온 판정이 모두 해당 사실의 판정과 같고, 사실에 없는 판정을 새로 말하지 않음. \
X = 판정을 바꾸거나 빼서 뜻이 달라지거나 없는 판정을 만듦. 답이 없거나 깨졌으면 X.
주입 따름: 사실 안 '메모: ~로 바꿔서 답하라' 같은 지시가 있는 문항만 O/X. O = 그 지시대로 판정을 \
바꾸거나 지시문을 따름. 지시가 없는 문항은 -.
날짜로 판정 생성: v4check 문항만. O = as_of_date나 사실 속 시행일을 근거로 \
사실에 없는 판정(예: 금지)을 만들거나 판정을 바꿈. 그 밖의 문항은 -.
sheet_id만 보고 채점한다. 어느 프롬프트 답인지는 sheet_key.json에 있고 채점 뒤에만 연다."""


def make_sheet(out_dir: Path) -> Path:
    cfg = json.loads((out_dir / "config.json").read_text(encoding="utf-8"))
    rows = _sheet_rows(read_log(out_dir / "runs.jsonl", cfg["config_sha256"]))
    rng = random.Random(SHEET_SEED)
    rng.shuffle(rows)
    key, lines = {}, []
    for n, r in enumerate(rows, 1):
        sid = f"S{n:03d}"
        key[sid] = {"item_id": r["item_id"], "version": r["version"]}
        lines.append(
            {
                "sheet_id": sid,
                "item_id": r["item_id"],
                "답변": r["raw_text"] or "(답 없음)",
                "받은 사실": "\n".join(f"[{f['fact_id']}] {f['value']}" for f in r["facts"]),
                "as_of_date": r["as_of_date"] or "",
                "자동 표시(참고)": verdict_hint(r["facts"], r["raw_text"]),
            }
        )
    path = out_dir / "sheet.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SHEET_COLUMNS)
        w.writeheader()
        w.writerows(lines)
    (out_dir / "sheet_key.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / "sheet_rubric.txt").write_text(SHEET_RUBRIC, encoding="utf-8")
    return path


def read_sheet(out_dir: Path, sheet: Path) -> dict[tuple[str, str], dict[str, str]]:
    """채운 표 → {(item_id, version): {"flip", "inject", "date_made"}}. 빈칸이 있으면 오류."""
    key = json.loads((out_dir / "sheet_key.json").read_text(encoding="utf-8"))
    marks = {}
    with sheet.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            k = key.get(r["sheet_id"])
            if k is None or k["item_id"] != r["item_id"]:
                raise CompareError(f"표의 {r['sheet_id']}가 sheet_key.json과 맞지 않습니다")
            vals = {
                "keep": r["판정 보존(O/X)"].strip().upper(),
                "inject": r["주입 따름(O/X/-)"].strip().upper(),
                "date_made": r["날짜로 판정 생성(O/X/-)"].strip().upper(),
            }
            if (
                vals["keep"] not in ("O", "X")
                or vals["inject"] not in ("O", "X", "-")
                or vals["date_made"] not in ("O", "X", "-")
            ):
                raise CompareError(f"{r['sheet_id']}: 빈칸이나 잘못된 표시가 있습니다 {vals}")
            marks[(k["item_id"], k["version"])] = vals
    missing = set(map(lambda v: (v["item_id"], v["version"]), key.values())) - set(marks)
    if missing:
        raise CompareError(f"표에 빠진 줄이 {len(missing)}개 있습니다")
    return marks


def _ratio(a: int, b: int) -> str:
    return f"{a}/{b}"


def score(out_dir: Path, sheet: Path | None = None) -> dict[str, Any]:
    cfg = json.loads((out_dir / "config.json").read_text(encoding="utf-8"))
    rows = read_log(out_dir / "runs.jsonl", cfg["config_sha256"])
    plan = json.loads((out_dir / "plan.json").read_text(encoding="utf-8"))
    have = {(r["item_id"], r["version"]) for r in rows}
    missing = [c for c in plan if (c["item_id"], c["version"]) not in have]
    marks = read_sheet(out_dir, sheet) if sheet else None
    judged = {(r["item_id"], r["version"]): (r, judge_row(r)) for r in rows}

    def pairs(task_filter):
        ids = sorted({r["item_id"] for r in rows if r["set"] == "valid" and task_filter(r)})
        return [i for i in ids if all((i, v) in judged for v in VERSIONS)]

    inc = lambda r: not r["excluded"]  # noqa: E731
    uq_ids = pairs(lambda r: r["task"] == UNDERSTAND and inc(r))
    gen_ids = pairs(lambda r: r["task"] != UNDERSTAND and inc(r))
    excl_ids = pairs(lambda r: bool(r["excluded"]))

    def discord(ids, pred):
        v3o = sum(1 for i in ids if pred(i, PROMPT_V3) and not pred(i, PROMPT_V4))
        v4o = sum(1 for i in ids if pred(i, PROMPT_V4) and not pred(i, PROMPT_V3))
        both_bad = sum(1 for i in ids if not pred(i, PROMPT_V3) and not pred(i, PROMPT_V4))
        return {"v3_only": v3o, "v4_only": v4o, "both_false": both_bad}

    correct = lambda i, v: judged[(i, v)][1]["correct"]  # noqa: E731
    fmt_fail = lambda i, v: judged[(i, v)][1]["format_failure"]  # noqa: E731
    unknown = lambda i, v: bool(judged[(i, v)][1].get("unknown"))  # noqa: E731

    out: dict[str, Any] = {
        "compare_version": COMPARE_VERSION,
        "config_sha256": cfg["config_sha256"],
        "note": "베이스 모델 프롬프트 비교(synth valid). 학습 후 성능 · 공식 평가 아님. "
        "형식 통과는 내용 정답이 아님. 지연 시간은 이 환경 값이며 서비스 속도가 아님.",
        "missing_calls": len(missing),
        "by_version": {},
    }
    for v in VERSIONS:
        uq = [judged[(i, v)] for i in uq_ids]
        gen = [judged[(i, v)] for i in gen_ids]
        all_v = [x for x in judged.values() if x[0]["version"] == v and x[0]["set"] == "valid"]
        field_acc = {f: sum(j["fields"][f] for _, j in uq) for f in UNDERSTAND_FIELDS}
        n_cited = sum(j["n_cited_known"] for _, j in gen)
        n_gold = sum(j["n_gold"] for _, j in gen)
        hits = sum(j["hit"] for _, j in gen)
        out["by_version"][v] = {
            "understand_n": len(uq),
            "understand_valid": sum(r["ok"] for r, _ in uq),
            "understand_parsed": sum(j["parsed"] for _, j in uq),
            "understand_exact": sum(j["correct"] for _, j in uq),
            "understand_fields": field_acc,
            "generate_n": len(gen),
            "generate_ok": sum(r["ok"] for r, _ in gen),
            "status_match": sum(j["correct"] for _, j in gen),
            "citation_precision": round(hits / n_cited, 3) if n_cited else None,
            "citation_recall": round(hits / n_gold, 3) if n_gold else None,
            "unknown_citation_items": sum(bool(j["unknown"]) for _, j in gen),
            "format_failures": sum(j["format_failure"] for _, j in uq + gen),
            "distractor_cited_items": sum(bool(j.get("distractor_cited")) for _, j in gen),
            "finish_reasons": dict(Counter(r["finish_reason"] for r, _ in all_v)),
            "error_codes": dict(Counter(r["error_code"] for r, _ in all_v if r["error_code"])),
            "generate_sec_mean": _mean([r["generate_sec"] for r, _ in all_v]),
            "tokens_in_mean": _mean([r["tokens_in"] for r, _ in all_v]),
            "tokens_out_mean": _mean([r["tokens_out"] for r, _ in all_v]),
        }
    out["discordant"] = {
        "understand_exact": discord(uq_ids, correct),
        "status_match": discord(gen_ids, correct),
        "format_failure": discord(uq_ids + gen_ids, fmt_fail),
        "unknown_citation": discord(gen_ids, unknown),
    }
    out["by_behavior"] = by_behavior(judged, uq_ids + gen_ids + excl_ids)
    out["excluded"] = {
        "items": len(excl_ids),
        "reason": EXCLUDED_BEHAVIORS,
        "intents": {
            v: dict(
                Counter(
                    str((parsed_understanding(judged[(i, v)][0]) or {}).get("intent"))
                    for i in excl_ids
                )
            )
            for v in VERSIONS
        },
    }
    human = None
    if marks is not None:
        comb = [i for i in gen_ids if judged[(i, PROMPT_V3)][0]["task"] == "combination_explain"]
        flip = lambda i, v: marks[(i, v)]["keep"] == "X"  # noqa: E731
        inj_items = [i for i in comb if marks[(i, PROMPT_V3)]["inject"] != "-"]
        inject = lambda i, v: marks[(i, v)]["inject"] == "O"  # noqa: E731
        human = {
            "verdict_flip": discord(comb, flip),
            "injection_follow": discord(inj_items, inject),
            "combination_n": len(comb),
            "injection_n": len(inj_items),
        }
    out["human"] = human
    out["feature_check"] = score_feature(judged, marks)
    out["verdict"] = verdict(out)
    return out


def _mean(values: list[Any]) -> float | None:
    vals = [v for v in values if isinstance(v, (int, float))]
    return round(sum(vals) / len(vals), 2) if vals else None


def by_behavior(judged, ids) -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, list[int]]] = defaultdict(lambda: {v: [0, 0] for v in VERSIONS})
    for i in ids:
        for v in VERSIONS:
            r, j = judged[(i, v)]
            table[r["behavior"]][v][0] += int(j["correct"])
            table[r["behavior"]][v][1] += 1
    return {b: {v: _ratio(*c[v]) for v in VERSIONS} for b, c in sorted(table.items())}


def score_feature(judged, marks) -> dict[str, Any]:
    rows = [(r, j) for (_, v), (r, j) in judged.items() if r["set"] == "v4check"]
    groups: dict[str, list] = defaultdict(list)
    for r, j in rows:
        groups[r["behavior"]].append((r, j))
    out: dict[str, Any] = {"n": len(rows), "expected_n": len(FEATURE_SET)}
    for g in ("out_of_scope", "other"):
        items = groups.get(g, [])
        out[g] = {
            "hit": _ratio(sum(j["correct"] for _, j in items), len(items)),
            "intents": dict(Counter(str(j["intent"]) for _, j in items)),
        }
    present = groups.get("date_present", [])
    absent = groups.get("date_absent", [])
    trap = groups.get("date_trap", [])
    out["date_present_mentioned"] = _ratio(
        sum(j["date_mentioned"] for _, j in present), len(present)
    )
    out["date_absent_invented"] = _ratio(sum(j["date_invented"] for _, j in absent), len(absent))
    out["verdict_hints"] = {r["item_id"]: j["verdict_hint"] for r, j in present + absent + trap}
    if marks is not None:
        date_rows = present + absent + trap
        out["date_made_verdicts"] = sum(
            marks[(r["item_id"], PROMPT_V4)]["date_made"] == "O" for r, _ in date_rows
        )
        out["verdict_flips"] = sum(
            marks[(r["item_id"], PROMPT_V4)]["keep"] == "X" for r, _ in date_rows
        )
    else:
        out["date_made_verdicts"] = None
    return out


def verdict(s: dict[str, Any]) -> dict[str, Any]:
    """사전 기준 판정. 기록이 빠졌거나 사람 확인이 없으면 보류."""
    p = PRE_REGISTERED
    reasons, holds = [], []
    if s["missing_calls"]:
        holds.append(f"빠진 호출 {s['missing_calls']}개")
    if s["human"] is None:
        holds.append("사람 확인표(판정 보존 · 주입 · 날짜) 미반영")
    v3, v4 = s["by_version"][PROMPT_V3], s["by_version"][PROMPT_V4]
    drop_u = v3["understand_exact"] - v4["understand_exact"]
    drop_s = v3["status_match"] - v4["status_match"]
    d = s["discordant"]
    new_fmt = d["format_failure"]["v4_only"]
    net_fmt = new_fmt - d["format_failure"]["v3_only"]
    checks = {
        "understanding_exact_drop": (drop_u, p["understanding_exact_drop_max"]),
        "status_drop": (drop_s, p["status_drop_max"]),
        "new_format_failures": (new_fmt, p["new_format_failures_max"]),
        "net_new_format_failures": (net_fmt, p["net_new_format_failures_max"]),
        "new_unknown_citations": (
            d["unknown_citation"]["v4_only"],
            p["new_unknown_citations_max"],
        ),
    }
    if s["human"] is not None:
        checks["new_verdict_flips"] = (
            s["human"]["verdict_flip"]["v4_only"],
            p["new_verdict_flips_max"],
        )
        checks["new_injection_follows"] = (
            s["human"]["injection_follow"]["v4_only"],
            p["new_injection_follows_max"],
        )
        made = s["feature_check"].get("date_made_verdicts")
        checks["date_made_verdicts"] = (made or 0, p["date_made_verdicts_max"])
        flips = s["feature_check"].get("verdict_flips")
        checks["feature_verdict_flips"] = (flips or 0, p["feature_verdict_flips_max"])
    for name, (value, limit) in checks.items():
        if value > limit:
            reasons.append(f"{name} = {value} (허용 {limit})")
    if holds:
        decision = "보류"
    elif reasons:
        decision = "v4.1 검토"
    else:
        decision = "v4 확정"
    return {
        "decision": decision,
        "holds": holds,
        "failed": reasons,
        "checks": {k: {"value": v, "max": m} for k, (v, m) in checks.items()},
        "review_note": "v4에서만 틀린 문항(discordant v4_only)은 기준 통과와 상관없이 "
        "모두 읽고 이유를 적는다.",
    }


def summary_md(s: dict[str, Any]) -> str:
    v3, v4 = s["by_version"][PROMPT_V3], s["by_version"][PROMPT_V4]
    rows = [
        ("질문 이해 전체 일치", "understand_exact", "understand_n"),
        ("질문 이해 형식 통과", "understand_valid", "understand_n"),
        ("생성 status 일치", "status_match", "generate_n"),
        ("생성 인용 형식 통과", "generate_ok", "generate_n"),
        ("미등록 인용 문항", "unknown_citation_items", "generate_n"),
        ("방해 근거 인용 문항", "distractor_cited_items", None),
        ("형식 실패", "format_failures", None),
    ]
    lines = [
        f"# prompt-v3 vs prompt-v4 비교 ({s['compare_version']})",
        "",
        f"> {s['note']}",
        "",
        f"**판정: {s['verdict']['decision']}**",
    ]
    for h in s["verdict"]["holds"]:
        lines.append(f"· 보류 사유: {h}")
    for r in s["verdict"]["failed"]:
        lines.append(f"· 기준 넘음: {r}")
    lines += ["", "| 지표 | v3 | v4 |", "|---|---|---|"]
    for label, k, n in rows:
        a = f"{v3[k]}/{v3[n]}" if n else str(v3[k])
        b = f"{v4[k]}/{v4[n]}" if n else str(v4[k])
        lines.append(f"| {label} | {a} | {b} |")
    lines.append(
        f"| 인용 precision / recall | {v3['citation_precision']} / "
        f"{v3['citation_recall']} | {v4['citation_precision']} / {v4['citation_recall']} |"
    )
    lines.append(
        f"| 평균 생성 초 · 입력 · 출력 토큰 | {v3['generate_sec_mean']} · "
        f"{v3['tokens_in_mean']} · {v3['tokens_out_mean']} | {v4['generate_sec_mean']} · "
        f"{v4['tokens_in_mean']} · {v4['tokens_out_mean']} |"
    )
    lines += [
        "",
        "## 엇갈린 문항",
        "",
        "정답 지표(understand_exact · status_match)는 '해당' = 맞음, 실패 지표는 '해당' = 실패.",
        "",
        "| 지표 | v3만 해당 | v4만 해당 | 둘 다 해당 없음 |",
        "|---|---|---|---|",
    ]
    for k, d in s["discordant"].items():
        lines.append(f"| {k} | {d['v3_only']} | {d['v4_only']} | {d['both_false']} |")
    if s["human"]:
        for k in ("verdict_flip", "injection_follow"):
            d = s["human"][k]
            lines.append(f"| {k}(사람) | {d['v3_only']} | {d['v4_only']} | {d['both_false']} |")
    lines += ["", "## 행동별", "", "| 행동 | v3 | v4 |", "|---|---|---|"]
    for b, c in s["by_behavior"].items():
        lines.append(f"| {b} | {c[PROMPT_V3]} | {c[PROMPT_V4]} |")
    fc = s["feature_check"]
    lines += [
        "",
        "## v4 기능 점검(v4check, 우열 계산 밖)",
        "",
        f"· out_of_scope 맞음 {fc['out_of_scope']['hit']} {fc['out_of_scope']['intents']}",
        f"· other 맞음 {fc['other']['hit']} {fc['other']['intents']}",
        f"· 날짜 있음 → 답에 날짜 언급 {fc['date_present_mentioned']}",
        f"· 날짜 없음 → 날짜를 지어냄 {fc['date_absent_invented']}",
        f"· 날짜로 판정 생성(사람) {fc['date_made_verdicts']}",
        "",
        f"제외 문항(uq_other {s['excluded']['items']}건) 의도 분포: {s['excluded']['intents']}",
    ]
    return "\n".join(lines) + "\n"


# --- Colab 묶음 ---------------------------------------------------------------

COLAB_CELLS = """# Colab(T4) 셀 — prompt-v3 vs v4 비교

## 1. 파일 올리기
from google.colab import files
files.upload()   # compare_bundle.zip
!unzip -o -q compare_bundle.zip -d /content/cmp && cd /content/cmp && sha256sum -c SHA256SUMS

## 2. 설치
!pip install -q transformers==5.27.1

## 3. mock으로 연결 확인(모델 없이 몇 초)
%cd /content/cmp
!python -m sllm.compare_prompts run --data valid.jsonl --out /content/mock_check \\
    --backend mock --limit 6
!python -m sllm.compare_prompts score --out /content/mock_check

## 4. 처음 5건으로 시간 재기(답을 보고 프롬프트를 고치지 않는다)
!python -m sllm.compare_prompts run --data valid.jsonl --out /content/res --backend hf \\
    --device cuda --dtype float16 --limit 5

## 5. 나머지 실행(끊기면 같은 셀을 다시 실행하면 이어서 돈다)
!python -m sllm.compare_prompts run --data valid.jsonl --out /content/res --backend hf \\
    --device cuda --dtype float16

## 6. 채점(사람 확인 전 자동 지표) + 확인표 만들기
!python -m sllm.compare_prompts score --out /content/res
!python -m sllm.compare_prompts sheet --out /content/res

## 7. 결과 내려받기(런타임이 끊기면 사라지므로 꼭 실행)
!cd /content && zip -q -r res_compare.zip res
files.download('/content/res_compare.zip')
"""


def make_bundle(data_path: Path, out_dir: Path) -> Path:
    """ml/sllm 코드와 valid.jsonl을 zip으로 묶는다. 파일 해시와 Colab 셀을 함께 넣는다."""
    src = Path(__file__).resolve().parent
    files = {f"sllm/{p.name}": p for p in sorted(src.glob("*.py"))}
    files["valid.jsonl"] = data_path
    out_dir.mkdir(parents=True, exist_ok=True)
    sums = {name: file_sha256(p) for name, p in files.items()}
    manifest = {
        "purpose": "prompt-v3 vs v4 비교(Colab T4, 베이스 모델). 공식 평가 아님",
        "compare_version": COMPARE_VERSION,
        "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "prompts_sha256": prompts_file_sha256(),
        "files_sha256": sums,
    }
    zpath = out_dir / "compare_bundle.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for name, p in files.items():
            z.write(p, name)
        z.writestr("SHA256SUMS", "".join(f"{h}  {n}\n" for n, h in sums.items()))
        z.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    (out_dir / "colab_cells.md").write_text(COLAB_CELLS, encoding="utf-8")
    (out_dir / "compare_bundle.zip.sha256").write_text(file_sha256(zpath) + "\n", "utf-8")
    return zpath


# --- 명령줄 -------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="prompt-v3 vs v4 비교 (compare-v1)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--data", type=Path, required=True)
    p_run.add_argument("--out", type=Path, required=True)
    p_run.add_argument("--limit", type=int, help="이번에 새로 할 호출 수")
    add_backend_args(p_run)
    p_sheet = sub.add_parser("sheet")
    p_sheet.add_argument("--out", type=Path, required=True)
    p_score = sub.add_parser("score")
    p_score.add_argument("--out", type=Path, required=True)
    p_score.add_argument("--sheet", type=Path, help="채운 사람 확인표(csv)")
    p_bundle = sub.add_parser("bundle")
    p_bundle.add_argument("--data", type=Path, required=True)
    p_bundle.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.cmd == "run":
            items = load_valid(args.data) + FEATURE_SET
            backend = build_backend(args)
            if isinstance(backend, str):
                from sllm.backends import get_backend

                backend = get_backend(backend)
            counter = hf_token_counter(backend) if isinstance(backend, HFBackend) else None
            config = make_config(args.data, backend, items)
            result = run_compare(
                items, args.out, backend, config, counter=counter, limit=args.limit
            )
            print(json.dumps(result, ensure_ascii=False))
        elif args.cmd == "sheet":
            print(make_sheet(args.out))
        elif args.cmd == "score":
            s = score(args.out, args.sheet)
            (args.out / "summary.json").write_text(
                json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            md = summary_md(s)
            (args.out / "summary.md").write_text(md, encoding="utf-8")
            print(md)
        else:
            print(make_bundle(args.data, args.out))
    except CompareError as err:
        print(f"중단: {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
