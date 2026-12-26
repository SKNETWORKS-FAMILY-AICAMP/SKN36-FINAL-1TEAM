"""26 → 27: 문장을 다듬은 뒤에도 읽은 판정이 이어지는지 작은 결과 폴더로 확인"""

import importlib

import _evidence_reading as rules
import pytest
from _common import CheckError, rd, table_cols, write
from fill_evidence_rank import with_rank

INCI = {"I1": "RETINOL", "I2": "BAKUCHIOL"}
READ = "Conclusion Retinol and bakuchiol reduced wrinkles."
DASHED = "Conclusion Retinol and bakuchiol – reduced wrinkles."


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
        ("P1", rules.group_of("efficacy"), rules.sentence_key(sentence)): {
            "finding_type": "직접 결과",
            "result_direction": "좋음",
            "test_subject": "사람",
            "test_route": "바름",
            "problems": "",
            "note": "",
            "label_method": "AI 확인",
        }
        for sentence in (READ, DASHED)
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


def test_effects_of_one_sentence_share_its_spelling(run):
    """부호만 다른 같은 문장은 효능을 모두 남기고, 바뀐 행의 읽은 판정도 이어진다"""
    rows, record = run([evidence("I1"), {**evidence("I1", DASHED), "effect_code": "보습"}], [])
    assert {(r["effect_code"], r["sentence"]) for r in rows} == {
        (effect, "Retinol and bakuchiol reduced wrinkles.") for effect in ("주름", "보습")
    }
    assert rules.sentence_key(DASHED) in {r["read_sentence_key"] for r in record}


def test_mark_from_name_check_is_not_erased(run):
    """이름을 확인하다 붙은 표시는 판정을 고쳐도 남는다"""
    rows, _ = run([evidence("I2", relation="이름 확인 필요")], [label_row()])
    assert rows[0]["relation"] == "이름 확인 필요"


def test_label_without_a_row_stops(run):
    with pytest.raises(CheckError):
        run([evidence("I1")], [label_row()])


def test_rank_is_filled_in_the_db_file(tmp_path, monkeypatch, run):
    """27이 매긴 순서가 DB에 넣는 evidence.csv와 Neo4j용 파일에 똑같이 들어간다"""
    run([evidence("I1"), evidence("I2")], [label_row()])
    script = importlib.import_module("27_evidence_labels")
    for folder in ("OUT", "LOG", "HERE", "COLLECTED"):
        monkeypatch.setattr(script, folder, str(tmp_path))
    write(str(tmp_path / "evidence_note_owners.csv"), [], ["note"])
    write(str(tmp_path / "evidence_sections.csv"), [], ["paper_id"])
    write(str(tmp_path / "evidence_neo4j_추가분.csv"), [], ["in_evidence_csv"])
    write(str(tmp_path / "evidence_읽고뺌.csv"), [], ["reason"])
    for _ in range(2):  # 다시 돌려도 같다
        script.main()
        rows = rd(str(tmp_path / "evidence.csv"))
        assert list(rows[0]) == table_cols("evidence")
        assert [r["evidence_rank"] for r in rows] == ["1", "9"]
        neo4j = rd(str(tmp_path / "Neo4j용" / "evidence_neo4j.csv"))
        assert [r["evidence_rank"] for r in neo4j] == ["1", "9"]


def neo4j_row(row, rank, in_csv="true"):
    key = rules.evidence_key(row)
    return {**row, "evidence_key": key, "evidence_rank": rank, "in_evidence_csv": in_csv}


def test_rank_needs_the_same_evidence():
    first, second = evidence("I1"), evidence("I2")
    only_neo4j = neo4j_row(evidence("I1", "Other."), "9", in_csv="false")
    rows = with_rank([first, second], [neo4j_row(second, "4"), neo4j_row(first, "2"), only_neo4j])
    assert [r["evidence_rank"] for r in rows] == ["2", "4"]
    with pytest.raises(CheckError):  # 한쪽에만 있는 근거
        with_rank([first, second], [neo4j_row(first, "2")])
    with pytest.raises(CheckError):  # 순서가 빈 효능 근거
        with_rank([first], [neo4j_row(first, "")])
