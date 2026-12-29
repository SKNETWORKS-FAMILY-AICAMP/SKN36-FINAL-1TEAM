"""main-v0.1 학습 코드 테스트. GPU 없이 돈다(작은 CPU 모델로 train_steps 훅을 시험)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from sllm import train_main as tm
from sllm import train_trial as tt
from sllm.schema import UNDERSTAND

torch = pytest.importorskip("torch")


def test_config_matches_request():
    cfg, spec = tm.load_config()
    assert (cfg.steps, cfg.micro_batch, cfg.grad_accum) == (540, 2, 2)
    assert cfg.effective_batch == 4 and cfg.steps * cfg.effective_batch == 2 * 1080
    assert (cfg.lr, cfg.warmup_steps, cfg.scheduler) == (1e-4, 27, "cosine")
    assert cfg.max_len == 2048 and cfg.seed == 42
    assert (cfg.lora_r, cfg.lora_alpha, cfg.lora_dropout) == (16, 32, 0.05)
    assert cfg.model == "Qwen/Qwen3-4B"
    assert spec["data_version"] == "synth-v0.2" and spec["probe_version"] == "probe-v0.2"
    assert list(spec["expected_sha256"]) == ["train.jsonl"]
    assert tuple(spec["checkpoints"]) == tm.CHECKPOINTS == (270, 540)


def test_lr_schedule_warmup_then_cosine():
    cfg, _ = tm.load_config()
    assert tt.lr_at(cfg, 0) == pytest.approx(1e-4 / 27)
    assert tt.lr_at(cfg, 26) == pytest.approx(1e-4)
    assert tt.lr_at(cfg, 27) == pytest.approx(1e-4)
    assert tt.lr_at(cfg, 539) < 1e-7


def test_pick_train_sample_by_task():
    recs = [{"id": f"r{k}", "task": t} for k in range(20) for t in tm.SAMPLE_PLAN]
    recs = [{"id": f"{r['id']}-{r['task']}", "task": r["task"]} for r in recs]
    picked = tm.pick_train_sample(recs)
    assert len(picked) == 10
    assert sum(1 for r in picked if r["task"] == UNDERSTAND) == 4
    assert tm.pick_train_sample(list(reversed(recs))) == picked  # 순서와 무관


def test_read_progress_counts_items():
    cfg, _ = tm.load_config()
    p = tm.read_progress({"updates": 540, "attempts": 543, "skipped": 3}, cfg, 1080)
    assert p["items_read"] == 543 * 4 and p["epochs_read"] == pytest.approx(2.0111, abs=1e-4)


# --- train_steps on_update 훅 (CPU 작은 모델) ------------------------------------------


class _Out:
    def __init__(self, loss):
        self.loss = loss


class TinyLM(torch.nn.Module):
    def __init__(self, vocab: int = 11) -> None:
        super().__init__()
        self.emb = torch.nn.Embedding(vocab, 8)
        self.head = torch.nn.Linear(8, vocab)

    def forward(self, input_ids, labels, attention_mask):
        logits = self.head(self.emb(input_ids))
        loss = torch.nn.functional.cross_entropy(
            logits[:, :-1].reshape(-1, logits.size(-1)), labels[:, 1:].reshape(-1),
            ignore_index=tt.IGNORE_INDEX,
        )  # fmt: skip
        return _Out(loss)


def _features(n: int = 8) -> list[dict]:
    return [
        {"id": f"f{k}", "input_ids": [1, 2, 3, 4, 5], "labels": [tt.IGNORE_INDEX] * 2 + [3, 4, 5],
         "n_prompt": 2}
        for k in range(n)
    ]  # fmt: skip


def test_on_update_called_once_per_successful_update(tmp_path):
    torch.manual_seed(0)
    model = TinyLM()
    feats = _features()
    cfg = tt.TrialConfig(steps=6, micro_batch=2, grad_accum=1, max_attempts=6, eval_every=3,
                         lr=1e-2, compute_dtype="fp32")  # fmt: skip
    plan = tt.plan_batches(len(feats), 2, 1, 6, 0)
    calls = []
    result = tt.train_steps(
        model, list(model.parameters()), feats, plan, cfg, dtype=torch.float32,
        device=torch.device("cpu"), pad_id=0, eval_features=feats[:2],
        log=tt.RunLog(tmp_path / "log.jsonl"), on_update=calls.append,
    )  # fmt: skip
    assert calls == [1, 2, 3, 4, 5, 6]
    assert result["updates"] == 6


def test_train_steps_without_hook_unchanged(tmp_path):
    torch.manual_seed(0)
    model = TinyLM()
    feats = _features()
    cfg = tt.TrialConfig(steps=2, micro_batch=2, grad_accum=1, max_attempts=2, eval_every=2,
                         compute_dtype="fp32")  # fmt: skip
    result = tt.train_steps(
        model, list(model.parameters()), feats, tt.plan_batches(8, 2, 1, 2, 0), cfg,
        dtype=torch.float32, device=torch.device("cpu"), pad_id=0, eval_features=feats[:2],
        log=tt.RunLog(tmp_path / "log.jsonl"),
    )  # fmt: skip
    assert result["updates"] == 2


# --- 중간 저장 ---------------------------------------------------------------------


class FakePeft(torch.nn.Module):
    """lora_ 이름의 파라미터와 save_pretrained만 흉내 낸다."""

    def __init__(self) -> None:
        super().__init__()
        self.lora_A = torch.nn.ParameterDict({"default": torch.nn.Parameter(torch.ones(2, 2))})

    def save_pretrained(self, out: Path) -> None:
        from safetensors.torch import save_file

        out.mkdir(parents=True)
        (out / "adapter_config.json").write_text("{}", encoding="utf-8")
        state = {tt.lora_key(k): v.detach().clone() for k, v in self.named_parameters()}
        save_file(state, str(out / tt.ADAPTER_FILE))


def _saver(tmp_path, model=None):
    summary = {"checks": {}}
    saver = tm.CheckpointSaver(model or FakePeft(), tmp_path, {"x": 1}, summary,
                               tt.RunLog(tmp_path / "log.jsonl"))  # fmt: skip
    return saver, summary


def test_checkpoint_saver_saves_only_at_270_and_540(tmp_path):
    saver, summary = _saver(tmp_path)
    for step in range(1, 541):
        saver(step)
    assert sorted(saver.saved) == [270, 540]
    assert saver.saved[270].name == "adapter_ep1_step270"
    assert summary["checks"]["adapter_saved_ep1"]["ok"]
    assert summary["checks"]["adapter_saved_ep2"]["ok"]
    assert (saver.saved[540] / tm.MAIN_NOTE_FILE).exists()


def test_checkpoint_saver_refuses_double_save(tmp_path):
    saver, _ = _saver(tmp_path)
    saver(270)
    with pytest.raises(tt.TrialAbort):
        saver(270)


def test_checkpoint_saver_failure_aborts(tmp_path):
    class Broken(FakePeft):
        def save_pretrained(self, out):
            raise OSError("디스크 가득")

    saver, _ = _saver(tmp_path, Broken())
    with pytest.raises(tt.TrialAbort, match="저장 실패"):
        saver(270)
    log = (tmp_path / "log.jsonl").read_text(encoding="utf-8")
    assert "저장 실패" in log


# --- 업로드 zip -----------------------------------------------------------------------


def _dirs(tmp_path):
    data = tmp_path / tm.R3_NAME
    probe = tmp_path / tm.PROBE_NAME
    for d, names in ((data, ("train.jsonl", "test.jsonl", "manifest.json")),
                     (probe, ("probe.jsonl", "manifest.json"))):  # fmt: skip
        d.mkdir()
        for n in names:
            (d / n).write_text("{}\n", encoding="utf-8")
    return data, probe


def test_bundle_files_exclude_test(tmp_path):
    data, probe = _dirs(tmp_path)
    arcs = [arc for _p, arc in tm.bundle_files(data, probe)]
    assert not any(a.endswith("test.jsonl") for a in arcs)
    assert f"ml/outputs/sllm/train_data/{tm.R3_NAME}/train.jsonl" in arcs
    assert f"ml/outputs/sllm/probe/{tm.PROBE_NAME}/probe.jsonl" in arcs
    assert "ml/sllm/train_main.py" in arcs and "ml/sllm/__init__.py" in arcs
    assert f"ml/sllm/trial_configs/{tm.CONFIG.name}" in arcs


def test_bundle_checks_hash(tmp_path):
    data, probe = _dirs(tmp_path)
    with pytest.raises(ValueError, match="해시"):
        tm.make_bundle(data, probe, tmp_path / "out")


def test_bundle_writes_zip_without_test(tmp_path, monkeypatch):
    data, probe = _dirs(tmp_path)
    cfg, spec = tm.load_config()
    spec = {**spec, "expected_sha256": {"train.jsonl": tt.sha256_file(data / "train.jsonl")},
            "probe_sha256": tt.sha256_file(probe / "probe.jsonl")}  # fmt: skip
    monkeypatch.setattr(tm, "load_config", lambda path=tm.CONFIG: (cfg, spec))
    path = tm.make_bundle(data, probe, tmp_path / "out")
    names = zipfile.ZipFile(path).namelist()
    assert "run_main.sh" in names and "BUNDLE_FILES.json" in names
    assert not any(n.endswith("test.jsonl") for n in names)
    listing = json.loads(zipfile.ZipFile(path).read("BUNDLE_FILES.json"))
    assert all(len(v) == 64 for v in listing.values())


def test_run_script_pins_and_paths():
    script = tm.run_script()
    for name, version in tt.PINNED_PACKAGES.items():
        assert f"{name}=={version}" in script
    assert "sllm.train_main run" in script and tm.R3_NAME in script
    assert "test.jsonl" not in script
    # RunPod 이미지 대응: torch · torchvision 짝, jinja2, 허브 커널 끄기, 학습 전 점검
    assert "torch==2.6.0 torchvision==0.21.0" in script and tm.TORCH_INDEX in script
    assert '"jinja2>=3.1.6"' in script and "export USE_HUB_KERNELS=0" in script
    assert "uninstall" not in script
    # 진행이 바로 보이게: 출력 버퍼 끄기, pip 조용히(-q) 쓰지 않기, filelock 경고 원인 해결
    assert "PYTHONUNBUFFERED=1" in script and "pip install -q" not in script
    assert '"filelock>=4.0"' in script
    assert script.index("사전 점검 통과") < script.index("sllm.train_main run")


def test_zip_run(tmp_path):
    run = tmp_path / "run1"
    (run / "adapter_ep1_step270").mkdir(parents=True)
    (run / "summary.json").write_text("{}", encoding="utf-8")
    path = tm.zip_run(run)
    assert path.name == "run1.zip"
    assert "run1/summary.json" in zipfile.ZipFile(path).namelist()
