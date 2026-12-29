"""refresh_export_tables.py: 새 자료로 만든 수출 표를 견주고, 승인한 표만 따로 만든 폴더에 넣는지"""

import os
import shutil

import _refresh
import pytest
import refresh_export_tables as refresh
from _common import (
    CUSTOMS_LAST_VARIABLE,
    NEW_RAW_VARIABLE,
    RECORD_NAME,
    TARGET_COUNTRIES,
    CheckError,
    customs_file,
    newest,
    rd,
    write,
)

RUN = os.path.join("관세청", "관세청_자동", "2027-01-18")
COLUMNS = [*refresh.KEYS, "value"]
NOTE = "메모 / 마지막 달 2026-11 · 2026년은 11개월치라 연 합계를 다른 해와 비교 금지"


def export(month, value, country="USA"):
    keys = {"country_code": country, "metric": "export_value", "dimension": "1", "period": month}
    return {**keys, "value": value}


OLD = [export("2026-10", "1"), export("2026-11", "2")]
NEW = [export("2026-10", "1"), export("2026-11", "3"), export("2026-12", "4")]


@pytest.mark.parametrize(
    ("last", "expected"),
    [
        ("2026-12", "메모 / 마지막 달 2026-12"),
        (
            "2027-01",
            "메모 / 마지막 달 2027-01 · 2027년은 1개월치라 연 합계를 다른 해와 비교 금지",
        ),
    ],
)
def test_source_note_follows_the_last_month(last, expected):
    assert refresh.last_month_note(NOTE, last) == expected


def test_newest_reads_the_new_file_only_inside_the_raw_folder(tmp_path, monkeypatch):
    raw, new = tmp_path / "원본데이터", tmp_path / "새원본"
    for folder in (raw, new):
        (folder / "자료").mkdir(parents=True)
    (new / "자료" / "a.csv").write_text("x", encoding="utf-8")
    monkeypatch.setattr("_common._PATHS", {"RAW": str(raw)})
    path = str(raw / "자료" / "a.csv")
    assert newest(path) == path
    monkeypatch.setenv(NEW_RAW_VARIABLE, str(new))
    assert newest(path) == str(new / "자료" / "a.csv")
    for other in (str(raw / "자료" / "b.csv"), str(tmp_path / "a.csv")):
        assert newest(other) == other


class Places:
    """두 품목을 새로 받은 데이터 폴더. 04·25번 대신 new를 수출 표로 쓰는 단계를 넣는다"""

    def __init__(self, root, monkeypatch):
        self.root, self.new, self.ran = root, NEW, []
        base, run = root / "전처리데이터", root / "원본데이터" / RUN
        for folder in (base / "_기록", base / "Neo4j용", run):
            folder.mkdir(parents=True)
        for table in refresh.TABLES:
            write(str(base / table.file), OLD, COLUMNS)
            months = [{"기간": month} for month in ("2026-11", "2026-12")]
            write(str(run / customs_file(table.hs, TARGET_COUNTRIES)), months, ["기간"])
        source = {"name": "관세청 통계", "check_note": NOTE, "checked_at": "2026-12-17"}
        write(str(base / "sources.csv"), [source], list(source))
        (base / RECORD_NAME).write_text("", encoding="utf-8")
        (run / "실행기록.json").write_text("{}", encoding="utf-8")
        self.folders = {
            **{"BASE": str(root), "RAW": str(root / "원본데이터"), "OUT": str(base)},
        }
        self.review = str(root / refresh.REVIEW_DIR)
        self.target = str(root / refresh.RESULT_DIR)
        for module in (refresh, _refresh):
            monkeypatch.setattr(module, "run_step", self.fake_step)

    def fake_step(self, script, folders, options, environment):
        self.ran.append((script, options, environment.get(CUSTOMS_LAST_VARIABLE)))
        for table in refresh.TABLES:
            if table.script == script:
                write(os.path.join(folders[1], table.file), self.new, COLUMNS)

    def receive_again(self, day):
        """같은 파일을 다른 날 다시 받은 것으로 한다"""
        run = self.root / "원본데이터" / RUN
        shutil.copytree(run, run.with_name(day))

    def make(self):
        refresh.make_review(self.folders, self.review)

    def apply(self):
        refresh.apply_approved(self.folders, self.review, self.target)

    def mark(self, title, mark="o"):
        path = os.path.join(self.review, refresh.REVIEW_FILE)
        rows = [{**r, "승인": mark if r["표"] == title else r["승인"]} for r in rd(path)]
        write(path, rows, refresh.REVIEW_COLUMNS, bom=True)

    def contents(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}


@pytest.fixture
def places(tmp_path, monkeypatch):
    return Places(tmp_path, monkeypatch)


def test_list_shows_new_months_and_changed_values(places):
    places.make()
    rows = rd(os.path.join(places.review, refresh.REVIEW_FILE))
    assert [row["표"] for row in rows] == ["기초화장품 수출", "클렌저 수출"]
    assert {row["바뀐_내용"] for row in rows} == {"추가 1줄 · 변경 1줄 · 새 달: 2026-12"}
    details = rd(os.path.join(places.review, refresh.DETAIL_FILE))
    values = [(d["구분"], d["달"], d["전"], d["후"]) for d in details[:2]]
    assert values == [("변경", "2026-11", "2", "3"), ("추가", "2026-12", "", "4")]
    assert {last for _, _, last in places.ran} == {"2026-12"}


def test_approved_table_goes_to_a_separate_folder(places):
    before = places.contents()
    places.make()
    places.mark("기초화장품 수출")
    places.apply()
    assert rd(os.path.join(places.target, "market_export.csv")) == NEW
    assert rd(os.path.join(places.target, "market_extra.csv")) == OLD
    (source,) = rd(os.path.join(places.target, "sources.csv"))
    assert (source["checked_at"], source["check_note"]) == (
        "2027-01-18",
        "메모 / 마지막 달 2026-12",
    )
    script, options, _ = places.ran[-1]
    assert (script, options[-1]) == ("verify_outputs.py", "market_export.csv,sources.csv")
    after = places.contents()
    assert {path: after[path] for path in before} == before  # 원본과 지금 결과는 그대로다


def test_source_stays_when_only_the_cleanser_is_approved(places):
    places.make()
    places.mark("클렌저 수출")
    places.apply()
    (source,) = rd(os.path.join(places.target, "sources.csv"))
    assert (source["checked_at"], source["check_note"]) == ("2026-12-17", NOTE)
    assert places.ran[-1][1][-1] == "market_extra.csv"
    assert places.ran[-1][2] is None  # 검사도 지금 원본으로 한다


def test_mark_stays_only_while_the_change_is_the_same(places):
    places.make()
    places.mark("클렌저 수출", "X")
    places.receive_again("2027-01-25")
    places.make()
    rows = rd(os.path.join(places.review, refresh.REVIEW_FILE))
    assert [row["승인"] for row in rows] == ["", "X"]
    places.new = [*NEW[:2], export("2026-12", "5")]
    places.receive_again("2027-02-01")
    places.make()
    rows = rd(os.path.join(places.review, refresh.REVIEW_FILE))
    assert [row["승인"] for row in rows] == ["", ""]


def test_nothing_is_made_without_approval(places):
    places.make()
    places.apply()
    assert not os.path.exists(places.target)


def test_approval_of_an_old_base_stops(places):
    places.make()
    places.mark("기초화장품 수출")
    path = os.path.join(places.folders["OUT"], "market_export.csv")
    write(path, [export("2026-10", "9"), OLD[1]], COLUMNS)
    with pytest.raises(CheckError, match="지금 결과가 바뀌었습니다"):
        places.apply()
    assert not os.path.exists(places.target)


def test_wrong_mark_stops(places):
    places.make()
    places.mark("클렌저 수출", "예")
    with pytest.raises(CheckError, match="O나 X만"):
        places.apply()


def test_folder_made_by_someone_else_is_not_replaced(places):
    os.makedirs(places.target)
    with pytest.raises(CheckError, match="바꾸지 않습니다"):
        _refresh.check_places(refresh.MARK, places.folders["OUT"], places.review, places.target)


def test_no_new_data_makes_nothing(places):
    os.remove(places.root / "원본데이터" / RUN / "실행기록.json")
    places.make()
    assert not os.path.exists(places.review)
