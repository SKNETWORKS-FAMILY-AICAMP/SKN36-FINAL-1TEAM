"""조각의 벡터 파일(npz). 글의 해시로 찾으므로 글이 그대로인 조각은 다시 계산하지 않는다."""

import hashlib
import os

import numpy as np


def text_hash(prefix: str, text: str) -> str:
    return hashlib.sha256((prefix + text).encode()).hexdigest()


def vector_file(folder: str, model_name: str) -> str:
    return os.path.join(folder, f"embeddings_{model_name}.npz")


def read_vectors(path: str) -> dict[str, np.ndarray]:
    if not os.path.exists(path):
        return {}
    with np.load(path) as saved:
        return dict(zip(saved["keys"].tolist(), saved["vectors"], strict=True))


def save_vectors(path: str, vectors: dict[str, np.ndarray]) -> None:
    """다 쓴 뒤에 이름을 바꾼다: 쓰다가 멈춰도 전에 저장한 벡터가 남는다"""
    part = path + ".part.npz"
    np.savez(part, keys=np.array(list(vectors)), vectors=np.stack(list(vectors.values())))
    os.replace(part, path)
