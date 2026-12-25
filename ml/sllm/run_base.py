"""#023 베이스 응답 기록: 고정 질문 세트를 한 개씩 별도 프로세스로 돌려 JSONL로 남긴다.

시간이 넘으면 프로세스째 끝낸다(max_time은 보조 제한). 성공한 사례만 고르지 않고 실패·
근거 부족 안내·목업을 모두 기록한다. model_invoked로 모델을 실제로 불렀는지 구분한다.
품질 평가가 아니다. 0.6B 기록은 연결 확인용이며, 파인튜닝 비교용 베이스는 같은 크기의
모델(GPU)로 같은 질문 세트를 다시 돌려 만든다.

    uv run python -m sllm.run_base --backend mock
    uv run --group sllm-cpu python -m sllm.run_base --backend hf --timeout 900
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from sllm.backends import resolve_revision
from sllm.base_set import BASE_SET, SET_VERSION
from sllm.generate import add_backend_args, build_backend, run
from sllm.prompts import prompt_rules, prompts_file_sha256
from sllm.schema import SllmError

ITEMS = {item[0]: item for item in BASE_SET}


def item_ids(question_id: str) -> dict[str, Any]:
    """부모 프로세스가 기록마다 붙이는 고정 정보(자식 출력과 상관없이 항상 남긴다)."""
    qid, task, _question, context, facts = ITEMS[question_id]
    return {
        "question_id": qid,
        "task": task,
        "set_version": SET_VERSION,
        "fact_ids": [f["fact_id"] for f in (facts or {}).get("items", [])],
        "candidate_ids": [
            c["ingredient_id"] for c in (context or {}).get("ingredient_candidates", [])
        ],
        "recent_ids": [c["ingredient_id"] for c in (context or {}).get("recent_ingredients", [])],
    }


def worker(question_id: str, args: argparse.Namespace) -> dict[str, Any]:
    """한 질문을 실행해 기록 한 줄을 만든다(자식 프로세스 안에서 돈다)."""
    _qid, task, question, context, facts = ITEMS[question_id]
    try:
        rec = run(
            task,
            question,
            context=context,
            facts=facts,
            backend=build_backend(args),
            prompt_version=args.prompt_version,
        )
        record = rec.to_dict()
    except SllmError as err:
        record = (
            err.run.to_dict()
            if err.run
            else {
                "task": task,
                "prompt_version": args.prompt_version,
                "outcome": "failed",
                "error_code": err.code,
                "model_invoked": False,
                "response": None,
            }
        )
    record["question_id"] = question_id
    return record


# 자식이 돌려준 기록에 반드시 있어야 하는 키
RECORD_KEYS = {"question_id", "task", "outcome", "model_invoked", "error_code", "response"}
OUTCOMES = {"generated", "code_insufficient", "mock", "failed"}


def failure(question_id: str, code: str, wall: float, **extra: Any) -> dict[str, Any]:
    return {
        **item_ids(question_id),
        "outcome": "failed",
        "error_code": code,
        "model_invoked": None,
        "response": None,
        "wall_sec": wall,
        **extra,
    }


def run_one(
    question_id: str,
    passthrough: list[str],
    timeout: float,
    runner: Any = subprocess.run,
    *,
    prompt_version: str | None = None,
) -> dict[str, Any]:
    """질문 하나를 자식 프로세스로 돌린다. 어떤 실패도 질문 ID가 붙은 실패 기록으로 바꾼다.

    prompt_version을 주면 자식 기록의 버전이 같은지 확인한다(헤더 · 행 · 실제 메시지 일치).
    """
    pv = {} if prompt_version is None else {"prompt_version": prompt_version}
    cmd = [sys.executable, "-m", "sllm.run_base", "--worker", question_id, *passthrough]
    # 루트에서 호출해도 sllm을 찾게 한다. 작업 폴더와 상대 파일 경로는 바꾸지 않는다.
    child_env = os.environ.copy()
    module_dir = str(Path(__file__).resolve().parents[1])
    child_env["PYTHONPATH"] = os.pathsep.join(
        value for value in (module_dir, child_env.get("PYTHONPATH")) if value
    )
    start = time.perf_counter()
    try:
        proc = runner(
            cmd,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            env=child_env,
        )
    except subprocess.TimeoutExpired:
        return failure(question_id, "process_timeout", round(time.perf_counter() - start, 1), **pv)
    wall = round(time.perf_counter() - start, 1)
    tail = (proc.stderr or "").strip().splitlines()[-1:]
    if proc.returncode != 0:
        return failure(
            question_id,
            "process_failed",
            wall,
            returncode=proc.returncode,
            stderr_tail=tail,
            **pv,
        )
    try:
        record = json.loads(proc.stdout)
    except ValueError:
        return failure(question_id, "process_output_invalid", wall, stderr_tail=tail, **pv)
    if (
        not isinstance(record, dict)
        or not RECORD_KEYS <= set(record)
        or record["question_id"] != question_id
        or not isinstance(record["outcome"], str)
        or record["outcome"] not in OUTCOMES
        or (prompt_version is not None and record.get("prompt_version") != prompt_version)
    ):
        return failure(question_id, "process_output_invalid", wall, stderr_tail=tail, **pv)
    return {**record, **item_ids(question_id), "wall_sec": wall}


def code_version() -> dict[str, Any]:
    """기록 재현용: 커밋과 미커밋 변경 여부."""

    def git(*cmd: str) -> str | None:
        try:
            out = subprocess.run(["git", *cmd], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return out.stdout.strip() if out.returncode == 0 else None

    status = git("status", "--porcelain", "--", ".")
    return {"commit": git("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


def digest(obj: Any) -> str:
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="#023 베이스 응답 기록")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument(
        "--timeout", type=float, default=900.0, help="질문 하나의 프로세스 제한(초)"
    )
    parser.add_argument("--out", type=Path, help="JSONL 저장 위치(기본 outputs/sllm/...)")
    add_backend_args(parser)
    args = parser.parse_args(argv)

    if args.worker:
        print(json.dumps(worker(args.worker, args), ensure_ascii=False))
        return 0

    passthrough = ["--backend", args.backend, "--prompt-version", args.prompt_version]
    settings: dict[str, Any] = {"backend": args.backend}
    if args.backend == "hf":
        revision = resolve_revision(args.model, args.revision)
        passthrough += [
            "--model",
            args.model,
            "--revision",
            revision,
            "--device",
            args.device,
            "--dtype",
            args.dtype,
            "--max-new-tokens",
            str(args.max_new_tokens),
            "--max-time",
            str(args.max_time),
        ]
        settings.update(
            model=args.model,
            revision=revision,
            device=args.device,
            dtype=args.dtype,
            max_new_tokens=args.max_new_tokens,
            max_time=args.max_time,
            decoding="greedy(연결 시험용 고정 설정)",
            thinking=False,
        )
    settings.update(
        timeout=args.timeout,
        set_version=SET_VERSION,
        set_sha=digest(BASE_SET),
        prompt_version=args.prompt_version,
        # 선택한 버전의 규칙 문자열 해시. 조립 코드까지 보려면 prompts_file_sha256을 본다.
        prompt_sha=digest(prompt_rules(args.prompt_version)),
        prompts_file_sha256=prompts_file_sha256(),
        code=code_version(),
    )

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    name = (args.model if args.backend == "hf" else args.backend).split("/")[-1].lower()
    out = args.out or Path("outputs/sllm") / f"base_responses_{name}_{stamp}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    header = {
        "kind": "run_header",
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "settings": settings,
        "note": (
            "연결·기록 형식 점검용 합성 세트. 품질 평가 아님. status=ok는 근거 검증 통과가 아님."
        ),
    }
    records = []
    with out.open("x", encoding="utf-8") as fh:
        fh.write(json.dumps(header, ensure_ascii=False) + "\n")
        fh.flush()
        for qid in ITEMS:
            record = run_one(qid, passthrough, args.timeout, prompt_version=args.prompt_version)
            records.append(record)
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            resp = record.get("response") or {}
            print(
                f"{qid:9} {record.get('outcome'):17} invoked={record.get('model_invoked')} "
                f"error={record.get('error_code')} latency_ms={resp.get('latency_ms')}"
            )
    counts: dict[str, int] = {}
    for r in records:
        counts[r.get("outcome", "failed")] = counts.get(r.get("outcome", "failed"), 0) + 1
    summary = {"out": str(out), "recorded": f"{len(records)}/{len(ITEMS)}", "outcomes": counts}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
