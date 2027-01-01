"""4B 3차 본 학습 main-v0.3 (1/1 사용자 요청). 설정은 main-v0.2와 똑같고 데이터만 synth-v0.3.

RunPod 실행 (업로드 zip을 푼 폴더에서):
    bash run_main_v03.sh

업로드 zip 만들기 (로컬, GPU 없음, 이 ml 폴더에서):
    python -m sllm.train_main_v03 bundle \
        --data ../../sllm-train-data-v03/ml/outputs/sllm/train_data/\
synth-v0.3_full_r7_prompt-v5_seed42 \
        --probe-dir ../../sllm-train-data-v02/ml/outputs/sllm/probe/probe-v0.2 \
        --realf ../../sllm-train-data-v02/ml/outputs/sllm/probe/probe-v0.2-realF \
        --diag outputs/sllm/probe/evidence-v3-diag3 \
        --out outputs/sllm/main_v03_bundle

main-v0.2와 같은 것:
- 학습 설정 · 저장 스텝(270 · 540) · 저장 텐서 대조 · 학습 표본 10건 손실 · 생성 설정(greedy ·
  thinking off · 최대 512토큰 · 복구 없음). settings · checkpoints가 main-v0.2와 다르면 멈춘다.
- 원본 베이스 + 새 LoRA 초기화에서 시작한다(2차 어댑터에서 이어 학습하지 않는다).
- 학습 전 대조: F번호 판 15건을 학습 전 모델로 다시 풀어 기존 실행과 글자 일치를 본다.

main-v0.2와 다른 것:
- 데이터: synth-v0.3 학습 1,080건(train.jsonl만 해시 고정으로 연다. test.jsonl은 열지 않고 zip에도
  넣지 않는다).
- 평가: 1 · 2 epoch 어댑터마다 probe-v0.2 60건 · 실제 근거 15건 + evidence-v3-diag3 36건.
  diag3 기대 답은 2차 1 epoch를 잴 때와 같은 확정본(해시 고정). 학습 전 diag3 칸은 다시 만들지 않고
  1/1 diag3 실행(base · v2_ep1)의 답과 나란히 본다.

지키는 것:
- 중간에 멈추면 이어서 하지 않는다. 처음부터 다시 실행한다.
- 어댑터는 3차 학습 결과다. 서비스 연결 전이고 모델 선택에 쓰지 않는다.
- probe · 실제 근거 15건 · diag3은 노출된 진단 세트다(diag3 카드는 3차 설계에 썼다).
  독립 평가가 아니다.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import random
import time
import zipfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import real_c_rerun as rc
from sllm import real_d_diag as rd
from sllm import real_f_rerun as rf
from sllm import train_data as td
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt

MAIN_VERSION = "main-v0.3"
CONFIG = Path(__file__).parent / "trial_configs" / "main-v0.3_4b_2ep.json"
V02_CONFIG = tm2.CONFIG
CHECKPOINTS = tm.CHECKPOINTS
CKPT_LABEL = tm.CKPT_LABEL
STATES = tm2.STATES
MAIN_NOTE_FILE = "MAIN_V03_NOTE.txt"
MAIN_NOTE = (
    "4B 3차 본 학습(main-v0.3, synth-v0.3) 어댑터다. 서비스 연결 전이고 모델 선택에 쓰지 않는다.\n"
)
PROBE_SAMPLES = tm2.PROBE_SAMPLES
REALF_SAMPLES = tm2.REALF_SAMPLES
BASE_CONTROL = tm2.BASE_CONTROL
DIAG3_SAMPLES = "diag3_samples.jsonl"
DIAG3_RECORDS = "diag.jsonl"
START_NOTE = "원본 베이스(4bit) + 새 LoRA 초기화에서 시작. 2차 어댑터에서 이어 학습하지 않는다."
PROBE_N, REALF_N, DIAG3_N = 60, 15, 36
REQUIRED_CHECKS = (*tm2.REQUIRED_CHECKS, "diag3")
CODE_FILES = (
    "train_main_v03.py",
    *tm2.CODE_FILES,
    "dev2_adapter.py",
    "real_d_diag.py",
    "real_d_diag2.py",
    "real_d_diag3.py",
    "evidence_card.py",
    "evidence_checks_v2.py",
)
BUNDLE_NAME = "main_v03_bundle.zip"
SCRIPT_NAME = "run_main_v03.sh"
FORBIDDEN = ("test.jsonl", "mapping.json", "expected.md")
RUNS_OUT = "outputs/sllm/main_runs"


# --- 설정 · 입력 (GPU 없음) --------------------------------------------------------


def load_config(path: Path = CONFIG) -> tuple[tt.TrialConfig, dict[str, Any]]:
    """main-v0.3 설정. settings · checkpoints · probe · realF가 main-v0.2와 다르면 멈춘다."""
    cfg, spec = tm.load_config(path)
    v02 = json.loads(V02_CONFIG.read_text(encoding="utf-8"))
    if spec["settings"] != v02["settings"] or spec["checkpoints"] != v02["checkpoints"]:
        raise ValueError("main-v0.3 학습 설정이 main-v0.2와 다릅니다(데이터만 바꿔야 합니다)")
    for key in ("probe_sha256", "realf_sha256", "realf_version", "realf_variant"):
        if spec[key] != v02[key]:
            raise ValueError(f"{key}가 main-v0.2와 다릅니다")
    if spec["version"] != MAIN_VERSION:
        raise ValueError(f"설정 version이 {MAIN_VERSION}이 아닙니다")
    return cfg, spec


def load_diag3(diag_dir: Path, spec: dict[str, Any]) -> list[dict[str, Any]]:
    """diag3 36건. 설정 해시 · manifest 해시 · 확정 기대 답 해시가 모두 맞아야 한다."""
    manifest = json.loads((diag_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != spec["diag3_version"]:
        raise ValueError(f"diag3 버전이 {spec['diag3_version']}이 아닙니다")
    if manifest.get("files_sha256", {}).get(DIAG3_RECORDS) != spec["diag3_sha256"]:
        raise ValueError("diag3 manifest의 문항 해시가 설정과 다릅니다")
    source = manifest.get("source", {})
    if source.get("expected_sha256") != spec["diag3_expected_sha256"]:
        raise ValueError("diag3 문항을 만든 기대 답이 2차 1 epoch 때와 다릅니다")
    if source.get("expected_status") != rd.CONFIRMED:
        raise ValueError("diag3 문항이 확정 기대 답으로 만들어지지 않았습니다")
    records = tt.load_probe(diag_dir / DIAG3_RECORDS, spec["diag3_sha256"])
    if [r["id"] for r in records] != manifest["ids"] or len(records) != DIAG3_N:
        raise ValueError("diag3 문항 순서 · 수가 manifest와 다릅니다")
    return records


# --- 업로드 zip (GPU 없음) ---------------------------------------------------------


def run_command(data_name: str, probe_name: str, realf_name: str, diag_name: str) -> str:
    return (
        f"python -m sllm.train_main_v03 run --config sllm/trial_configs/{CONFIG.name} \\\n"
        f"  --data outputs/sllm/train_data/{data_name} \\\n"
        f"  --probe outputs/sllm/probe/{probe_name}/probe.jsonl \\\n"
        f"  --realf outputs/sllm/probe/{realf_name} \\\n"
        f"  --diag outputs/sllm/probe/{diag_name} \\\n"
        "  --bundle-files ../BUNDLE_FILES.json \\\n"
        f"  --out {RUNS_OUT}\n"
    )


def run_script(data_name: str, probe_name: str, realf_name: str, diag_name: str) -> str:
    """main-v0.1 · v0.2와 같은 설치 · 사전 점검 뒤 main-v0.3 실행."""
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    new = (
        "# main-v0.3 한 번에 실행: 설치 → 사전 점검 → 학습(synth-v0.3) → 1 · 2 epoch × "
        "(probe 60 + 실제 근거 15 + diag3 36) → 결과 zip → /workspace/RESULT_…zip"
    )
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    return (
        head.replace(old, new)
        + run_command(data_name, probe_name, realf_name, diag_name)
        + f"ls -la {RUNS_OUT}\n"
        + 'echo "다음: RESULT 파일 받기 → 다운로드 폴더 확인 → terminate"\n'
    )


def bundle_files(
    data_dir: Path, probe_dir: Path, realf_dir: Path, diag_dir: Path
) -> list[tuple[Path, str]]:
    """(로컬 경로, zip 안 경로). 코드 · 설정 3개 · 학습 파일 · probe · f_keep · diag3 문항.

    test.jsonl · mapping.json · 기대 답(expected.md)은 넣지 않는다.
    """
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    for cfg_path in (tm2.V01_CONFIG, V02_CONFIG, CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    for name in ("train.jsonl", "manifest.json"):
        files.append((data_dir / name, f"ml/outputs/sllm/train_data/{data_dir.name}/{name}"))
    for folder, names in (
        (probe_dir, ("probe.jsonl", "manifest.json")),
        (realf_dir, (tm2.REALF_FILE, "manifest.json")),
        (diag_dir, (DIAG3_RECORDS, "manifest.json")),
    ):
        for name in names:
            files.append((folder / name, f"ml/outputs/sllm/probe/{folder.name}/{name}"))
    if any(Path(arc).name in FORBIDDEN for _p, arc in files):
        raise ValueError(
            "업로드 zip에 test.jsonl · mapping.json · expected.md가 들어가면 안 됩니다"
        )
    return files


def make_bundle(
    data_dir: Path, probe_dir: Path, realf_dir: Path, diag_dir: Path, out_dir: Path
) -> Path:
    """해시를 먼저 확인하고(train · probe · f_keep · diag3) 업로드 zip 하나를 만든다."""
    _cfg, spec = load_config()
    tt.verify_data(data_dir, spec["expected_sha256"], spec["data_version"])
    tt.load_probe(probe_dir / "probe.jsonl", spec["probe_sha256"])
    tm2.load_realf(realf_dir, spec)
    load_diag3(diag_dir, spec)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    if path.exists():
        raise FileExistsError(f"{path}가 이미 있습니다. 덮어쓰지 않습니다.")
    files = bundle_files(data_dir, probe_dir, realf_dir, diag_dir)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(
            SCRIPT_NAME, run_script(data_dir.name, probe_dir.name, realf_dir.name, diag_dir.name)
        )
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 학습 · 평가 (GPU) -------------------------------------------------------------


class CheckpointSaver(tm.CheckpointSaver):
    """main-v0.2와 같은 저장 · 대조. 어댑터 폴더에 넣는 메모만 main-v0.3용이다."""

    def save(self, updates: int, label: str) -> Path:
        out = super().save(updates, label)
        (out / tm.MAIN_NOTE_FILE).unlink(missing_ok=True)
        (out / MAIN_NOTE_FILE).write_text(MAIN_NOTE, encoding="utf-8")
        return out


def expected_counts(n_probe: int, n_realf: int, n_diag: int) -> dict[str, int]:
    want = {
        f"{s}/{k}": n
        for s in STATES
        for k, n in (("probe", n_probe), ("realF", n_realf), ("diag3", n_diag))
    }
    want["base/realF"] = n_realf
    return want


def run_main(cfg, spec, data_info, records, run_dir, log, summary) -> None:
    """main-v0.2 run_main과 같은 순서(학습 → 어댑터마다 생성). 생성 묶음에 diag3을 더한다."""
    import torch

    train_records = records["train"]
    probe_records, realf_records, diag_records = (
        records["probe"],
        records["realf"],
        records["diag3"],
    )
    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다")
    device = torch.device("cuda")
    dtype = tt.resolve_dtype(cfg.compute_dtype)
    memory: dict[str, Any] = {}
    summary["memory"] = memory
    tt.set_check(summary, log, "data", True, data_info["sha256"])
    versions = tt.package_versions()
    sample_records = tm.pick_train_sample(train_records)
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
            f"{cfg.max_new_tokens} · 복구 없음(main-v0.2와 같음)",
        },
        "same_as_v02": "settings · checkpoints · 생성 설정은 main-v0.2와 같다. "
        "데이터만 synth-v0.3.",
        "start": START_NOTE,
        "resume": "지원하지 않는다. 멈추면 처음부터 다시 실행한다.",
        "data": data_info,
        "probe": {"version": spec["probe_version"], "sha256": spec["probe_sha256"],
                  "items": len(probe_records)},
        "realf": {"version": spec["realf_version"], "variant": spec["realf_variant"],
                  "sha256": spec["realf_sha256"], "items": len(realf_records)},
        "diag3": {"version": spec["diag3_version"], "sha256": spec["diag3_sha256"],
                  "expected_sha256": spec["diag3_expected_sha256"], "items": len(diag_records)},
        "train_sample_ids": [r["id"] for r in sample_records],
        "packages": versions,
        "packages_pinned": tt.PINNED_PACKAGES,
        "packages_mismatch": tt.pin_mismatch(versions),
        "gpu": {"name": torch.cuda.get_device_name(0), "cuda": torch.version.cuda},
        "code_sha256": {n: tt.sha256_file(td.CODE_DIR / n) for n in CODE_FILES},
        "created_at": datetime.now(UTC).isoformat(),
    }  # fmt: skip
    tt.write_json(run_dir / "config.json", config)
    random.seed(cfg.seed)
    torch.manual_seed(cfg.seed)
    torch.cuda.manual_seed_all(cfg.seed)

    print("[1/5] 베이스 모델 불러오기 (4bit)")
    tokenizer, model = tt.load_base(cfg, dtype)
    memory["base_loaded"] = tt.cuda_memory()
    template_sha = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
    if template_sha != data_info["chat_template_sha256"]:
        raise ValueError("토크나이저 채팅 템플릿이 synth-v0.3을 만들 때와 다릅니다")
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
    summary["train_tokens"] = tm2.token_stats(feats)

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
    summary["training"] = tm.read_progress(result, cfg, len(feats))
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

    print("[4/5] 학습 전 대조 15건 → 1 epoch → 2 epoch (probe 60 + F번호 15 + diag3 36)")
    counts: dict[str, int] = {}
    groups = (
        ("probe", probe_records, PROBE_SAMPLES),
        ("realF", realf_records, REALF_SAMPLES),
        ("diag3", diag_records, DIAG3_SAMPLES),
    )
    for step in CHECKPOINTS:
        label = CKPT_LABEL[step]
        _, base = tt.load_base(cfg, dtype)
        base.eval()
        if step == CHECKPOINTS[0]:
            summary["generation_config"] = rf.generation_config(base, cfg.max_new_tokens)
            counts["base/realF"] = len(
                tm.generate_all(
                    base, tokenizer, realf_records, cfg, device, "base", run_dir / BASE_CONTROL, log
                )
            )
        tuned = tm._attach(base, saved[step], label, snapshots[step], summary, log)
        for kind, recs, name in groups:
            rows = tm.generate_all(tuned, tokenizer, recs, cfg, device, label, run_dir / name, log)
            counts[f"{label}/{kind}"] = len(rows)
        del tuned, base
        gc.collect()
        torch.cuda.empty_cache()
    memory["generated"] = tt.cuda_memory()
    want = expected_counts(len(probe_records), len(realf_records), len(diag_records))
    tt.set_check(summary, log, "generated", counts == want, counts)


def passed(summary: dict[str, Any]) -> bool:
    checks = summary.get("checks", {})
    return "error" not in summary and all(
        checks.get(name, {}).get("ok") is True for name in REQUIRED_CHECKS
    )


def run(args: argparse.Namespace) -> int:
    cfg, spec = load_config(args.config)
    bundle = tm2.verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬 실행)"
    data_info = tt.verify_data(args.data, spec["expected_sha256"], spec["data_version"])
    records = {
        "probe": tt.load_probe(args.probe, spec["probe_sha256"]),
        "realf": tm2.load_realf(args.realf, spec),
        "diag3": load_diag3(args.diag, spec),
        "train": tt.read_jsonl(args.data / "train.jsonl"),
    }
    run_dir = Path(args.out) / tt.run_name(cfg, MAIN_VERSION, spec["data_label"])
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    started = time.perf_counter()
    summary: dict[str, Any] = {"main_version": MAIN_VERSION, "run_dir": str(run_dir),
                               "checks": {}}  # fmt: skip
    tt.set_check(summary, log, "bundle", True, bundle)
    tt.set_check(summary, log, "probe", len(records["probe"]) == PROBE_N, len(records["probe"]))
    tt.set_check(summary, log, "realf", len(records["realf"]) == REALF_N, len(records["realf"]))
    tt.set_check(summary, log, "diag3", len(records["diag3"]) == DIAG3_N, len(records["diag3"]))
    try:
        run_main(cfg, spec, data_info, records, run_dir, log, summary)
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        summary["passed"] = passed(summary)
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = tm.zip_run(run_dir)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
        copied = rc.copy_result(archive)
        if copied:
            print(f"★ 내려받을 결과 파일: {copied}")
            print("다음: RESULT 파일 받기 → 다운로드 폴더 확인 → terminate")
    return 0 if summary["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="4B 3차 본 학습 main-v0.3")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="학습 · 1 · 2 epoch 생성 · 결과 zip (GPU)")
    p_run.add_argument("--config", type=Path, default=CONFIG)
    p_run.add_argument("--data", type=Path, required=True, help="synth-v0.3 폴더(train.jsonl만)")
    p_run.add_argument("--probe", type=Path, required=True, help="probe-v0.2 probe.jsonl")
    p_run.add_argument("--realf", type=Path, required=True, help="probe-v0.2-realF 폴더")
    p_run.add_argument("--diag", type=Path, required=True, help="evidence-v3-diag3 문항 폴더")
    p_run.add_argument("--bundle-files", type=Path)
    p_run.add_argument("--out", type=Path, default=Path(RUNS_OUT))
    p_bundle = sub.add_parser("bundle", help="RunPod 업로드 zip (GPU 없음)")
    p_bundle.add_argument("--data", type=Path, required=True)
    p_bundle.add_argument("--probe-dir", type=Path, required=True)
    p_bundle.add_argument("--realf", type=Path, required=True)
    p_bundle.add_argument("--diag", type=Path, required=True)
    p_bundle.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "bundle":
        print(make_bundle(args.data, args.probe_dir, args.realf, args.diag, args.out))
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
