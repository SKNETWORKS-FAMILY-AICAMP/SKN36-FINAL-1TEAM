"""_blank_reasons.py: 이유 없는 빈칸 찾기(데이터 없이)"""

import csv

import _blank_reasons as blanks
import pytest
from _common import CheckError, table_cols
from test_verify_outputs import verify


def reason(rows, row_filter="", column="note", file="t.csv", status=blanks.NOT_FOUND):
    return {
        "file": file,
        "column": column,
        "row_filter": row_filter,
        "rows": str(rows),
        "status": status,
        "reason": "이유",
    }


def table(*notes, kind="가"):
    return {"t.csv": [{"id": f"R{n}", "kind": kind, "note": v} for n, v in enumerate(notes)]}


def errors(data, *reasons):
    return blanks.check_blanks(data, list(reasons))[0]


def test_blank_without_reason_stops():
    assert errors(table("값", "", " ", "{}", "[]")) == [
        "t.csv: note 이유 없는 빈칸 4행 (예: ['R1', 'R2', 'R3'])"
    ]


def test_blank_with_reason_passes_and_is_counted():
    found, notes = blanks.check_blanks(table("값", ""), [reason(1)])
    assert found == []
    assert notes == ["t.csv 빈칸 1개 (적힌 이유: 찾지 못함 1)"]


@pytest.mark.parametrize("notes", [("", ""), ("값", "값")])
def test_changed_count_stops(notes):
    (message,) = errors(table(*notes), reason(1))
    assert f"적힌 1행, 실제 {notes.count('')}행" in message


@pytest.mark.parametrize(
    ("row_filter", "ok"),
    [
        ("kind=가", True),
        ("kind=나|가&id=R0", True),
        ("kind!=", True),
        ("kind=나", False),
        ("kind=", False),
        ("id=R1", False),
    ],
)
def test_row_filter(row_filter, ok):
    assert (errors(table(""), reason(1, row_filter)) == []) is ok


def test_two_reasons_for_one_blank_stop():
    assert "t.csv: note 이유가 둘 이상인 빈칸 1행" in errors(
        table(""), reason(1), reason(1, "kind=가")
    )


@pytest.mark.parametrize(
    "bad", [{"file": "x.csv"}, {"column": "없는열"}, {"row_filter": "없는열=1"}]
)
def test_wrong_reason_line_is_reported(bad):
    assert any("blank_reasons.csv:" in e for e in errors(table(""), reason(1) | bad))


@pytest.mark.parametrize("bad", [{"status": "몰라"}, {"reason": " "}, {"rows": "많음"}])
def test_reason_file_needs_status_reason_and_count(tmp_path, bad):
    path = tmp_path / "r.csv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, list(reason(1)))
        writer.writeheader()
        writer.writerow(reason(1) | bad)
    with pytest.raises(CheckError):
        blanks.read_reasons(str(path))


def test_reason_table_has_no_duplicate_lines():
    lines = [(r["file"], r["column"], r["row_filter"]) for r in blanks.read_reasons()]
    assert len(lines) == len(set(lines))


def test_verify_outputs_stops_on_blank(tmp_path):
    cols = table_cols("ingredient_related")
    text = ",".join(cols) + "\n" + ",".join("" if c == "note" else "x" for c in cols) + "\n"
    done = verify(tmp_path, {"ingredient_related.csv": text})
    assert done.returncode == 1
    assert "✗ ingredient_related.csv: note 이유 없는 빈칸 1행" in done.stdout


def test_table_with_added_papers_keeps_reasons_but_not_counts():
    assert blanks.check_blanks(table("", ""), [reason(1)], ("t.csv",))[0] == []
    found, _ = blanks.check_blanks(table("", ""), [reason(1, "id=R0")], ("t.csv",))
    assert found == ["t.csv: note 이유 없는 빈칸 1행 (예: ['R1'])"]
