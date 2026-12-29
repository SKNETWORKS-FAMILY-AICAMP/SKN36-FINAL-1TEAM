"""refresh_mfds_tables.py: 새 자료로 만든 규제 표를 견주고, 승인한 줄만 따로 만든 폴더에 넣는지"""

import os

import _refresh
import pytest
import refresh_mfds_tables as refresh
from _common import RECORD_NAME, CheckError, rd, write
from _snapshots import RECORD_FILE

RULES = refresh.REGULATIONS
RULE_COLUMNS = ["reg_id", "raw_name", *refresh.JUDGED, "conditions", "source_id"]
COLLECTED = os.path.join(refresh.RUNS, "2026-12-29")
STATUS = "규제 {}행(원문 0·식약처 보충 {} | 금지 {}) · 설명"


def rule(number, conditions="", status="prohibited", **values):
    row = dict.fromkeys(RULE_COLUMNS, "")
    fixed = {"reg_id": number, "raw_name": f"성분{number}", "jurisdiction_code": "KR"}
    kind = {"list_type": "prohibited", "status": status, "source_id": "3"}
    return {**row, **fixed, **kind, "conditions": conditions, **values}


def table(*rows):
    return {(row["reg_id"],): row for row in rows}


def changes_of(old, new):
    return _refresh.differences(table(*old), table(*new))


def test_only_changed_rows_are_listed():
    old = [rule("1"), rule("2", "가"), rule("3")]
    new = [rule("1"), rule("2", "나"), rule("4")]
    rows = refresh.review_rows(RULES, changes_of(old, new))
    assert [(row["구분"], row["대상"]) for row in rows] == [
        ("변경", "KR / 성분2"),
        ("삭제", "KR / 성분3"),
        ("추가", "KR / 성분4"),
    ]
    assert rows[0]["바뀐_내용"] == "conditions: 가 → 나"
    assert rows[0]["영향"] == "설명만 바뀜"
    assert "규제가 없어짐" in rows[1]["영향"]


def test_change_of_the_judgement_is_marked():
    changes = changes_of([rule("1")], [rule("1", status="restricted")])
    assert "판정이 바뀜" in refresh.review_rows(RULES, changes)[0]["영향"]


def test_only_approved_rows_are_merged_in_place():
    old = [rule("1"), rule("2", "가"), rule("3")]
    changes = changes_of(old, [rule("1"), rule("2", "나"), rule("4")])
    assert refresh.merged(table(*old), {}) == old
    assert refresh.merged(table(*old), changes) == [rule("1"), rule("2", "나"), rule("4")]
    del changes[("3",)]
    kept = refresh.merged(table(*old), changes)
    assert [row["reg_id"] for row in kept] == ["1", "2", "3", "4"]


def test_repeated_key_stops(tmp_path):
    write(str(tmp_path / RULES.file), [rule("1"), rule("1")], RULE_COLUMNS)
    with pytest.raises(CheckError, match="같은 줄이 둘 이상"):
        _refresh.read_table(str(tmp_path), RULES.file, (RULES.key,))


def test_additions_follow_the_regulation_step():
    options = refresh.step_options(refresh.ADDITIONS, "data")
    assert options.count("--addition") == 3 and len(options) == 9
    assert refresh.step_options("05_regulations.py", "data") == []


@pytest.fixture
def places(tmp_path, monkeypatch):
    """식약처 자료를 한 번 받은 데이터 폴더. 05번 대신 NEW를 규제 표로 쓰는 단계를 넣는다"""
    base, raw = tmp_path / "전처리데이터", tmp_path / "원본데이터"
    for folder in (base / "_기록", base / "Neo4j용", raw / COLLECTED):
        folder.mkdir(parents=True)
    old = [rule("1"), rule("2", "가"), rule("3")]
    write(str(base / "regulations.csv"), old, RULE_COLUMNS)
    country = {"jurisdiction_code": "KR", "reg_data_status": STATUS.format(3, 3, 3)}
    write(str(base / "countries.csv"), [country], list(country))
    note = "기준일 확인 필요(확인한 날 2026-12-17)"
    source = {"name": refresh.MFDS_SOURCE, "check_note": note, "checked_at": "2026-12-17"}
    write(str(base / "sources.csv"), [source], list(source))
    (base / RECORD_NAME).write_text("", encoding="utf-8")
    for name in (refresh.RESTRICTED, RECORD_FILE):
        (raw / COLLECTED / name).write_text("", encoding="utf-8")

    new, ran = [rule("1"), rule("2", "나"), rule("4")], []

    def fake_step(script, step_folders, options, environment):
        ran.append((script, options))
        if script == RULES.steps[0]:
            write(os.path.join(step_folders[1], RULES.file), new, RULE_COLUMNS)

    for module in (refresh, _refresh):
        monkeypatch.setattr(module, "run_step", fake_step)
    folders = {"BASE": str(tmp_path), "RAW": str(raw), "OUT": str(base)}
    review, target = (str(tmp_path / name) for name in (refresh.REVIEW_DIR, refresh.RESULT_DIR))
    return folders, review, target, ran


def approve(review, *kinds):
    path = os.path.join(review, refresh.REVIEW_FILE)
    rows = rd(path)
    for row in rows:
        row["승인"] = "o" if row["구분"] in kinds else row["승인"]
    write(path, rows, refresh.REVIEW_COLUMNS, bom=True)


def contents(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_approved_changes_go_to_a_separate_folder(places, tmp_path):
    folders, review, target, ran = places
    before = contents(tmp_path)
    refresh.make_review(folders, review)
    approve(review, "변경", "삭제")
    refresh.apply_approved(folders, review, target)

    rows = rd(os.path.join(target, "regulations.csv"))
    assert [(r["reg_id"], r["conditions"]) for r in rows] == [("1", ""), ("2", "나")]
    status = rd(os.path.join(target, "countries.csv"))[0]["reg_data_status"]
    assert status == STATUS.format(2, 2, 2)
    source = rd(os.path.join(target, "sources.csv"))[0]
    assert source["checked_at"] == "2026-12-29"
    assert "확인한 날 2026-12-29" in source["check_note"]
    scripts = [script for script, _ in ran]
    assert scripts == [*RULES.steps, *refresh.AFTER_REGULATIONS, "verify_outputs.py"]
    assert set(ran[-1][1][-1].split(",")) == {
        "sources.csv",
        "regulations.csv",
        "countries.csv",
    }
    after = contents(tmp_path)
    assert {path: after[path] for path in before} == before  # 원본과 지금 결과는 그대로다


def test_same_inputs_are_not_made_again(places):
    folders, review, _, ran = places
    refresh.make_review(folders, review)
    approve(review, "삭제")
    done = len(ran)
    refresh.make_review(folders, review)
    assert len(ran) == done
    change_base(folders)
    refresh.make_review(folders, review)
    assert len(ran) > done


def change_base(folders):
    """규제와 상관없는 표를 고쳐 목록을 다시 만들게 한다"""
    path = os.path.join(folders["OUT"], "ingredients.csv")
    write(path, [{"ingredient_id": "ING00001"}], ["ingredient_id"])


def test_marks_stay_when_the_list_is_made_again(places):
    folders, review, _, _ = places
    refresh.make_review(folders, review)
    approve(review, "삭제")
    change_base(folders)
    refresh.make_review(folders, review)
    marks = {row["구분"]: row["승인"] for row in rd(os.path.join(review, refresh.REVIEW_FILE))}
    assert marks == {"변경": "", "삭제": "O", "추가": ""}


def test_nothing_is_made_without_approval(places):
    folders, review, target, _ = places
    refresh.make_review(folders, review)
    refresh.apply_approved(folders, review, target)
    assert not os.path.exists(target)


def test_approval_of_an_old_base_stops(places):
    folders, review, target, _ = places
    refresh.make_review(folders, review)
    approve(review, "변경")
    changed = [rule("1"), rule("2", "다"), rule("3")]
    write(os.path.join(folders["OUT"], "regulations.csv"), changed, RULE_COLUMNS)
    with pytest.raises(CheckError, match="지금 결과가 바뀌었습니다"):
        refresh.apply_approved(folders, review, target)
    assert not os.path.exists(target)


def test_wrong_mark_stops(places):
    folders, review, target, _ = places
    refresh.make_review(folders, review)
    path = os.path.join(review, refresh.REVIEW_FILE)
    write(path, [{**row, "승인": "예"} for row in rd(path)], refresh.REVIEW_COLUMNS, bom=True)
    with pytest.raises(CheckError, match="O나 X만"):
        refresh.apply_approved(folders, review, target)


def test_folder_made_by_someone_else_is_not_replaced(places, tmp_path):
    folders, review, target, _ = places
    os.makedirs(target)
    with pytest.raises(CheckError, match="바꾸지 않습니다"):
        _refresh.check_places(refresh.MARK, folders["OUT"], review, target)


def test_no_new_data_makes_nothing(places, tmp_path):
    folders, review, _, _ = places
    os.remove(tmp_path / "원본데이터" / COLLECTED / RECORD_FILE)
    refresh.make_review(folders, review)
    assert not os.path.exists(review)
