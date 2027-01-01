"""uq_diag 질문 이해 확대 진단(GPU 없는 부분). 문항은 모두 가짜 자료다."""

from __future__ import annotations

import json

from sllm import uq_diag as u


def test_case_table_is_consistent():
    assert u.check_cases() == []
    assert len(u.CASES) == 48
    assert {c[0][0] for c in u.CASES} == set(u.CATEGORIES)


def test_records_have_no_adapter_warnings_and_allowed_ids():
    for case in u.CASES:
        r = u.make_record(case)
        assert r["meta"]["warnings"] == []
        want = u.expected_of(case)["ingredient_ids"]
        assert set(want) <= set(r["meta"]["allowed_ids"])
        assert r["messages"][1]["content"].startswith(f"질문: {case[1]}")


def _answer(e: dict, **change) -> str:
    data = {"intent": e["intent"], "ingredient_ids": list(reversed(e["ingredient_ids"])),
            "country": e["country"], "concentrations": e["concentrations"],
            "needs_clarification": e["clarify"],
            "clarifying_question": "어떤 성분인가요?" if e["clarify"] else None}  # fmt: skip
    data.update(change)
    return "```json\n" + json.dumps(data, ensure_ascii=False) + "\n```"


def test_judge_counts_each_field():
    exp = {c[0]: u.expected_of(c) for c in u.CASES}
    assert all(u.judge(_answer(e), e)["all"] for e in exp.values())
    e = exp["Q4"]
    j = u.judge(_answer(e, country="US"), e)
    assert j["country"] is False and j["intent"] and j["ingredient_ids"] and not j["all"]
    j = u.judge(_answer(exp["U1"], clarifying_question=None), exp["U1"])
    assert j["clarify"] is False
    j = u.judge(_answer(exp["P2"], concentrations=[]), exp["P2"])
    assert j["concentrations"] is False
    assert u.judge("JSON 아님", e)["parsed"] is False


def test_name_collisions(tmp_path):
    clean = tmp_path / "a.jsonl"
    clean.write_text("다른 성분만 있음", encoding="utf-8")
    hit = tmp_path / "b.jsonl"
    hit.write_text(f"… {u.ING['a1'][0]} …", encoding="utf-8")
    assert u.name_collisions([clean]) == {}
    assert u.name_collisions([clean, hit]) == {u.ING["a1"][0]: ["b.jsonl"]}


def test_expected_md_and_run_script():
    exp = {c[0]: u.expected_of(c) for c in u.CASES}
    md = u.expected_md(exp)
    assert md.count("\n| ") == 49  # 머리 1 + 문항 48
    script = u.run_script()
    assert "python -m sllm.uq_diag run" in script and "terminate" in script
    assert u.EXPECTED not in script
