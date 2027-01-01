"""main_report_v03 보고 도구. 가짜 줄 · 가짜 카드만 쓴다."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sllm import main_report_v02 as m2
from sllm import main_report_v03 as m3
from sllm import train_trial as tt


def _write(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    return path


def test_states_of_restores_module_values():
    mod = SimpleNamespace(STATES=("a",), STATE_KO={"a": "가"})
    with m3.states_of(mod, ("x", "y"), {"x": "엑스", "y": "와이"}):
        assert mod.STATES == ("x", "y") and mod.STATE_KO["x"] == "엑스"
    assert mod.STATES == ("a",) and mod.STATE_KO == {"a": "가"}
    with pytest.raises(RuntimeError), m3.states_of(mod, ("z",)):
        raise RuntimeError("안에서 실패해도 되돌린다")
    assert mod.STATES == ("a",)


def test_base_only_keeps_base_rows_and_checks_hash(tmp_path):
    rows = [
        {"model": m, "id": i, "text": f"{m}-{i}"} for m in ("base", "ep1") for i in ("p1", "p2")
    ]
    path = _write(tmp_path / "s.jsonl", rows)
    got = m3.base_only(path, ["p1", "p2"], "가짜", tt.sha256_file(path))
    assert set(got) == {"base"} and got["base"]["p2"]["text"] == "base-p2"
    with pytest.raises(m3.ReportError, match="해시"):
        m3.base_only(path, ["p1"], "가짜", "0" * 64)
    with pytest.raises(m3.ReportError, match="1/2|2/3"):
        m3.base_only(path, ["p1", "p2", "p3"], "가짜", tt.sha256_file(path))


def test_base_only_refuses_duplicates_and_errors(tmp_path):
    dup = _write(tmp_path / "d.jsonl", [{"model": "base", "id": "p1", "text": "a"}] * 2)
    with pytest.raises(m3.ReportError, match="두 번"):
        m3.base_only(dup, ["p1"], "가짜", tt.sha256_file(dup))
    err = _write(tmp_path / "e.jsonl", [{"model": "base", "id": "p1", "error": "x"}])
    with pytest.raises(m3.ReportError, match="오류"):
        m3.base_only(err, ["p1"], "가짜", tt.sha256_file(err))


def test_merge_needs_every_state():
    parts = [{"base": {}}, {"v2_ep1": {}, "v2_ep2": {}}, {"v3_ep1": {}, "v3_ep2": {}}]
    assert set(m3._merge(*parts)) == set(m3.STATES)
    with pytest.raises(m3.ReportError, match="모자"):
        m3._merge(*parts[:2])
    with pytest.raises(m3.ReportError, match="두 곳"):
        m3._merge(*parts, {"base": {}})


def test_v02_state_names_are_not_changed_after_report_helpers():
    with m3.states_of(m2, m3.STATES, m3.STATE_KO):
        assert m2.STATES == m3.STATES
    assert m2.STATES == ("base", "v1_ep1", "v1_ep2", "v2_ep1", "v2_ep2")


def _card_record(key: str, kind: str = "사람") -> dict:
    card = {"ingredient": "가나다추출물", "subject": "사람(성인 30명)", "dose": "1% 크림",
            "duration": "4주", "result": "피부 수분이 12.5% 유의하게 증가함", "kind": kind,
            "direction": "좋아짐"}  # fmt: skip
    card["value"] = (
        f"가나다추출물 관련 논문 정리: 시험 대상: {card['subject']} / 결과: {card['result']}"
    )
    return {"id": f"fake-card-{key}", "meta": {"group": "card", "key": key, "card": card}}


def test_failure_table_counts_auto_new_and_human_separately():
    good = (
        "사람 연구에서 성인 30명이 가나다추출물 1% 크림을 4주 쓴 결과, "
        "피부 수분이 12.5% 유의하게 증가했어요 [F1]."
    )
    typo = good.replace("가나다추출물", "가나타추출물")
    records = [_card_record("00001"), _card_record("00002")]
    samples = []
    for state in m3.DIAG_STATES:
        samples += [{"model": state, "id": "fake-card-00001", "text": good},
                    {"model": state, "id": "fake-card-00002",
                     "text": typo if state == "v3_ep2" else good}]  # fmt: skip
    data = {"remaining_failures": {"base": {"check_fail": ["00001(필수 단어)"]}}}
    human = {"judged_states": ["v3_ep2"], "failures": {"v3_ep2": {"00002": "오타"}}}
    lines, out = m3.failure_table(records, samples, data, human)
    assert out["base"]["auto_v21"] == ["00001"] and out["base"]["human"] is None
    assert out["v3_ep2"]["new_v30"] == {"00002": ["카드 낱말 오타"]}
    assert out["v3_ep2"]["human_caught"] == ["00002"]
    table = "\n".join(lines)
    assert "판정 안 함" in table and "1/1" in table


def test_limits_keep_english_source_note():
    assert m3.LIMITS[0].startswith(
        "영어 원문 모양은 3차 상담에서 43.1% → 13.9%로 줄었고, 46 · 47 · 48번 퇴보는 서비스 경로 밖"
    )
