"""main-v0.3 학습 코드 테스트. GPU 없이 돈다(가짜 소형 파일만)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sllm import real_d_diag as rd
from sllm import train_main_v02 as tm2
from sllm import train_main_v03 as tm3
from sllm import train_trial as tt


def test_settings_same_as_v02():
    cfg, spec = tm3.load_config()
    v02 = json.loads(tm2.CONFIG.read_text(encoding="utf-8"))
    assert spec["settings"] == v02["settings"] and spec["checkpoints"] == [270, 540]
    assert cfg.steps == 540 and spec["data_version"] == "synth-v0.3"
    assert spec["probe_sha256"] == v02["probe_sha256"]
    assert spec["realf_sha256"] == v02["realf_sha256"]


def test_config_refuses_changed_settings(tmp_path):
    spec = json.loads(tm3.CONFIG.read_text(encoding="utf-8"))
    spec["settings"]["lr"] = 0.0002
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="main-v0.2와 다릅니다"):
        tm3.load_config(path)


def _diag_dir(root: Path, status: str = rd.CONFIRMED, n: int = tm3.DIAG3_N) -> tuple[Path, dict]:
    folder = root / "evidence-v3-diag3"
    folder.mkdir()
    rows = [{"id": f"fake-{k:03d}", "behavior": "fake", "split": "probe",
             "messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]}
            for k in range(n)]  # fmt: skip
    path = folder / tm3.DIAG3_RECORDS
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    sha = tt.sha256_file(path)
    manifest = {"version": "evidence-v3-diag3", "files_sha256": {tm3.DIAG3_RECORDS: sha},
                "ids": [r["id"] for r in rows],
                "source": {"expected_sha256": "e" * 64, "expected_status": status}}  # fmt: skip
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "expected.md").write_text("기대 답(올리지 않음)", encoding="utf-8")
    spec = {"diag3_version": "evidence-v3-diag3", "diag3_sha256": sha,
            "diag3_expected_sha256": "e" * 64}  # fmt: skip
    return folder, spec


def test_load_diag3_checks_hash_and_confirmed(tmp_path):
    folder, spec = _diag_dir(tmp_path)
    assert len(tm3.load_diag3(folder, spec)) == 36
    with pytest.raises(ValueError, match="기대 답"):
        tm3.load_diag3(folder, {**spec, "diag3_expected_sha256": "f" * 64})
    with pytest.raises(ValueError, match="해시"):
        tm3.load_diag3(folder, {**spec, "diag3_sha256": "0" * 64})


def test_load_diag3_refuses_draft(tmp_path):
    folder, spec = _diag_dir(tmp_path, status=rd.DRAFT)
    with pytest.raises(ValueError, match="확정"):
        tm3.load_diag3(folder, spec)


def test_bundle_files_leave_out_test_and_expected(tmp_path):
    data = tmp_path / "synth-v0.3_full_r7_prompt-v5_seed42"
    data.mkdir()
    for name in ("train.jsonl", "test.jsonl", "manifest.json"):
        (data / name).write_text("{}\n", encoding="utf-8")
    probe, realf = tmp_path / "probe-v0.2", tmp_path / "probe-v0.2-realF"
    for folder in (probe, realf):
        folder.mkdir()
    diag, _spec = _diag_dir(tmp_path)
    arcs = [arc for _p, arc in tm3.bundle_files(data, probe, realf, diag)]
    names = {Path(a).name for a in arcs}
    assert "test.jsonl" not in names and "expected.md" not in names
    assert f"ml/outputs/sllm/probe/{diag.name}/diag.jsonl" in arcs
    assert "ml/sllm/train_main_v03.py" in arcs and "ml/sllm/real_d_diag3.py" in arcs
    assert f"ml/sllm/trial_configs/{tm3.CONFIG.name}" in arcs


def test_run_script_and_counts():
    script = tm3.run_script("synth-v0.3_x", "probe-v0.2", "probe-v0.2-realF", "evidence-v3-diag3")
    assert "python -m sllm.train_main_v03 run" in script
    assert "--diag outputs/sllm/probe/evidence-v3-diag3" in script
    assert "terminate" in script and "test.jsonl" not in script
    want = tm3.expected_counts(60, 15, 36)
    assert want == {"ep1/probe": 60, "ep1/realF": 15, "ep1/diag3": 36, "ep2/probe": 60,
                    "ep2/realF": 15, "ep2/diag3": 36, "base/realF": 15}  # fmt: skip
    assert sum(want.values()) == 237
