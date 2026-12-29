"""관세청 자동 수집(_snapshots·collect_customs) 시험. 가짜 응답을 쓴다"""

import os

import _snapshots
import collect_customs
import pytest
from _common import EXPORT_HS, CheckError, customs_file, customs_year_file, rd, today, write
from _paper_api import ApiClient, RequestFailed
from _snapshots import RECORD_FILE, Dataset, compare, finished_runs, read_previous, save_run

SECRET = "ab+c/d=="
ITEM = Dataset("자료", "item.csv", "처음", ("id",))


def rows(*pairs):
    return [{"id": key, "text": text} for key, text in pairs]


def kinds(changes):
    return [change["구분"] for change in changes]


# 비교


def test_same_rows_in_another_order_are_not_changes():
    old = rows(("1", "a"), ("2", "b"))
    assert compare(ITEM, old, rows(("2", "b"), ("1", "a "))) == []


def test_added_removed_and_changed_rows():
    changes = compare(ITEM, rows(("1", "a"), ("2", "b")), rows(("1", "z"), ("3", "c")))
    assert kinds(changes) == ["변경", "삭제", "추가"]
    assert changes[0]["바뀐_내용"] == "text: a → z"


def test_duplicate_rows_are_counted():
    changes = compare(ITEM, rows(("1", "a"), ("1", "a")), rows(("1", "a")))
    assert kinds(changes) == ["삭제"]


def test_late_change_in_long_text_is_shown():
    before, after = "가" * 2000 + "0.5%", "가" * 2000 + "0.3%"
    [change] = compare(ITEM, rows(("1", before)), rows(("1", after)))
    assert "0.5%" in change["바뀐_내용"] and "0.3%" in change["바뀐_내용"]


def test_outside_text_does_not_start_a_cell():
    [change] = compare(ITEM, rows(("1", "a")), rows(("1", "a"), ("=HYPERLINK(1)", "=1+1")))
    assert not change["항목"].startswith("=") and not change["바뀐_내용"].startswith("=")


def test_missing_column_stops():
    with pytest.raises(CheckError, match="사라진 열"):
        compare(ITEM, rows(("1", "a")), [{"id": "1"}])


def test_large_drop_stops():
    old = rows(*((str(n), "a") for n in range(100)))
    _snapshots.check_size(ITEM, old, old[:90])
    with pytest.raises(CheckError, match="너무 많이 줄었습니다"):
        _snapshots.check_size(ITEM, old, old[:89])


# 실행 폴더


def test_previous_rows_come_from_the_latest_finished_run(tmp_path):
    original = tmp_path / "처음"
    original.mkdir()
    write(original / "item.csv", rows(("1", "처음")), ["id", "text"])
    runs = tmp_path / "자동"
    assert read_previous(str(tmp_path), str(runs), ITEM)[0]["text"] == "처음"
    for day, text, done in (("2026-01-05", "끝남", True), ("2026-01-12", "중간에 멈춤", False)):
        (runs / day).mkdir(parents=True)
        write(runs / day / "item.csv", rows(("1", text)), ["id", "text"])
        if done:
            (runs / day / RECORD_FILE).write_text("{}", encoding="utf-8")
    assert read_previous(str(tmp_path), str(runs), ITEM)[0]["text"] == "끝남"


def test_missing_previous_file_stops_unless_optional(tmp_path):
    assert read_previous(str(tmp_path), str(tmp_path), ITEM, optional=True) == []
    with pytest.raises(CheckError, match="지난 파일이 없습니다"):
        read_previous(str(tmp_path), str(tmp_path), ITEM)


def test_saved_run_is_finished(tmp_path):
    save_run(str(tmp_path), {}, [], {})
    assert [os.path.basename(folder) for folder in finished_runs(str(tmp_path))] == [today]
    assert _snapshots.finished_today(str(tmp_path))


# 인증키


def test_failed_get_does_not_show_the_key():
    client = ApiClient("example.test", 0)
    sent = []
    client._send = lambda path, body: sent.append((path, body)) or (403, b"")
    with pytest.raises(RequestFailed) as error:
        client.get("/x", {"serviceKey": SECRET})
    assert str(error.value) == "HTTP 403"
    assert sent == [("/x?serviceKey=ab%2Bc%2Fd%3D%3D", None)]


def test_key_from_file_or_variable(tmp_path, monkeypatch):
    monkeypatch.delenv(collect_customs.KEY_VARIABLE, raising=False)
    with pytest.raises(CheckError, match="인증키가 없습니다"):
        collect_customs.service_key(str(tmp_path))
    (tmp_path / "_keys").mkdir()
    (tmp_path / "_keys" / "data_go_kr.txt").write_text("ab%2Bc%2Fd%3D%3D\n", encoding="utf-8")
    assert collect_customs.service_key(str(tmp_path)) == SECRET
    monkeypatch.setenv(collect_customs.KEY_VARIABLE, "other")
    assert collect_customs.service_key(str(tmp_path)) == "other"


# 관세청

COUNTRIES = {"미국": "USA", "일본": "JPN"}


def customs_item(month, country, dollars=1_000_000, hs=EXPORT_HS):
    names = {"year": month, "statCdCntnKor1": country, "hsCd": hs, "statKor": "품목"}
    return {**names, **dict.fromkeys(collect_customs.DIGITS, dollars)}


def customs_xml(items, code="00"):
    rows = "".join(
        "<item>" + "".join(f"<{k}>{v}</{k}>" for k, v in item.items()) + "</item>" for item in items
    )
    header = f"<header><resultCode>{code}</resultCode></header>"
    return f"<response>{header}<body><items>{rows}</items></body></response>"


class FakeCustoms:
    """{연도: 줄}로 답하는 서버. missing만큼 총계가 줄의 합보다 크다"""

    def __init__(self, items, missing=0):
        self.items, self.missing = items, missing

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def get(self, path, fields):
        found = [
            customs_item(*i, hs=fields["hsSgn"]) for i in self.items[int(fields["strtYymm"][:4])]
        ]
        if not found:
            return customs_xml([])
        total = sum(item["expDlr"] for item in found) + self.missing
        return customs_xml([customs_item("총계", "-", total, "-") | {"statKor": "-"}, *found])


class Answers:
    def __init__(self, text):
        self.text = text

    def get(self, path, fields):
        return self.text


def read_2026(client):
    items = collect_customs.read_year(client, SECRET, EXPORT_HS, 2026)
    return collect_customs.year_rows(items, [])


def test_customs_row_format():
    total, row = read_2026(FakeCustoms({2026: [("2026.01", "미국", 71_170_736)]}))
    assert (total["기간"], total["국가"], total["HS코드"], total["품목명"]) == ("총계", "", "", "")
    assert (row["기간"], row["국가"]) == ("2026-01", "미국")
    assert (row["수출 금액"], row["수출 중량"]) == ("71171", "71170.7")


@pytest.mark.parametrize(
    ("name", "value", "before", "expected"),
    [
        ("expWgt", "1550", "1.5", "1.5"),
        ("expWgt", "1550", "1.6", "1.6"),
        ("expWgt", "1550", "", "1.6"),
        ("expWgt", "1550", "1.4", "1.6"),
        ("expWgt", "1551", "1.5", "1.6"),
        ("expWgt", "0", "", "0.0"),
        ("balPayments", "-400", "", "0"),
        ("balPayments", "-1600", "", "-2"),
        ("balPayments", "-1500", "-1", "-1"),
    ],
)
def test_customs_rounding_keeps_the_known_value_only_at_the_half(name, value, before, expected):
    assert collect_customs.rounded(value, collect_customs.DIGITS[name], before) == expected


def test_customs_total_allows_rounding_only_for_weight():
    row = customs_item("2026.01", "미국", 100)
    collect_customs.check_total([row | {"year": "총계", "expWgt": 102}, row], "")
    for name, value in (("expWgt", 103), ("expDlr", 101)):
        with pytest.raises(CheckError, match="총계와 다릅니다"):
            collect_customs.check_total([row | {"year": "총계", name: value}, row], "")


def test_customs_wrong_answers_stop():
    with pytest.raises(CheckError, match="총계와 다릅니다"):
        read_2026(FakeCustoms({2026: [("2026.01", "미국")]}, missing=1))
    with pytest.raises(CheckError, match="첫 줄이 총계가 아닙니다"):
        read_2026(Answers(customs_xml([customs_item("2026.01", "미국")])))
    with pytest.raises(CheckError, match="없는 항목"):
        read_2026(Answers(customs_xml([{"year": "총계"}])))
    with pytest.raises(CheckError, match=r"오류로 답했습니다\(22\)"):
        read_2026(Answers(customs_xml([], code="22")))
    with pytest.raises(CheckError, match="XML 아님") as error:
        read_2026(Answers(f"차단되었습니다 {SECRET}"))
    assert SECRET not in str(error.value)


@pytest.fixture
def customs(tmp_path, monkeypatch):
    """2026년 1월까지 모은 관세청 자료 폴더와, 2027년 2월에 다시 받는 함수"""
    monkeypatch.setattr(collect_customs, "CUSTOMS_YEARS", (2026, 2027))
    monkeypatch.setattr(collect_customs, "today", "2027-02-20")
    monkeypatch.setattr(_snapshots, "today", "2027-02-20")
    folder = tmp_path / "관세청"
    folder.mkdir()
    base = {2026: [("2026.01", "미국"), ("2026.01", "일본"), ("2026.01", "가나")]}
    for hs in collect_customs.ITEMS:
        saved = collect_customs.read_year(FakeCustoms(base), SECRET, hs, 2026)
        saved = collect_customs.year_rows(saved, [])
        write(folder / customs_year_file(hs, 2026), saved, collect_customs.YEAR_COLUMNS)
        joined = collect_customs.joined_rows(saved, COUNTRIES)
        targets = [row for row in joined if row["iso3"]]
        name = customs_file(hs, "14countries")
        write(folder / name, targets, collect_customs.JOINED_COLUMNS)

    def run(items):
        monkeypatch.setattr(
            collect_customs, "ApiClient", lambda *_: FakeCustoms({2027: [], **items})
        )
        return collect_customs.run(str(tmp_path), SECRET), folder / "관세청_자동" / "2027-02-20"

    return base, run


def test_customs_without_changes_saves_no_data(customs):
    base, run = customs
    summaries, folder = run(base)
    assert [row["추가"] + row["삭제"] + row["변경"] for row in summaries] == [0, 0]
    assert sorted(os.listdir(folder)) == sorted([RECORD_FILE, "바뀐_내용.csv"])


def test_customs_new_month_revision_and_new_year(customs):
    base, run = customs
    february = [("2026.02", "미국"), ("2026.02", "일본")]
    items = {2026: [("2026.01", "미국", 1_001_000), *base[2026][1:], *february]}
    months = [f"2026.{month:02}" for month in range(3, 13)]
    items[2026] += [(month, country) for month in months for country in ("미국", "일본")]
    items[2027] = [("2027.01", "미국"), ("2027.01", "일본")]
    summaries, folder = run(items)
    assert (summaries[0]["추가"], summaries[0]["변경"]) == (24, 1)
    assert summaries[0]["마지막 달"] == "2027-01"
    joined = rd(folder / customs_file(EXPORT_HS, "14countries"))
    assert len(joined) == 13 * 2
    assert [row["기간"] for row in joined[-2:]] == ["2027-01", "2027-01"]
    assert (folder / f"customs_{EXPORT_HS}_2027.csv").is_file()


def test_customs_year_that_disappears_stops(customs):
    base, run = customs
    with pytest.raises(CheckError, match="2026년: 지난번에 있던 자료가 없습니다"):
        run({2026: []})


def test_customs_month_missing_in_a_target_country_stops(customs):
    base, run = customs
    with pytest.raises(CheckError, match="일부 국가에서 빠진"):
        run({2026: [*base[2026], ("2026.02", "미국")]})


# 주간 실행
