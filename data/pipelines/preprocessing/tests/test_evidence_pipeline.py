"""26 → 27: 문장을 다듬은 뒤에도 읽은 판정이 이어지는지 작은 결과 폴더로 확인"""

import importlib

import _evidence_reading as rules
import pytest
from _common import CheckError, rd, table_cols, write

INCI = {"I1": "RETINOL", "I2": "BAKUCHIOL"}
READ = "Conclusion Retinol and bakuchiol reduced wrinkles."


def evidence(ingredient, sentence=READ, relation=""):
    blank = dict.fromkeys(table_cols("evidence"), "")
    values = {"evidence_type": "efficacy", "ingredient_id": ingredient, "effect_code": "주름"}
    return {**blank, **values, "paper_id": "P1", "sentence": sentence, "relation": relation}


def label_row(**values):
    base = {"paper_id": "P1", "evidence_type": "efficacy", "inci_a": "BAKUCHIOL", "inci_b": ""}
    base |= {"effect_code": "주름", "conc_pct": "", "sentence_start": "Retinol and bakuchiol"}
    return base | {"field": "problems", "new_value": "comp:BAKUCHIOL", "reason": "시험"} | values


@pytest.fixture
def run(tmp_path, monkeypatch):
    """근거 행과 성분별 판정을 넣고 26을 돌린 결과"""
    reading = {
        ("P1", rules.group_of("efficacy"), rules.sentence_key(READ)): {
            "finding_type": "직접 결과",
            "result_direction": "좋음",
            "test_subject": "사람",
            "test_route": "바름",
            "problems": "",
            "note": "",
        }
    }
    (tmp_path / "원본데이터").mkdir()
    monkeypatch.setattr("_common._PATHS", {})  # 다른 시험이 이 폴더를 이어받지 않게
    monkeypatch.setenv("FITCH_DATA_DIR", str(tmp_path))  # 불러올 때 데이터 폴더를 찾는다
    script = importlib.import_module("26_evidence_tidy")
    for folder in ("OUT", "LOG", "HERE"):
        monkeypatch.setattr(script, folder, str(tmp_path))
    monkeypatch.setattr(rules, "load_reading", lambda rows: reading)

    def execute(rows, labels):
        write(str(tmp_path / "evidence.csv"), rows, table_cols("evidence"))
        names = [{"ingredient_id": i, "inci_name": n} for i, n in INCI.items()]
        write(str(tmp_path / "ingredients.csv"), names, ["ingredient_id", "inci_name"])
        write(str(tmp_path / "evidence_reading.csv"), [], ["paper_id"])
        write(str(tmp_path / "evidence_row_fixes.csv"), [], list(label_row()))
        write(str(tmp_path / "evidence_row_labels.csv"), labels, list(label_row()))
        script.main()
        return rd(str(tmp_path / "evidence.csv")), rd(str(tmp_path / "evidence_문장정리.csv"))

    return execute


def test_label_follows_the_tidied_sentence_and_key_is_recorded(run):
    rows, record = run([evidence("I1"), evidence("I2")], [label_row()])
    assert [r["sentence"] for r in rows] == ["Retinol and bakuchiol reduced wrinkles."] * 2
    assert rows[0]["relation"] == "" and rows[1]["relation"] != ""
    assert {r["old_evidence_key"] for r in record} == {
        rules.evidence_key(evidence(i)) for i in INCI
    }
    assert {r["read_sentence_key"] for r in record} == {rules.sentence_key(READ)}


def test_mark_from_name_check_is_not_erased(run):
    """이름을 확인하다 붙은 표시는 판정을 고쳐도 남는다"""
    rows, _ = run([evidence("I2", relation="이름 확인 필요")], [label_row()])
    assert rows[0]["relation"] == "이름 확인 필요"


def test_label_without_a_row_stops(run):
    with pytest.raises(CheckError):
        run([evidence("I1")], [label_row()])
