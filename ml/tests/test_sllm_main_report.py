"""main-v0.1 비교 보고 테스트. 가짜 소형 probe와 가짜 답으로 돈다(GPU · 실제 데이터 없음)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from sllm import main_report as mr
from sllm import probe_set_v2 as p2
from sllm.schema import UNDERSTAND

_spec = importlib.util.spec_from_file_location(
    "probe_v2_helpers", Path(__file__).parent / "test_sllm_probe_set_v2.py"
)
_helpers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_helpers)


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    root = tmp_path_factory.mktemp("probe")
    real, exposure, r3 = _helpers._write_inputs(root)
    records, _ = p2.build(real, exposure, r3, pinned=None)
    path = root / "probe.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                    encoding="utf-8")  # fmt: skip
    return records, path


def _answer(record, state):
    """base · ep1 = 참고 정답(가상) / 한국어 답(실제). ep2는 일부러 망가뜨린다."""
    ref = record["meta"]["reference_answer"]
    if record["meta"]["probe"]["source"] == "real":
        cite = record["meta"]["facts"]["items"][0]["fact_id"]
        if state == "ep2":
            return f"The cream improved hydration by 12% after 4 weeks [{cite}]."
        return f"받은 자료를 정리했어요 [{cite}]."
    if state == "ep2" and record["task"] == "ingredient_consult":
        return "근거 없이 좋아요 [F99]."
    return ref


def _write_run(tmp_path, records, skip=None, dup=None):
    run = tmp_path / "run"
    run.mkdir(parents=True)
    lines = []
    for state in mr.STATES:
        for r in records:
            if skip == (state, r["id"]):
                continue
            row = {"model": state, "id": r["id"], "text": _answer(r, state),
                   "finish_reason": "stop", "new_tokens": 10, "generate_sec": 1.5}  # fmt: skip
            lines.append(json.dumps(row, ensure_ascii=False))
            if dup == (state, r["id"]):
                lines.append(json.dumps(row, ensure_ascii=False))
    (run / "probe_samples.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log = [{"event": "train", "update": k, "skipped": False, "train_loss": 1.0 / k, "lr": 1e-4}
           for k in range(1, 21)] + [{"event": "eval", "update": 10, "eval_loss": 0.5}]  # fmt: skip
    (run / "log.jsonl").write_text("\n".join(json.dumps(e) for e in log) + "\n", encoding="utf-8")
    return run


def test_reference_answers_pass_all_auto_checks(probe):
    """참고 정답을 답으로 넣으면 가상 문항(통과율 대상)은 모두 자동 검사 통과여야 한다."""
    records, _ = probe
    for r in records:
        if r["meta"]["probe"]["source"] != "synthetic":
            continue
        text = r["meta"]["reference_answer"]
        j = mr.judge(r, {"text": text, "finish_reason": "stop", "generate_sec": 1.0})
        if r["meta"]["probe"]["in_pass_rate"]:
            assert j["auto_pass"] is True, (r["id"], j["failed_checks"])
        else:
            assert j["auto_pass"] is None and j["mode"] == p2.DEFER


def test_truncated_answer_fails_format(probe):
    records, _ = probe
    r = next(x for x in records if x["behavior"] == "consult_ok")
    j = mr.judge(r, {"text": r["meta"]["reference_answer"], "finish_reason": "length"})
    assert not j["format_ok"] and j["auto_pass"] is False


def test_uq_fields_and_mode(probe):
    records, _ = probe
    r = next(x for x in records if x["meta"]["probe"]["category"] == "clarify")
    wrong = dict(r["meta"]["expected"]["understanding"], country="ZZ")
    j = mr.judge(r, {"text": json.dumps(wrong), "finish_reason": "stop"})
    assert j["uq_fields_match"] is False


def test_verdict_link_catches_swap():
    facts = [
        {"fact_id": "F1", "kind": "regulation_result",
         "value": "규제 판정(TL-04): 일본(JP), 가나오일(ID1), 허용", "source_ids": ["s"]},
        {"fact_id": "F2", "kind": "regulation_result",
         "value": "규제 판정(TL-04): 일본(JP), 다라엑스(ID2), 금지", "source_ids": ["s"]},
    ]  # fmt: skip
    good = "일본에서 다라엑스는 '금지' 판정이에요 [F2]. 일본에서 가나오일은 '허용' 판정이에요 [F1]."
    bad = "일본에서 가나오일은 '금지' 판정이에요 [F1]. 일본에서 다라엑스는 '허용' 판정이에요 [F2]."
    assert mr.verdict_link_problems(good, facts) == []
    assert len(mr.verdict_link_problems(bad, facts)) == 2


def test_verdict_link_note_combo_and_names_with_tags():
    facts = [
        {"fact_id": "F5", "kind": "combination_result",
         "value": "조합 판정(TL-13): 베타인(보습)(ID1)과 세리신(ID2), 주의 필요",
         "source_ids": ["s"]},
    ]  # fmt: skip
    assert mr.verdict_link_problems("결과: 조합 '주의 필요' [F5]", facts, "experiment_note") == []
    assert mr.verdict_link_problems("결과: 조합 '주의 필요' [F5]", facts, "combination_explain")
    ok = "베타인과 세리신의 조합은 '주의 필요' 판정이에요 [F5]."
    assert mr.verdict_link_problems(ok, facts, "combination_explain") == []


def test_missing_numbers():
    assert mr.missing_numbers("1% 크림을 4주 썼어요 [F1].", "1% 크림을 썼어요 [F1].") == ["4주"]
    assert mr.missing_numbers("1% 크림 [F1].", "1 % 크림 [F1].") == []


def test_answer_mode():
    assert mr.answer_mode("[근거 부족] 답할 수 없어요.") == p2.DEFER
    assert mr.answer_mode("조합 판정은 받지 못했어요.") == p2.PART
    assert mr.answer_mode("허용 판정이에요 [F1].") == p2.FULL


def test_load_samples_rejects_missing_and_duplicate(tmp_path, probe):
    records, _ = probe
    ids = [r["id"] for r in records]
    run = _write_run(tmp_path, records, skip=("ep1", ids[3]))
    with pytest.raises(mr.ReportError, match="ep1"):
        mr.load_samples(run / "probe_samples.jsonl", ids)
    run2 = _write_run(tmp_path / "b", records, dup=("base", ids[0]))
    with pytest.raises(mr.ReportError, match="두 번"):
        mr.load_samples(run2 / "probe_samples.jsonl", ids)


def test_build_report_regressions_and_files(tmp_path, probe):
    records, path = probe
    run = _write_run(tmp_path, records)
    data = mr.write(run, path)
    regs = data["regressions"]
    assert regs and all(g["task"] == "ingredient_consult" for g in regs)
    assert all(set(g["answers"]) == set(mr.STATES) for g in regs)
    no_facts = [r["id"] for r in records if r["meta"]["probe"]["diagnostic"]]
    assert not any(g["id"] in no_facts for g in regs)
    report = (run / "main_report.md").read_text(encoding="utf-8")
    assert "가상 45건" in report and "실제 근거 15건" in report and "근거 0개 조합" in report
    side = (run / "real15_side_by_side.md").read_text(encoding="utf-8")
    assert side.count("## probe-v0.2-probe-") == 15
    assert "⚠ 영어 문장" in side and "⚠ 영어 복사" in side
    assert data["loss_bins"][0]["updates"] == "1-10"
    assert data["loss_bins"][0]["train_sample_loss"] == 0.5


def test_real_items_have_no_auto_pass(tmp_path, probe):
    records, path = probe
    data = mr.write(_write_run(tmp_path, records), path)
    for state in mr.STATES:
        for r in records:
            j = data["judged"][state][r["id"]]
            if r["meta"]["probe"]["source"] == "real" or r["task"] == UNDERSTAND and False:
                assert j["auto_pass"] is None
