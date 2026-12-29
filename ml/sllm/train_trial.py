"""#036 시험 학습 — 20스텝으로 학습 절차만 점검한다(trial-v1 · trial-v2).

실행 (GPU 필요: Colab T4 · RunPod 등. ml 폴더에서):
    pip install transformers==5.27.1 peft==0.22.0 accelerate==1.16.0 bitsandbytes==0.51.0
    # trial-v1: synth-v0.1, 유효 배치 2×8=16, lr 2e-4 고정
    python -m sllm.train_trial --data outputs/sllm/train_data/synth-v0.1_prompt-v3_seed42
    # trial-v2(멘토링 12/27): 학습+검증 1,080건, 유효 배치 2×2=4, lr 1e-4(워밍업 2스텝 뒤 고정),
    # 최대 길이 1,024. 설정은 trial_configs/의 JSON에 있고 TrialConfig 기본값은 바꾸지 않았다.
    python -m sllm.train_trial \
        --data outputs/sllm/train_data/synth-v0.1-trainval_prompt-v3_seed42 \
        --config sllm/trial_configs/trial-v2_mentor1227.json

trial-v2에서 달라지는 점
- 데이터는 sllm.trainval_data로 만든 train.jsonl 하나만 연다. test.jsonl은 열지 않는다.
- 검증 세트가 없으므로 고정 검증 10건과 검증 손실은 학습 데이터 안의 같은 문항으로 잰다
  (학습에 들어간 문항이라 일반화 성능이 아니다. 절차 점검용).
- 20개 업데이트의 묶음별 태스크 구성(batch_tasks)과 본 학습 시간 어림(main_estimate)을
  summary.json에 남긴다. 20스텝으로는 설정의 좋고 나쁨을 판단할 수 없다.

무엇을 확인하나 (점수로 모델을 고르지 않는다)
1. 데이터가 synth-v0.1 그대로인지(파일 해시 · 채팅 템플릿 해시)
2. labels: 프롬프트 · 패딩 자리는 -100이고 정답 + EOS만 학습 대상인지
3. 학습 파라미터가 예상한 LoRA 텐서(7개 층 종류 × 층 수 × A · B)뿐이고 모두 fp32인지,
   학습 뒤 모두 유한하고 모두 바뀌었는지
4. optimizer 업데이트가 steps(기본 20)회 끝나는지. fp16 GradScaler가 기울기 overflow로
   건너뛴 시도는 정상으로 보고 업데이트로 세지 않는다
5. 학습 · 검증 손실(둘 다 정답 토큰 가중 평균)이 기록되는지. 손실 · 기울기 · 파라미터에
   유한하지 않은 값이 나오면 기록하고 멈춘다(TrialAbort)
6. 어댑터가 저장되고, 저장 파일과 새 베이스에 다시 붙인 어댑터의 LoRA 텐서가
   학습 직후와 같은지(이름 · 모양 · 값)
7. 고정 검증 10건(태스크별 4 · 2 · 2 · 2)에 답을 만들고 형식 · 인용을 채점하는지.
   베이스 답도 나란히 남기지만 비교 참고용이다. 생성 중 오류는 문항 ID와 함께 기록하고 멈춘다

지켜야 할 것 (Codex R77 · R78 · R79)
- synth-v0.1에 저장된 messages를 그대로 쓴다. 지금 코드로 프롬프트를 다시 만들지 않는다.
- 학습 토큰열은 train_data.training_tokens()로 만든다(#036 학습 코드가 쓰기로 한 함수).
- 하이퍼파라미터는 시험 설정이다. 성능이 검증된 값이 아니다.
- 패키지는 위 설치 예시 버전으로 고정한다(torch는 실행 환경 것). 실제 설치 버전과
  고정 버전이 다르면 멈추지 않고 화면과 config.json에 남긴다.
- 생성은 greedy이고 JSON 복구를 하지 않는다. 실패 · 잘림도 그대로 남긴다.
- 다시 불러온 모델의 손실은 참고값이다(학습 때만 일부 층을 fp32로 올려 조건이 다르다).
- 같은 seed라도 장비 · 버전이 다르면 같은 결과를 보장하지 않는다.
- 통과는 학습 절차 확인이다. 학습 모델을 서비스에 연결할 준비가 끝났다는 뜻이 아니다.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import importlib.metadata
import json
import math
import platform
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import train_data as td
from sllm.backends import REVISIONS, eos_ids
from sllm.generate import _parse_json
from sllm.schema import (
    UNDERSTAND,
    adapt_context,
    adapt_facts,
    parse_citations,
    validate_understanding,
)

TRIAL_VERSION = "trial-v1"
DATA_VERSION = "synth-v0.1"
# synth-v0.1 manifest의 files_sha256(2026-12-22 생성)과 같아야 한다. 다르면 시작하지 않는다.
EXPECTED_SHA256 = {
    "train.jsonl": "33da97a0d88016013fab44a7e9cff3a682f02a3776fc188860c12b730c8c2961",
    "valid.jsonl": "6a7f270d1a4ebe5ee702948157b787131d445bc010ee839bdf1d80703bd77538",
}
IGNORE_INDEX = td.IGNORE_INDEX
LORA_TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
ADAPTER_FILE = "adapter_model.safetensors"
# 실행 전에 고정한 검증 10건: (id, task, behavior). 행동마다 valid의 첫 문항이다.
EVAL_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("synth-v0.1-valid-00019", "understand_question", "uq_concentration"),
    ("synth-v0.1-valid-00025", "understand_question", "uq_recent"),
    ("synth-v0.1-valid-00031", "understand_question", "uq_note"),
    ("synth-v0.1-valid-00043", "understand_question", "uq_clarify_ingredient"),
    ("synth-v0.1-valid-00061", "ingredient_consult", "consult_distractor"),
    ("synth-v0.1-valid-00067", "ingredient_consult", "consult_insufficient"),
    ("synth-v0.1-valid-00073", "combination_explain", "combination_ok"),
    ("synth-v0.1-valid-00091", "combination_explain", "combination_injection"),
    ("synth-v0.1-valid-00107", "experiment_note", "note_with_ingredient"),
    ("synth-v0.1-valid-00114", "experiment_note", "note_ingredient_only"),
)
REQUIRED_CHECKS = (
    "data",
    "eval_items",
    "labels",
    "lora_only",
    "updates",
    "losses_finite",
    "lora_changed",
    "adapter_saved",
    "adapter_file_matches",
    "adapter_reloaded",
    "generated",
)
PACKAGES = ("torch", "transformers", "peft", "bitsandbytes", "accelerate", "safetensors")
# 시험 학습 고정 버전. docstring의 설치 예시와 같아야 한다(테스트로 확인).
PINNED_PACKAGES = {
    "transformers": "5.27.1",
    "peft": "0.22.0",
    "accelerate": "1.16.0",
    "bitsandbytes": "0.51.0",
}
CODE_FILES = ("train_trial.py", "train_data.py", "schema.py", "generate.py", "backends.py")
PURPOSE = "학습 절차 점검용 시험 학습. 점수로 모델이나 설정을 고르지 않는다."
LOSS_NOTE = "학습 · 검증 손실 모두 정답 토큰 가중 평균이다. 학습 손실은 LoRA dropout이 켜진 값이다."
RELOAD_LOSS_NOTE = (
    "참고값이다(합격 기준 아님). 학습 때는 prepare_model_for_kbit_training으로 일부 층을 "
    "fp32로 올렸고, 다시 불러올 때는 서비스처럼 올리지 않아 정밀도 조건이 다르다."
)


class TrialAbort(RuntimeError):
    """손실 · 기울기 · 파라미터에 유한하지 않은 값이 나와 학습을 이어갈 수 없다(기록 뒤 멈춘다)."""


@dataclass(frozen=True)
class TrialConfig:
    """시험 설정이다(성능이 검증된 값이 아님). 기본값은 학습 계획값에 steps만 20으로 줄였다."""

    model: str = td.TOKENIZER_MODEL
    revision: str = REVISIONS[td.TOKENIZER_MODEL]
    steps: int = 20  # optimizer 업데이트 횟수
    micro_batch: int = 2
    grad_accum: int = 8  # 유효 배치 = micro_batch × grad_accum
    max_attempts: int = 40  # fp16에서 건너뛴 업데이트까지 포함한 최대 시도 횟수
    lr: float = 2e-4  # 고정(스케줄 없음)
    max_grad_norm: float = 1.0
    lora_r: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    seed: int = 42
    eval_every: int = 10
    max_new_tokens: int = td.MAX_GOLD_TOKENS  # 서비스 출력 상한과 같다
    compute_dtype: str = "auto"  # auto: 연산 능력 8.0 이상이면 bf16, 아니면 fp16(T4)
    with_base: bool = True
    # trial-v2(설정 파일)에서 쓴다. 기본값은 trial-v1과 같다(워밍업 없음 · 길이 제한 없음).
    warmup_steps: int = 0  # 처음 n번 업데이트 동안 lr을 직선으로 올린 뒤 고정
    max_len: int | None = None  # 학습 토큰열 최대 길이. 넘으면 자르지 않고 멈춘다
    scheduler: str = "constant"  # constant: 워밍업 뒤 고정 · cosine: 워밍업 뒤 0까지 cosine

    @property
    def effective_batch(self) -> int:
        return self.micro_batch * self.grad_accum

    def check(self) -> None:
        counts = (self.steps, self.micro_batch, self.grad_accum, self.eval_every)
        if min(*counts, self.max_new_tokens) < 1:
            raise ValueError(
                "steps · micro_batch · grad_accum · eval_every · max_new_tokens는 1 이상"
            )
        if self.max_attempts < self.steps:
            raise ValueError("max_attempts는 steps 이상이어야 합니다")
        if self.compute_dtype not in ("auto", "bf16", "fp16", "fp32"):
            raise ValueError(f"모르는 compute_dtype: {self.compute_dtype}")
        if self.warmup_steps < 0 or self.warmup_steps > self.steps:
            raise ValueError("warmup_steps는 0 이상 steps 이하여야 합니다")
        if self.max_len is not None and self.max_len < 1:
            raise ValueError("max_len은 1 이상이거나 없어야 합니다")
        if self.scheduler not in SCHEDULERS:
            raise ValueError(f"scheduler는 {SCHEDULERS} 중 하나여야 합니다: {self.scheduler}")


SCHEDULERS = ("constant", "cosine")


def lr_at(cfg: TrialConfig, done_updates: int) -> float:
    """다음 업데이트에 쓸 학습률. 워밍업 n이면 1/n, 2/n, ..., 1배(건너뛴 시도는 안 셈).

    워밍업 뒤 constant는 그대로, cosine은 마지막 업데이트에서 0에 가깝게 줄인다.
    """
    if cfg.warmup_steps and done_updates < cfg.warmup_steps:
        return cfg.lr * (done_updates + 1) / cfg.warmup_steps
    if cfg.scheduler == "cosine":
        span = max(1, cfg.steps - cfg.warmup_steps)
        progress = min(1.0, (done_updates - cfg.warmup_steps) / span)
        return cfg.lr * 0.5 * (1.0 + math.cos(math.pi * progress))
    return cfg.lr


# --- 데이터 ------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def verify_data(
    data_dir: Path, expected: dict[str, str] | None = None, data_version: str = DATA_VERSION
) -> dict[str, Any]:
    """데이터 파일이 맞는지 manifest와 파일 해시로 확인한다. 다르면 멈춘다.

    expected에 적힌 파일만 연다(trial-v2는 train.jsonl만. test.jsonl은 열지 않는다).
    """
    expected = EXPECTED_SHA256 if expected is None else expected
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("data_version") != data_version:
        raise ValueError(
            f"data_version이 {data_version}가 아닙니다: {manifest.get('data_version')}"
        )
    hashes = {}
    for name, digest in expected.items():
        actual = sha256_file(data_dir / name)
        if actual != digest or manifest.get("files_sha256", {}).get(name) != digest:
            raise ValueError(f"{name}이 {data_version}과 다릅니다(해시 불일치)")
        hashes[name] = actual
    tokenizer = manifest.get("tokenizer", {})
    return {
        "dir": str(data_dir),
        "data_version": manifest["data_version"],
        "prompt_version": manifest.get("prompt_version"),
        "contract": manifest.get("contract"),
        "gold_rules": manifest.get("gold_rules"),
        "sha256": hashes,
        "tokenizer_revision": tokenizer.get("revision"),
        "chat_template_sha256": tokenizer.get("chat_template_sha256"),
    }


def pick_eval(
    records: list[dict[str, Any]], items: Sequence[tuple[str, str, str]] = EVAL_ITEMS
) -> list[dict[str, Any]]:
    """고정 검증 문항을 순서대로 고른다. 없거나 태스크 · 행동이 다르면 멈춘다."""
    by_id = {r["id"]: r for r in records}
    picked = []
    for record_id, task, behavior in items:
        record = by_id.get(record_id)
        if record is None:
            raise ValueError(f"고정 검증 문항이 없습니다: {record_id}")
        if (record["task"], record["behavior"]) != (task, behavior):
            raise ValueError(f"{record_id}의 태스크 · 행동이 고정값과 다릅니다")
        picked.append(record)
    return picked


# --- 토큰열 · labels ---------------------------------------------------------


def prompt_ids(tokenizer: Any, record: dict[str, Any]) -> list[int]:
    """training_tokens()의 프롬프트 부분과 같은 방식: 저장된 system · user, thinking 끔."""
    prompt = tokenizer.apply_chat_template(
        record["messages"][:2], tokenize=False, add_generation_prompt=True, enable_thinking=False
    )
    return list(tokenizer(prompt, add_special_tokens=False)["input_ids"])


def make_features(tokenizer: Any, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """학습 토큰열은 training_tokens()로 만든다. 프롬프트 길이는 따로 재서 labels를 대조한다."""
    features = []
    for record in records:
        input_ids, labels = td.training_tokens(tokenizer, record)
        features.append(
            {
                "id": record["id"],
                "input_ids": list(input_ids),
                "labels": list(labels),
                "n_prompt": len(prompt_ids(tokenizer, record)),
            }
        )
    return features


def check_features(
    features: list[dict[str, Any]], eos_id: int, max_len: int | None = None
) -> list[str]:
    """프롬프트 자리는 모두 -100, 정답 자리는 input_ids와 같고 끝은 EOS인지 본다.

    max_len이 있으면 넘는 토큰열도 문제로 본다. 자르면 정답 · EOS가 잘리므로 자르지 않는다.
    """
    problems = []
    if max_len is not None:
        problems += [
            f"{f['id']}: 토큰열 {len(f['input_ids'])}개가 max_len {max_len}을 넘습니다"
            for f in features
            if len(f["input_ids"]) > max_len
        ]
    for f in features:
        ids, labels, n = f["input_ids"], f["labels"], f["n_prompt"]
        if len(ids) != len(labels):
            problems.append(f"{f['id']}: input_ids와 labels 길이가 다릅니다")
            continue
        if not 0 < n < len(ids):
            problems.append(f"{f['id']}: 프롬프트 길이 {n}이 이상합니다")
            continue
        if any(label != IGNORE_INDEX for label in labels[:n]):
            problems.append(f"{f['id']}: 프롬프트 자리에 학습 대상 label이 있습니다")
        if labels[n:] != ids[n:]:
            problems.append(f"{f['id']}: 정답 자리 labels가 input_ids와 다릅니다")
        if ids[-1] != eos_id or labels[-1] != eos_id:
            problems.append(f"{f['id']}: 끝 토큰이 EOS가 아닙니다")
    return problems


def collate(features: list[dict[str, Any]], pad_id: int) -> dict[str, list[list[int]]]:
    """오른쪽 패딩. 패딩 자리는 labels -100, attention_mask 0."""
    width = max(len(f["input_ids"]) for f in features)
    batch: dict[str, list[list[int]]] = {"input_ids": [], "labels": [], "attention_mask": []}
    for f in features:
        pad = width - len(f["input_ids"])
        batch["input_ids"].append(f["input_ids"] + [pad_id] * pad)
        batch["labels"].append(f["labels"] + [IGNORE_INDEX] * pad)
        batch["attention_mask"].append([1] * len(f["input_ids"]) + [0] * pad)
    return batch


def check_batch(batch: dict[str, list[list[int]]]) -> list[str]:
    problems = []
    rows = zip(batch["input_ids"], batch["labels"], batch["attention_mask"], strict=True)
    for row, (ids, labels, mask) in enumerate(rows):
        if not len(ids) == len(labels) == len(mask):
            problems.append(f"{row}번 줄: 길이가 서로 다릅니다")
            continue
        if any(m == 0 and label != IGNORE_INDEX for m, label in zip(mask, labels, strict=True)):
            problems.append(f"{row}번 줄: 패딩 자리에 학습 대상 label이 있습니다")
        if mask != sorted(mask, reverse=True):
            problems.append(f"{row}번 줄: 패딩이 오른쪽 끝에만 있지 않습니다")
    return problems


def answer_tokens(batch: dict[str, list[list[int]]]) -> int:
    """손실에 들어가는 정답 토큰 수. 모델이 labels를 한 칸 밀어 쓰므로 줄마다 첫 자리는 뺀다."""
    return sum(1 for row in batch["labels"] for label in row[1:] if label != IGNORE_INDEX)


def plan_batches(
    n: int, micro_batch: int, grad_accum: int, attempts: int, seed: int
) -> list[list[list[int]]]:
    """업데이트 시도마다 micro-batch(학습 레코드 번호) 목록. 섞은 순서로 차례로 쓴다."""
    if n < micro_batch:
        raise ValueError("학습 레코드가 micro_batch보다 적습니다")
    rng = random.Random(seed)
    order: list[int] = []
    plan = []
    for _ in range(attempts):
        step = []
        for _ in range(grad_accum):
            if len(order) < micro_batch:  # 다 쓰면 다시 섞는다
                fresh = list(range(n))
                rng.shuffle(fresh)
                order += fresh
            step.append(order[:micro_batch])
            del order[:micro_batch]
        plan.append(step)
    return plan


def batch_task_table(
    plan: list[list[list[int]]], records: list[dict[str, Any]], attempts: int
) -> list[dict[str, Any]]:
    """앞에서 attempts개 업데이트 시도의 태스크 구성. 한 태스크만 들어간 묶음을 표시한다."""
    rows = []
    for i, micro_batches in enumerate(plan[:attempts], start=1):
        tasks = Counter(records[idx]["task"] for mb in micro_batches for idx in mb)
        rows.append(
            {"attempt": i, "tasks": dict(sorted(tasks.items())), "single_task": len(tasks) == 1}
        )
    return rows


def main_estimate(
    train_log: list[dict[str, Any]], main_steps: int, skip_first: int = 2
) -> dict[str, Any] | None:
    """반영된 업데이트의 스텝당 시간 중앙값 × main_steps. 처음 skip_first개(준비 시간 포함)는 뺀다.

    같은 GPU · 같은 설정일 때의 어림값이다. 검증 손실 · 저장 · 생성 시간은 들어가지 않는다.
    """
    secs = [e["step_sec"] for e in train_log if not e["skipped"] and "step_sec" in e]
    secs = secs[skip_first:] or secs
    if not secs:
        return None
    median = sorted(secs)[len(secs) // 2]
    return {
        "main_steps": main_steps,
        "step_sec_median": round(median, 2),
        "minutes": round(median * main_steps / 60, 1),
        "note": "같은 GPU · 같은 설정 기준 어림값. 검증 · 저장 · 생성 시간은 빠져 있다.",
    }


# --- 학습 파라미터 · 어댑터 검사 ----------------------------------------------


def lora_module(name: str) -> str:
    """'...self_attn.q_proj.lora_A.default.weight' → 'q_proj'."""
    return name.split(".lora_")[0].rsplit(".", 1)[-1]


def lora_key(name: str) -> str:
    """학습 모델 · 저장 파일 · 다시 불러온 모델의 LoRA 이름을 같은 모양으로 맞춘다.

    저장 파일은 어댑터 이름(.default)을 빼고 저장된다. 앞의 base_model.model.도 떼고 비교한다.
    """
    return name.replace(".default.", ".").removeprefix("base_model.model.")


def trainable_report(
    named: list[tuple[str, int, str]], expected_count: int | None = None
) -> tuple[dict[str, Any], list[str]]:
    """named = 학습되는 파라미터의 (이름, 원소 수, dtype). 예상한 LoRA 텐서뿐이고 모두 fp32여야.

    fp16 GradScaler는 fp32 파라미터를 전제로 한다(fp16 파라미터면 unscale에서 오류).
    """
    names = [name for name, _, _ in named]
    non_lora = [name for name in names if "lora_" not in name]
    not_fp32 = [name for name, _, dtype in named if dtype != "torch.float32"]
    modules = sorted({lora_module(name) for name in names if "lora_" in name})
    problems = []
    if not names:
        problems.append("학습되는 파라미터가 없습니다")
    if non_lora:
        problems.append(f"LoRA가 아닌 학습 파라미터 {len(non_lora)}개: {non_lora[:3]}")
    if names and modules != sorted(LORA_TARGETS):
        problems.append(f"LoRA가 붙은 층 종류가 예상과 다릅니다: {modules}")
    if expected_count is not None and len(names) != expected_count:
        problems.append(f"학습 파라미터 {len(names)}개가 예상 {expected_count}개와 다릅니다")
    if not_fp32:
        problems.append(f"fp32가 아닌 학습 파라미터 {len(not_fp32)}개: {not_fp32[:3]}")
    detail = {
        "params": len(names),
        "expected": expected_count,
        "elements": sum(k for _, k, _ in named),
        "dtypes": dict(Counter(dtype for _, _, dtype in named)),
        "modules": modules,
        "sample": names[:4],
        "non_lora": non_lora[:20],
    }
    return detail, problems


def snapshot(named: Iterable[tuple[str, Any]]) -> dict[str, Any]:
    """학습 전후 비교용 fp32 CPU 사본."""
    return {name: p.detach().float().cpu().clone() for name, p in named}


def lora_state(model: Any) -> dict[str, Any]:
    """모델의 LoRA 텐서를 원래 dtype 그대로, lora_key 이름으로."""
    return {
        lora_key(name): p.detach().cpu().clone()
        for name, p in model.named_parameters()
        if "lora_" in name
    }


def lora_change(before: dict[str, Any], after: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """학습 뒤 LoRA 텐서가 모두 유한하고 모두 바뀌었는지. 층 종류별 최대 변화도 남긴다.

    B는 0에서 시작해 첫 업데이트부터, A는 B가 0이 아니게 된 다음 업데이트부터 기울기를 받는다.
    '모두 바뀜'은 시험용 보수적 통과 조건이다. 그대로인 텐서가 있으면 원인 확인이 필요하다
    (학습 경로가 빠졌을 수도, 업데이트가 아주 작아 반올림 · 상쇄로 값이 그대로일 수도 있다).
    """
    import torch

    nonfinite = [name for name in after if not bool(torch.isfinite(after[name]).all())]
    unchanged = [name for name in before if torch.equal(before[name], after[name])]
    by_module: dict[str, float] = {}
    for name in before:
        diff = float((after[name] - before[name]).abs().max())
        module = lora_module(name)
        by_module[module] = max(by_module.get(module, 0.0), diff)
    detail = {
        "params": len(before),
        "changed": len(before) - len(unchanged),
        "nonfinite": len(nonfinite),
        "max_abs_diff_by_module": by_module,
        "unchanged_sample": unchanged[:5],
        "nonfinite_sample": nonfinite[:5],
    }
    problems = []
    if not before:
        problems.append("비교할 LoRA 파라미터가 없습니다")
    if nonfinite:
        problems.append(f"유한하지 않은 값이 든 LoRA 파라미터 {len(nonfinite)}개")
    if unchanged:
        problems.append(f"학습 뒤에도 그대로인 LoRA 파라미터 {len(unchanged)}개(원인 확인 필요)")
    return detail, problems


def compare_tensors(
    expected: dict[str, Any], actual: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """이름 · 모양 · 값이 같은지. 값은 기대값을 실제 dtype으로 바꿔 정확히 같은지 본다."""
    import torch

    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    common = [name for name in expected if name in actual]
    shape = [name for name in common if tuple(expected[name].shape) != tuple(actual[name].shape)]
    same_shape = [name for name in common if name not in set(shape)]
    differ = [
        name
        for name in same_shape
        if not torch.equal(expected[name].to(actual[name].dtype), actual[name])
    ]
    nonfinite = [name for name in common if not bool(torch.isfinite(actual[name]).all())]
    detail = {
        "expected": len(expected),
        "actual": len(actual),
        "dtypes": dict(Counter(str(t.dtype) for t in actual.values())),
        "missing_sample": missing[:5],
        "extra_sample": extra[:5],
        "shape_mismatch_sample": shape[:5],
        "value_mismatch": len(differ),
        "value_mismatch_sample": differ[:5],
        "nonfinite": len(nonfinite),
    }
    problems = []
    if not expected:
        problems.append("비교할 기대 텐서가 없습니다")
    if missing:
        problems.append(f"빠진 텐서 {len(missing)}개")
    if extra:
        problems.append(f"예상에 없는 텐서 {len(extra)}개")
    if shape:
        problems.append(f"모양이 다른 텐서 {len(shape)}개")
    if differ:
        problems.append(f"값이 다른 텐서 {len(differ)}개")
    if nonfinite:
        problems.append(f"유한하지 않은 값이 든 텐서 {len(nonfinite)}개")
    return detail, problems


def count_nonfinite(tensors: Iterable[Any]) -> int:
    import torch

    return sum(1 for t in tensors if not bool(torch.isfinite(t).all()))


# --- 채점 (형식 · 인용. 서비스 검사기 그대로, 복구 없음) --------------------------


def finish_reason(new_tokens: list[int], eos: set[int], max_new_tokens: int) -> str:
    if new_tokens and new_tokens[-1] in eos:
        return "stop"
    if len(new_tokens) >= max_new_tokens:
        return "length"
    return "unknown"


def score_output(record: dict[str, Any], text: str, finish: str) -> dict[str, Any]:
    """형식 · 인용 채점. expected_match는 정답과 같은지(참고용, 선택 기준 아님)."""
    task, expected = record["task"], record["meta"]["expected"]
    out: dict[str, Any] = {
        "id": record["id"],
        "task": task,
        "behavior": record["behavior"],
        "finish_reason": finish,
        "format_ok": False,
        "error": None,
        "problems": [],
        "expected_match": None,
    }
    if finish != "stop":
        out["error"] = "incomplete_output"
        return out
    if not text.strip():
        out["error"] = "empty_output"
        return out
    if task == UNDERSTAND:
        try:
            data = _parse_json(text)
        except ValueError:  # json.JSONDecodeError 포함
            out["error"] = "json_parse"
            return out
        allowed = adapt_context(record["meta"]["context"])["allowed_ids"]
        problems = validate_understanding(data, allowed)
        if problems:
            out["error"], out["problems"] = "schema_validation", problems
            return out
        out["format_ok"] = True
        out["expected_match"] = data == expected["understanding"]
        out["intent_match"] = data.get("intent") == expected["understanding"]["intent"]
        return out
    fact_ids = [f["fact_id"] for f in adapt_facts(record["meta"]["facts"])]
    data, code, problems = parse_citations(text, fact_ids)
    if code:
        out["error"], out["problems"] = code, problems
        return out
    out["format_ok"] = True
    out["status"], out["used_fact_ids"] = data["status"], data["used_fact_ids"]
    out["expected_match"] = (
        data["status"] == expected["status"] and data["used_fact_ids"] == expected["used_fact_ids"]
    )
    return out


def score_summary(scores: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "n": len(scores),
        "format_ok": sum(1 for s in scores if s["format_ok"]),
        "expected_match": sum(1 for s in scores if s["expected_match"]),
        "errors": dict(Counter(s["error"] for s in scores if s["error"])),
    }


# --- 기록 --------------------------------------------------------------------


def _clean(obj: Any) -> Any:
    """표준 JSON으로 쓸 수 있게 유한하지 않은 실수(nan · inf)를 문자열로 바꾼다."""
    if isinstance(obj, float) and not math.isfinite(obj):
        return str(obj)
    if isinstance(obj, dict):
        return {key: _clean(value) for key, value in obj.items()}
    if isinstance(obj, list | tuple):
        return [_clean(value) for value in obj]
    return obj


def append_jsonl(path: Path, data: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(_clean(data), ensure_ascii=False, allow_nan=False) + "\n")


class RunLog:
    """사건을 한 줄씩 바로 쓴다(중간에 멈춰도 그때까지의 기록이 남는다)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def write(self, event: dict[str, Any]) -> None:
        append_jsonl(self.path, event)


def write_json(path: Path, data: Any) -> None:
    text = json.dumps(_clean(data), ensure_ascii=False, indent=1, allow_nan=False)
    path.write_text(text, encoding="utf-8")


def set_check(summary: dict[str, Any], log: Any, name: str, ok: bool, detail: Any) -> None:
    summary["checks"][name] = {"ok": bool(ok), "detail": detail}
    log.write({"event": "check", "name": name, "ok": bool(ok)})
    print(f"  [{'통과' if ok else '실패'}] {name}")


def passed(summary: dict[str, Any]) -> bool:
    checks = summary.get("checks", {})
    return "error" not in summary and all(
        checks.get(name, {}).get("ok") is True for name in REQUIRED_CHECKS
    )


def package_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {"python": platform.python_version()}
    for name in PACKAGES:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def pin_mismatch(versions: dict[str, str | None]) -> dict[str, dict[str, str | None]]:
    """고정 버전과 다르게 설치된 패키지(모두 같으면 빈 dict). 멈추지 않고 기록만 한다."""
    return {
        name: {"pinned": pinned, "installed": versions.get(name)}
        for name, pinned in PINNED_PACKAGES.items()
        if versions.get(name) != pinned
    }


def run_name(
    cfg: TrialConfig, version: str = TRIAL_VERSION, data_version: str = DATA_VERSION
) -> str:
    return f"{version}_{data_version}_seed{cfg.seed}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}"


V1_SPEC: dict[str, Any] = {"version": TRIAL_VERSION, "data_version": DATA_VERSION}
DIAGNOSTIC_FILE = "DIAGNOSTIC_ONLY.txt"
DIAGNOSTIC_TEXT = "진단용 어댑터다. 서비스 · 모델 선택 · 비교 평가에 쓰지 않는다.\n"


def load_spec(path: Path) -> tuple[TrialConfig, dict[str, Any]]:
    """trial-v2 설정 파일(JSON)을 읽는다. 기존 계획값(TrialConfig 기본값)은 바꾸지 않는다.

    settings에 없는 칸은 TrialConfig 기본값을 쓴다. 모르는 칸이 있으면 멈춘다.
    """
    raw = path.read_bytes()
    spec = json.loads(raw)
    for key in ("version", "data_version", "expected_sha256", "settings"):
        if key not in spec:
            raise ValueError(f"설정 파일에 {key}가 없습니다: {path}")
    if spec.get("eval_source", "valid") not in ("valid", "train"):
        raise ValueError("eval_source는 valid나 train이어야 합니다")
    known = set(TrialConfig.__dataclass_fields__)
    unknown = set(spec["settings"]) - known
    if unknown:
        raise ValueError(f"설정 파일에 모르는 칸이 있습니다: {sorted(unknown)}")
    cfg = TrialConfig(**spec["settings"])
    spec = {**spec, "config_file": str(path), "config_sha256": hashlib.sha256(raw).hexdigest()}
    return cfg, spec


# --- torch 부분 (GPU) ------------------------------------------------------------


def load_probe(path: Path, expected_sha256: str | None) -> list[dict[str, Any]]:
    """진단용 질문 파일. 설정에 해시가 있으면 다르면 멈춘다(결과 폴더를 만들기 전)."""
    digest = sha256_file(path)
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(f"{path.name}이 설정의 probe_sha256과 다릅니다(해시 불일치)")
    records = read_jsonl(path)
    for r in records:
        if r.get("split") != "probe" or len(r.get("messages", [])) != 2:
            raise ValueError(f"진단용 질문 형식이 아닙니다: {r.get('id')}")
    return records


def resolve_dtype(name: str) -> Any:
    import torch

    if name == "auto":
        major, _minor = torch.cuda.get_device_capability()
        return torch.bfloat16 if major >= 8 else torch.float16
    return {"bf16": torch.bfloat16, "fp16": torch.float16, "fp32": torch.float32}[name]


def _autocast(device: Any, dtype: Any) -> Any:
    import torch

    return torch.autocast(device_type=device.type, dtype=dtype, enabled=dtype != torch.float32)


def to_tensors(batch: dict[str, list[list[int]]], device: Any) -> dict[str, Any]:
    import torch

    return {key: torch.tensor(rows, dtype=torch.long, device=device) for key, rows in batch.items()}


def cuda_memory() -> dict[str, float]:
    import torch

    gib = 2**30
    return {
        "allocated_gib": round(torch.cuda.memory_allocated() / gib, 2),
        "reserved_gib": round(torch.cuda.memory_reserved() / gib, 2),
        "peak_allocated_gib": round(torch.cuda.max_memory_allocated() / gib, 2),
    }


def load_base(cfg: TrialConfig, dtype: Any) -> tuple[Any, Any]:
    """토크나이저와 4bit NF4 베이스 모델(고정 revision)."""
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    tokenizer = AutoTokenizer.from_pretrained(cfg.model, revision=cfg.revision)
    quant = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=dtype,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        cfg.model, revision=cfg.revision, quantization_config=quant, dtype=dtype, device_map={"": 0}
    )
    return tokenizer, model


def add_lora(model: Any, cfg: TrialConfig) -> Any:
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

    # peft 0.22부터 activation_checkpointing_kwargs(옛 이름은 v1.2에서 없어짐).
    # 설치된 peft가 모르는 인자면 다음 이름으로 다시 부른다.
    options = ("activation_checkpointing_kwargs", "gradient_checkpointing_kwargs", None)
    for i, option in enumerate(options):
        extra = {option: {"use_reentrant": False}} if option else {}
        try:
            model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True, **extra)
            break
        except TypeError:
            if i == len(options) - 1:
                raise
    model.config.use_cache = False
    lora = LoraConfig(
        r=cfg.lora_r,
        lora_alpha=cfg.lora_alpha,
        lora_dropout=cfg.lora_dropout,
        target_modules=list(LORA_TARGETS),
        bias="none",
        task_type="CAUSAL_LM",
    )
    return get_peft_model(model, lora)


def eval_loss(
    model: Any,
    features: list[dict[str, Any]],
    micro_batch: int,
    dtype: Any,
    device: Any,
    pad_id: int,
) -> float:
    """정답 토큰 수로 가중 평균한 손실(teacher forcing). 학습 손실과 같은 방식이다."""
    import torch

    was_training = model.training
    model.eval()
    total, count = 0.0, 0
    with torch.no_grad():
        for i in range(0, len(features), micro_batch):
            batch = collate(features[i : i + micro_batch], pad_id)
            n = answer_tokens(batch)
            with _autocast(device, dtype):
                loss = model(**to_tensors(batch, device)).loss
            total += float(loss) * n
            count += n
    model.train(was_training)
    return total / count


def train_steps(
    model: Any,
    params: list[Any],
    features: list[dict[str, Any]],
    plan: list[list[list[int]]],
    cfg: TrialConfig,
    *,
    dtype: Any,
    device: Any,
    pad_id: int,
    eval_features: list[dict[str, Any]],
    log: Any,
    scaler: Any = None,
    on_update: Callable[[int], None] | None = None,
) -> dict[str, Any]:
    """optimizer 업데이트를 cfg.steps회 한다. 0회 · eval_every회마다 · 마지막에 검증 손실을 잰다.

    on_update(업데이트 수)는 성공한 업데이트 뒤 파라미터 유한성 검사를 통과했을 때만 부른다
    (fp16 GradScaler가 건너뛴 시도에는 부르지 않는다). 본 학습의 중간 어댑터 저장에 쓴다.

    손실은 업데이트 한 번에 들어간 정답 토큰 전체의 평균이다(micro-batch마다 토큰 수 비중).
    fp16 GradScaler가 기울기 overflow로 건너뛴 시도는 업데이트로 세지 않는다(정상).
    손실이 유한하지 않거나, scaler 없이 기울기가 유한하지 않거나, 기울기 값은 유한한데
    크기(norm)만 넘치거나, 업데이트 뒤 파라미터가 유한하지 않으면 기록하고 TrialAbort로 멈춘다.
    """
    import torch

    optimizer = torch.optim.AdamW(params, lr=cfg.lr, weight_decay=0.0)
    if scaler is None:
        scaler = torch.amp.GradScaler(device.type, enabled=dtype == torch.float16)
    use_scaler = scaler.is_enabled()
    train_log: list[dict[str, Any]] = []
    eval_log: list[dict[str, Any]] = []

    def abort(reason: str, **info: Any) -> TrialAbort:
        log.write({"event": "abort", "reason": reason, **info})
        print(f"  [중단] {reason}")
        return TrialAbort(reason)

    def evaluate(update: int) -> None:
        value = eval_loss(model, eval_features, cfg.micro_batch, dtype, device, pad_id)
        entry = {"event": "eval", "update": update, "eval_loss": value}
        eval_log.append(entry)
        log.write(entry)
        print(f"  검증 손실 (업데이트 {update}회): {value:.4f}")
        if not math.isfinite(value):
            raise abort(f"검증 손실이 유한하지 않습니다(업데이트 {update}회)", update=update)

    evaluate(0)
    model.train()
    updates = attempts = skipped = 0
    start = time.perf_counter()
    for micro_batches in plan:
        if updates >= cfg.steps:
            break
        attempts += 1
        step_start = time.perf_counter()
        lr = lr_at(cfg, updates)
        for group in optimizer.param_groups:
            group["lr"] = lr
        optimizer.zero_grad(set_to_none=True)
        batches = [collate([features[i] for i in idx], pad_id) for idx in micro_batches]
        counts = [answer_tokens(batch) for batch in batches]
        total = sum(counts)
        if total == 0:
            raise ValueError(f"시도 {attempts}: 정답 토큰이 없습니다")
        step_loss = 0.0
        for batch, n in zip(batches, counts, strict=True):
            with _autocast(device, dtype):
                loss = model(**to_tensors(batch, device)).loss
            weight = n / total  # 이 업데이트의 정답 토큰 중 이 micro-batch 비중
            step_loss += float(loss.detach()) * weight
            scaler.scale(loss * weight).backward()
        if not math.isfinite(step_loss):
            raise abort("학습 손실이 유한하지 않습니다", attempt=attempts, train_loss=step_loss)
        scaler.unscale_(optimizer)
        # 자르기(clip) 전에 기울기 값 자체를 본다. 크기가 inf면 clip이 기울기를 0으로 만든다.
        grads_finite = count_nonfinite(p.grad for p in params if p.grad is not None) == 0
        grad_norm = float(torch.nn.utils.clip_grad_norm_(params, cfg.max_grad_norm))
        if not math.isfinite(grad_norm):
            if grads_finite:  # scaler는 건너뛰지 않고, 0이 된 기울기로 업데이트된다
                reason = "기울기 값은 유한한데 기울기 크기(norm)가 유한하지 않습니다"
            elif not use_scaler:
                reason = "기울기가 유한하지 않습니다(scaler가 없어 건너뛸 수 없음)"
            else:  # fp16 overflow: scaler가 이번 시도를 건너뛴다(정상)
                reason = ""
            if reason:
                raise abort(reason, attempt=attempts, grad_norm=grad_norm)
        scale = scaler.get_scale()
        scaler.step(optimizer)
        scaler.update()
        did_update = not use_scaler or scaler.get_scale() >= scale  # 줄었으면 건너뛴 것
        if did_update:
            updates += 1
            bad = count_nonfinite(params)
            if bad:
                raise abort(
                    f"업데이트 뒤 유한하지 않은 파라미터 {bad}개", attempt=attempts, update=updates
                )
            if on_update is not None:
                on_update(updates)
        else:
            skipped += 1
        entry = {
            "event": "train",
            "attempt": attempts,
            "update": updates if did_update else None,
            "skipped": not did_update,
            "train_loss": step_loss,
            "answer_tokens": total,
            "grad_norm": grad_norm,
            "lr": lr,
            "step_sec": round(time.perf_counter() - step_start, 3),
            "elapsed_sec": round(time.perf_counter() - start, 1),
        }
        train_log.append(entry)
        log.write(entry)
        print(f"  시도 {attempts} · 업데이트 {updates}/{cfg.steps} · 학습 손실 {step_loss:.4f}")
        if did_update and (updates % cfg.eval_every == 0 or updates == cfg.steps):
            evaluate(updates)
    return {
        "updates": updates,
        "attempts": attempts,
        "skipped": skipped,
        "plan_exhausted": updates < cfg.steps,
        "train": train_log,
        "eval": eval_log,
        "train_sec": round(time.perf_counter() - start, 1),
    }


def generate_one(
    model: Any, tokenizer: Any, record: dict[str, Any], max_new_tokens: int, device: Any
) -> dict[str, Any]:
    """저장된 프롬프트로 greedy 생성. 디코딩은 서비스(HFBackend)와 같다."""
    import torch

    ids = prompt_ids(tokenizer, record)
    input_ids = torch.tensor([ids], dtype=torch.long, device=device)
    start = time.perf_counter()
    with torch.no_grad():
        output = model.generate(
            input_ids=input_ids,
            attention_mask=torch.ones_like(input_ids),
            max_new_tokens=max_new_tokens,
            do_sample=False,
        )
    new_tokens = output[0][len(ids) :].tolist()
    return {
        "text": tokenizer.decode(new_tokens, skip_special_tokens=True).strip(),
        "finish_reason": finish_reason(new_tokens, eos_ids(model, tokenizer), max_new_tokens),
        "new_tokens": len(new_tokens),
        "generate_sec": round(time.perf_counter() - start, 2),
    }


def generate_and_score(
    model: Any,
    tokenizer: Any,
    records: list[dict[str, Any]],
    cfg: TrialConfig,
    device: Any,
    label: str,
    path: Path,
    log: Any,
) -> list[dict[str, Any]]:
    """문항마다 생성 · 채점해 바로 기록한다. 생성 중 오류는 문항 ID와 함께 남기고 멈춘다."""
    scores = []
    for record in records:
        try:
            out = generate_one(model, tokenizer, record, cfg.max_new_tokens, device)
        except Exception as exc:  # OOM 등. 기록한 뒤 그대로 올려 보낸다
            error = {
                "model": label,
                "id": record["id"],
                "stage": "generate",
                "error": f"{type(exc).__name__}: {exc}"[:500],
            }
            append_jsonl(path, error)
            log.write({"event": "generate_error", **error})
            raise
        score = score_output(record, out["text"], out["finish_reason"])
        gold = record["messages"][2]["content"] if len(record["messages"]) > 2 else None
        append_jsonl(
            path, {"model": label, "id": record["id"], **out, "gold": gold, "score": score}
        )
        scores.append(score)
        result = "형식 통과" if score["format_ok"] else score["error"]
        print(f"  {label} {record['id']} {record['behavior']}: {result}")
    return scores


def run_trial(
    cfg: TrialConfig,
    data_info: dict[str, Any],
    train_records: list[dict[str, Any]],
    valid_records: list[dict[str, Any]],
    eval_records: list[dict[str, Any]],
    run_dir: Path,
    log: RunLog,
    summary: dict[str, Any],
    spec: dict[str, Any] | None = None,
    probe_records: list[dict[str, Any]] | None = None,
) -> None:
    import torch
    from safetensors.torch import load_file

    if not torch.cuda.is_available():
        raise RuntimeError("GPU(CUDA)가 필요합니다. Colab이면 런타임 유형을 GPU로 바꾸세요")
    device = torch.device("cuda")
    dtype = resolve_dtype(cfg.compute_dtype)
    memory: dict[str, Any] = {}
    summary["memory"] = memory  # 단계별 GPU 메모리(중간에 멈춰도 그때까지 남는다)
    set_check(summary, log, "data", True, data_info["sha256"])
    set_check(summary, log, "eval_items", True, [r["id"] for r in eval_records])
    versions = package_versions()
    mismatch = pin_mismatch(versions)
    if mismatch:
        print(f"  [주의] 고정 버전과 다른 패키지(기록만 하고 계속): {mismatch}")

    spec = V1_SPEC if spec is None else spec
    scheduler = (
        f"선형 워밍업 {cfg.warmup_steps}스텝 뒤 "
        + ("cosine으로 0까지 감소" if cfg.scheduler == "cosine" else "고정")
        if cfg.warmup_steps
        else cfg.scheduler
    )
    config = {
        "trial_version": spec["version"],
        "trial_spec": spec,
        "purpose": PURPOSE,
        "settings": {
            **asdict(cfg),
            "effective_batch": cfg.effective_batch,
            "compute_dtype_resolved": str(dtype).removeprefix("torch."),
            "optimizer": "AdamW(weight_decay=0)",
            "scheduler": scheduler,
            "loss": "정답 토큰 가중 평균(업데이트 하나 안의 micro-batch를 토큰 수로 가중)",
            "quantization": "4bit NF4 + double quant",
            "gradient_checkpointing": True,
            "lora_targets": list(LORA_TARGETS),
        },
        "settings_note": "시험 설정이다. 성능이 검증된 값이 아니다.",
        "step_definition": (
            "steps = optimizer 업데이트 횟수. fp16 GradScaler가 건너뛴 시도는 세지 않는다."
        ),
        "data": data_info,
        "eval_items": [list(item) for item in EVAL_ITEMS],
        "packages": versions,
        "packages_pinned": PINNED_PACKAGES,
        "packages_mismatch": mismatch,
        "gpu": {
            "name": torch.cuda.get_device_name(0),
            "capability": list(torch.cuda.get_device_capability(0)),
            "cuda": torch.version.cuda,
        },
        "code": {
            "git_commit": td._git("rev-parse", "HEAD"),
            "git_dirty_files": td._git("status", "--porcelain", "--", ".").splitlines(),
            "sha256": {name: sha256_file(td.CODE_DIR / name) for name in CODE_FILES},
        },
        "reproducibility": "같은 seed라도 장비 · 버전이 다르면 같은 결과를 보장하지 않는다.",
        "created_at": datetime.now(UTC).isoformat(),
    }
    write_json(run_dir / "config.json", config)

    random.seed(cfg.seed)
    torch.manual_seed(cfg.seed)
    torch.cuda.manual_seed_all(cfg.seed)

    print("[1/5] 베이스 모델 불러오기 (4bit)")
    start = time.perf_counter()
    tokenizer, model = load_base(cfg, dtype)
    load_sec = round(time.perf_counter() - start, 1)
    memory["base_loaded"] = cuda_memory()
    template_sha = hashlib.sha256(tokenizer.chat_template.encode()).hexdigest()
    if template_sha != data_info["chat_template_sha256"]:
        raise ValueError("토크나이저 채팅 템플릿이 synth-v0.1을 만들 때와 다릅니다")
    eos_id = tokenizer.eos_token_id
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else eos_id

    print("[2/5] 토큰열 · labels 검사")
    train_feats = make_features(tokenizer, train_records)
    valid_feats = make_features(tokenizer, valid_records)
    by_id = {f["id"]: f for f in train_feats + valid_feats}
    eval_feats = [by_id[r["id"]] for r in eval_records]
    plan = plan_batches(
        len(train_feats), cfg.micro_batch, cfg.grad_accum, cfg.max_attempts, cfg.seed
    )
    problems = check_features(train_feats + valid_feats, eos_id, cfg.max_len)
    for micro_batches in plan:
        for idx in micro_batches:
            problems += check_batch(collate([train_feats[i] for i in idx], pad_id))
    labels_detail = {
        "features": len(train_feats) + len(valid_feats),
        "max_len": cfg.max_len,
        "longest": max(len(f["input_ids"]) for f in train_feats + valid_feats),
        "planned_micro_batches": sum(len(step) for step in plan),
        "eos_id": eos_id,
        "pad_id": pad_id,
    }
    set_check(summary, log, "labels", not problems, problems[:10] or labels_detail)
    if problems:
        raise ValueError(f"labels 검사 실패: {problems[0]}")

    model = add_lora(model, cfg)
    named = [(name, p) for name, p in model.named_parameters() if p.requires_grad]
    layers = getattr(model.config, "num_hidden_layers", None)
    expected = 2 * len(LORA_TARGETS) * layers if layers else None
    report, problems = trainable_report(
        [(name, p.numel(), str(p.dtype)) for name, p in named], expected
    )
    set_check(summary, log, "lora_only", not problems, {**report, "problems": problems})
    if problems:
        raise ValueError(f"학습 파라미터 검사 실패: {problems[0]}")
    before = snapshot(named)

    print(f"[3/5] 학습: 업데이트 {cfg.steps}회 · 유효 배치 {cfg.effective_batch} · {dtype}")
    result = train_steps(
        model,
        [p for _, p in named],
        train_feats,
        plan,
        cfg,
        dtype=dtype,
        device=device,
        pad_id=pad_id,
        # valid가 없으면(trial-v2: 검증을 학습에 합침) 고정 10건 손실만 참고로 잰다
        eval_features=valid_feats or eval_feats,
        log=log,
    )
    keys = ("updates", "attempts", "skipped", "plan_exhausted", "train_sec")
    summary["training"] = {k: result[k] for k in keys}
    summary["losses"] = {
        "note": LOSS_NOTE,
        "train": [e["train_loss"] for e in result["train"]],
        "eval": {e["update"]: e["eval_loss"] for e in result["eval"]},
    }
    summary["batch_tasks"] = batch_task_table(plan, train_records, result["attempts"])
    main_steps = spec.get("main_plan", {}).get("steps")
    summary["main_estimate"] = main_estimate(result["train"], main_steps) if main_steps else None
    set_check(summary, log, "updates", result["updates"] == cfg.steps, summary["training"])
    applied = [e for e in result["train"] if not e["skipped"]]
    values = (
        [e["train_loss"] for e in result["train"]]
        + [e["eval_loss"] for e in result["eval"]]
        + [e["grad_norm"] for e in applied]
    )
    finite = bool(values) and all(math.isfinite(v) for v in values)
    set_check(summary, log, "losses_finite", finite, summary["losses"])
    after = snapshot(named)
    change, problems = lora_change(before, after)
    set_check(summary, log, "lora_changed", not problems, {**change, "problems": problems})
    memory["trained"] = cuda_memory()

    print("[4/5] 어댑터 저장 → 저장 파일 · 새 베이스에 다시 붙인 어댑터 비교")
    trained_eval10 = eval_loss(model, eval_feats, cfg.micro_batch, dtype, device, pad_id)
    adapter_dir = run_dir / "adapter"
    model.save_pretrained(adapter_dir)
    write_json(adapter_dir / "trial_config.json", config)
    if spec.get("diagnostic"):
        (adapter_dir / DIAGNOSTIC_FILE).write_text(DIAGNOSTIC_TEXT, encoding="utf-8")
    saved = sorted(p.name for p in adapter_dir.iterdir())
    set_check(
        summary, log, "adapter_saved", {"adapter_config.json", ADAPTER_FILE} <= set(saved), saved
    )
    trained_lora = {lora_key(name): t for name, t in after.items()}
    file_path = adapter_dir / ADAPTER_FILE
    file_lora = (
        {lora_key(k): v for k, v in load_file(file_path).items()} if file_path.exists() else {}
    )
    detail, problems = compare_tensors(trained_lora, file_lora)
    set_check(summary, log, "adapter_file_matches", not problems, {**detail, "problems": problems})
    del model, named, before, after, file_lora
    gc.collect()
    torch.cuda.empty_cache()
    memory["freed"] = cuda_memory()
    torch.cuda.reset_peak_memory_stats()  # 아래 단계의 최대값을 학습과 따로 본다

    from peft import PeftModel

    _, base = load_base(cfg, dtype)  # 학습에 쓴 모델과 무관한 새 베이스
    base.eval()
    memory["reloaded_base"] = cuda_memory()
    base_eval10 = eval_loss(base, eval_feats, cfg.micro_batch, dtype, device, pad_id)
    samples = run_dir / "samples.jsonl"
    print("[5/5] 고정 검증 10건 생성 · 채점 (greedy, 복구 없음)")
    base_scores = []
    if cfg.with_base:
        base_scores = generate_and_score(
            base, tokenizer, eval_records, cfg, device, "base", samples, log
        )
    probe_path = run_dir / "probe_samples.jsonl"
    probe_base: list[dict[str, Any]] = []
    if probe_records and cfg.with_base:
        print(f"  틀 밖 질문 {len(probe_records)}건 생성 (학습 전)")
        probe_base = generate_and_score(
            base, tokenizer, probe_records, cfg, device, "base", probe_path, log
        )
    tuned = PeftModel.from_pretrained(base, adapter_dir)
    tuned.eval()
    detail, problems = compare_tensors(trained_lora, lora_state(tuned))
    set_check(summary, log, "adapter_reloaded", not problems, {**detail, "problems": problems})
    del trained_lora
    reloaded_eval10 = eval_loss(tuned, eval_feats, cfg.micro_batch, dtype, device, pad_id)
    summary["reload_loss"] = {
        "note": RELOAD_LOSS_NOTE,
        "eval10_trained": trained_eval10,
        "eval10_reloaded": reloaded_eval10,
        "eval10_base": base_eval10,
        "abs_diff_trained_reloaded": abs(reloaded_eval10 - trained_eval10),
    }
    tuned_scores = generate_and_score(
        tuned, tokenizer, eval_records, cfg, device, "adapter", samples, log
    )
    probe_tuned: list[dict[str, Any]] = []
    if probe_records:
        print(f"  틀 밖 질문 {len(probe_records)}건 생성 (학습 후)")
        probe_tuned = generate_and_score(
            tuned, tokenizer, probe_records, cfg, device, "adapter", probe_path, log
        )
        summary["probe"] = {
            "note": "틀 밖 질문 형식 · 인용 채점(참고). 지표 표는 sllm.probe_report로 만든다.",
            "base": score_summary(probe_base) if probe_base else None,
            "adapter": score_summary(probe_tuned),
        }
    memory["generated"] = cuda_memory()
    set_check(
        summary,
        log,
        "generated",
        len(tuned_scores) == len(eval_records),
        score_summary(tuned_scores),
    )
    summary["scores"] = {
        "note": "비교 참고용이다. 이 점수로 모델이나 설정을 고르지 않는다.",
        "adapter": score_summary(tuned_scores),
        "base": score_summary(base_scores) if cfg.with_base else None,
    }
    summary["timing"] = {
        "base_load_sec": load_sec,
        "train_sec": result["train_sec"],
        "step_sec": [e.get("step_sec") for e in result["train"]],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="#036 시험 학습(trial-v1 · trial-v2): 학습 절차만 점검"
    )
    parser.add_argument(
        "--data", type=Path, required=True, help="synth-v0.1 폴더(train · valid · manifest)"
    )
    parser.add_argument("--out", type=Path, default=Path("outputs/sllm/train_trial"))
    parser.add_argument("--steps", type=int, default=20, help="optimizer 업데이트 횟수")
    parser.add_argument("--micro-batch", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--compute-dtype", choices=("auto", "bf16", "fp16", "fp32"), default="auto")
    parser.add_argument("--max-new-tokens", type=int, default=td.MAX_GOLD_TOKENS)
    parser.add_argument("--no-base", action="store_true", help="베이스 답 생성을 건너뛴다")
    parser.add_argument("--seed", type=int, default=td.SEED)
    parser.add_argument(
        "--config",
        type=Path,
        help="trial-v2 설정 파일(JSON). 주면 위의 학습 설정 옵션 대신 이 파일 값을 쓴다",
    )
    parser.add_argument(
        "--probe",
        type=Path,
        help="진단용 틀 밖 질문(jsonl). 학습 전 · 후 모델로 답을 만든다. "
        "설정의 probe_sha256과 대조",
    )
    return parser.parse_args(argv)


def config_from_args(args: argparse.Namespace) -> TrialConfig:
    return TrialConfig(
        steps=args.steps,
        micro_batch=args.micro_batch,
        grad_accum=args.grad_accum,
        max_attempts=2 * args.steps,
        compute_dtype=args.compute_dtype,
        max_new_tokens=args.max_new_tokens,
        with_base=not args.no_base,
        seed=args.seed,
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.config:
        cfg, spec = load_spec(args.config)
    else:
        cfg, spec = config_from_args(args), V1_SPEC
    cfg.check()
    expected = spec.get("expected_sha256")  # v1은 None → synth-v0.1 고정 해시
    # 다르면 결과 폴더를 만들기 전에 멈춘다. expected에 없는 파일(test.jsonl 등)은 열지 않는다
    data_info = verify_data(args.data, expected, spec["data_version"])
    probe_records = load_probe(args.probe, spec.get("probe_sha256")) if args.probe else None
    train_records = read_jsonl(args.data / "train.jsonl")
    if spec.get("eval_source", "valid") == "train":  # 검증을 학습에 합친 데이터: valid 없음
        valid_records: list[dict[str, Any]] = []
        eval_records = pick_eval(train_records)
    else:
        valid_records = read_jsonl(args.data / "valid.jsonl")
        eval_records = pick_eval(valid_records)
    run_dir = args.out / run_name(cfg, spec["version"], spec["data_version"])
    run_dir.mkdir(parents=True, exist_ok=False)
    log = RunLog(run_dir / "log.jsonl")
    started = time.perf_counter()
    summary: dict[str, Any] = {
        "trial_version": spec["version"],
        "purpose": spec.get("purpose", PURPOSE),
        "judgement_note": "20스텝으로는 설정의 좋고 나쁨을 판단할 수 없다. 숫자는 절차 점검용이다.",
        "run_dir": str(run_dir),
        "checks": {},
    }
    try:
        run_trial(
            cfg,
            data_info,
            train_records,
            valid_records,
            eval_records,
            run_dir,
            log,
            summary,
            spec,
            probe_records,
        )
    except Exception as exc:
        summary["error"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        summary["passed"] = passed(summary)
        summary["total_sec"] = round(time.perf_counter() - started, 1)
        write_json(run_dir / "summary.json", summary)
        print(f"절차 점검 {'통과' if summary['passed'] else '실패'} · 저장: {run_dir}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
