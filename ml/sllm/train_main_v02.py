"""4B 2차 본 학습 main-v0.2 (12/30 사용자 요청). 데이터만 r4로 바꾸고 나머지는 main-v0.1과 같다.

RunPod 실행 (업로드 zip을 푼 폴더에서):
    bash run_main_v02.sh

업로드 zip 만들기 (로컬, GPU 없음, ml 폴더에서):
    python -m sllm.train_main_v02 bundle \
        --data outputs/sllm/train_data/synth-v0.2_full_r4_prompt-v5_seed42 \
        --probe-dir outputs/sllm/probe/probe-v0.2 --realf outputs/sllm/probe/probe-v0.2-realF \
        --out outputs/sllm/main_v02_bundle

main-v0.1과 같은 것 (train_main의 함수를 그대로 쓴다):
- 학습 설정(main-v0.2_4b_2ep.json의 settings는 main-v0.1 설정과 글자까지 같다. 테스트로 확인)
- 270 · 540스텝 어댑터 저장과 저장 텐서 대조, 학습 표본 10건 손실, 읽은 문항 수 기록
- 설치 · 사전 점검 스크립트, 생성 설정(greedy · thinking off · 최대 512토큰 · 복구 없음)

main-v0.1과 다른 것:
- 데이터: synth-v0.2 r4 학습 1,080건(train.jsonl만 해시 고정으로 연다. test.jsonl은 열지 않고
  업로드 zip에도 넣지 않는다).
- 평가: 학습 뒤 1 epoch · 2 epoch 어댑터로만 생성한다. 문항은 probe-v0.2 60건(그대로)과 실제 근거
  15건 F번호 원래 순서 판(probe-v0.2-realF f_keep). 두 묶음은 문항 ID가 겹쳐 파일을 나눠 쓴다
  (probe_samples.jsonl · realF_keep_samples.jsonl).
- 학습 전 · 1차 칸은 다시 생성하지 않는다. main_report_v02가 main-v0.1 실행과 realF 실행의 답을
  해시 고정으로 읽는다(생성 설정이 같고, realF 재실행에서 긴 ID 15건이 세 시점 모두
  글자까지 같았다). 대신 학습 전 대조로 F번호 판 15건만 학습 전 모델로 다시 풀어
  realF 실행의 답과 글자 일치를 본다(base_control_realF_keep.jsonl). 모델 · 생성 설정 · 패키지 ·
  장비는 config.json · summary.json에 남기고 보고서에서 기존 실행과 나란히 비교한다.
- 2차도 원본 베이스 + 새 LoRA 초기화에서 시작한다(1차 어댑터에서 이어 학습하지 않는다).

지키는 것:
- 중간에 멈추면 이어서 하지 않는다. 처음부터 다시 실행한다.
- 어댑터는 2차 학습 결과다. 서비스 연결 전이고 모델 선택에 쓰지 않는다.
- probe-v0.2 · 실제 근거 15건은 노출된 진단 세트다. 결과를 독립 평가로 쓰지 않는다.
- 같은 seed라도 장비 · 버전이 다르면 같은 결과를 보장하지 않는다.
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

from sllm import real_f_rerun as rf
from sllm import train_data as td
from sllm import train_main as tm
from sllm import train_trial as tt

MAIN_VERSION = "main-v0.2"
CONFIG = Path(__file__).parent / "trial_configs" / "main-v0.2_4b_2ep.json"
V01_CONFIG = tm.CONFIG
CHECKPOINTS = tm.CHECKPOINTS
CKPT_LABEL = tm.CKPT_LABEL
STATES = ("ep1", "ep2")
MAIN_NOTE_FILE = "MAIN_V02_NOTE.txt"
MAIN_NOTE = (
    "4B 2차 본 학습(main-v0.2, synth-v0.2 r4) 어댑터다. 서비스 연결 전이고 모델 선택에 쓰지 "
    "않는다.\n"
)
PROBE_SAMPLES = "probe_samples.jsonl"
REALF_SAMPLES = "realF_keep_samples.jsonl"
BASE_CONTROL = "base_control_realF_keep.jsonl"
START_NOTE = "원본 베이스(4bit) + 새 LoRA 초기화에서 시작. 1차 어댑터에서 이어 학습하지 않는다."
REALF_FILE = "probe_f_keep.jsonl"
REQUIRED_CHECKS = (
    "bundle",
    "data",
    "probe",
    "realf",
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
    "train_main_v02.py",
    "main_report_v02.py",
    "train_main.py",
    "main_report.py",
    "train_trial.py",
    "train_data.py",
    "train_data_v2.py",
    "train_data_v2_r4.py",
    "literature_v2.py",
    "probe_set_v2.py",
    "gold_checks_v2.py",
    "gold_checks_v23.py",
    "real_f_rerun.py",
    "probe_report.py",
    "schema.py",
    "prompts.py",
    "generate.py",
    "backends.py",
)
R4_NAME = "synth-v0.2_full_r4_prompt-v5_seed42"
PROBE_NAME = "probe-v0.2"
REALF_NAME = "probe-v0.2-realF"
BUNDLE_NAME = "main_v02_bundle.zip"
SCRIPT_NAME = "run_main_v02.sh"
FORBIDDEN = ("test.jsonl", "mapping.json")


# --- 설정 · 입력 (GPU 없음) --------------------------------------------------------


def load_config(path: Path = CONFIG) -> tuple[tt.TrialConfig, dict[str, Any]]:
    """main-v0.2 설정. settings가 main-v0.1과 다르면 멈춘다(데이터만 바꾼다는 요청)."""
    cfg, spec = tm.load_config(path)
    v01 = json.loads(V01_CONFIG.read_text(encoding="utf-8"))
    if spec["settings"] != v01["settings"] or spec["checkpoints"] != v01["checkpoints"]:
        raise ValueError("main-v0.2 학습 설정이 main-v0.1과 다릅니다(데이터만 바꿔야 합니다)")
    if spec["probe_sha256"] != v01["probe_sha256"]:
        raise ValueError("probe-v0.2 해시가 main-v0.1과 다릅니다")
    if spec["version"] != MAIN_VERSION:
        raise ValueError(f"설정 version이 {MAIN_VERSION}이 아닙니다")
    return cfg, spec


def load_realf(realf_dir: Path, spec: dict[str, Any]) -> list[dict[str, Any]]:
    """실제 근거 15건 F번호 원래 순서 판. 설정 해시와 realF manifest 해시가 모두 맞아야 한다."""
    manifest = json.loads((realf_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != spec["realf_version"]:
        raise ValueError(f"realF 버전이 {spec['realf_version']}이 아닙니다")
    if manifest.get("files_sha256", {}).get(REALF_FILE) != spec["realf_sha256"]:
        raise ValueError("realF manifest의 f_keep 해시가 설정과 다릅니다")
    records = tt.load_probe(realf_dir / REALF_FILE, spec["realf_sha256"])
    if [r["id"] for r in records] != manifest["ids"]:
        raise ValueError("f_keep 문항 순서가 realF manifest와 다릅니다")
    if any(r["meta"]["probe"].get("variant") != "f_keep" for r in records):
        raise ValueError("f_keep 판이 아닌 문항이 있습니다")
    return records


def verify_bundle(listing_path: Path) -> dict[str, Any]:
    """업로드 뒤 파일마다 해시를 다시 본다."""
    listing = json.loads(listing_path.read_text(encoding="utf-8"))
    root = listing_path.parent
    bad = [arc for arc, sha in listing.items() if tt.sha256_file(root / arc) != sha]
    if bad:
        raise ValueError(f"업로드 파일 해시가 다릅니다: {bad[0]}")
    return {"files": len(listing)}


# --- 업로드 zip (GPU 없음) ---------------------------------------------------------


def run_script(r4_name: str = R4_NAME, probe_name: str = PROBE_NAME) -> str:
    """main-v0.1과 같은 설치 · 사전 점검 뒤 main-v0.2 실행."""
    head = tm.run_script().split("python -m sllm.train_main run")[0]
    old = "# main-v0.1 한 번에 실행: 설치 → 사전 점검 → 학습 · 평가 → 보고 → 결과 zip"
    new = "# main-v0.2 한 번에 실행: 설치 → 사전 점검 → 학습(r4) → 1 · 2 epoch 생성 → 결과 zip"
    if old not in head:
        raise ValueError("main-v0.1 실행 스크립트 머리가 예상과 다릅니다")
    return head.replace(old, new) + (
        f"python -m sllm.train_main_v02 run --config sllm/trial_configs/{CONFIG.name} \\\n"
        f"  --data outputs/sllm/train_data/{r4_name} \\\n"
        f"  --probe outputs/sllm/probe/{probe_name}/probe.jsonl \\\n"
        f"  --realf outputs/sllm/probe/{REALF_NAME} \\\n"
        "  --bundle-files ../BUNDLE_FILES.json \\\n"
        "  --out outputs/sllm/main_runs\n"
        "ls -la outputs/sllm/main_runs\n"
    )


def bundle_files(data_dir: Path, probe_dir: Path, realf_dir: Path) -> list[tuple[Path, str]]:
    """(로컬 경로, zip 안 경로). 코드 · 설정 2개 · r4 학습 파일 · probe · f_keep.

    test.jsonl · mapping.json은 넣지 않는다.
    """
    code_dir = Path(__file__).parent
    files = [(p, f"ml/sllm/{p.name}") for p in sorted(code_dir.glob("*.py"))]
    for cfg_path in (V01_CONFIG, CONFIG):
        files.append((cfg_path, f"ml/sllm/trial_configs/{cfg_path.name}"))
    for name in ("train.jsonl", "manifest.json"):
        files.append((data_dir / name, f"ml/outputs/sllm/train_data/{data_dir.name}/{name}"))
    for name in ("probe.jsonl", "manifest.json"):
        files.append((probe_dir / name, f"ml/outputs/sllm/probe/{probe_dir.name}/{name}"))
    for name in (REALF_FILE, "manifest.json"):
        files.append((realf_dir / name, f"ml/outputs/sllm/probe/{realf_dir.name}/{name}"))
    if any(Path(arc).name in FORBIDDEN for _p, arc in files):
        raise ValueError("업로드 zip에 test.jsonl · mapping.json이 들어가면 안 됩니다")
    return files


def make_bundle(data_dir: Path, probe_dir: Path, realf_dir: Path, out_dir: Path) -> Path:
    """해시를 먼저 확인하고(train · probe · f_keep) 업로드 zip 하나를 만든다."""
    _cfg, spec = load_config()
    tt.verify_data(data_dir, spec["expected_sha256"], spec["data_version"])
    tt.load_probe(probe_dir / "probe.jsonl", spec["probe_sha256"])
    load_realf(realf_dir, spec)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / BUNDLE_NAME
    files = bundle_files(data_dir, probe_dir, realf_dir)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for local, arc in files:
            z.write(local, arc)
        z.writestr(SCRIPT_NAME, run_script(data_dir.name, probe_dir.name))
        listing = {arc: tt.sha256_file(local) for local, arc in files}
        z.writestr("BUNDLE_FILES.json", json.dumps(listing, ensure_ascii=False, indent=1))
    (out_dir / f"{BUNDLE_NAME}.sha256").write_text(tt.sha256_file(path) + "\n", encoding="utf-8")
    return path


# --- 학습 · 평가 (GPU) -------------------------------------------------------------


def token_stats(feats: list[dict[str, Any]]) -> dict[str, Any]:
    """학습 토큰 수 · 평균 길이(손실을 1차와 비교할 때 데이터가 다르다는 것을 함께 보려고)."""
    lengths = [len(f["input_ids"]) for f in feats]
    answer = [sum(1 for x in f["labels"] if x != -100) for f in feats]
    return {
        "items": len(feats),
        "tokens_total": sum(lengths),
        "tokens_mean": round(sum(lengths) / len(lengths), 1),
        "tokens_max": max(lengths),
        "answer_tokens_total": sum(answer),
        "answer_tokens_mean": round(sum(answer) / len(answer), 1),
    }


class CheckpointSaver(tm.CheckpointSaver):
    """main-v0.1과 같은 저장 · 대조. 어댑터 폴더에 넣는 메모만 main-v0.2용이다."""

    def save(self, updates: int, label: str) -> Path:
        out = super().save(updates, label)
        (out / tm.MAIN_NOTE_FILE).unlink(missing_ok=True)
        (out / MAIN_NOTE_FILE).write_text(MAIN_NOTE, encoding="utf-8")
        return out


def run_main(cfg, spec, data_info, train_records, probe_records, realf_records, run_dir, log,
             summary) -> None:  # fmt: skip
    import torch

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
            f"{cfg.max_new_tokens} · 복구 없음(main-v0.1과 같음)",
        },
        "same_as_v01": "settings · checkpoints · 생성 설정은 main-v0.1과 같다. 데이터만 r4.",
        "start": START_NOTE,
        "resume": "지원하지 않는다. 멈추면 처음부터 다시 실행한다.",
        "data": data_info,
        "probe": {"version": spec["probe_version"], "sha256": spec["probe_sha256"],
                  "items": len(probe_records)},
        "realf": {"version": spec["realf_version"], "variant": spec["realf_variant"],
                  "sha256": spec["realf_sha256"], "items": len(realf_records)},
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
        raise ValueError("토크나이저 채팅 템플릿이 r4를 만들 때와 다릅니다")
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
    summary["train_tokens"] = token_stats(feats)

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

    print("[4/5] 학습 전 대조 15건 → 2차 1 epoch → 2 epoch (probe-v0.2 60건 + F번호 15건)")
    counts: dict[str, int] = {}

    def solve(tuned, label):
        counts[f"{label}/probe"] = len(
            tm.generate_all(
                tuned, tokenizer, probe_records, cfg, device, label, run_dir / PROBE_SAMPLES, log
            )
        )
        counts[f"{label}/realF"] = len(
            tm.generate_all(
                tuned, tokenizer, realf_records, cfg, device, label, run_dir / REALF_SAMPLES, log
            )
        )

    for step in CHECKPOINTS:
        label = CKPT_LABEL[step]
        _, base = tt.load_base(cfg, dtype)
        base.eval()
        if step == CHECKPOINTS[0]:
            # 어댑터를 붙이기 전에 학습 전 모델로 F번호 15건(기존 realF 실행과 글자 비교용)
            summary["generation_config"] = rf.generation_config(base, cfg.max_new_tokens)
            counts["base/realF"] = len(
                tm.generate_all(
                    base, tokenizer, realf_records, cfg, device, "base", run_dir / BASE_CONTROL, log
                )
            )
        tuned = tm._attach(base, saved[step], label, snapshots[step], summary, log)
        solve(tuned, label)
        del tuned, base
        gc.collect()
        torch.cuda.empty_cache()
    memory["generated"] = tt.cuda_memory()
    want = {
        f"{s}/{k}": n
        for s in STATES
        for k, n in (("probe", len(probe_records)), ("realF", len(realf_records)))
    }
    want["base/realF"] = len(realf_records)
    tt.set_check(summary, log, "generated", counts == want, counts)  # fmt: skip


def passed(summary: dict[str, Any]) -> bool:
    checks = summary.get("checks", {})
    return "error" not in summary and all(
        checks.get(name, {}).get("ok") is True for name in REQUIRED_CHECKS
    )


def run(args: argparse.Namespace) -> int:
    cfg, spec = load_config(args.config)
    bundle = verify_bundle(args.bundle_files) if args.bundle_files else "건너뜀(로컬 실행)"
    data_info = tt.verify_data(args.data, spec["expected_sha256"], spec["data_version"])
    probe_records = tt.load_probe(args.probe, spec["probe_sha256"])
    realf_records = load_realf(args.realf, spec)
    train_records = tt.read_jsonl(args.data / "train.jsonl")
    run_dir = args.out / tt.run_name(cfg, MAIN_VERSION, spec["data_label"])
    run_dir.mkdir(parents=True, exist_ok=False)
    log = tt.RunLog(run_dir / "log.jsonl")
    started = time.perf_counter()
    summary: dict[str, Any] = {"main_version": MAIN_VERSION, "run_dir": str(run_dir),
                               "checks": {}}  # fmt: skip
    tt.set_check(summary, log, "bundle", True, bundle)
    tt.set_check(summary, log, "probe", len(probe_records) == 60, len(probe_records))
    tt.set_check(summary, log, "realf", len(realf_records) == 15, len(realf_records))
    try:
        run_main(cfg, spec, data_info, train_records, probe_records, realf_records, run_dir,
                 log, summary)  # fmt: skip
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        summary["passed"] = passed(summary)
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        tt.write_json(run_dir / "summary.json", summary)
        archive = tm.zip_run(run_dir)
        print(f"{'통과' if summary['passed'] else '실패'} · 결과 zip: {archive}")
    return 0 if summary["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="4B 2차 본 학습 main-v0.2")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="학습 · 1 · 2 epoch 생성 · 결과 zip (GPU)")
    p_run.add_argument("--config", type=Path, default=CONFIG)
    p_run.add_argument("--data", type=Path, required=True, help="r4 폴더(train.jsonl만 연다)")
    p_run.add_argument("--probe", type=Path, required=True, help="probe-v0.2 probe.jsonl")
    p_run.add_argument("--realf", type=Path, required=True, help="probe-v0.2-realF 폴더")
    p_run.add_argument("--bundle-files", type=Path)
    p_run.add_argument("--out", type=Path, default=Path("outputs/sllm/main_runs"))
    p_bundle = sub.add_parser("bundle", help="RunPod 업로드 zip (GPU 없음)")
    p_bundle.add_argument("--data", type=Path, required=True)
    p_bundle.add_argument("--probe-dir", type=Path, required=True)
    p_bundle.add_argument("--realf", type=Path, required=True)
    p_bundle.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "bundle":
        print(make_bundle(args.data, args.probe_dir, args.realf, args.out))
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
