"""태스크 4개 연결 시험. 태스크마다 별도 프로세스로 돌리고 시간이 넘으면 프로세스째 끝낸다.

품질 평가가 아니다. "답이 나오는지, 형식 검사를 통과하는지, 시간이 얼마나 걸리는지"만 본다.
시험 자료는 합성 자료이며 실제 성분 사실로 검증되지 않았다.

    uv run python -m sllm.smoke --backend mock
    uv run --group sllm-cpu python -m sllm.smoke --backend hf --timeout 900
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sllm.backends import DEFAULT_MODEL, resolve_revision
from sllm.schema import QUERY

SOURCE = "synthetic-test"  # 합성 시험 자료 표시
SAMPLE_FACTS = {
    "items": [
        {
            "id": "f1",
            "subject": "성분A",
            "text": "성분A는 보습 목적으로 쓰이는 시험용 가상 성분이다.",
            "source": SOURCE,
        },
        {
            "id": "f2",
            "subject": "성분A",
            "text": "성분A의 권장 배합 범위는 시험 자료에 없다.",
            "source": SOURCE,
        },
        {
            "id": "f3",
            "subject": "성분A+성분B",
            "text": "조합 검토 결과: 주의 필요(시험용 가상 결과).",
            "source": SOURCE,
        },
        {
            "id": "f4",
            "subject": "실험1",
            "text": "시안 1의 점도는 시안 2보다 높았다(시험용 가상 결과).",
            "source": SOURCE,
        },
    ]
}
SAMPLES = [
    (QUERY, "미국에 낼 세럼에 성분A랑 성분B 같이 넣어도 돼?", None),
    ("ingredient_consult", "성분A는 어떤 성분이야?", SAMPLE_FACTS),
    ("combination_explain", "성분A와 성분B 조합 검토 결과를 설명해 줘.", SAMPLE_FACTS),
    ("experiment_note", "실험1 결과를 노트로 정리해 줘.", SAMPLE_FACTS),
]


def run_one(
    task: str, question: str, facts: dict | None, extra: list[str], timeout: float, workdir: Path
) -> dict:
    cmd = [sys.executable, "-m", "sllm.generate", "--task", task, "--question", question, *extra]
    if facts is not None:
        path = workdir / f"{task}_facts.json"
        path.write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
        cmd += ["--facts", str(path)]
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=timeout, encoding="utf-8", errors="replace"
        )
    except subprocess.TimeoutExpired:
        return {
            "task": task,
            "ok": False,
            "error": "process_timeout",
            "wall_sec": round(time.perf_counter() - start, 1),
        }
    wall = round(time.perf_counter() - start, 1)
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        tail = proc.stderr.strip().splitlines()[-1:] if proc.stderr else []
        return {
            "task": task,
            "ok": False,
            "error": "process_failed",
            "returncode": proc.returncode,
            "stderr_tail": tail,
            "wall_sec": wall,
        }
    result["wall_sec"] = wall
    return result


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="sLLM 태스크 4개 연결 시험")
    parser.add_argument("--backend", default="mock", choices=["mock", "hf", "remote"])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--revision", default="")
    parser.add_argument(
        "--timeout", type=float, default=900.0, help="태스크 하나의 프로세스 제한(초)"
    )
    parser.add_argument("--max-time", type=float, default=600.0, help="생성 보조 제한(초)")
    parser.add_argument("--out", type=Path, help="결과 JSON 저장 위치")
    args = parser.parse_args(argv)
    revision = resolve_revision(args.model, args.revision) if args.backend == "hf" else None

    extra = ["--backend", args.backend]
    if args.backend == "hf":
        extra += ["--model", args.model, "--revision", revision, "--max-time", str(args.max_time)]
    with tempfile.TemporaryDirectory() as tmp:
        results = [run_one(t, q, f, extra, args.timeout, Path(tmp)) for t, q, f in SAMPLES]

    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    summary = {
        "backend": args.backend,
        "model": args.model if args.backend == "hf" else None,
        "revision": revision,
        "ok": sum(bool(r.get("ok")) for r in results),
        "total": len(results),
        "grounding_checked": False,
        "note": "연결 시험. 품질·근거 준수 평가 아님. 시험 자료는 합성 자료.",
    }
    print(json.dumps(summary, ensure_ascii=False))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    return 0 if summary["ok"] == summary["total"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
