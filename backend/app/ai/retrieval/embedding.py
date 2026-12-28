"""글을 벡터로 바꾼다(CPU, ONNX). 모델 파일은 자동으로 받지 않고 지정한 폴더에서 읽는다."""

import os
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from backend.app.ai.retrieval.settings import EMBED_MODEL, EmbedModel

MODEL_FILE, TOKENIZER_FILE = "model.onnx", "tokenizer.json"
PAD_TOKEN = "<pad>"
DEFAULT_THREADS = 4
# onnxruntime은 기본으로 사용 통계를 Microsoft에 보낸다. 불러오기 전에 꺼야 한다
TELEMETRY_OFF_ENV = "ORT_DISABLE_TELEMETRY"


class Embedder:
    def __init__(
        self, model_dir: Path, model: EmbedModel = EMBED_MODEL, threads: int = DEFAULT_THREADS
    ) -> None:
        os.environ[TELEMETRY_OFF_ENV] = "1"
        # 저장된 벡터만 쓰는 곳과 단위 테스트에서는 이 두 패키지가 없어도 된다
        import onnxruntime
        from tokenizers import Tokenizer

        missing = [n for n in (MODEL_FILE, TOKENIZER_FILE) if not (model_dir / n).is_file()]
        if missing:
            raise FileNotFoundError(f"{model_dir}에 {', '.join(missing)}이 없음: {model.source}")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self.model = model
        self._session = onnxruntime.InferenceSession(
            str(model_dir / MODEL_FILE), options, providers=["CPUExecutionProvider"]
        )
        self._input_names = {item.name for item in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(model_dir / TOKENIZER_FILE))
        self._tokenizer.enable_truncation(model.max_tokens)
        self._tokenizer.enable_padding(
            pad_id=self._tokenizer.token_to_id(PAD_TOKEN), pad_token=PAD_TOKEN
        )

    def query(self, text: str) -> list[float]:
        return self.encode([self.model.query_prefix + text])[0].tolist()

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """앞말(query: / passage:)까지 붙은 글 → 길이 1인 벡터"""
        encoded = self._tokenizer.encode_batch(list(texts))
        ids = np.array([item.ids for item in encoded], dtype=np.int64)
        mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
        inputs = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._input_names:
            inputs["token_type_ids"] = np.zeros_like(ids)
        return mean_pool(self._session.run(None, inputs)[0], mask)


def mean_pool(hidden: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """빈칸을 뺀 낱말 벡터의 평균을 길이 1로 맞춘다"""
    pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
    return (pooled / np.linalg.norm(pooled, axis=1, keepdims=True)).astype(np.float32)
