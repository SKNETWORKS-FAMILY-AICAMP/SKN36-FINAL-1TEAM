"""논문 조각 → 벡터 파일

  python -X utf8 embed_chunks.py --data-dir <데이터 폴더> --model-dir <모델 폴더> [--threads 4]

읽는 것: 30번이 만든 rag_chunks.csv, <모델 폴더>의 model.onnx·tokenizer.json(자동으로 받지 않음)
만드는 것: 같은 폴더의 embeddings_<모델>.npz
이미 계산한 글은 건너뛴다. 중간에 멈춰도 다시 실행하면 저장한 곳부터 이어 간다.
"""

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import paths, rd
from _rag_settings import CHUNKS_FILE, rag_folder
from _rag_vectors import read_vectors, save_vectors, text_hash, vector_file

from backend.app.ai.retrieval.settings import EMBED_MODEL

BATCH = 16
SAVE_EVERY = 5000  # 이만큼 계산할 때마다 저장


def new_texts(chunks: list[dict], vectors: dict) -> dict[str, str]:
    """{글의 해시: 앞말을 붙인 글}. 비슷한 길이끼리 묶이게 짧은 것부터(빈칸 계산을 줄임)"""
    prefix = EMBED_MODEL.passage_prefix
    texts = {text_hash(prefix, c["content"]): prefix + c["content"] for c in chunks}
    waiting = [(len(text), key) for key, text in texts.items() if key not in vectors]
    return {key: texts[key] for _, key in sorted(waiting)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=4)
    args, _ = parser.parse_known_args()
    folder = rag_folder(paths()["OUT"])
    path = vector_file(folder, EMBED_MODEL.name)
    vectors = read_vectors(path)
    waiting = new_texts(rd(os.path.join(folder, CHUNKS_FILE)), vectors)
    print(f"저장된 벡터 {len(vectors)} · 새로 만들 글 {len(waiting)}", flush=True)
    if not waiting:
        return
    from backend.app.ai.retrieval.embedding import Embedder

    embedder = Embedder(args.model_dir, threads=args.threads)
    keys, started = list(waiting), time.monotonic()
    unsaved = 0
    for start in range(0, len(keys), BATCH):
        batch = keys[start : start + BATCH]
        found = embedder.encode([waiting[key] for key in batch])
        vectors.update(zip(batch, found, strict=True))
        unsaved += len(batch)
        if unsaved >= SAVE_EVERY:
            save_vectors(path, vectors)
            unsaved = 0
            spent = time.monotonic() - started
            print(f"{start + len(batch)}/{len(keys)} · {spent:.0f}초", flush=True)
    save_vectors(path, vectors)
    print(f"벡터 {len(vectors)}개 → {path}")


if __name__ == "__main__":
    main()
