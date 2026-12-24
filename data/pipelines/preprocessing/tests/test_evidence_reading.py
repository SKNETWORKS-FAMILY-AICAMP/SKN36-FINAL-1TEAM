"""읽은 판정을 근거 행에 붙이는 규칙 — 잘못 빼는 경우(오탐)와 못 거르는 경우(누락)를 함께 본다"""

import _evidence_reading as er
import pytest
from _common import CheckError

INCI = {"A": "NIACINAMIDE", "B": "RETINOL"}


def label(**values):
    base = {
        "finding_type": "직접 결과",
        "result_direction": "좋음",
        "test_subject": "사람",
        "test_route": "바름",
        "problems": "",
        "note": "",
    }
    return {**base, **values}


def row(**values):
    base = {
        "evidence_type": "efficacy",
        "ingredient_id": "A",
        "ingredient_b": "",
        "effect_code": "미백",
        "conc_pct": "",
        "relation": "",
        "paper_id": "P1",
        "sentence": "Niacinamide reduced melanin.",
    }
    return {**base, **values}


def test_clean_human_result_is_first():
    assert er.relation_of(label(), "NIACINAMIDE", "미백") == ""
    assert er.rank_of(label(), "") == er.RANK_HUMAN


@pytest.mark.parametrize("problem", ["name", "comp", "carrier"])
def test_owner_problem_only_hits_that_ingredient(problem):
    read = label(problems=f"{problem}:RETINOL")
    assert er.relation_of(read, "RETINOL", "주름") == er.UNSURE
    assert er.relation_of(read, "NIACINAMIDE", "주름") == ""


@pytest.mark.parametrize(
    "values",
    [
        {"test_route": "먹음"},
        {"test_route": "먹음+주사·미세바늘"},
        {"finding_type": "목적·방법"},
        {"result_direction": "차이 없음"},
        {"result_direction": "나쁨"},
        {"problems": "nonskin"},
    ],
)
def test_not_topical_evidence_is_excluded(values):
    read = label(**values)
    assert er.relation_of(read, "NIACINAMIDE", "미백") == er.NOT_BODY
    assert er.rank_of(read, er.NOT_BODY) == er.RANK_UNUSED


def test_ingredient_only_eaten_is_excluded():
    """먹은 성분과 바른 성분이 한 문장에 있으면 먹은 쪽만 뺀다"""
    read = label(test_route="바름+먹음", problems="oral:RETINOL")
    assert er.relation_of(read, "RETINOL", "미백") == er.NOT_BODY
    assert "먹음" in er.exclude_reason(read, "RETINOL", "미백")
    assert er.relation_of(read, "NIACINAMIDE", "미백") == ""


def test_mixed_route_is_kept_with_condition():
    read = label(test_route="바름+먹음")
    assert er.relation_of(read, "NIACINAMIDE", "미백") == ""
    assert "섞임" in er.condition_of(read)
    assert er.rank_of(read, "") == er.RANK_MIXED


def test_effect_is_corrected_or_excluded():
    read = label(problems="eff:NIACINAMIDE:피지>주름")
    assert er.corrected_effect(read, "NIACINAMIDE", "피지") == "주름"
    assert er.corrected_effect(read, "RETINOL", "피지") == "피지"
    wrong = label(problems="eff:NIACINAMIDE:피지")
    assert er.relation_of(wrong, "NIACINAMIDE", "피지") == er.NOT_BODY
    assert er.relation_of(wrong, "NIACINAMIDE", "미백") == ""


def test_rank_orders_lab_mixed_and_cited():
    assert er.rank_of(label(test_subject="동물"), "") == er.RANK_LAB
    assert er.rank_of(label(problems="mix"), "") == er.RANK_MIXED
    assert er.rank_of(label(finding_type="종설"), "") == er.RANK_CITED


def fix(**values):
    base = {
        "paper_id": "P1",
        "evidence_type": "efficacy",
        "inci_a": "NIACINAMIDE",
        "inci_b": "",
        "effect_code": "미백",
        "sentence_start": "Niacinamide reduced",
        "field": "제외",
        "new_value": "",
        "reason": "이유",
    }
    return {**base, **values}


def test_fixes_drop_or_change_only_the_target():
    rows = [row(), row(effect_code="주름")]
    kept, dropped = er.apply_fixes(rows, [fix()], INCI)
    assert [r["effect_code"] for r in kept] == ["주름"]
    assert dropped[0]["reason"] == "이유"
    kept, _ = er.apply_fixes(rows, [fix(field="relation", new_value="본문 아님")], INCI)
    assert [r["relation"] for r in kept] == ["본문 아님", ""]


def test_unused_fix_and_unread_sentence_stop():
    with pytest.raises(CheckError):
        er.apply_fixes([row(paper_id="P2")], [fix()], INCI)
    with pytest.raises(CheckError):
        er.reading_of({}, row())


def test_fix_can_name_one_concentration():
    """한 문장에 농도가 여럿이면 그 농도 행만 고친다"""
    rows = [row(conc_pct="0.1"), row(conc_pct="0.3")]
    kept, _ = er.apply_fixes(rows, [fix(conc_pct="0.3", field="conc_pct", new_value="0.247")], INCI)
    assert [r["conc_pct"] for r in kept] == ["0.1", "0.247"]


def test_reading_is_found_by_the_sentence_that_was_read():
    read = label()
    key = er.sentence_key("Conclusion Niacinamide reduced melanin.")
    reading = {("P1", er.group_of("efficacy"), key): read}
    tidied = row(sentence="Niacinamide reduced melanin.")
    assert er.reading_of(reading, tidied, key) is read
    with pytest.raises(CheckError):
        er.reading_of(reading, tidied)


def test_note_stays_only_with_its_ingredient():
    owners = er.load_note_owners([{"note": "주사용", "inci_name": "RETINOL"}])
    read = label(note="주사용 / 8주 시험")
    assert er.own_notes(read, {"NIACINAMIDE"}, owners)["note"] == "8주 시험"
    assert er.own_notes(read, {"NIACINAMIDE", "RETINOL"}, owners)["note"] == "주사용 / 8주 시험"


@pytest.mark.parametrize(
    ("route", "unusable"),
    [
        ("바름", False),
        ("바름+세포에 처리", False),
        ("바름+먹음", True),
        ("먹음", True),
        ("주사·미세바늘", True),
        ("바름+주사·미세바늘", False),
    ],
)
def test_combo_that_was_not_applied_is_marked(route, unusable):
    assert bool(er.unusable_combo(label(test_route=route))) is unusable
