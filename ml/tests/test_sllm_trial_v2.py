"""trial-v2(멘토링 12/27 반영) 추가분 테스트. 가짜 소형 데이터만 쓴다(GPU 없이 돈다)."""

import hashlib
import json
from pathlib import Path

import pytest

from sllm import train_trial as tt
from sllm import trainval_data as tv

CONFIG = Path(tt.__file__).parent / "trial_configs" / "trial-v2_mentor1227.json"


# --- 학습률 · 설정 -----------------------------------------------------------------


def test_lr_warmup_then_constant():
    cfg = tt.TrialConfig(steps=20, lr=1e-4, warmup_steps=2)
    assert [tt.lr_at(cfg, n) for n in range(4)] == pytest.approx([5e-5, 1e-4, 1e-4, 1e-4])


def test_lr_without_warmup_is_constant_like_v1():
    cfg = tt.TrialConfig()
    assert tt.lr_at(cfg, 0) == tt.lr_at(cfg, 10) == cfg.lr == 2e-4


def test_plan_defaults_are_not_changed():
    """기존 계획값은 지우지 않는다: 기본값은 2×8=16, lr 2e-4, 워밍업 · 길이 제한 없음."""
    cfg = tt.TrialConfig()
    assert (cfg.micro_batch, cfg.grad_accum, cfg.lr) == (2, 8, 2e-4)
    assert (cfg.warmup_steps, cfg.max_len) == (0, None)


@pytest.mark.parametrize("kwargs", [{"warmup_steps": 21}, {"warmup_steps": -1}, {"max_len": 0}])
def test_check_rejects_bad_v2_values(kwargs):
    with pytest.raises(ValueError):
        tt.TrialConfig(steps=20, **kwargs).check()


def test_mentor_config_file_values():
    cfg, spec = tt.load_spec(CONFIG)
    cfg.check()
    assert (cfg.micro_batch, cfg.grad_accum, cfg.effective_batch) == (2, 2, 4)
    assert (cfg.lr, cfg.warmup_steps, cfg.max_len, cfg.steps) == (1e-4, 2, 1024, 20)
    assert (cfg.lora_r, cfg.lora_alpha, cfg.lora_dropout, cfg.seed) == (16, 32, 0.05, 42)
    assert spec["data_version"] == tv.DATA_VERSION and spec["eval_source"] == "train"
    assert list(spec["expected_sha256"]) == ["train.jsonl"]  # test.jsonl은 열지 않는다
    plan = spec["main_plan"]
    assert (plan["steps"], plan["scheduler"], plan["warmup_ratio"]) == (540, "cosine", 0.05)
    assert plan["steps"] == 1080 // cfg.effective_batch * plan["epochs"]


def test_load_spec_rejects_unknown_setting(tmp_path):
    spec = json.loads(CONFIG.read_text(encoding="utf-8"))
    spec["settings"]["learning_rate"] = 1e-4  # 오타 칸은 조용히 무시하지 않는다
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="모르는 칸"):
        tt.load_spec(path)


# --- 길이 · 묶음 · 시간 -------------------------------------------------------------


def _feature(record_id, n_prompt, n_answer, eos=1):
    ids = [5] * n_prompt + [6] * (n_answer - 1) + [eos]
    labels = [tt.IGNORE_INDEX] * n_prompt + ids[n_prompt:]
    return {"id": record_id, "input_ids": ids, "labels": labels, "n_prompt": n_prompt}


def test_check_features_flags_too_long_without_cutting():
    features = [_feature("short", 3, 2), _feature("long", 6, 3)]
    assert tt.check_features(features, eos_id=1, max_len=8) == [
        "long: 토큰열 9개가 max_len 8을 넘습니다"
    ]
    assert len(features[1]["input_ids"]) == 9  # 자르지 않았다
    assert tt.check_features(features, eos_id=1) == []


def test_batch_task_table_marks_single_task_batches():
    records = [{"task": t} for t in ("a", "a", "b", "a")]
    plan = [[[0, 1]], [[2, 3]], [[3, 0]]]
    rows = tt.batch_task_table(plan, records, attempts=2)
    assert rows == [
        {"attempt": 1, "tasks": {"a": 2}, "single_task": True},
        {"attempt": 2, "tasks": {"a": 1, "b": 1}, "single_task": False},
    ]


def test_mentor_plan_batches_are_shuffled_and_reproducible():
    a = tt.plan_batches(1080, 2, 2, 40, 42)
    assert a == tt.plan_batches(1080, 2, 2, 40, 42)
    first80 = [i for step in a[:20] for mb in step for i in mb]
    assert len(set(first80)) == 80 and first80 != list(range(80))  # 섞였고 겹치지 않음


def test_main_estimate_uses_median_after_first_steps():
    log = [{"skipped": False, "step_sec": s} for s in (30.0, 9.0, 2.0, 2.2, 1.8, 2.0)]
    log.insert(3, {"skipped": True, "step_sec": 99.0})  # 건너뛴 시도는 빼고 센다
    est = tt.main_estimate(log, main_steps=540)
    assert est["step_sec_median"] == 2.0 and est["minutes"] == 18.0
    assert tt.main_estimate([], 540) is None


# --- 학습 + 검증 합치기 ----------------------------------------------------------------


def _source(tmp_path):
    src = tmp_path / "src"
    src.mkdir(parents=True)
    files = {
        "train.jsonl": b'{"id": "tr-1", "task": "a"}\n{"id": "tr-2", "task": "b"}\n',
        "valid.jsonl": b'{"id": "va-1", "task": "a"}',  # 끝 줄바꿈 없음
    }
    for name, data in files.items():
        (src / name).write_bytes(data)
    (src / "test.jsonl").write_bytes(b"not json: must never be read\n")
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    manifest = {
        "data_version": tt.DATA_VERSION,
        "prompt_version": "prompt-v3",
        "files_sha256": hashes,
        "tokenizer": {"revision": "r", "chat_template_sha256": "t"},
    }
    (src / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return src, hashes


def test_build_merges_train_and_valid_without_test(tmp_path):
    src, hashes = _source(tmp_path)
    out = tmp_path / "out"
    manifest = tv.build(src, out, hashes)
    data = (out / "train.jsonl").read_bytes()
    assert data == (
        b'{"id": "tr-1", "task": "a"}\n{"id": "tr-2", "task": "b"}\n{"id": "va-1", "task": "a"}\n'
    )
    assert sorted(p.name for p in out.iterdir()) == ["manifest.json", "train.jsonl"]
    assert manifest["files_sha256"]["train.jsonl"] == hashlib.sha256(data).hexdigest()
    assert manifest["counts"]["train"] == 3 and manifest["counts"]["by_task"] == {"a": 2, "b": 1}
    assert manifest["tokenizer"]["chat_template_sha256"] == "t"
    info = tt.verify_data(out, manifest["files_sha256"], tv.DATA_VERSION)
    assert info["data_version"] == tv.DATA_VERSION


def test_build_stops_on_changed_source_or_existing_out(tmp_path):
    src, hashes = _source(tmp_path)
    (src / "valid.jsonl").write_bytes(b'{"id": "changed"}\n')
    with pytest.raises(ValueError, match="해시"):
        tv.build(src, tmp_path / "out", hashes)
    assert not (tmp_path / "out").exists()
    src2, hashes2 = _source(tmp_path / "again")
    (tmp_path / "exists").mkdir()
    with pytest.raises(FileExistsError):
        tv.build(src2, tmp_path / "exists", hashes2)


def test_main_with_config_stops_before_run_dir_on_hash_mismatch(tmp_path):
    src, hashes = _source(tmp_path)
    data_dir = tmp_path / "trainval"
    tv.build(src, data_dir, hashes)  # 해시가 설정 파일의 진짜 값과 다르다
    out = tmp_path / "runs"
    with pytest.raises(ValueError, match="해시"):
        tt.main(["--data", str(data_dir), "--out", str(out), "--config", str(CONFIG)])
    assert not out.exists()


# --- 학습 반복의 워밍업 기록 ----------------------------------------------------------


def test_train_steps_logs_warmup_lr_and_step_time():
    torch = pytest.importorskip("torch")
    from test_sllm_train_trial import LossModel, run_steps

    cfg = tt.TrialConfig(
        steps=3, micro_batch=1, grad_accum=1, max_attempts=6, eval_every=3, lr=1e-4, warmup_steps=2
    )
    result, _ = run_steps(torch, LossModel(torch), cfg)
    assert [e["lr"] for e in result["train"]] == pytest.approx([5e-5, 1e-4, 1e-4])
    assert all(e["step_sec"] >= 0 for e in result["train"])


def test_skipped_attempt_does_not_use_up_warmup():
    """fp16 scaler가 건너뛴 시도는 업데이트가 아니므로 워밍업 칸을 쓰지 않는다."""
    torch = pytest.importorskip("torch")
    from test_sllm_train_trial import FakeScaler, LossModel, run_steps

    cfg = tt.TrialConfig(
        steps=2, micro_batch=1, grad_accum=1, max_attempts=4, eval_every=2, lr=1e-4, warmup_steps=2
    )
    result, _ = run_steps(torch, LossModel(torch), cfg, scaler=FakeScaler(skip={1}))
    assert [e["lr"] for e in result["train"]] == pytest.approx([5e-5, 5e-5, 1e-4])


def test_8b_config_differs_from_4b_only_in_model():
    cfg4, spec4 = tt.load_spec(CONFIG)
    cfg8, spec8 = tt.load_spec(CONFIG.with_name("trial-v2_mentor1227_8b.json"))
    cfg8.check()
    assert (cfg8.model, cfg8.revision) == ("Qwen/Qwen3-8B", tt.REVISIONS["Qwen/Qwen3-8B"])
    assert spec8["version"] == "trial-v2-8b"
    keep = {k: v for k, v in vars(cfg8).items() if k not in ("model", "revision")}
    assert keep == {k: v for k, v in vars(cfg4).items() if k not in ("model", "revision")}
    for key in ("data_version", "expected_sha256", "eval_source", "main_plan"):
        assert spec8[key] == spec4[key]
