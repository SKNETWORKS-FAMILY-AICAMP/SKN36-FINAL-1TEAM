"""판정이 바뀌지 않는 빈칸 채우기 (_clue_fill.py)"""

import pytest
from _clue_fill import CAS_ADDED, NOTE, with_cas, with_clues, without_added_cas
from _common import CheckError, rd
from _matching import cas_ok


def row(**changes):
    base = {
        "reg_id": "R1", "ingredient_id": "I1", "status": "restricted", "max_conc_pct": "",
        "leave_on_max_pct": "", "rinse_off_max_pct": "", "limit_note": "", "product_scope": "",
        "conditions": "",
    }  # fmt: skip
    return base | changes


def note(**changes):
    return with_clues([row(**changes)])[0]["limit_note"]


@pytest.mark.parametrize(
    ("scope", "conditions", "use"),
    [
        ("Hair dye substance", "max_concentration: 1 %", "염모"),
        ("", "구분: 염모제 | 사용한도: 산화염모제에4.0 %", "염모"),
        ("(a) Oral hygiene products", "최대농도: 0,15 %", "구강"),
        ("Artificial nail systems", "max_concentration: 0.7 %", "손발톱"),
    ],
)
def test_limit_reason_names_the_use_but_not_the_number(scope, conditions, use):
    text = note(product_scope=scope, conditions=conditions)
    assert use in text and NOTE in text
    assert not any(c.isdigit() for c in text) and len(text) <= 300


def test_warning_text_is_not_read_as_a_use():
    text = note(product_scope="Callosity softener", conditions="최대농도: 1,5 % | Avoid eyes, hair")
    assert text == NOTE
    dye = "Hair dye. Use for dyeing eyelashes and eyebrows is not permitted."
    assert "속눈썹" not in note(product_scope=dye, conditions="최대농도: 1 %")


@pytest.mark.parametrize(
    "changes",
    [{"status": "prohibited"}, {"limit_note": "수동 확인"}, {"leave_on_max_pct": "0.5"}],
)
def test_other_rows_stay_the_same(changes):
    old = row(conditions="max_concentration: 1 %", **changes)
    assert with_clues([old]) == [old]


def test_scope_comes_from_the_text_and_judged_columns_stay():
    text = "Field of application and/or use : Anti-perspirants * Maximum concentration : 20%"
    old = row(conditions=text)
    new = with_clues([old])
    assert new[0]["product_scope"] == "Anti-perspirants" and "지한" in new[0]["limit_note"]
    changed = {k for k in old if old[k] != new[0][k]}
    assert changed == {"product_scope", "limit_note"}
    assert with_clues(new) == new


def person(name="우레아", cas_no=""):
    return {"name_ko": name, "inci_name": "UREA", "cas_no": cas_no}


def test_cas_is_filled_and_hidden_from_matching():
    old = [person(), person("다른 성분", "67-56-1")]
    added = [person(cas_no="57-13-6")]
    new = with_cas(old, added)
    assert [i["cas_no"] for i in new] == ["57-13-6", "67-56-1"]
    assert with_cas(new, added) == new
    assert without_added_cas(new, added) == old


@pytest.mark.parametrize(
    ("people", "number"),
    [
        ([person()], "57-13-7"),
        ([person(cas_no="67-56-1")], "57-13-6"),
        ([person(), person("다른 성분", "57-13-6")], "57-13-6"),
        ([person("다른 성분")], "57-13-6"),
    ],
)
def test_doubtful_cas_stops(people, number):
    with pytest.raises(CheckError):
        with_cas(people, [person(cas_no=number)])


def test_real_cas_table_is_valid():
    added = rd(CAS_ADDED)
    assert added and all(cas_ok(a["cas_no"]) for a in added)
    assert len({a["cas_no"] for a in added}) == len(added)
