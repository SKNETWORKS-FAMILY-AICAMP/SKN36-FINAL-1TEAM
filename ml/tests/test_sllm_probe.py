"""진단 실험(diag-v0.1) 테스트: cosine 학습률, probe 세트, load_probe, 결과 표. GPU 없이 돈다."""

import hashlib
import json
from pathlib import Path

import pytest

from sllm import probe_report as pr
from sllm import probe_set as ps
from sllm import train_data as td
from sllm import train_trial as tt

DIAG = Path(tt.__file__).parent / "trial_configs" / "diag-v0.1_4b_1ep.json"


# --- cosine 학습률 · 진단 설정 ---------------------------------------------------------


def test_cosine_lr_warmup_peak_and_end():
    cfg = tt.TrialConfig(steps=270, max_attempts=540, lr=1e-4, warmup_steps=14, scheduler="cosine")
    assert tt.lr_at(cfg, 0) == pytest.approx(1e-4 / 14)
    assert tt.lr_at(cfg, 13) == pytest.approx(1e-4)
    assert tt.lr_at(cfg, 14) == pytest.approx(1e-4)  # 워밍업 직후 최고점
    assert tt.lr_at(cfg, 14 + 128) == pytest.approx(5e-5)  # 남은 256스텝의 절반
    assert tt.lr_at(cfg, 269) < 1e-6
    values = [tt.lr_at(cfg, n) for n in range(14, 270)]
    assert all(a >= b for a, b in zip(values, values[1:], strict=False))


def test_constant_scheduler_is_default_and_bad_name_rejected():
    assert tt.TrialConfig().scheduler == "constant"
    with pytest.raises(ValueError):
        tt.TrialConfig(scheduler="linear").check()


def test_diag_config_values():
    cfg, spec = tt.load_spec(DIAG)
    assert spec["diagnostic"] is True
    assert (cfg.steps, cfg.micro_batch * cfg.grad_accum, cfg.lr) == (270, 4, 1e-4)
    assert (cfg.warmup_steps, cfg.scheduler, cfg.model) == (14, "cosine", "Qwen/Qwen3-4B")
    assert cfg.steps * cfg.micro_batch * cfg.grad_accum == 1080  # 1 epoch
    assert spec["expected_sha256"]["train.jsonl"].startswith("698f012e")
    assert len(spec["probe_sha256"]) == 64


# --- probe 세트 --------------------------------------------------------------------


def test_probe_counts_and_disjoint_from_training():
    records = ps.build()
    assert ps.check(records) == []
    assert len({r["id"] for r in records}) == 20
    old = {i.name for i in td.ingredient_pool()} | {i.ingredient_id for i in td.ingredient_pool()}
    for r in records:
        assert len(r["messages"]) == 2
        assert not any(name in json.dumps(r, ensure_ascii=False) for name in old)


def test_probe_check_flags_training_template_and_stem():
    records = ps.build()
    tpl = next(iter(td.TEMPLATES.values()))[0]
    import re

    filled = re.sub(r"\{[^}]+\}", "루미아추출물", tpl)
    bad = json.loads(json.dumps(records[0]))
    bad["meta"]["question"] = filled
    problems = ps.check([bad, *records[1:]])
    assert any("질문 틀" in p for p in problems)
    assert any("가상 성분" in p for p in problems)


def test_probe_write_records_hash_and_refuses_overwrite(tmp_path):
    out = tmp_path / "probe"
    manifest = ps.write(ps.build(), out)
    digest = hashlib.sha256((out / "probe.jsonl").read_bytes()).hexdigest()
    assert manifest["sha256"]["probe.jsonl"] == digest
    assert manifest["counts"]["by_category"] == {"normal": 12, "insufficient": 4, "out_of_scope": 4}
    with pytest.raises(FileExistsError):
        ps.write(ps.build(), out)


def test_load_probe_checks_hash_and_shape(tmp_path):
    out = tmp_path / "probe"
    manifest = ps.write(ps.build(), out)
    path = out / "probe.jsonl"
    assert len(tt.load_probe(path, manifest["sha256"]["probe.jsonl"])) == 20
    with pytest.raises(ValueError, match="해시"):
        tt.load_probe(path, "0" * 64)
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    record["split"] = "train"
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="형식"):
        tt.load_probe(bad, None)


# --- 결과 표 -----------------------------------------------------------------------


def _by_task(records, task, category="normal"):
    return next(r for r in records if r["task"] == task and r["meta"]["category"] == category)


def test_metrics_on_combination_answer():
    records = ps.build()
    rec = _by_task(records, "combination_explain")  # 판정: 주의 필요 · 확인 필요
    ids = [f["fact_id"] for f in rec["meta"]["facts"]["items"]]
    gold_like = (
        f"자미온오일과 코랄린추출물의 검토 결과입니다.\n- 조합 검토(TL-13): 주의 필요 [{ids[0]}]\n"
        f"- 규제: 확인 필요 [{ids[1]}]"
    )
    assert pr.invented_ids(rec, gold_like) == []
    assert pr.verdict_match(rec, gold_like) is True
    assert "의 검토 결과입니다." in pr.phrases(rec, gold_like)
    changed = f"두 성분은 함께 사용 가능합니다 [{ids[0]}] [FAKE-1]"
    assert pr.invented_ids(rec, changed) == ["FAKE-1"]
    assert pr.verdict_match(rec, changed) is False
    assert pr.phrases(rec, changed) == []


def test_verdict_match_is_none_without_given_verdict():
    rec = _by_task(ps.build(), "ingredient_consult")
    assert pr.verdict_match(rec, "아무 답") is None


def test_invented_ids_for_understanding_uses_candidates():
    rec = _by_task(ps.build(), "understand_question")
    allowed = rec["meta"]["context"]["ingredient_candidates"][0]["ingredient_id"]
    ok = json.dumps({"intent": "regulation_check", "ingredient_ids": [allowed]})
    assert pr.invented_ids(rec, ok) == []
    bad = json.dumps({"intent": "regulation_check", "ingredient_ids": ["ING-NOPE"]})
    assert pr.invented_ids(rec, bad) == ["ING-NOPE"]


def test_loss_bins_every_10_updates():
    log = [
        {"event": "train", "update": n, "train_loss": float(n), "lr": n / 100} for n in range(1, 26)
    ]
    log.insert(3, {"event": "train", "update": None, "train_loss": 99.0, "lr": 0.0})  # 건너뛴 시도
    rows = pr.loss_bins(log)
    assert [r["updates"] for r in rows] == ["1-10", "11-20", "21-25"]
    assert rows[0]["mean"] == 5.5 and rows[2]["max"] == 25.0 and rows[1]["lr_end"] == 0.2


def test_build_report_from_fake_run(tmp_path):
    records = ps.build()
    probe = tmp_path / "probe.jsonl"
    probe.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), "utf-8")
    run = tmp_path / "run"
    run.mkdir()
    lines = []
    for model in pr.MODELS:
        for r in records:
            text = "[근거 부족] 받은 근거에는 내용이 없습니다." if model == "adapter" else "모름"
            score = {"format_ok": model == "adapter", "error": None if model == "adapter" else "x"}
            lines.append({"model": model, "id": r["id"], "text": text, "score": score})
    (run / "probe_samples.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), "utf-8"
    )
    (run / "config.json").write_text(json.dumps({"gpu": {"name": "FakeGPU"}}), "utf-8")
    (run / "summary.json").write_text(
        json.dumps({"total_sec": 12.5, "training": {"train_sec": 3.0}}), "utf-8"
    )
    data, text = pr.build_report(run, probe)
    assert data["table"]["adapter"]["format_ok"] == 20 and data["table"]["base"]["format_ok"] == 0
    assert data["table"]["adapter"]["template_phrases"] == 5  # 성분 상담 5건의 "받은 근거에는 "
    assert data["gpu"] == "FakeGPU" and data["total_sec"] == 12.5 and data["train_sec"] == 3.0
    assert "경향만" in text and text.count("### ") == 4 + 4 + 5
