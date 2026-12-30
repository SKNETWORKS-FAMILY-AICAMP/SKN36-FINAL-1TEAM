"""vllm-compare-v0.1: 2차 1 epoch 어댑터를 transformers · vLLM 여러 방식으로 풀어 본다. 학습 없음.

목적: 서비스에서 vLLM으로 돌렸을 때 지금까지 transformers로 잰 결과가 유지되는지와 속도.
입력: probe-v0.2 60건 + 실제 근거 F번호 원래 순서 판(f_keep) 15건(main-v0.2와 같은 입력).
probe와 f_keep는 일부 ID가 같으므로 결과 키는 '입력 묶음:ID'다. 진단 세트이며 독립 평가가 아니다.

| 단계 | 엔진 | 가중치 | 어댑터 |
| A | transformers | 4bit NF4 + double quant | 따로(PEFT) — 기존 답 재현 확인 |
| B | transformers | bf16 | 따로(PEFT) |
| C | transformers | bf16 | 합침(merge_and_unload, safe_merge) → 저장본을 다시 읽어 생성 |
| D · E · F | vLLM | sllm.vllm_bench 참고 |

이 파일은 업로드 zip · 실행 스크립트(GPU 없음)와 A · B · C(pod, env-hf)를 맡는다.

사용:
  python -m sllm.vllm_compare bundle --src <sllm-train-data-v02 워크트리의 ml>
  python -m sllm.vllm_compare download --run-dir <run>               # pod
  python -m sllm.vllm_compare hf --mode smoke|full --run-dir <run>   # pod
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sllm import real_c_rerun as rc
from sllm import real_f_rerun as rf
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt
from sllm import vllm_bench as vb
from sllm.backends import eos_ids

VERSION = "vllm-compare-v0.1"
V02_RUN = rc.V02_RUN
ADAPTER_FOLDER = rc.ADAPTERS["v2_ep1"][1]
ADAPTER_SHA = rc.ADAPTERS["v2_ep1"][2]
LORA_NAME = vb.LORA_NAME
PREV_MODEL = "ep1"
# 기존 2차 1 epoch 답: 묶음 → (main-v0.2 실행 폴더 안 파일, sha256)
PREV = {
    "probe": (
        tm2.PROBE_SAMPLES,
        "ee55acf7d6d42ba92f07fcc2c5482c4375a3a0ddcc8c8c502818ade184ea17e0",
    ),
    "realF": (
        tm2.REALF_SAMPLES,
        "75c105404905874454355922c64761a96bec49673932b25a73f920a9dd4e1d3c",
    ),
}
SETS = ("probe", "realF")
SET_SIZES = {"probe": 60, "realF": 15}
HF_STAGES = ("A", "B", "C")
STAGES = {
    "A": {"engine": "transformers", "weights": "4bit NF4 + double quant", "adapter": "따로(PEFT)"},
    "B": {"engine": "transformers", "weights": "bf16", "adapter": "따로(PEFT)"},
    "C": {
        "engine": "transformers",
        "weights": "bf16",
        "adapter": "합침(safe_merge, 저장본 다시 읽음)",
    },
    "D": {"engine": "vLLM", "weights": "bf16", "adapter": "합친 모델(C 저장본)"},
    "E": {"engine": "vLLM", "weights": "bf16", "adapter": "따로(LoRA)"},
    "F": {"engine": "vLLM", "weights": "4bit bitsandbytes(in-flight)", "adapter": "따로(LoRA)"},
}
PAIRS = (
    ("A", "B", "4bit와 bf16"),
    ("B", "C", "어댑터 병합"),
    ("C", "D", "transformers와 vLLM"),
    ("D", "E", "합친 모델과 별도 LoRA"),
    ("E", "F", "vLLM 안에서 4bit"),
)
BUNDLE_NAME = "vllm_bundle.zip"
SCRIPT_NAME = "run_vllm.sh"
FORBIDDEN = ("test.jsonl", "mapping.json", rc.CARDS_NAME)
MIN_CUDA = "13.2"
VLLM_VERSION = "0.36.0"
VLLM_BNB_PLUGIN = "0.0.3"
VLLM_INDEX = f"https://wheels.vllm.ai/{VLLM_VERSION}/cu132"
RUNS_DIR = Path("outputs/sllm/main_runs")
MERGED_DIR = vb.WORKSPACE / "merged_v2_ep1"


class CompareError(ValueError):
    """입력 · 어댑터 · 기존 답이 예상과 달라 진행할 수 없다."""


def key(set_name: str, record_id: str) -> str:
    return f"{set_name}:{record_id}"


# --- 입력 · 기존 답 (GPU 없음) -------------------------------------------------------


def load_inputs(probe_path: Path, realf_dir: Path, spec: dict[str, Any]) -> list[dict[str, Any]]:
    """[{set, id, key, record}] 75건. 묶음별 건수와 키 중복을 확인한다."""
    items = [{"set": "probe", "record": r} for r in tt.load_probe(probe_path, spec["probe_sha256"])]
    items += [{"set": "realF", "record": r} for r in tm2.load_realf(realf_dir, spec)]
    for item in items:
        item["id"] = item["record"]["id"]
        item["key"] = key(item["set"], item["id"])
    sizes = {s: sum(1 for i in items if i["set"] == s) for s in SETS}
    if sizes != SET_SIZES:
        raise CompareError(f"입력 수가 예상과 다릅니다: {sizes}")
    if len({i["key"] for i in items}) != len(items):
        raise CompareError("입력 키가 겹칩니다")
    return items


def smoke_keys(items: list[dict[str, Any]]) -> list[str]:
    """소량 실행: probe에서 task마다 첫 문항 + realF 첫 문항. 고정이라 매번 같다."""
    picked, seen = [], set()
    for item in items:
        task = item["record"]["task"]
        if item["set"] == "probe" and task not in seen:
            seen.add(task)
            picked.append(item["key"])
    picked.append(next(i["key"] for i in items if i["set"] == "realF"))
    return picked


def pick(items: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
    if mode == "full":
        return items
    want = smoke_keys(items)
    return [i for k in want for i in items if i["key"] == k]


def prev_paths(runs: Path) -> dict[str, Path]:
    return {s: runs / V02_RUN / name for s, (name, _sha) in PREV.items()}


def load_prev(runs: Path) -> dict[str, dict[str, Any]]:
    """{키: 기존 2차 1 epoch 생성 줄}. 파일 해시가 고정값과 달라야 멈춘다."""
    out: dict[str, dict[str, Any]] = {}
    for set_name, path in prev_paths(runs).items():
        if tt.sha256_file(path) != PREV[set_name][1]:
            raise CompareError(f"기존 답 {path.name}이 고정 해시와 다릅니다")
        for row in tt.read_jsonl(path):
            if row.get("model") == PREV_MODEL:
                out[key(set_name, row["id"])] = row
    return out


def check_adapter(runs: Path, revision: str) -> dict[str, Any]:
    path = runs / V02_RUN / ADAPTER_FOLDER
    got = tt.sha256_file(path / tt.ADAPTER_FILE)
    if got != ADAPTER_SHA:
        raise CompareError("2차 1 epoch 어댑터 가중치 해시가 고정값과 다릅니다")
    config = json.loads((path / "main_config.json").read_text(encoding="utf-8"))
    if config.get("main_version") != "main-v0.2" or config["settings"]["revision"] != revision:
        raise CompareError("어댑터의 main_version · revision이 예상과 다릅니다")
    return {
        "path": str(path),
        "weights_sha256": got,
        "adapter_config_sha256": tt.sha256_file(path / "adapter_config.json"),
        "chat_template_sha256": config["data"]["chat_template_sha256"],
    }


# --- 업로드 zip · 실행 스크립트 (GPU 없음) ----------------------------------------------


def bundle_files(src_ml: Path) -> list[tuple[Path, str]]:
    """코드(이 워크트리) · 설정 2개 · probe · f_keep · 어댑터 1개 · 기존 답 2개."""
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    for cfg_path in (tm2.V01_CONFIG, tm2.CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    probe_dir = src_ml / "outputs/sllm/probe" / tm2.PROBE_NAME
    realf_dir = src_ml / "outputs/sllm/probe" / tm2.REALF_NAME
    for folder, names in (
        (probe_dir, ("probe.jsonl", "manifest.json")),
        (realf_dir, (tm2.REALF_FILE, "manifest.json")),
    ):
        for name in names:
            files.append((folder / name, f"ml/outputs/sllm/probe/{folder.name}/{name}"))
    adapter = src_ml / RUNS_DIR / V02_RUN / ADAPTER_FOLDER
    for p in sorted(adapter.iterdir()):
        files.append((p, f"ml/{RUNS_DIR.as_posix()}/{V02_RUN}/{ADAPTER_FOLDER}/{p.name}"))
    for name, _sha in PREV.values():
        files.append(
            (src_ml / RUNS_DIR / V02_RUN / name, f"ml/{RUNS_DIR.as_posix()}/{V02_RUN}/{name}")
        )
    bad = [arc for _p, arc in files if Path(arc).name in FORBIDDEN]
    if bad:
        raise CompareError(f"업로드 zip에 넣으면 안 되는 파일: {bad[0]}")
    return files


def run_script() -> str:
    """smoke · full 두 방식. 실패해도 결과 zip을 만들어 /workspace/RESULT_…로 복사한다."""
    hf_pins = " ".join(f"{k}=={v}" for k, v in tt.PINNED_PACKAGES.items())
    torch_pins = " ".join(f"{k}=={v}" for k, v in tm.TORCH_PINS.items())
    extras = " ".join(tm.EXTRA_PINS)
    hf_py = "/workspace/env-hf/bin/python"
    vllm_py = "/workspace/env-vllm/bin/python"
    adapter = f"outputs/sllm/main_runs/{V02_RUN}/{ADAPTER_FOLDER}"
    return f"""#!/usr/bin/env bash
# {VERSION}: transformers(A·B·C) · vLLM(D·E·F) 비교. 학습 없음.
#   bash run_vllm.sh smoke   소량(단계마다 5건) → 예상 시간 출력 → 멈춤
#   bash run_vllm.sh full    전체 75건 × 단계
set -uo pipefail
MODE="${{1:-}}"
if [ "$MODE" != smoke ] && [ "$MODE" != full ]; then
  echo "사용: bash run_vllm.sh smoke  또는  bash run_vllm.sh full"; exit 2
fi
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT/ml"
export HF_HOME=/workspace/hf PYTHONUNBUFFERED=1 USE_HUB_KERNELS=0 HF_HUB_DISABLE_TELEMETRY=1
TS="$(date -u +%Y%m%dT%H%M%SZ)"
RUN="$ROOT/ml/outputs/sllm/vllm_runs/vllm_${{MODE}}_${{TS}}"
mkdir -p "$RUN"
exec > >(tee -a "$RUN/console.log") 2>&1
finish() {{ python3 -m sllm.vllm_bench pack --run-dir "$RUN" --mode "$MODE"; }}
trap finish EXIT

echo "[사전 점검 1/3] GPU 드라이버 · CUDA ({MIN_CUDA} 이상 필요)"
nvidia-smi | tee "$RUN/nvidia_smi.txt"
python3 -m sllm.vllm_bench cuda-check --min {MIN_CUDA} --out "$RUN/gpu_check.json" || exit 3

echo "[설치 1/2] transformers 환경(main-v0.2와 같은 고정 버전)"
if [ ! -f /workspace/env-hf/.ok ]; then
  pip install -q uv
  uv venv /workspace/env-hf --python 3.11 || exit 4
  uv pip install --python {hf_py} {torch_pins} --index-url {tm.TORCH_INDEX} || exit 4
  uv pip install --python {hf_py} {hf_pins} {extras} || exit 4
  touch /workspace/env-hf/.ok
fi
uv pip freeze --python {hf_py} > "$RUN/pip_freeze_hf.txt"

echo "[설치 2/2] vLLM {VLLM_VERSION} 환경"
if [ ! -f /workspace/env-vllm/.ok ]; then
  uv venv /workspace/env-vllm --python 3.12 || exit 5
  uv pip install --python {vllm_py} "vllm=={VLLM_VERSION}" \\
    --extra-index-url {VLLM_INDEX} --torch-backend=cu132 || exit 5
  touch /workspace/env-vllm/.ok
fi
if [ ! -f /workspace/env-vllm/.bnb ]; then
  if uv pip install --python {vllm_py} "vllm-bnb-plugin=={VLLM_BNB_PLUGIN}" bitsandbytes; then
    touch /workspace/env-vllm/.bnb
  else
    echo "  (F 준비 실패: vllm-bnb-plugin 설치 실패. F는 '설치 문제'로 기록됩니다)"
    echo "vllm-bnb-plugin 설치 실패" > "$RUN/bnb_install_failed.txt"
  fi
fi
uv pip freeze --python {vllm_py} > "$RUN/pip_freeze_vllm.txt"

echo "[사전 점검 2/3] transformers 환경"
{hf_py} - <<'PY' || exit 6
import torch, transformers
import transformers.models.qwen3.modeling_qwen3  # noqa: F401
assert torch.cuda.is_available(), "GPU가 안 보입니다"
print("  통과", torch.__version__, transformers.__version__, torch.cuda.get_device_name(0))
PY
echo "[사전 점검 3/3] vLLM 환경(CUDA 계산 확인)"
{vllm_py} - <<'PY' || exit 7
import torch, vllm
x = torch.ones(4, device="cuda")
assert float((x + 1).sum()) == 8.0
print("  통과 vllm", vllm.__version__, "torch", torch.__version__, "cuda", torch.version.cuda)
PY

echo "[모델 내려받기] (시간 기록)"
{hf_py} -m sllm.vllm_compare download --run-dir "$RUN" || exit 8

echo "[transformers A · B · C]"
{hf_py} -m sllm.vllm_compare hf --mode "$MODE" --run-dir "$RUN" \\
  --bundle-files ../BUNDLE_FILES.json || echo "  (transformers 단계에 실패가 있습니다. 계속)"

echo "[vLLM D · E · F]"
if [ -f "$RUN/{vb.TOKENS_FILE}" ]; then
  {hf_py} -m sllm.vllm_bench bench --mode "$MODE" --run-dir "$RUN" \\
    --vllm-bin /workspace/env-vllm/bin/vllm --adapter-dir "$ROOT/ml/{adapter}" \\
    --merged-dir {MERGED_DIR.as_posix()} || echo "  (vLLM 단계에 실패가 있습니다. 계속)"
else
  echo "  입력 토큰 파일이 없어 vLLM 단계를 건너뜁니다"
fi

echo "[보고서]"
{hf_py} -m sllm.vllm_report --mode "$MODE" --run-dir "$RUN" || echo "  (보고서 실패)"
"""


def make_bundle(src_ml: Path, out_dir: Path) -> Path:
    cfg, spec = tm2.load_config()
    probe = src_ml / "outputs/sllm/probe" / tm2.PROBE_NAME / "probe.jsonl"
    realf = src_ml / "outputs/sllm/probe" / tm2.REALF_NAME
    load_inputs(probe, realf, spec)
    check_adapter(src_ml / RUNS_DIR, cfg.revision)
    load_prev(src_ml / RUNS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    files = bundle_files(src_ml)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script())
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- transformers 단계 (GPU) ---------------------------------------------------------


def token_rows(tokenizer: Any, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """모든 단계가 그대로 쓰는 입력 토큰열(tt.prompt_ids: 기존과 같은 채팅 틀 · thinking 끔)."""
    rows = []
    for item in items:
        record = item["record"]
        ids = tt.prompt_ids(tokenizer, record)
        rows.append(
            {
                "key": item["key"],
                "set": item["set"],
                "id": item["id"],
                "task": record["task"],
                "prompt_ids": ids,
                "prompt_tokens": len(ids),
                "messages": record["messages"][:2],
            }
        )
    return rows


def first_token_timer() -> Any:
    """generate의 streamer 자리에 넣어 첫 새 토큰 시각만 적는다(출력에는 손대지 않는다)."""
    from transformers.generation.streamers import BaseStreamer

    class Timer(BaseStreamer):
        def __init__(self) -> None:
            self.calls = 0
            self.first: float | None = None

        def put(self, value: Any) -> None:
            self.calls += 1
            if self.calls == 2 and self.first is None:  # 첫 호출은 입력 토큰열
                self.first = time.perf_counter()

        def end(self) -> None:
            pass

    return Timer()


def generate_hf(model: Any, tokenizer: Any, row: dict[str, Any], eos: set[int]) -> dict[str, Any]:
    """tt.generate_one과 같은 greedy 생성. 첫 토큰 시간 · 토큰 ID를 더 남긴다."""
    import torch

    ids = row["prompt_ids"]
    input_ids = torch.tensor([ids], dtype=torch.long, device=model.device)
    timer = first_token_timer()
    start = time.perf_counter()
    with torch.no_grad():
        output = model.generate(
            input_ids=input_ids,
            attention_mask=torch.ones_like(input_ids),
            max_new_tokens=vb.MAX_NEW_TOKENS,
            do_sample=False,
            streamer=timer,
        )
    total = time.perf_counter() - start
    new_tokens = output[0][len(ids) :].tolist()
    return {
        "token_ids": new_tokens,
        "text": tokenizer.decode(new_tokens, skip_special_tokens=True).strip(),
        "finish_reason": tt.finish_reason(new_tokens, eos, vb.MAX_NEW_TOKENS),
        "new_tokens": len(new_tokens),
        "ttft_sec": round(timer.first - start, 4) if timer.first else None,
        "total_sec": round(total, 4),
    }


def solve(stage: str, model: Any, tokenizer: Any, rows: list[dict], eos: set[int], run_dir: Path):
    path = run_dir / f"hf_{stage}.jsonl"
    for row in rows:
        base = {"stage": stage, "key": row["key"], "set": row["set"], "id": row["id"]}
        try:
            out = generate_hf(model, tokenizer, row, eos)
        except Exception as exc:
            vb.append_jsonl(path, {**base, "error": f"{type(exc).__name__}: {exc}"[:500]})
            raise
        vb.append_jsonl(path, {**base, **out})
        print(f"  {stage} {row['key']}: {out['finish_reason']} {out['new_tokens']}토큰")


def adapter_dtypes(model: Any) -> list[str]:
    return sorted(
        {str(p.dtype).removeprefix("torch.") for n, p in model.named_parameters() if "lora_" in n}
    )


def free() -> None:
    """호출한 쪽에서 del로 참조를 지운 뒤 부른다."""
    import torch

    gc.collect()
    torch.cuda.empty_cache()


def load_bf16(cfg: Any, path: str, revision: str | None) -> Any:
    import torch
    from transformers import AutoModelForCausalLM

    return AutoModelForCausalLM.from_pretrained(
        path, revision=revision, dtype=torch.bfloat16, device_map={"": 0}
    )


def run_hf(cfg, rows, adapter_dir: Path, run_dir: Path, log, summary) -> None:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다")
    stages: dict[str, Any] = {}
    summary["stages"] = stages
    expected = rf._expected(adapter_dir)
    dtype = tt.resolve_dtype(cfg.compute_dtype)

    def measure(stage: str, load, gen):
        info: dict[str, Any] = {**STAGES[stage]}
        stages[stage] = info
        torch.cuda.reset_peak_memory_stats()
        with vb.GpuWatch() as watch:
            start = time.perf_counter()
            model, tokenizer, extra = load()
            info["load_sec"] = round(time.perf_counter() - start, 2)
            info |= extra
            info["use_cache"] = bool(getattr(model.config, "use_cache", None))
            gen(model, tokenizer)
        info["torch_max_allocated_gib"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        info["memory"] = watch.result()
        info["ok"] = True
        tt.write_json(run_dir / "hf_summary.json", summary)
        return model, tokenizer

    print("[A] transformers · 4bit · 어댑터 따로(기존 답 재현 확인)")

    def load_a():
        tokenizer, base = tt.load_base(cfg, dtype)
        base.eval()
        tuned = tm._attach(base, adapter_dir, LORA_NAME, expected, summary, log)
        return (
            tuned,
            tokenizer,
            {
                "quantization": "load_in_4bit · nf4 · double quant",
                "compute_dtype": str(dtype).removeprefix("torch."),
                "adapter_dtypes": adapter_dtypes(tuned),
            },
        )

    eos_holder: dict[str, set[int]] = {}

    def gen(stage):
        def _gen(model, tokenizer):
            eos = eos_holder.setdefault("eos", eos_ids(model, tokenizer))
            solve(stage, model, tokenizer, rows, eos, run_dir)

        return _gen

    model, tokenizer = measure("A", load_a, gen("A"))
    summary["generation_config"] = rf.generation_config(model, vb.MAX_NEW_TOKENS)
    del model
    free()

    print("[B] transformers · bf16 · 어댑터 따로")

    def load_b():
        base = load_bf16(cfg, cfg.model, cfg.revision)
        base.eval()
        tuned = tm._attach(base, adapter_dir, LORA_NAME, expected, summary, log)
        return tuned, tokenizer, {"adapter_dtypes": adapter_dtypes(tuned)}

    model, _ = measure("B", load_b, gen("B"))

    print("[C] 어댑터 합치기(safe_merge) → 저장 → 다시 읽어 생성")
    start = time.perf_counter()
    merged = model.merge_and_unload(safe_merge=True)
    merge_sec = time.perf_counter() - start
    start = time.perf_counter()
    MERGED_DIR.mkdir(parents=True, exist_ok=True)
    merged.save_pretrained(MERGED_DIR, safe_serialization=True)
    tokenizer.save_pretrained(MERGED_DIR)
    save_sec = time.perf_counter() - start
    del merged, model
    free()

    def load_c():
        reloaded = load_bf16(cfg, str(MERGED_DIR), None)
        reloaded.eval()
        return (
            reloaded,
            tokenizer,
            {
                "merge_sec": round(merge_sec, 2),
                "save_sec": round(save_sec, 2),
                "merged_dir": str(MERGED_DIR),
                "merged_dtype": str(reloaded.dtype).removeprefix("torch."),
            },
        )

    model, _ = measure("C", load_c, gen("C"))
    del model
    free()
    summary["eos_ids"] = sorted(eos_holder.get("eos", set()))


def download(args: argparse.Namespace) -> int:
    from huggingface_hub import snapshot_download

    cfg, _spec = tm2.load_config(args.config)
    start = time.perf_counter()
    path = snapshot_download(cfg.model, revision=cfg.revision)
    sec = round(time.perf_counter() - start, 1)
    vb.write_json(
        args.run_dir / "download.json",
        {"model": cfg.model, "revision": cfg.revision, "sec": sec, "path": path},
    )
    print(f"  내려받기 {sec}초 (이미 있으면 짧다)")
    return 0


def run(args: argparse.Namespace) -> int:
    cfg, spec = tm2.load_config(args.config)
    run_dir: Path = args.run_dir
    run_dir.mkdir(parents=True, exist_ok=True)
    log = tt.RunLog(run_dir / "hf_log.jsonl")
    summary: dict[str, Any] = {"version": VERSION, "mode": args.mode, "checks": {}}
    started = time.perf_counter()
    try:
        detail = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬)"
        tt.set_check(summary, log, "bundle", True, detail)
        items = load_inputs(args.probe, args.realf, spec)
        chosen = pick(items, args.mode)
        adapter = check_adapter(args.runs, cfg.revision)
        tt.set_check(summary, log, "adapter", True, adapter)
        load_prev(args.runs)
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(cfg.model, revision=cfg.revision)
        template = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
        if template != adapter["chat_template_sha256"]:
            raise CompareError("토크나이저 채팅 템플릿이 어댑터 학습 때와 다릅니다")
        from transformers import GenerationConfig

        gen_cfg = GenerationConfig.from_pretrained(cfg.model, revision=cfg.revision)
        eos_first = sorted(eos_ids(SimpleNamespace(generation_config=gen_cfg), tokenizer))
        rows = token_rows(tokenizer, chosen)
        for row in rows:
            vb.append_jsonl(run_dir / vb.TOKENS_FILE, row)
        info = {
            "version": VERSION,
            "mode": args.mode,
            "model": cfg.model,
            "revision": cfg.revision,
            "keys": [r["key"] for r in rows],
            "chat_template_sha256": template,
            "tokens_sha256": tt.sha256_file(run_dir / vb.TOKENS_FILE),
            "adapter": adapter,
            "stages": STAGES,
            "pairs": PAIRS,
            "prev": {
                s: {"file": n, "sha256": h, "model": PREV_MODEL} for s, (n, h) in PREV.items()
            },
            "packages": tt.package_versions(),
            "created_at": datetime.now(UTC).isoformat(),
            "eos_ids": eos_first,
        }
        vb.write_json(run_dir / vb.RUN_INFO, info)
        run_hf(cfg, rows, Path(adapter["path"]), run_dir, log, summary)
        ok = summary["eos_ids"] == eos_first
        tt.set_check(
            summary, log, "eos_same", ok, {"config": eos_first, "model": summary["eos_ids"]}
        )
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "hf_summary.json", summary)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{VERSION} 업로드 zip · transformers 단계")
    sub = parser.add_subparsers(dest="cmd", required=True)
    z = sub.add_parser("bundle", help="업로드 zip(어댑터 1개 포함)")
    z.add_argument("--src", type=Path, required=True, help="입력이 있는 ml 폴더")
    z.add_argument("--out", type=Path, default=Path("outputs/sllm/vllm_bundle"))
    d = sub.add_parser("download", help="모델 내려받기(시간 기록)")
    d.add_argument("--run-dir", type=Path, required=True)
    d.add_argument("--config", type=Path, default=tm2.CONFIG)
    h = sub.add_parser("hf", help="A · B · C (pod)")
    h.add_argument("--mode", choices=("smoke", "full"), required=True)
    h.add_argument("--run-dir", type=Path, required=True)
    h.add_argument("--config", type=Path, default=tm2.CONFIG)
    h.add_argument(
        "--probe", type=Path, default=Path("outputs/sllm/probe") / tm2.PROBE_NAME / "probe.jsonl"
    )
    h.add_argument("--realf", type=Path, default=Path("outputs/sllm/probe") / tm2.REALF_NAME)
    h.add_argument("--runs", type=Path, default=RUNS_DIR)
    h.add_argument("--bundle-files", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.cmd == "bundle":
        path = make_bundle(args.src, args.out)
        print(f"업로드 zip: {path} · sha256 {tt.sha256_file(path)}")
        return 0
    if args.cmd == "download":
        return download(args)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
