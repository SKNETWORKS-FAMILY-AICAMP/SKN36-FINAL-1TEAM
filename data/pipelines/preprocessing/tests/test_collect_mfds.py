"""식약처 자동 수집(collect_mfds) 시험. 가짜 응답을 쓴다"""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import collect_mfds
import pytest
from _common import CheckError, rd, write
from _snapshots import CHANGES_FILE, RETRIEVED, Dataset, compare

SECRET = "ab+c/d=="


class FakeMfds:
    """쪽마다 정해 둔 답을 주는 서버"""

    def __init__(self, pages, total, code="00"):
        self.pages, self.total, self.code = pages, total, code

    def get(self, path, fields):
        total = self.total[fields["pageNo"] - 1] if isinstance(self.total, list) else self.total
        body = {"totalCount": total, "items": self.pages[fields["pageNo"] - 1]}
        return json.dumps({"header": {"resultCode": self.code}, "body": body})


def read_mfds(client, monkeypatch):
    monkeypatch.setattr(collect_mfds, "PAGE_SIZE", 2)
    with ThreadPoolExecutor(2) as pool:
        return collect_mfds.read_all(client, pool, collect_mfds.SOURCES[0], SECRET)


def test_all_pages_are_read_in_order(monkeypatch):
    pages = [[{"a": "1"}, {"item": {"a": "2"}}], [{"a": None}]]
    assert read_mfds(FakeMfds(pages, 3), monkeypatch) == [{"a": "1"}, {"a": "2"}, {"a": ""}]


@pytest.mark.parametrize(
    ("client", "message"),
    [
        (FakeMfds([[{"a": "1"}, {"a": "2"}], []], 3), "3줄 중 2줄만"),
        (FakeMfds([[{"a": "1"}, {"a": "2"}], [{"a": "3"}]], [3, 4]), "받는 동안"),
        (FakeMfds([[]], 0, code="22"), "오류로 답했습니다"),
    ],
)
def test_incomplete_answers_stop(client, message, monkeypatch):
    with pytest.raises(CheckError, match=message):
        read_mfds(client, monkeypatch)


def test_answer_that_is_not_json_stops_without_the_key():
    class Broken:
        def get(self, path, fields):
            return f"<error>{SECRET}</error>"

    with pytest.raises(CheckError, match="JSON 아님") as error:
        collect_mfds.read_page(Broken(), collect_mfds.SOURCES[0], SECRET, 1)
    assert SECRET not in str(error.value)


# 비교와 저장


def test_change_shows_the_names_and_ignores_the_day_received():
    named = Dataset("자료", "item.csv", "처음", ("id",), ("text",), {"limit": "제한"})
    old = [{"id": "1", "text": "이름", "limit": "1%", RETRIEVED: "2026-12-17"}]
    [change] = compare(named, old, [{"id": "1", "text": "이름", "limit": "2%"}])
    assert (change["항목"], change["바뀐_내용"]) == ("id: 1 / text: 이름", "제한: 1% → 2%")
    assert compare(named, old, [{"id": "1", "text": "이름", "limit": "1%"}]) == []


class FakeServer:
    """자료마다 정해 둔 줄을 주는 서버. with 문에도 쓴다"""

    def __init__(self, answers):
        self.answers = answers

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def get(self, path, fields):
        body = {"totalCount": len(self.answers[path]), "items": self.answers[path]}
        return json.dumps({"header": {"resultCode": "00"}, "body": body})


@pytest.fixture
def mfds(tmp_path, monkeypatch):
    """다섯 자료를 한 줄씩 모아 둔 폴더와, 그중 changed만 바뀐 채로 다시 받는 함수"""
    answers = {}
    for source in collect_mfds.SOURCES:
        dataset = source.dataset
        row = dict.fromkeys(dataset.shown, "가") | {"PROVIS_ATRCL": "1%"}
        answers[source.path] = [row]
        folder = tmp_path / dataset.original
        folder.mkdir(parents=True, exist_ok=True)
        write(folder / dataset.file, [{**row, RETRIEVED: "2026-12-17"}], [*row, RETRIEVED])

    def run(changed=""):
        rows = {
            source.path: [{**answers[source.path][0], "PROVIS_ATRCL": "2%"}]
            for source in collect_mfds.SOURCES
            if source.dataset.file == changed
        }
        server = FakeServer({**answers, **rows})
        monkeypatch.setattr(collect_mfds, "ApiClient", lambda *_: server)
        summaries = collect_mfds.run(str(tmp_path), SECRET)
        (folder,) = (tmp_path / collect_mfds.RUNS).iterdir()
        return summaries, folder

    return run


def test_nothing_is_saved_when_nothing_changed(mfds):
    summaries, folder = mfds()
    assert len(summaries) == len(collect_mfds.SOURCES)
    assert not [name for name in os.listdir(folder) if name.startswith("mfds_")]


def test_only_the_changed_file_is_saved(mfds):
    summaries, folder = mfds(collect_mfds.RESTRICTED)
    assert [row["변경"] for row in summaries] == [0, 1, 0, 0, 0]
    saved = [name for name in os.listdir(folder) if name.startswith("mfds_")]
    assert saved == [collect_mfds.RESTRICTED]
    assert rd(folder / collect_mfds.RESTRICTED)[0]["PROVIS_ATRCL"] == "2%"
    assert rd(folder / CHANGES_FILE)[0]["바뀐_내용"] == "단서 조항: 1% → 2%"
