"""파일명 전환 중 ID·검수 보존과 검사 모드의 저장 금지를 확인한다."""

import importlib

import pytest


@pytest.fixture(autouse=True)
def configured_root(tmp_path, monkeypatch):
    monkeypatch.setenv("FITCH_INGREDIENT_ROOT", str(tmp_path))


def load(name):
    return importlib.import_module(f"data.pipelines.ingredient_preprocessing.{name}")


def test_legacy_review_is_read_until_english_file_exists(tmp_path, monkeypatch):
    artifacts = load("common.artifacts")
    files = load("common.files")
    monkeypatch.setattr(artifacts, "OUT", tmp_path)
    path = artifacts.artifact_path("mx_match_candidates.csv")
    legacy = tmp_path / "멕시코_연결후보.csv"
    files.write_csv(legacy, ["candidate_id", "approve"], [["ID-1", "Y"]])
    assert files.read_csv(path) == [{"candidate_id": "ID-1", "approve": "Y"}]
    files.write_csv(path, ["candidate_id", "approve"], [["ID-2", "Y"]])
    assert files.read_csv(path) == [{"candidate_id": "ID-2", "approve": "Y"}]
    assert legacy.exists()


def test_existing_ingredient_ids_survive_filename_change(tmp_path, monkeypatch):
    artifacts = load("common.artifacts")
    files = load("common.files")
    ingredients = load("processors.ingredients")
    monkeypatch.setattr(artifacts, "OUT", tmp_path)
    files.write_csv(tmp_path / "성분ID.csv", ["key", "ingredient_id"], [["old", "FC-ING-000042"]])
    rows = [{"key": "old"}, {"key": "new"}]
    ingredients.assign_ids(rows)
    assert [r["ingredient_id"] for r in rows] == ["FC-ING-000042", "FC-ING-000043"]
    assert not (tmp_path / "ingredient_id_registry.csv").exists()


def test_mexico_check_does_not_write(tmp_path, monkeypatch):
    mx = load("processors.mx_candidates")
    monkeypatch.setattr(mx, "names_index", lambda: ({}, {}))
    monkeypatch.setattr(mx.regulation_gb_mx, "mexico", lambda find: ([], []))
    monkeypatch.setattr(mx, "latest_delivery", lambda: tmp_path)
    monkeypatch.setattr(mx, "read_csv", lambda path: [])
    monkeypatch.setattr(mx, "translations", dict)
    monkeypatch.setattr(mx, "chemical_names", dict)
    monkeypatch.setattr(mx, "artifact_path", lambda name: tmp_path / name)

    def forbidden_write(*args):
        raise AssertionError("검사 모드에서 저장을 시도함")

    monkeypatch.setattr(mx, "write_csv", forbidden_write)
    mx.main(check=True)
    assert list(tmp_path.iterdir()) == []


def test_flat_and_legacy_delivery_locations_are_supported(tmp_path, monkeypatch):
    paths = load("common.paths")
    monkeypatch.setattr(paths, "OUT", tmp_path)
    dated = tmp_path / "전달" / "2026-12-30"
    dated.mkdir(parents=True)
    assert paths.latest_delivery() == dated
    (tmp_path / "ingredient.csv").write_text("ingredient_id\n", encoding="utf-8")
    assert paths.latest_delivery() == tmp_path
    assert paths.delivery_folder() == tmp_path
