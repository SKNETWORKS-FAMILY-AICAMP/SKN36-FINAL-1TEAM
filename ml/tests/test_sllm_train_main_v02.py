"""main-v0.2 학습 코드 테스트. GPU 없이 돈다(가짜 소형 probe · 가짜 파일만)."""

from __future__ import annotations

import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from sllm import probe_set_v2 as p2
from sllm import real_f_rerun as rf
from sllm import train_main as tm
from sllm import train_main_v02 as tm2
from sllm import train_trial as tt

torch = pytest.importorskip("torch")

_spec = importlib.util.spec_from_file_location(
    "probe_v2_helpers", Path(__file__).parent / "test_sllm_probe_set_v2.py"
)
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    """가짜 probe(60건) · 가짜 realF 폴더 · 가짜 r4 폴더(train · test · manifest)."""
    root = tmp_path_factory.mktemp("v02")
    real, exposure, r3 = _helpers._write_inputs(root)
    records, _ = p2.build(real, exposure, r3, pinned=None)
    probe_dir = root / tm2.PROBE_NAME
    probe_dir.mkdir()
    probe = probe_dir / "probe.jsonl"
    probe.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                     encoding="utf-8")  # fmt: skip
    (probe_dir / "manifest.json").write_text("{}", encoding="utf-8")
    realf = root / tm2.REALF_NAME
    rf.build(probe, realf, pinned=None)
    data = root / tm2.R4_NAME
    data.mkdir()
    (data / "train.jsonl").write_text('{"id": "a"}\n', encoding="utf-8")
    (data / "test.jsonl").write_text('{"id": "열면 안 됨"}\n', encoding="utf-8")
    manifest = {
        "data_version": "synth-v0.2",
        "files_sha256": {"train.jsonl": tt.sha256_file(data / "train.jsonl")},
    }
    (data / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")  # fmt: skip
    return {"probe_dir": probe_dir, "probe": probe, "realf": realf, "data": data}


def _spec_for(inputs):
    cfg, spec = tm2.load_config()
    spec = {
        **spec,
        "expected_sha256": {"train.jsonl": tt.sha256_file(inputs["data"] / "train.jsonl")},
        "probe_sha256": tt.sha256_file(inputs["probe"]),
        "realf_sha256": tt.sha256_file(inputs["realf"] / tm2.REALF_FILE),
    }
    return cfg, spec


def test_config_only_data_differs_from_v01():
    cfg, spec = tm2.load_config()
    v01 = json.loads(tm.CONFIG.read_text(encoding="utf-8"))
    assert spec["settings"] == v01["settings"] and spec["checkpoints"] == v01["checkpoints"]
    assert spec["probe_sha256"] == v01["probe_sha256"]
    assert spec["expected_sha256"] != v01["expected_sha256"]
    assert spec["expected_sha256"]["train.jsonl"].startswith("8fd83f8a96c8c529")
    assert list(spec["expected_sha256"]) == ["train.jsonl"]
    assert (cfg.steps, cfg.micro_batch, cfg.grad_accum, cfg.lr) == (540, 2, 2, 1e-4)
    assert spec["version"] == tm2.MAIN_VERSION == "main-v0.2"
    assert spec["realf_variant"] == "f_keep" and spec["data_label"] == "synth-v0.2-r4"


def test_load_config_refuses_changed_settings(tmp_path):
    spec = json.loads(tm2.CONFIG.read_text(encoding="utf-8"))
    spec["settings"]["lr"] = 2e-4
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="main-v0.1과 다릅니다"):
        tm2.load_config(path)


def test_load_realf_checks_hash_and_variant(inputs):
    _cfg, spec = _spec_for(inputs)
    records = tm2.load_realf(inputs["realf"], spec)
    assert len(records) == 15
    assert all(r["meta"]["probe"]["variant"] == "f_keep" for r in records)
    with pytest.raises(ValueError, match="해시"):
        tm2.load_realf(inputs["realf"], {**spec, "realf_sha256": "0" * 64})


def test_bundle_files_exclude_test_and_mapping(inputs):
    assert (inputs["realf"] / "mapping.json").exists()
    arcs = [arc for _p, arc in tm2.bundle_files(inputs["data"], inputs["probe_dir"],
                                                inputs["realf"])]  # fmt: skip
    names = {Path(a).name for a in arcs}
    assert "test.jsonl" not in names and "mapping.json" not in names
    assert "probe_f_shuffle.jsonl" not in names and "probe_long.jsonl" not in names
    assert f"ml/outputs/sllm/train_data/{tm2.R4_NAME}/train.jsonl" in arcs
    assert f"ml/outputs/sllm/probe/{tm2.REALF_NAME}/{tm2.REALF_FILE}" in arcs
    assert f"ml/sllm/trial_configs/{tm2.CONFIG.name}" in arcs
    assert f"ml/sllm/trial_configs/{tm.CONFIG.name}" in arcs  # 설정 동일성 검사에 필요
    assert "ml/sllm/train_main_v02.py" in arcs and "ml/sllm/main_report_v02.py" in arcs


def test_make_bundle_and_verify(inputs, tmp_path, monkeypatch):
    cfg, spec = _spec_for(inputs)
    monkeypatch.setattr(tm2, "load_config", lambda path=tm2.CONFIG: (cfg, spec))
    path = tm2.make_bundle(inputs["data"], inputs["probe_dir"], inputs["realf"], tmp_path / "out")
    z = zipfile.ZipFile(path)
    names = z.namelist()
    assert tm2.SCRIPT_NAME in names and "BUNDLE_FILES.json" in names
    assert not any(Path(n).name in tm2.FORBIDDEN for n in names)
    root = tmp_path / "unzipped"
    z.extractall(root)
    assert tm2.verify_bundle(root / "BUNDLE_FILES.json")["files"] == len(names) - 2
    (root / "ml/sllm/train_main_v02.py").write_text("# 바뀜\n", encoding="utf-8")
    with pytest.raises(ValueError, match="해시"):
        tm2.verify_bundle(root / "BUNDLE_FILES.json")


def test_make_bundle_refuses_wrong_train_hash(inputs, tmp_path):
    with pytest.raises(ValueError, match="해시"):
        tm2.make_bundle(inputs["data"], inputs["probe_dir"], inputs["realf"], tmp_path / "out")


def test_run_script_same_install_as_v01():
    script = tm2.run_script()
    v01_head = tm.run_script().split("python -m sllm.train_main run")[0]
    body = v01_head.split("set -euo pipefail\n", 1)[1]
    assert body in script  # 설치 · 사전 점검은 v0.1과 글자까지 같다
    assert "sllm.train_main_v02 run" in script and "sllm.train_main run" not in script
    assert tm2.R4_NAME in script and f"--realf outputs/sllm/probe/{tm2.REALF_NAME}" in script
    assert "--bundle-files ../BUNDLE_FILES.json" in script
    assert "test.jsonl" not in script and "mapping.json" not in script
    assert script.index("사전 점검 통과") < script.index("sllm.train_main_v02 run")


class FakePeft(torch.nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.lora_A = torch.nn.ParameterDict({"default": torch.nn.Parameter(torch.ones(2, 2))})

    def save_pretrained(self, out: Path) -> None:
        from safetensors.torch import save_file

        out.mkdir(parents=True)
        (out / "adapter_config.json").write_text("{}", encoding="utf-8")
        state = {tt.lora_key(k): v.detach().clone() for k, v in self.named_parameters()}
        save_file(state, str(out / tt.ADAPTER_FILE))


def test_checkpoint_saver_writes_v02_note(tmp_path):
    summary = {"checks": {}}
    saver = tm2.CheckpointSaver(FakePeft(), tmp_path, {"main_version": "main-v0.2"}, summary,
                                tt.RunLog(tmp_path / "log.jsonl"))  # fmt: skip
    for step in range(1, 541):
        saver(step)
    assert sorted(saver.saved) == [270, 540]
    for out in saver.saved.values():
        assert (out / tm2.MAIN_NOTE_FILE).read_text(encoding="utf-8") == tm2.MAIN_NOTE
        assert not (out / tm.MAIN_NOTE_FILE).exists()
    assert summary["checks"]["adapter_saved_ep2"]["ok"]


def test_run_dir_and_config_point_to_v02():
    cfg, spec = tm2.load_config()
    name = tt.run_name(cfg, tm2.MAIN_VERSION, spec["data_label"])
    assert name.startswith("main-v0.2_synth-v0.2-r4_seed42_")
    assert "main-v0.2" in tm2.MAIN_NOTE and "r4" in tm2.MAIN_NOTE
    assert tm2.MAIN_NOTE_FILE != tm.MAIN_NOTE_FILE
    assert "새 LoRA" in tm2.START_NOTE


def test_token_stats():
    feats = [
        {"input_ids": [1, 2, 3, 4], "labels": [-100, -100, 3, 4]},
        {"input_ids": [1, 2], "labels": [-100, 2]},
    ]
    got = tm2.token_stats(feats)
    assert got["tokens_total"] == 6 and got["tokens_max"] == 4 and got["tokens_mean"] == 3.0
    assert got["answer_tokens_total"] == 3 and got["answer_tokens_mean"] == 1.5


def test_code_files_exist():
    for name in tm2.CODE_FILES:
        assert (Path(tm2.__file__).parent / name).exists(), name


def test_run_glue_without_gpu(inputs, tmp_path, monkeypatch):
    """입력 확인 → 결과 폴더(main-v0.2 이름) → 요약 · zip. 학습 · 생성(run_main)은 가짜로 바꾼다."""
    import argparse

    cfg, spec = _spec_for(inputs)
    monkeypatch.setattr(tm2, "load_config", lambda path=tm2.CONFIG: (cfg, spec))
    seen = {}

    def fake_run_main(cfg_, spec_, data_info, train, probe, realf, run_dir, log, summary):
        seen.update(probe=len(probe), realf=len(realf), train=len(train))
        for name in tm2.REQUIRED_CHECKS:
            if name not in summary["checks"]:
                tt.set_check(summary, log, name, True, "가짜")

    monkeypatch.setattr(tm2, "run_main", fake_run_main)
    args = argparse.Namespace(
        config=tm2.CONFIG,
        data=inputs["data"],
        probe=inputs["probe"],
        realf=inputs["realf"],
        bundle_files=None,
        out=tmp_path / "runs",
    )
    assert tm2.run(args) == 0
    (run_dir,) = [p for p in (tmp_path / "runs").iterdir() if p.is_dir()]
    assert run_dir.name.startswith("main-v0.2_synth-v0.2-r4_seed42_")
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["passed"] and summary["main_version"] == "main-v0.2"
    assert seen == {"probe": 60, "realf": 15, "train": 1}
    assert (tmp_path / "runs" / f"{run_dir.name}.zip").exists()
