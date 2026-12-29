"""4B 1차 본 학습 main-v0.1 (12/29 사용자 요청). diag-v0.1(train_trial.py) 코드를 바탕으로 한다.

RunPod 실행 (업로드 zip을 푼 폴더에서):
    bash run_main.sh

직접 실행 (ml 폴더에서, GPU 필요):
    python -m sllm.train_main run --config sllm/trial_configs/main-v0.1_4b_2ep.json \
        --data outputs/sllm/train_data/synth-v0.2_full_r3_prompt-v5_seed42 \
        --probe outputs/sllm/probe/probe-v0.2/probe.jsonl --out outputs/sllm/main_runs

업로드 zip 만들기 (로컬, GPU 없음):
    python -m sllm.train_main bundle --data <r3 폴더> --probe-dir <probe-v0.2 폴더> --out <폴더>

설정 (어제 diag-v0.1과 다른 것):
- 데이터 synth-v0.2 r3 학습 1,080건(prompt-v5). train.jsonl만 해시 고정으로 연다. test.jsonl은
  열지 않고 업로드 zip에도 넣지 않는다.
- 540스텝(2 epoch, 유효 배치 4 = 2×2), lr 1e-4, 워밍업 27스텝 뒤 cosine, 최대 길이 2,048.
- 270스텝 · 540스텝에서 어댑터를 저장한다(train_steps의 on_update. 옵티마이저 · 스케줄은 끊기지
  않는다). 저장 직후 저장 파일과 학습 중 LoRA 텐서가 같은지 확인한다.
- 학습 손실은 스텝마다 log.jsonl에, 10스텝 평균은 보고서에 남긴다. '학습 표본 손실'은 학습 데이터
  고정 10건의 손실이다(검증 세트가 없어 검증 손실이 아니다).
- 성공 업데이트 · 시도 · 실제로 읽은 문항 수를 따로 남긴다(fp16에서 건너뛴 시도가 있으면 2 epoch
  보다 더 읽는다).

평가 (Codex S40 ⑦):
- 학습이 끝난 뒤 새 4bit 베이스로 probe-v0.2 60건을 푼다(base). 같은 베이스에 1 epoch 어댑터를 붙여
  다시 60건(ep1). 메모리를 비우고 새 베이스에 2 epoch 어댑터를 붙여 60건(ep2). 붙일 때마다 저장
  텐서와 같은지 확인하고 eval()과 활성 어댑터 이름을 기록한다.
- 생성은 세 시점 모두 greedy · thinking off · 최대 512토큰, 복구 없음. 실패 · 잘림도 그대로 남긴다.
- 끝나면 main_report로 비교표를 만들고 결과 폴더를 zip 하나로 묶는다.

지키는 것:
- 중간에 멈추면 이어서 하지 않는다. 처음부터 다시 실행한다(optimizer · scaler · RNG · 배치 위치를
  저장하지 않는다).
- 어댑터는 1차 학습 결과다. 서비스 연결 전이고 모델 선택에 쓰지 않는다.
- probe-v0.2는 노출된 진단 세트다. 결과를 독립 평가로 쓰지 않는다.
- 같은 seed라도 장비 · 버전이 다르면 같은 결과를 보장하지 않는다.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import random
import shutil
import time
import zipfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import train_data as td
from sllm import train_trial as tt
from sllm.schema import UNDERSTAND

MAIN_VERSION = "main-v0.1"
CONFIG = Path(__file__).parent / "trial_configs" / "main-v0.1_4b_2ep.json"
CHECKPOINTS = (270, 540)
CKPT_LABEL = {270: "ep1", 540: "ep2"}
STATES = ("base", "ep1", "ep2")
# 학습 표본 손실용 고정 10건: task마다 이만큼, id의 sha256 순서로 고른다
SAMPLE_PLAN = {
    UNDERSTAND: 4,
    "ingredient_consult": 2,
    "combination_explain": 2,
    "experiment_note": 2,
}
MAIN_NOTE_FILE = "MAIN_V01_NOTE.txt"
MAIN_NOTE = "4B 1차 본 학습(main-v0.1) 어댑터다. 서비스 연결 전이고 모델 선택에 쓰지 않는다.\n"
REQUIRED_CHECKS = (
    "data",
    "probe",
    "labels",
    "lora_only",
    "updates",
    "losses_finite",
    "lora_changed",
    "adapter_saved_ep1",
    "adapter_saved_ep2",
    "adapter_reloaded_ep1",
    "adapter_reloaded_ep2",
    "generated",
)
CODE_FILES = (
    "train_main.py",
    "main_report.py",
    "train_trial.py",
    "train_data.py",
    "train_data_v2.py",
    "probe_set_v2.py",
    "gold_checks_v2.py",
    "probe_report.py",
    "schema.py",
    "prompts.py",
    "generate.py",
    "backends.py",
)
R3_NAME = "synth-v0.2_full_r3_prompt-v5_seed42"
PROBE_NAME = "probe-v0.2"
BUNDLE_NAME = "main_v01_bundle.zip"


# --- 설정 · 데이터 (GPU 없음) ------------------------------------------------------


def load_config(path: Path = CONFIG) -> tuple[tt.TrialConfig, dict[str, Any]]:
    cfg, spec = tt.load_spec(path)
    cfg.check()
    if tuple(spec.get("checkpoints", ())) != CHECKPOINTS:
        raise ValueError(f"checkpoints는 {list(CHECKPOINTS)}여야 합니다")
    if cfg.steps != CHECKPOINTS[-1]:
        raise ValueError("steps는 마지막 저장 스텝과 같아야 합니다")
    return cfg, spec


def pick_train_sample(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """학습 표본 손실용 10건(task마다 정한 수, id의 sha256 순)."""
    order = sorted(records, key=lambda r: hashlib.sha256(r["id"].encode()).hexdigest())
    picked = []
    for task, k in SAMPLE_PLAN.items():
        chosen = [r for r in order if r["task"] == task][:k]
        if len(chosen) < k:
            raise ValueError(f"학습 데이터에 {task}가 {k}건보다 적습니다")
        picked += chosen
    return picked


def read_progress(result: dict[str, Any], cfg: tt.TrialConfig, n_train: int) -> dict[str, Any]:
    """성공 업데이트 · 시도 · 실제로 읽은 문항 수(Codex S40 ②)."""
    read = result["attempts"] * cfg.effective_batch
    return {
        "updates": result["updates"],
        "attempts": result["attempts"],
        "skipped": result["skipped"],
        "items_read": read,
        "epochs_read": round(read / n_train, 4),
        "note": "건너뛴 시도도 배치를 읽으므로 items_read가 updates × 유효 배치보다 클 수 있다.",
    }


class CheckpointSaver:
    """train_steps의 on_update. 정한 스텝에서 한 번씩 어댑터를 저장하고 저장 파일을 대조한다.

    저장 · 대조에 실패하면 기록하고 TrialAbort로 멈춘다.
    """

    def __init__(self, model, run_dir, config, summary, log, steps=CHECKPOINTS) -> None:
        self.model, self.run_dir, self.config = model, run_dir, config
        self.summary, self.log, self.steps = summary, log, tuple(steps)
        self.saved: dict[int, Path] = {}
        self.snapshots: dict[int, dict[str, Any]] = {}

    def __call__(self, updates: int) -> None:
        if updates not in self.steps:
            return
        if updates in self.saved:
            raise tt.TrialAbort(f"{updates}스텝 어댑터를 두 번 저장하려 했습니다")
        label = CKPT_LABEL.get(updates, f"step{updates}")
        try:
            self.saved[updates] = self.save(updates, label)
        except tt.TrialAbort:
            raise
        except Exception as exc:
            self.log.write({"event": "abort", "reason": f"{label} 저장 실패: {exc}"[:500]})
            raise tt.TrialAbort(f"{label} 어댑터 저장 실패") from exc

    def save(self, updates: int, label: str) -> Path:
        out = self.run_dir / f"adapter_{label}_step{updates}"
        print(f"  [{label}] 어댑터 저장: {out.name}")
        self.model.save_pretrained(out)
        tt.write_json(out / "main_config.json", self.config)
        (out / MAIN_NOTE_FILE).write_text(MAIN_NOTE, encoding="utf-8")
        state = {tt.lora_key(k): v for k, v in tt.lora_state(self.model).items()}
        self.snapshots[updates] = state
        saved = sorted(p.name for p in out.iterdir())
        ok = {"adapter_config.json", tt.ADAPTER_FILE} <= set(saved)
        detail: dict[str, Any] = {"files": saved, "dir": out.name}
        problems: list[str] = [] if ok else ["어댑터 파일이 없습니다"]
        if ok:
            from safetensors.torch import load_file

            file_state = {tt.lora_key(k): v for k, v in load_file(out / tt.ADAPTER_FILE).items()}
            info, problems = tt.compare_tensors(state, file_state)
            detail.update(info)
        tt.set_check(self.summary, self.log, f"adapter_saved_{label}", not problems,
                     {**detail, "problems": problems})  # fmt: skip
        if problems:
            raise tt.TrialAbort(f"{label} 저장 파일이 학습 텐서와 다릅니다: {problems[0]}")
        return out


# --- 업로드 zip (GPU 없음) ---------------------------------------------------------


# RunPod 기본 이미지(runpod/pytorch:2.4.0)는 부품이 오래돼 transformers 5.27과 맞지 않는다.
# torch · torchvision을 짝 맞춰 올리고 jinja2 · filelock을 올린다.
# kernels는 transformers 필수 의존이라 지우지 않고,
# USE_HUB_KERNELS=0으로 허브 커널 내려받기(429 대기 원인)만 끈다.
TORCH_PINS = {"torch": "2.6.0", "torchvision": "0.21.0"}
TORCH_INDEX = "https://download.pytorch.org/whl/cu124"
EXTRA_PINS = ('"jinja2>=3.1.6"', '"filelock>=4.0"')

PREFLIGHT = """python - <<'PY'
import torch, torchvision, jinja2, transformers
import transformers.models.qwen3.modeling_qwen3  # noqa: F401
from transformers import AutoTokenizer
assert torch.cuda.is_available(), "GPU가 안 보입니다"
tok = AutoTokenizer.from_pretrained("Qwen/Qwen3-4B")
tok.apply_chat_template([{"role": "user", "content": "확인"}], tokenize=False,
                        add_generation_prompt=True, enable_thinking=False)
print("사전 점검 통과", torch.__version__, torchvision.__version__,
      jinja2.__version__, transformers.__version__, torch.cuda.get_device_name(0))
PY
"""


def run_script(r3_name: str = R3_NAME, probe_name: str = PROBE_NAME) -> str:
    pins = " ".join(f"{k}=={v}" for k, v in tt.PINNED_PACKAGES.items())
    torch_pins = " ".join(f"{k}=={v}" for k, v in TORCH_PINS.items())
    extras = " ".join(EXTRA_PINS)
    return (
        "#!/usr/bin/env bash\n"
        "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")/ml"\n'
        "export USE_HUB_KERNELS=0 PYTHONUNBUFFERED=1\n"
        'if [ -d /workspace ]; then export HF_HOME="${HF_HOME:-/workspace/hf}"; fi\n'
        'echo "[설치 1/2] torch · torchvision"\n'
        f"pip install {torch_pins} --index-url {TORCH_INDEX}\n"
        'echo "[설치 2/2] transformers 등"\n'
        f"pip install {pins} {extras}\n"
        'echo "[사전 점검]"\n'
        f"{PREFLIGHT}"
        "python -m sllm.train_main run --config sllm/trial_configs/main-v0.1_4b_2ep.json \\\n"
        f"  --data outputs/sllm/train_data/{r3_name} \\\n"
        f"  --probe outputs/sllm/probe/{probe_name}/probe.jsonl \\\n"
        "  --out outputs/sllm/main_runs\n"
        "ls -la outputs/sllm/main_runs\n"
    )


def bundle_files(data_dir: Path, probe_dir: Path) -> list[tuple[Path, str]]:
    """(로컬 경로, zip 안 경로). 코드 · 설정 · r3 학습 파일 · probe. test.jsonl은 넣지 않는다."""
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    files.append((CONFIG, f"ml/sllm/trial_configs/{CONFIG.name}"))
    for name in ("train.jsonl", "manifest.json"):
        files.append((data_dir / name, f"ml/outputs/sllm/train_data/{data_dir.name}/{name}"))
    for name in ("probe.jsonl", "manifest.json"):
        files.append((probe_dir / name, f"ml/outputs/sllm/probe/{probe_dir.name}/{name}"))
    names = [arc for _p, arc in files]
    if any(Path(arc).name == "test.jsonl" for arc in names):
        raise ValueError("업로드 zip에 test.jsonl이 들어가면 안 됩니다")
    return files


def make_bundle(data_dir: Path, probe_dir: Path, out_dir: Path) -> Path:
    """해시를 먼저 확인하고(설정의 train · probe 해시) 업로드 zip 하나를 만든다."""
    _cfg, spec = load_config()
    if tt.sha256_file(data_dir / "train.jsonl") != spec["expected_sha256"]["train.jsonl"]:
        raise ValueError("train.jsonl이 설정의 해시와 다릅니다")
    if tt.sha256_file(probe_dir / "probe.jsonl") != spec["probe_sha256"]:
        raise ValueError("probe.jsonl이 설정의 해시와 다릅니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    files = bundle_files(data_dir, probe_dir)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr("run_main.sh", run_script(data_dir.name, probe_dir.name))
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


def zip_run(run_dir: Path) -> Path:
    """결과 폴더 전체(어댑터 2개 · 기록 · 보고서)를 zip 하나로."""
    return Path(shutil.make_archive(str(run_dir), "zip", run_dir.parent, run_dir.name))


# --- 학습 · 평가 (GPU) -------------------------------------------------------------


def generate_all(model, tokenizer, records, cfg, device, label, path, log) -> list[dict[str, Any]]:
    """문항마다 생성해 바로 기록한다. 채점은 main_report가 한다. 오류는 기록하고 멈춘다."""
    rows = []
    for record in records:
        try:
            out = tt.generate_one(model, tokenizer, record, cfg.max_new_tokens, device)
        except Exception as exc:
            error = {"model": label, "id": record["id"], "stage": "generate",
                     "error": f"{type(exc).__name__}: {exc}"[:500]}  # fmt: skip
            tt.append_jsonl(path, error)
            log.write({"event": "generate_error", **error})
            raise
        row = {"model": label, "id": record["id"], **out}
        tt.append_jsonl(path, row)
        rows.append(row)
        print(f"  {label} {record['id']} {record['behavior']}: {out['finish_reason']}")
    return rows


def _attach(base, adapter_dir: Path, label: str, expected, summary, log):
    from peft import PeftModel

    tuned = PeftModel.from_pretrained(base, adapter_dir, adapter_name=label)
    tuned.eval()
    state = {tt.lora_key(k.replace(f".{label}.", ".")): v for k, v in tt.lora_state(tuned).items()}
    detail, problems = tt.compare_tensors(expected, state)
    detail["active_adapter"] = str(getattr(tuned, "active_adapter", None))
    detail["training_mode"] = bool(tuned.training)
    tt.set_check(summary, log, f"adapter_reloaded_{label}", not problems,
                 {**detail, "problems": problems})  # fmt: skip
    if problems:
        raise ValueError(f"{label} 어댑터를 다시 붙인 텐서가 저장본과 다릅니다: {problems[0]}")
    return tuned


def run_main(cfg, spec, data_info, train_records, probe_records, run_dir, log, summary) -> None:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다")
    device = torch.device("cuda")
    dtype = tt.resolve_dtype(cfg.compute_dtype)
    memory: dict[str, Any] = {}
    summary["memory"] = memory
    tt.set_check(summary, log, "data", True, data_info["sha256"])
    versions = tt.package_versions()
    sample_records = pick_train_sample(train_records)
    config = {
        "main_version": MAIN_VERSION,
        "spec": spec,
        "settings": {
            **asdict(cfg),
            "effective_batch": cfg.effective_batch,
            "compute_dtype_resolved": str(dtype).removeprefix("torch."),
            "optimizer": "AdamW(weight_decay=0)",
            "scheduler": f"선형 워밍업 {cfg.warmup_steps}스텝 뒤 cosine으로 0까지",
            "loss": "정답 + EOS 토큰만(프롬프트 · 패딩은 -100), 업데이트 안에서 토큰 수 가중",
            "quantization": "4bit NF4 + double quant",
            "gradient_checkpointing": True,
            "lora_targets": list(tt.LORA_TARGETS),
            "checkpoints": list(CHECKPOINTS),
            "generation": "greedy · thinking off · max_new_tokens "
            f"{cfg.max_new_tokens} · 복구 없음(세 시점 같음)",
        },
        "resume": "지원하지 않는다. 멈추면 처음부터 다시 실행한다.",
        "data": data_info,
        "probe": {
            "version": spec["probe_version"],
            "sha256": spec["probe_sha256"],
            "items": len(probe_records),
        },  # fmt: skip
        "train_sample_ids": [r["id"] for r in sample_records],
        "packages": versions,
        "packages_pinned": tt.PINNED_PACKAGES,
        "packages_mismatch": tt.pin_mismatch(versions),
        "gpu": {"name": torch.cuda.get_device_name(0), "cuda": torch.version.cuda},
        "code_sha256": {n: tt.sha256_file(td.CODE_DIR / n) for n in CODE_FILES},
        "created_at": datetime.now(UTC).isoformat(),
    }
    tt.write_json(run_dir / "config.json", config)
    random.seed(cfg.seed)
    torch.manual_seed(cfg.seed)
    torch.cuda.manual_seed_all(cfg.seed)

    print("[1/5] 베이스 모델 불러오기 (4bit)")
    tokenizer, model = tt.load_base(cfg, dtype)
    memory["base_loaded"] = tt.cuda_memory()
    template_sha = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
    if template_sha != data_info["chat_template_sha256"]:
        raise ValueError("토크나이저 채팅 템플릿이 r3를 만들 때와 다릅니다")
    eos_id = tokenizer.eos_token_id
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else eos_id

    print("[2/5] 토큰열 · labels 검사")
    feats = tt.make_features(tokenizer, train_records)
    by_id = {f["id"]: f for f in feats}
    sample_feats = [by_id[r["id"]] for r in sample_records]
    plan = tt.plan_batches(len(feats), cfg.micro_batch, cfg.grad_accum, cfg.max_attempts, cfg.seed)
    problems = tt.check_features(feats, eos_id, cfg.max_len)
    for micro_batches in plan:
        for idx in micro_batches:
            problems += tt.check_batch(tt.collate([feats[i] for i in idx], pad_id))
    tt.set_check(summary, log, "labels", not problems, problems[:10] or {
        "features": len(feats), "max_len": cfg.max_len,
        "longest": max(len(f["input_ids"]) for f in feats),
    })  # fmt: skip
    if problems:
        raise ValueError(f"labels 검사 실패: {problems[0]}")

    model = tt.add_lora(model, cfg)
    named = [(n, p) for n, p in model.named_parameters() if p.requires_grad]
    layers = getattr(model.config, "num_hidden_layers", None)
    expected = 2 * len(tt.LORA_TARGETS) * layers if layers else None
    report, problems = tt.trainable_report([(n, p.numel(), str(p.dtype)) for n, p in named],
                                           expected)  # fmt: skip
    tt.set_check(summary, log, "lora_only", not problems, {**report, "problems": problems})
    if problems:
        raise ValueError(f"학습 파라미터 검사 실패: {problems[0]}")
    before = tt.snapshot(named)

    print(f"[3/5] 학습: {cfg.steps}스텝 · 유효 배치 {cfg.effective_batch} · {dtype}")
    saver = CheckpointSaver(model, run_dir, config, summary, log)
    result = tt.train_steps(
        model, [p for _, p in named], feats, plan, cfg, dtype=dtype, device=device,
        pad_id=pad_id, eval_features=sample_feats, log=log, on_update=saver,
    )  # fmt: skip
    summary["training"] = read_progress(result, cfg, len(feats))
    summary["training"]["train_sec"] = result["train_sec"]
    summary["losses"] = {
        "note": "학습 손실은 LoRA dropout이 켜진 값. 학습 표본 손실은 학습 데이터 10건(검증 아님).",
        "train": [e["train_loss"] for e in result["train"]],
        "train_sample": {e["update"]: e["eval_loss"] for e in result["eval"]},
    }
    ok_updates = result["updates"] == cfg.steps and set(saver.saved) == set(CHECKPOINTS)
    tt.set_check(summary, log, "updates", ok_updates, summary["training"])
    applied = [e for e in result["train"] if not e["skipped"]]
    values = summary["losses"]["train"] + [e["eval_loss"] for e in result["eval"]]
    values += [e["grad_norm"] for e in applied]
    tt.set_check(summary, log, "losses_finite", all(map(math.isfinite, values)), len(values))
    change, problems = tt.lora_change(before, tt.snapshot(named))
    tt.set_check(summary, log, "lora_changed", not problems, {**change, "problems": problems})
    memory["trained"] = tt.cuda_memory()
    snapshots, saved = saver.snapshots, saver.saved
    del model, named, before, saver
    gc.collect()
    torch.cuda.empty_cache()

    print("[4/5] probe-v0.2 60건: 학습 전 → 1 epoch → 2 epoch")
    samples = run_dir / "probe_samples.jsonl"
    counts = {}
    _, base = tt.load_base(cfg, dtype)
    base.eval()
    counts["base"] = len(generate_all(base, tokenizer, probe_records, cfg, device, "base",
                                      samples, log))  # fmt: skip
    tuned = _attach(base, saved[270], "ep1", snapshots[270], summary, log)
    counts["ep1"] = len(generate_all(tuned, tokenizer, probe_records, cfg, device, "ep1",
                                     samples, log))  # fmt: skip
    del tuned, base
    gc.collect()
    torch.cuda.empty_cache()
    _, base = tt.load_base(cfg, dtype)
    base.eval()
    tuned = _attach(base, saved[540], "ep2", snapshots[540], summary, log)
    counts["ep2"] = len(generate_all(tuned, tokenizer, probe_records, cfg, device, "ep2",
                                     samples, log))  # fmt: skip
    memory["generated"] = tt.cuda_memory()
    tt.set_check(summary, log, "generated", set(counts.values()) == {len(probe_records)}, counts)


def passed(summary: dict[str, Any]) -> bool:
    checks = summary.get("checks", {})
    return "error" not in summary and all(
        checks.get(name, {}).get("ok") is True for name in REQUIRED_CHECKS
    )


def run(args: argparse.Namespace) -> int:
    from sllm import main_report

    cfg, spec = load_config(args.config)
    data_info = tt.verify_data(args.data, spec["expected_sha256"], spec["data_version"])
    probe_records = tt.load_probe(args.probe, spec["probe_sha256"])
    train_records = tt.read_jsonl(args.data / "train.jsonl")
    run_dir = args.out / tt.run_name(cfg, MAIN_VERSION, spec["data_version"])
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    started = time.perf_counter()
    summary: dict[str, Any] = {"main_version": MAIN_VERSION, "run_dir": str(run_dir),
                               "checks": {}}  # fmt: skip
    tt.set_check(summary, log, "probe", len(probe_records) == 60, len(probe_records))
    try:
        run_main(cfg, spec, data_info, train_records, probe_records, run_dir, log, summary)
        main_report.write(run_dir, args.probe)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        summary["passed"] = passed(summary)
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = zip_run(run_dir)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
    return 0 if summary["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="4B 1차 본 학습 main-v0.1")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="학습 · 평가 · 보고 · 결과 zip (GPU)")
    p_run.add_argument("--config", type=Path, default=CONFIG)
    p_run.add_argument("--data", type=Path, required=True, help="r3 폴더(train.jsonl만 연다)")
    p_run.add_argument("--probe", type=Path, required=True, help="probe-v0.2 probe.jsonl")
    p_run.add_argument("--out", type=Path, default=Path("outputs/sllm/main_runs"))
    p_bundle = sub.add_parser("bundle", help="RunPod 업로드 zip (GPU 없음)")
    p_bundle.add_argument("--data", type=Path, required=True)
    p_bundle.add_argument("--probe-dir", type=Path, required=True)
    p_bundle.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "bundle":
        print(make_bundle(args.data, args.probe_dir, args.out))
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
