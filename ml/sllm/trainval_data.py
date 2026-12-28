"""synth-v0.1의 학습 960건과 검증 120건을 합쳐 학습 1,080건짜리 새 데이터 버전을 만든다.

실행 (ml 폴더에서):
    python -m sllm.trainval_data \
        --src outputs/sllm/train_data/synth-v0.1_prompt-v3_seed42 \
        --out outputs/sllm/train_data/synth-v0.1-trainval_prompt-v3_seed42

왜: 멘토링(12/27) 피드백. 데이터가 작아 학습 90 : 테스트 10으로 쓴다(trial-v2).
- 원본 train.jsonl · valid.jsonl의 해시가 synth-v0.1 고정값과 같을 때만 만든다.
- test.jsonl은 열지도 복사하지도 않는다. 테스트 120건은 원본 폴더에 그대로 둔다.
- 줄을 바꾸지 않고 train 다음에 valid를 그대로 이어 붙인다(섞기는 학습 코드가 seed로 한다).
- 결과 폴더가 이미 있으면 멈춘다(덮어쓰지 않음).
- 검증 세트가 없어지므로 본 학습 스텝 수는 미리 고정하고, 결과를 보고 설정을 고르지 않는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sllm import train_trial as tt

DATA_VERSION = "synth-v0.1-trainval"
SOURCE_FILES = ("train.jsonl", "valid.jsonl")
NOTE = (
    "synth-v0.1 train 960 + valid 120을 합친 학습 전용 데이터(멘토링 12/27, 학습 90 : 테스트 10). "
    "test.jsonl은 열지도 복사하지도 않았다. 검증 세트가 없으므로 본 학습 스텝 수는 미리 "
    "고정하고 결과를 보고 설정을 고르지 않는다."
)


def merged_bytes(src: Path) -> bytes:
    """train · valid를 그대로 이어 붙인다. 각 파일 끝에 줄바꿈이 없으면 하나 넣는다."""
    parts = []
    for name in SOURCE_FILES:
        data = (src / name).read_bytes()
        parts.append(data if data.endswith(b"\n") else data + b"\n")
    return b"".join(parts)


def build(src: Path, out: Path, expected: dict[str, str] | None = None) -> dict[str, Any]:
    """새 폴더에 train.jsonl · manifest.json을 쓴다. 원본 해시가 다르면 아무것도 쓰지 않는다."""
    source_info = tt.verify_data(src, expected)  # train · valid만 연다
    data = merged_bytes(src)
    records = [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("합친 데이터에 같은 id가 있습니다")
    source_manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(data).hexdigest()
    manifest = {
        "data_version": DATA_VERSION,
        "source_data_version": source_info["data_version"],
        "source_sha256": source_info["sha256"],
        "files_sha256": {"train.jsonl": digest},
        "counts": {
            "train": len(records),
            "by_task": dict(sorted(Counter(r["task"] for r in records).items())),
            "from_source": {
                name: sum(1 for _ in (src / name).open(encoding="utf-8")) for name in SOURCE_FILES
            },
        },
        "prompt_version": source_manifest.get("prompt_version"),
        "contract": source_manifest.get("contract"),
        "gold_rules": source_manifest.get("gold_rules"),
        "tokenizer": source_manifest.get("tokenizer"),
        "note": NOTE,
        "created_at": datetime.now(UTC).isoformat(),
    }
    out.mkdir(parents=True, exist_ok=False)
    (out / "train.jsonl").write_bytes(data)
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="synth-v0.1 train + valid → synth-v0.1-trainval")
    parser.add_argument("--src", type=Path, required=True, help="synth-v0.1 폴더")
    parser.add_argument("--out", type=Path, required=True, help="새로 만들 폴더(없어야 함)")
    args = parser.parse_args(argv)
    manifest = build(args.src, args.out)
    print(f"{DATA_VERSION}: 학습 {manifest['counts']['train']}건 · {manifest['counts']['by_task']}")
    print(f"train.jsonl sha256 {manifest['files_sha256']['train.jsonl']} · 저장: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
