"""vllm-compare-v0.1의 vLLM 단계(D · E · F)와 공용 도구. 표준 라이브러리만 쓴다.

vLLM은 파이썬으로 불러오지 않고 별도 환경(env-vllm)의 `vllm serve`를 하위 프로세스로 띄워
HTTP로 묻는다(서비스와 같은 방식). 그래서 이 파일은 env-hf의 파이썬으로도 돈다.

- 입력은 HF 단계가 만든 inputs_tokens.jsonl의 토큰열을 /v1/completions에 그대로 넘긴다
  (vLLM이 채팅 틀을 다시 적용하지 않는다). 채팅 경로 확인만 /v1/chat/completions를 쓴다.
- 비교 글자는 이 파일에서 만들지 않는다. 받은 token_ids를 저장하고, 보고서가 HF 단계와 같은
  토크나이저로 decode한다.
- 주 측정은 프리픽스 캐시를 끈다. 캐시 켠 속도는 full에서 D만 보조로 잰다.

사용:
  python3 -m sllm.vllm_bench cuda-check --min 13.2 --out <run>/gpu_check.json
  python -m sllm.vllm_bench bench --mode smoke|full --run-dir <run> --vllm-bin ... (pod)
  python3 -m sllm.vllm_bench pack --run-dir <run> --mode smoke|full
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import re
import shutil
import statistics
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HOST, PORT = "127.0.0.1", 8000
LORA_NAME = "v2_ep1"
MAX_NEW_TOKENS = 512
MAX_MODEL_LEN = 4096 + MAX_NEW_TOKENS  # 완성 입력 상한 4,096 + 출력 512
GPU_UTIL = 0.85
MAX_NUM_SEQS = 8
CONCURRENCY = (4, 8)  # 동시 1은 한 건씩 실행(c1) 결과를 다시 쓴다
LORA_CHECK_N = 3  # E · F에서 어댑터 없이 같은 입력을 풀어 어댑터가 실제로 쓰였는지 본다
READY_TIMEOUT = 1800
REQUEST_TIMEOUT = 900
WORKSPACE = Path("/workspace")
TOKENS_FILE = "inputs_tokens.jsonl"
RUN_INFO = "run_info.json"
STAGES = ("D", "E", "F")
SERVED = {"D": "merged", "E": "base", "F": "base"}
MEMORY_LINE = re.compile(
    r"(Model loading took|model weights|KV cache|Maximum concurrency|CUDA graph|"
    r"memory profiling|torch\.compile|Loading weights took)",
    re.IGNORECASE,
)
LORA_LINE = re.compile(r"lora", re.IGNORECASE)
QUANT_LINE = re.compile(r"(bitsandbytes|nf4|double.?quant|quantiz)", re.IGNORECASE)


class BenchError(RuntimeError):
    """서버 준비 · 요청이 실패했다."""


# --- 작은 공용 도구 ------------------------------------------------------------------


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


_LOCK = threading.Lock()


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    with _LOCK, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def parse_cuda_version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"CUDA Version:\s*([\d.]+)", text)
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def parse_driver_version(text: str) -> str | None:
    m = re.search(r"Driver Version:\s*([\d.]+)", text)
    return m.group(1) if m else None


def gpu_used_mib() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    vals = [int(x) for x in out.split() if x.strip().isdigit()]
    return vals[0] if vals else None


class GpuWatch:
    """nvidia-smi를 0.5초마다 읽어 관측된 최대값을 남긴다(순간 최고치를 놓칠 수 있다)."""

    def __init__(self, interval: float = 0.5, reader=gpu_used_mib) -> None:
        self.interval, self.reader = interval, reader
        self.peak: int | None = None
        self.samples = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.read_once()
            self._stop.wait(self.interval)

    def read_once(self) -> None:
        value = self.reader()
        if value is not None:
            self.samples += 1
            self.peak = value if self.peak is None else max(self.peak, value)

    def __enter__(self) -> GpuWatch:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self.read_once()

    def result(self) -> dict[str, Any]:
        return {
            "observed_peak_mib": self.peak,
            "samples": self.samples,
            "interval_sec": self.interval,
        }


def stats(values: list[float]) -> dict[str, Any]:
    """중앙값 · p95(가까운 순위) · 평균 · 건수."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return {"n": 0, "median": None, "p95": None, "mean": None}
    rank = max(0, min(len(vals) - 1, math.ceil(0.95 * len(vals)) - 1))
    return {
        "n": len(vals),
        "median": round(statistics.median(vals), 4),
        "p95": round(vals[rank], 4),
        "mean": round(statistics.fmean(vals), 4),
    }


# --- 서버 인자 ---------------------------------------------------------------------


def prefix_flag(help_text: str, enable: bool) -> str:
    """설치된 vLLM의 도움말에 있는 이름으로 프리픽스 캐시를 켜거나 끈다."""
    if enable:
        if "--enable-prefix-caching" not in help_text:
            raise BenchError("vLLM 도움말에 --enable-prefix-caching이 없습니다")
        return "--enable-prefix-caching"
    for flag in ("--no-enable-prefix-caching", "--disable-prefix-caching"):
        if flag in help_text:
            return flag
    raise BenchError("vLLM 도움말에 프리픽스 캐시를 끄는 인자가 없습니다")


def server_args(
    stage: str,
    *,
    model: str,
    revision: str,
    merged_dir: Path,
    adapter_dir: Path,
    help_text: str,
    prefix_cache: bool = False,
    load_format: bool = False,
) -> list[str]:
    """단계별 `vllm serve` 인자. D 합친 모델 · E bf16+LoRA · F bnb 4bit+LoRA."""
    common = [
        "--host",
        HOST,
        "--port",
        str(PORT),
        "--dtype",
        "bfloat16",
        "--max-model-len",
        str(MAX_MODEL_LEN),
        "--gpu-memory-utilization",
        str(GPU_UTIL),
        "--max-num-seqs",
        str(MAX_NUM_SEQS),
        "--generation-config",
        "vllm",
        "--seed",
        "0",
        "--served-model-name",
        SERVED[stage[0]],
        prefix_flag(help_text, prefix_cache),
    ]
    if stage[0] == "D":
        return [str(merged_dir), *common]
    lora = [
        "--revision",
        revision,
        "--tokenizer-revision",
        revision,
        "--enable-lora",
        "--lora-modules",
        f"{LORA_NAME}={adapter_dir}",
        "--max-lora-rank",
        "16",
        "--max-loras",
        "1",
    ]
    if stage[0] == "E":
        return [model, *common, *lora]
    quant = ["--quantization", "bitsandbytes"]
    if load_format:
        quant += ["--load-format", "bitsandbytes"]
    return [model, *common, *lora, *quant]


def classify_failure(log_text: str, timed_out: bool = False) -> str:
    """F 실패를 나눈다. 한 번 실패로 '지원 안 함'이라고 쓰지 않는다(오류 원문을 함께 남김)."""
    if timed_out:
        return "준비 시간 초과"
    low = log_text.lower()
    if "out of memory" in low or "outofmemoryerror" in low:
        return "메모리 부족(OOM)"
    if "no module named" in low or "plugin" in low and "not" in low and "found" in low:
        return "설치 문제(모듈 · 플러그인 없음)"
    if "not supported" in low or "notimplementederror" in low or "unsupported" in low:
        return "지원 안 함 후보(오류 원문 확인 필요)"
    return "설정 오류 또는 기타(오류 원문 확인 필요)"


# --- HTTP ---------------------------------------------------------------------------


def http_get(path: str, timeout: float = 10) -> tuple[int, str]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        return resp.status, resp.read().decode("utf-8", "replace")
    finally:
        conn.close()


def completion_payload(model: str, prompt_ids: list[int], eos: list[int]) -> dict[str, Any]:
    return {
        "model": model,
        "prompt": prompt_ids,
        "max_tokens": MAX_NEW_TOKENS,
        "temperature": 0.0,
        "stream": True,
        "return_token_ids": True,
        "skip_special_tokens": True,
        "stop_token_ids": eos,
        "ignore_eos": False,
        "stream_options": {"include_usage": True},
    }


def chat_payload(model: str, messages: list[dict], eos: list[int]) -> dict[str, Any]:
    return {
        "model": model,
        "messages": messages,
        "max_tokens": MAX_NEW_TOKENS,
        "temperature": 0.0,
        "stream": True,
        "return_token_ids": True,
        "skip_special_tokens": True,
        "stop_token_ids": eos,
        "chat_template_kwargs": {"enable_thinking": False},
        "stream_options": {"include_usage": True},
    }


def parse_stream(events: list[tuple[float, str]], start: float) -> dict[str, Any]:
    """SSE 줄들(받은 시각, 줄)을 한 결과로 합친다.

    첫 토큰 시간 = 토큰이 하나라도 든 조각을 받은 시각(첫 메타데이터 조각은 세지 않는다).
    token_ids는 조각마다 delta이므로 순서대로 붙인다. finish_reason · stop_reason은 서버 값을 둔다.
    """
    out: dict[str, Any] = {
        "token_ids": [],
        "server_text": "",
        "finish_reason_server": None,
        "stop_reason": None,
        "prompt_token_ids": None,
        "ttft_sec": None,
        "total_sec": None,
        "usage": None,
        "chunks": 0,
    }
    last = start
    for when, line in events:
        line = line.strip()
        if not line.startswith("data:"):
            continue
        body = line[5:].strip()
        if body == "[DONE]":
            last = when
            break
        data = json.loads(body)
        if data.get("error") or data.get("object") == "error":
            raise BenchError(f"서버 오류 조각: {json.dumps(data, ensure_ascii=False)[:300]}")
        out["chunks"] += 1
        last = when
        if data.get("usage"):
            out["usage"] = data["usage"]
        if data.get("prompt_token_ids") and out["prompt_token_ids"] is None:
            out["prompt_token_ids"] = data["prompt_token_ids"]
        for choice in data.get("choices") or []:
            if choice.get("prompt_token_ids") and out["prompt_token_ids"] is None:
                out["prompt_token_ids"] = choice["prompt_token_ids"]
            ids = choice.get("token_ids") or []
            if ids and out["ttft_sec"] is None:
                out["ttft_sec"] = round(when - start, 4)
            out["token_ids"].extend(ids)
            delta = choice.get("delta") or {}
            out["server_text"] += choice.get("text") or delta.get("content") or ""
            if choice.get("finish_reason"):
                out["finish_reason_server"] = choice["finish_reason"]
                out["stop_reason"] = choice.get("stop_reason")
    if out["finish_reason_server"] is None:
        raise BenchError(f"불완전한 스트림(종료 사유 없음, 받은 토큰 {len(out['token_ids'])}개)")
    out["total_sec"] = round(last - start, 4)
    out["new_tokens"] = len(out["token_ids"])
    return out


def post_stream(path: str, payload: dict[str, Any], clock=time.perf_counter) -> dict[str, Any]:
    conn = http.client.HTTPConnection(HOST, PORT, timeout=REQUEST_TIMEOUT)
    start = clock()
    try:
        conn.request(
            "POST", path, body=json.dumps(payload), headers={"Content-Type": "application/json"}
        )
        resp = conn.getresponse()
        if resp.status != 200:
            raise BenchError(f"HTTP {resp.status}: {resp.read().decode('utf-8', 'replace')[:300]}")
        events = []
        while True:
            raw = resp.readline()
            if not raw:
                break
            events.append((clock(), raw.decode("utf-8", "replace")))
            if raw.strip() == b"data: [DONE]":
                break
    finally:
        conn.close()
    return parse_stream(events, start)


# --- 서버 띄우기 · 끄기 --------------------------------------------------------------


def start_server(vllm_bin: str, args: list[str], log_path: Path) -> tuple[Any, dict[str, Any]]:
    """서버를 띄워 /health 200까지 기다린다. 실패하면 로그 끝과 분류를 담아 BenchError."""
    started = time.perf_counter()
    log = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen([vllm_bin, "serve", *args], stdout=log, stderr=subprocess.STDOUT)
    while True:
        if proc.poll() is not None:
            log.close()
            raise BenchError(f"서버가 시작 중 종료됨(코드 {proc.returncode})")
        if time.perf_counter() - started > READY_TIMEOUT:
            stop_server(proc)
            log.close()
            raise BenchError("준비 시간 초과")
        try:
            status, _ = http_get("/health", timeout=5)
            if status == 200:
                break
        except OSError:
            pass
        time.sleep(2)
    return proc, {"ready_sec": round(time.perf_counter() - started, 1), "log": log}


def stop_server(proc: Any, wait_free_sec: int = 90) -> dict[str, Any]:
    proc.terminate()
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=30)
    used = gpu_used_mib()
    deadline = time.perf_counter() + wait_free_sec
    while used is not None and used > 1500 and time.perf_counter() < deadline:
        time.sleep(2)
        used = gpu_used_mib()
    return {"gpu_used_after_stop_mib": used, "freed": used is not None and used <= 1500}


def log_lines(log_path: Path, pattern: re.Pattern[str], limit: int = 40) -> list[str]:
    if not log_path.exists():
        return []
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [ln.strip()[:300] for ln in lines if pattern.search(ln)][:limit]


def log_tail(log_path: Path, n: int = 60) -> str:
    if not log_path.exists():
        return ""
    return "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])


# --- 실행 ---------------------------------------------------------------------------


def run_pass(
    rows: list[dict[str, Any]],
    *,
    stage: str,
    pass_name: str,
    model: str,
    eos: list[int],
    concurrency: int,
    out_path: Path,
    chat: bool = False,
) -> dict[str, Any]:
    """rows를 동시 concurrency개로 보낸다. 결과 키: 입력 묶음 · ID · 단계 · 통과 이름 · 동시성."""

    def one(row: dict[str, Any]) -> dict[str, Any]:
        base = {
            "stage": stage,
            "pass": pass_name,
            "concurrency": concurrency,
            "key": row["key"],
            "set": row["set"],
            "id": row["id"],
            "model": model,
        }
        try:
            if chat:
                res = post_stream("/v1/chat/completions", chat_payload(model, row["messages"], eos))
            else:
                res = post_stream(
                    "/v1/completions", completion_payload(model, row["prompt_ids"], eos)
                )
            res.pop("chunks", None)
            out = {**base, **res}
        except Exception as exc:  # 실패도 결과에 남긴다
            out = {**base, "error": f"{type(exc).__name__}: {exc}"[:500]}
        append_jsonl(out_path, out)
        return out

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one, rows))
    wall = time.perf_counter() - start
    ok = [r for r in results if "error" not in r]
    tokens = sum(r["new_tokens"] for r in ok)
    return {
        "stage": stage,
        "pass": pass_name,
        "concurrency": concurrency,
        "items": len(rows),
        "failures": len(results) - len(ok),
        "wall_sec": round(wall, 2),
        "output_tokens": tokens,
        "throughput_tok_per_sec": round(tokens / wall, 2) if wall else None,
    }


def warmup(model: str, rows: list[dict[str, Any]], eos: list[int]) -> dict[str, Any]:
    """준비 호출(측정에서 뺀다). 첫 정상 응답까지의 시간을 잰다."""
    payload = completion_payload(model, rows[0]["prompt_ids"], eos)
    payload["max_tokens"] = 8
    start = time.perf_counter()
    res = post_stream("/v1/completions", payload)
    return {"first_ok_sec": round(time.perf_counter() - start, 2), "tokens": res["new_tokens"]}


def run_stage(stage: str, ctx: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """서버 하나를 띄워 한 단계의 모든 통과를 잰다. 실패해도 기록을 남기고 돌아온다."""
    run_dir: Path = ctx["run_dir"]
    eos: list[int] = ctx["eos"]
    info: dict[str, Any] = {"stage": stage, "attempts": [], "passes": []}
    smoke = ctx["mode"] == "smoke"
    variants = [{"load_format": False}]
    if stage == "F":
        variants.append({"load_format": True})  # 첫 시도가 OOM이 아니면 한 번 더 시도
    for attempt, variant in enumerate(variants, start=1):
        log_path = run_dir / f"server_{stage}_try{attempt}.log"
        args = server_args(
            stage,
            model=ctx["model"],
            revision=ctx["revision"],
            merged_dir=ctx["merged_dir"],
            adapter_dir=ctx["adapter_dir"],
            help_text=ctx["help_text"],
            prefix_cache=stage.endswith("cache"),
            **variant,
        )
        record: dict[str, Any] = {"attempt": attempt, "args": args, "log": log_path.name}
        info["attempts"].append(record)
        with GpuWatch() as watch:
            try:
                proc, ready = start_server(ctx["vllm_bin"], args, log_path)
            except BenchError as exc:
                record["error"] = str(exc)
                record["failure_kind"] = classify_failure(
                    log_tail(log_path, 400), timed_out="시간 초과" in str(exc)
                )
                record["log_tail"] = log_tail(log_path)
                record["memory"] = watch.result()
                print(f"  {stage} 시도 {attempt} 실패: {record['failure_kind']}")
                if record["failure_kind"].startswith("메모리") or attempt == len(variants):
                    info["ok"] = False
                    return info
                continue
            try:
                record["ready_sec"] = ready["ready_sec"]
                status, models = http_get("/v1/models")
                record["models"] = json.loads(models) if status == 200 else models[:300]
                record |= warmup(SERVED[stage[0]], rows, eos)
                served = LORA_NAME if stage[0] in "EF" else SERVED[stage[0]]
                if stage.endswith("cache"):
                    passes = [(f"c{max(CONCURRENCY)}", max(CONCURRENCY), False, rows, served)]
                else:
                    passes = [("c1", 1, False, rows, served)]
                    if stage[0] in "EF":
                        passes.append(("no_adapter", 1, False, rows[:LORA_CHECK_N], SERVED["E"]))
                    if stage[0] in "DE":
                        passes.append(("chat", 1, True, rows, served))
                    conc = CONCURRENCY[:1] if smoke else CONCURRENCY
                    passes += [(f"c{c}", c, False, rows, served) for c in conc]
                for name, conc_n, chat, items, model in passes:
                    print(f"  {stage} {name}: {len(items)}건 (동시 {conc_n})")
                    out_path = run_dir / f"vllm_{stage}_{name}.jsonl"
                    info["passes"].append(
                        run_pass(
                            items,
                            stage=stage,
                            pass_name=name,
                            model=model,
                            eos=eos,
                            concurrency=conc_n,
                            out_path=out_path,
                            chat=chat,
                        )
                    )
            finally:
                record["stop"] = stop_server(proc)
                ready["log"].close()
                if not record["stop"]["freed"]:
                    info["gpu_not_freed"] = True
            record["memory"] = watch.result()
            record["memory_log_lines"] = log_lines(log_path, MEMORY_LINE)
            record["lora_log_lines"] = log_lines(log_path, LORA_LINE)
            record["quant_log_lines"] = log_lines(log_path, QUANT_LINE)
            info["ok"] = True
            return info
    return info


def vllm_help(vllm_bin: str) -> str:
    texts = []
    for extra in (["--help=all"], ["--help"]):
        try:
            res = subprocess.run(
                [vllm_bin, "serve", *extra], capture_output=True, text=True, timeout=300
            )
            texts.append(res.stdout + res.stderr)
        except (OSError, subprocess.SubprocessError) as exc:
            texts.append(f"{type(exc).__name__}: {exc}")
    return "\n".join(texts)


def bench(args: argparse.Namespace) -> int:
    run_dir: Path = args.run_dir
    info = json.loads((run_dir / RUN_INFO).read_text(encoding="utf-8"))
    rows = read_jsonl(run_dir / TOKENS_FILE)
    help_text = vllm_help(args.vllm_bin)
    (run_dir / "vllm_serve_help.txt").write_text(help_text, encoding="utf-8")
    ctx = {
        "run_dir": run_dir,
        "mode": args.mode,
        "eos": sorted(info["eos_ids"]),
        "model": info["model"],
        "revision": info["revision"],
        "merged_dir": args.merged_dir,
        "adapter_dir": args.adapter_dir,
        "vllm_bin": args.vllm_bin,
        "help_text": help_text,
    }
    stages = [s for s in args.stages.split(",") if s]
    if args.mode == "full" and "D" in stages:
        stages.append("D_cache")
    summary: dict[str, Any] = {
        "mode": args.mode,
        "settings": {
            "max_model_len": MAX_MODEL_LEN,
            "gpu_memory_utilization": GPU_UTIL,
            "max_num_seqs": MAX_NUM_SEQS,
            "kv_cache_dtype": "auto(기본값)",
            "generation_config": "vllm",
            "prefix_caching_main": False,
            "concurrency": [1, *CONCURRENCY],
            "temperature": 0.0,
            "max_tokens": MAX_NEW_TOKENS,
            "stop_token_ids": ctx["eos"],
            "input": "토큰 ID 목록(/v1/completions)",
        },
        "stages": {},
    }
    used = gpu_used_mib()
    summary["gpu_used_before_mib"] = used
    if used is not None and used > 1500:
        summary["stopped"] = (
            f"시작 전 GPU 메모리가 이미 {used} MiB 쓰이고 있어 vLLM 단계를 하지 않음"
        )
        print(f"  ✗ {summary['stopped']}")
        write_json(run_dir / "vllm_summary.json", summary)
        return 1
    for stage in stages:
        if summary.get("stopped"):
            summary["stages"][stage] = {"stage": stage, "ok": False, "skipped": summary["stopped"]}
            continue
        if stage[0] == "D" and not (args.merged_dir / "config.json").exists():
            summary["stages"][stage] = {
                "stage": stage,
                "ok": False,
                "skipped": "합친 모델이 없습니다(C 단계 실패)",
            }
            continue
        print(f"[vLLM {stage}]")
        summary["stages"][stage] = run_stage(stage, ctx, rows)
        if summary["stages"][stage].get("gpu_not_freed"):
            summary["stopped"] = f"{stage} 서버를 끈 뒤 GPU 메모리가 반환되지 않아 뒤 단계를 중단"
            print(f"  ✗ {summary['stopped']}")
        write_json(run_dir / "vllm_summary.json", summary)
    write_json(run_dir / "vllm_summary.json", summary)
    return 1 if summary.get("stopped") else 0


def cuda_check(args: argparse.Namespace) -> int:
    try:
        text = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        text = f"{type(exc).__name__}: {exc}"
    got = parse_cuda_version(text)
    need = tuple(int(x) for x in args.min.split("."))
    ok = got is not None and got >= need
    result = {
        "cuda_version": ".".join(map(str, got)) if got else None,
        "driver_version": parse_driver_version(text),
        "need": args.min,
        "ok": ok,
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        write_json(args.out, result)
    if ok:
        drv, cuda = result["driver_version"], result["cuda_version"]
        print(f"  드라이버 {drv} · CUDA {cuda} (필요 {args.min} 이상)")
        return 0
    print(f"  ✗ 이 Pod의 CUDA {result['cuda_version']} < {args.min}. 설치 전에 멈춥니다.")
    print("    Pod를 terminate하고, 배포 화면 Additional filters → CUDA Versions에서")
    print(f"    {args.min} 이상만 골라 새로 만들어 주세요.")
    return 3


def pack(args: argparse.Namespace) -> int:
    """결과 zip을 만들고 /workspace/RESULT_…zip으로 복사한다(업로드 zip과 헷갈리지 않게)."""
    run_dir: Path = args.run_dir
    archive = Path(shutil.make_archive(str(run_dir), "zip", run_dir.parent, run_dir.name))
    target = copy_result(archive)
    print(f"결과 zip: {archive}")
    if target:
        print(f"★ 내려받을 결과 파일: {target}")
    print("다음: ① RESULT 파일 받기 → ② 다운로드 폴더에서 파일 확인", end="")
    if args.mode == "smoke":
        print(" → ③ 위 예상 시간을 보고 계속하려면 bash run_vllm.sh full,")
        print("   그만두려면 terminate (멈춰 있는 동안에도 요금이 나갑니다)")
    else:
        print(" → ③ terminate")
    return 0


def copy_result(archive: Path, workspace: Path = WORKSPACE) -> Path | None:
    if not workspace.is_dir():
        return None
    target = workspace / f"RESULT_{archive.name}"
    shutil.copy2(archive, target)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="vllm-compare-v0.1 vLLM 단계 · 공용 도구")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cuda-check", help="nvidia-smi의 CUDA 버전 확인")
    c.add_argument("--min", default="13.2")
    c.add_argument("--out", type=Path, default=None)
    b = sub.add_parser("bench", help="vLLM D · E · F (pod)")
    b.add_argument("--mode", choices=("smoke", "full"), required=True)
    b.add_argument("--run-dir", type=Path, required=True)
    b.add_argument("--vllm-bin", default="/workspace/env-vllm/bin/vllm")
    b.add_argument("--adapter-dir", type=Path, required=True)
    b.add_argument("--merged-dir", type=Path, default=WORKSPACE / "merged_v2_ep1")
    b.add_argument("--stages", default=",".join(STAGES))
    p = sub.add_parser("pack", help="결과 zip · RESULT 복사")
    p.add_argument("--run-dir", type=Path, required=True)
    p.add_argument("--mode", choices=("smoke", "full"), required=True)
    args = parser.parse_args(argv)
    if args.cmd == "cuda-check":
        return cuda_check(args)
    if args.cmd == "bench":
        return bench(args)
    return pack(args)


if __name__ == "__main__":
    raise SystemExit(main())
