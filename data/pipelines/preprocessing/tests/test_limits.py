"""원문 번호별 최대 농도 표(_limits.py)"""

import ast
import csv
from pathlib import Path

import pytest

import _limits

EXPECTED = Path(__file__).with_name("limits_expected.csv")


def row(jur, list_type, ref, conditions, scope="", max_conc=""):
    return {"jurisdiction_code": jur, "list_type": list_type, "ref_no": ref, "conditions": conditions,
            "product_scope": scope, "max_conc_pct": max_conc, "raw_name": "시험"}


@pytest.mark.parametrize(("r", "expected"), [
    (row("ASEAN", "restricted", "346", "max_concentration: (a) 1.0 % (b) 0.2 %"), (1, 1, "")),
    (row("EU", "preservative", "7", "최대농도: (a) 0,2 % (as phenol (b) 0,15 % (as phenol)"), (0.15, 0.2, "phenol")),
    (row("EU", "restricted", "194", "최대농도: 100 mg/kg"), (0.01, 0.01, "")),
    (row("KR", "preservative", "", "구분: 보존제 | 사용한도: 페놀로서 0.15% | PDF쪽: 97"), (0.15, 0.15, "phenol")),
    (row("KR", "restricted", "", "사용한도: 사용 후씻어내지 않는제품에 2.5% | PDF쪽: 1"), (2.5, None, "")),
    (row("JP", "restricted", "부속서2 2-2", "상한_100g당: 7.0 g", "씻어내는 제품 이외", "7"), (7, None, "")),
])
def test_limit_from_source_text(r, expected):
    assert _limits.lookup(r)[:3] == expected


@pytest.mark.parametrize("r", [
    row("KR", "restricted", "", "구분: 염모제 | 사용한도: 산화염모제에1.5 % | 비고: 기타 제품에는사용금지"),
    row("KR", "preservative", "", "사용한도: 두발용 제품에0.5%"),
    row("EU", "restricted", "3", "최대농도: 5 %", "Hair products", "5"),
])
def test_out_of_scope_limit_is_not_copied(r):
    assert _limits.lookup(r) is None


def test_impurity_limit_is_not_a_product_limit():
    r = row("EU", "restricted", "61", "최대농도: Maximum secondary amine content: 0,5 %")
    assert _limits.lookup(r)[:2] == (None, None)


def test_stops_when_number_is_not_in_source():
    with pytest.raises(ValueError):
        _limits.lookup(row("EU", "restricted", "375", "최대농도: 2 %"))


def test_in_text_does_not_match_part_of_a_number():
    assert _limits.in_text(0.5, "0,50 (como ácido)")
    assert not _limits.in_text(0.5, "10.55 %")
    assert not _limits.in_text(2, "0.2 %")


def test_uk_286_without_face_line_stops():
    with pytest.raises(ValueError):
        _limits.lookup(row("UK", "restricted", "286", "max_concentration: (a) 2,5 %", "(a) Rinse-off hair products"))


@pytest.mark.parametrize("r", [
    row("MX", "restricted", "6-2", "concentracion_maxima: 0,80 (como ácido para mezcla de ésteres)"),
    row("KR", "preservative", "", "사용한도: 밀납, 백납의유화의목적으로 사용시 0.76%(이 경우, | 비고: 기타 목적에는사용금지"),
])
def test_conditional_or_sum_limit_stays_blank_with_reason(r):
    leave, rinse, _, note = _limits.lookup(r)
    assert (leave, rinse) == (None, None) and note


def limit_table():
    """한도표를 (관할, 목록, 번호 또는 글자 규칙, 남기는, 씻어내는, 기준 물질) 줄로 편다."""
    rows = [(*key, *value[:3]) for key, value in _limits.BY_REF.items()]
    rows += [("KR", list_type, pattern.pattern, *value[:3]) for list_type, pattern, value in _limits.KR_TEXT]
    rows += [(jur, "restricted", pattern.pattern, *value[:3]) for jur, pattern, value in _limits.MFDS_TEXT]
    return {tuple("" if v is None else str(v) for v in r) for r in rows}


def test_table_matches_reviewed_answers():
    """원문과 대조를 마친 정답표와 비교한다. 한도표를 바꾸면 원문을 다시 보고 정답표도 함께 고친다."""
    with EXPECTED.open(encoding="utf-8", newline="") as f:
        expected = {tuple(r) for r in list(csv.reader(f))[1:]}
    assert limit_table() == expected


@pytest.mark.parametrize(("r", "expected"), [
    (row("EU", "uv_filter", "3", "최대농도: 7,34 %", "Face products with the exception of propellent spray products"), "얼굴 제품"),
    (row("EU", "restricted", "378", "최대농도: 7 %", "Face cream"), "얼굴 크림"),
    (row("UK", "restricted", "323", "max_concentration: 1%", "Face and hand products"), "얼굴·손 제품"),
    (row("ASEAN", "restricted", "346", "(a) 1.0 %", "(a) Face (neck), hand Leave- on and all rinse-off products"), "남기는 제품은 얼굴·손만"),
    (row("KR", "uv_filter", "", "사용한도: 2.4%(다만, 얼굴,손및 입술에사용되는제품에는 5%)"), "얼굴·손·입술 제품"),
    (row("UK", "uv_filter", "3", "max_concentration: 10 %"), ""),
    (row("EU", "restricted", "376", "(a) 0,05 % (b) 0,3 %", "(a) Body lotion (b) other leave-on and rinse-off products"), ""),
])
def test_face_only_scope(r, expected):
    assert _limits.scope(r) == expected


def test_scope_stops_when_source_has_no_face_wording():
    with pytest.raises(ValueError):
        _limits.scope(row("EU", "restricted", "375", "최대농도: 1 %", "All products"))


def test_aha_lists_do_not_overlap():
    names = [*_limits.AHA_LIMIT, *_limits.AHA_CHECK, *_limits.AHA_SKIP]
    assert len(names) == len(set(names))
    assert all(_limits.AHA_NAME.search(x) for x in names if x not in ("GLYCOLIC ACID", "LACTIC ACID"))


def test_aha_raw_name():
    assert _limits.aha_raw_name("TEA-LACTATE") == "TEA-lactate"
    assert _limits.aha_raw_name("PEG-5 STEARYL AMMONIUM LACTATE") == "PEG-5 stearyl ammonium lactate"
    assert _limits.aha_raw_name("STEARYL LACTATE") == "Stearyl lactate"


def test_need_check_note_starts_the_limit_note():
    """TL-04는 limit_note의 앞부분만 읽으므로, '확인 필요'가 든 메모는 그 말로 시작해야 함(_limits.py 표와 05의 수동 확인 표 모두)"""
    notes = [v[3] for v in _limits.BY_REF.values()] + [v[3] for *_, v in (*_limits.KR_TEXT, *_limits.MFDS_TEXT)]
    source = Path(_limits.__file__).with_name("05_regulations.py").read_text(encoding="utf-8")
    for call in ast.walk(ast.parse(source)):
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "lm":
            notes += [x.value for x in ast.walk(call) if isinstance(x, ast.Constant) and isinstance(x.value, str)]
    assert [x for x in notes if _limits.NEED_CHECK in x and not x.startswith(_limits.NEED_CHECK)] == []
    assert _limits.BY_REF["MX", "preservative", "2"][3].startswith(_limits.NEED_CHECK)
