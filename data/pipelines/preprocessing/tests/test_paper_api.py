"""_paper_api.py·collect_papers.py: 재시도 구분, 쪽 넘기기, 이어받기(가짜 연결로 확인)"""

import json

import _paper_api
import collect_papers
import pytest
from _common import CheckError
from _paper_api import ApiClient, RequestFailed, fetch_bodies, search, split_articles
from _paper_library import Library, is_target


class FakeClient:
    def __init__(self, *pages):
        self.pages = list(pages)
        self.sent = []

    def post(self, path, fields):
        self.sent.append(fields)
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


@pytest.fixture
def client(monkeypatch):
    """기다리지 않고, 정해 둔 답을 차례로 주는 ApiClient"""
    monkeypatch.setattr(_paper_api.time, "sleep", lambda seconds: None)

    def make(*answers):
        queue, api = list(answers), ApiClient("example.test", 0)
        api.calls = 0

        def send(path, body):
            api.calls += 1
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        api._send = send
        return api

    return make


def test_retries_temporary_errors(client):
    api = client(TimeoutError(), (503, b""), (200, b"ok"))
    assert api.post("/", {}) == "ok"
    assert api.calls == 3


def test_rejected_request_is_not_retried(client):
    api = client((404, b""), (200, b"ok"))
    with pytest.raises(RequestFailed, match="HTTP 404"):
        api.post("/", {})
    assert api.calls == 1


def test_retry_has_a_limit(client):
    api = client(*[(500, b"")] * 20)
    with pytest.raises(RequestFailed, match="HTTP 500"):
        api.post("/", {})
    assert api.calls == _paper_api.MAX_ATTEMPTS


def test_search_follows_pages(monkeypatch):
    monkeypatch.setattr(_paper_api, "SEARCH_PAGE_SIZE", 1)

    def page(pmcid, cursor):
        result = {"result": [{"pmcid": pmcid, "license": "CC BY"}]}
        return json.dumps({"resultList": result, "nextCursorMark": cursor})

    fake = FakeClient(page("PMC1", "b"), page("PMC2", "b"))
    assert [p["paper_id"] for p in search(fake, "q")] == ["PMC1", "PMC2"]
    assert [f["cursorMark"] for f in fake.sent] == ["*", "b"]


def article(number, body="<body><p>x</p></body>"):
    return f'<article><article-id pub-id-type="pmc">{number}</article-id>{body}</article>'


def test_split_articles_keeps_each_paper():
    xml = f"<pmc-articleset>{article(1)}\n{article(2, '')}</pmc-articleset>"
    assert set(split_articles(xml)) == {"PMC1", "PMC2"}


def test_fetch_bodies_reports_reason():
    xml = f"<pmc-articleset>{article(1)}{article(2, '')}</pmc-articleset>"
    bodies, failed = fetch_bodies(FakeClient(xml), ["PMC1", "PMC2", "PMC3"])
    assert set(bodies) == {"PMC1"}
    assert failed == {"PMC2": "본문 비공개(초록만)", "PMC3": "응답에 없음"}


def test_fetch_failure_is_recorded():
    bodies, failed = fetch_bodies(FakeClient(RequestFailed("HTTP 500")), ["PMC1"])
    assert (bodies, failed) == ({}, {"PMC1": "HTTP 500"})


def test_download_skips_saved_bodies(tmp_path, monkeypatch):
    library = Library(str(tmp_path), "run")
    (tmp_path / "run" / "본문").mkdir(parents=True)
    (tmp_path / "run" / "본문" / "PMC1.xml").write_text("old", encoding="utf-8")
    asked = []

    def fake_fetch(client, ids):
        asked.extend(ids)
        return {i: "new" for i in ids}, {}

    monkeypatch.setattr(collect_papers, "fetch_bodies", fake_fetch)
    assert collect_papers.download(library, ["PMC1", "PMC2"]) == (1, {})
    assert asked == ["PMC2"]
    assert (tmp_path / "run" / "본문" / "PMC1.xml").read_text(encoding="utf-8") == "old"


def test_one_query_per_ingredient():
    rows = [
        {"target_inci": "A", "search_scope": "전용", "term": "a one"},
        {"target_inci": "A", "search_scope": "일반", "term": "a two"},
        {"target_inci": "B", "search_scope": "본문까지", "term": "b"},
    ]
    made = collect_papers.queries(rows)
    assert set(made) == {"A", "B"}
    assert '"a one"' in made["A"] and '"a two"' in made["A"]
    assert all('LICENSE:"cc by"' in q and "NOT SRC:PPR" in q for q in made.values())


def test_ingredient_without_term_stops():
    with pytest.raises(CheckError):
        collect_papers.build_query({})


@pytest.mark.parametrize(
    ("license_name", "year", "expected"),
    [
        ("cc by", "2024", True),
        ("cc by-nc", "2024", False),
        ("cc0", "2022", False),
        ("cc0", "", False),
    ],
)
def test_target_papers(license_name, year, expected):
    assert is_target(license_name, year) is expected
