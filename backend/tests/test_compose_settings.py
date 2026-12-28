"""공용 설정 검사: 코드가 읽는 값과 compose·패키지 목록이 어긋나면 서버를 켤 때에야 드러난다."""

import re
import tomllib
from pathlib import Path

import pytest

from backend.app.ai.retrieval.connect import MODEL_DIR_ENV, NEO4J_ENV
from backend.app.core.reference_db import DATABASE_URL_ENV

ROOT = Path(__file__).resolve().parents[2]


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def backend_service() -> str:
    found = re.search(r"^  backend:\n(.*?)(?=^  \w|^\w)", read("compose.yaml"), re.M | re.S)
    assert found
    return found[1]


@pytest.mark.parametrize("name", [DATABASE_URL_ENV, *NEO4J_ENV, MODEL_DIR_ENV])
def test_compose_passes_the_names_the_code_reads(name: str) -> None:
    assert re.search(rf"^      {name}: ", backend_service(), re.M)


def test_search_is_on_only_when_the_model_folder_is_given() -> None:
    line = f"{MODEL_DIR_ENV}: ${{EMBED_MODEL_HOST_DIR:+/models/embedding}}"
    assert line in backend_service()
    assert ":/models/embedding:ro" in backend_service()


@pytest.mark.parametrize(
    ("name", "path"), [("FITCH_TL02_URL", "candidates"), ("FITCH_TL03_URL", "evidence")]
)
def test_lab_tools_use_real_data_only_with_the_reference_db(name: str, path: str) -> None:
    value = f"${{{DATABASE_URL_ENV}:+http://127.0.0.1:8001/api/ingredients/{path}}}"
    assert f"{name}: {value}" in backend_service()


def test_env_example_explains_every_compose_value() -> None:
    used = set(re.findall(r"\$\{(\w+)", read("compose.yaml")))
    explained = set(re.findall(r"^#? ?(\w+)=", read(".env.example"), re.M))
    assert used <= explained


@pytest.mark.parametrize("package", ["neo4j", "numpy", "onnxruntime", "tokenizers"])
def test_image_installs_the_packages_loaded_later(package: str) -> None:
    # 함수 안에서 불러오는 패키지라 빠져도 서버를 켜기 전에는 모른다
    group = tomllib.loads(read("pyproject.toml"))["dependency-groups"]["backend"]
    assert any(re.match(rf"{package}[<>=\[]", item) for item in group)
