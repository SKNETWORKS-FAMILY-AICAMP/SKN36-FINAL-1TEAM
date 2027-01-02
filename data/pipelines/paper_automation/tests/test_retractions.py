import io
import json
import os
import urllib.parse

import pytest

from data.pipelines.paper_automation import retractions

PAPERS = [
    ("1", "10.1/Ret", None, "A"),
    ("2", "10.1/concern", None, "B"),
    ("3", None, "PMC3", "C"),
    ("4", "10.1/ok", None, "Withdrawal syndrome after topical use"),
]


def epmc(**values):
    return {"title": "Paper", **values}


def fake(epmc_by_field, crossref):
    def get(url, data=None):
        if url == retractions.EPMC_URL:
            query = urllib.parse.parse_qs(data.decode())["query"][0]
            results = epmc_by_field.get(query.split(":")[0], [])
            return {"resultList": {"result": results}}
        return {"message": {"items": crossref}}

    return get


def test_check_uses_both_sources_and_separates_concern():
    get = fake(
        {
            "DOI": [
                epmc(doi="10.1/ret", pubTypeList={"pubType": ["Retracted Publication"]}),
                epmc(doi="10.1/ok", title="Withdrawal syndrome after topical use"),
            ],
            "PMCID": [epmc(pmcid="PMC3", commentCorrectionList={"commentCorrection": []})],
        },
        [
            {"DOI": "10.1/concern", "updated-by": [{"type": "expression_of_concern"}]},
            {"DOI": "10.1/ok", "updated-by": [{"type": "correction"}]},
        ],
    )
    result = retractions.check(PAPERS, get)
    assert set(result["retracted"]) == {"1"}
    assert set(result["concern"]) == {"2"}
    assert (result["matched"], result["unmatched"]) == (4, [])


@pytest.mark.parametrize(
    "record",
    [
        {"updated-by": [{"type": "retraction"}]},
        {"updated-by": [{"type": "withdrawal"}]},
        {"title": ["RETRACTED ARTICLE:\n   Something"]},
        {"title": ["RETRACTED: Something"]},
    ],
)
def test_crossref_retraction_forms(record):
    assert retractions.judge_crossref(record)[0][0] == retractions.RETRACTED


def test_comma_doi_is_asked_alone():
    urls = []

    def get(url, data=None):
        urls.append(url)
        return {"message": {"items": []} if "filter=" in url else {"DOI": "10.1/a,b"}}

    assert len(list(retractions.crossref_records(["10.1/a,b", "10.1/c"], get))) == 1
    assert len(urls) == 2 and urls[1].endswith("10.1/a%2Cb")


def test_fetch_gives_up_after_three_tries():
    calls = []

    def opener(request, timeout):
        calls.append(request)
        raise OSError

    with pytest.raises(retractions.Unavailable):
        retractions.fetch("https://example.org/x", opener=opener, sleep=lambda s: None)
    assert len(calls) == 3
    ok = retractions.fetch("https://example.org/x", opener=lambda r, timeout: io.StringIO("{}"))
    assert ok == {} and json.dumps(ok) == "{}"


@pytest.fixture
def conn():
    """시험 전용 DB. 이 환경변수만 보며, 바꾼 것은 모두 되돌린다."""
    url = os.environ.get("PAPER_TEST_DB")
    if not url:
        pytest.skip("PAPER_TEST_DB 없음")
    if not any(host in url for host in ("127.0.0.1", "localhost")) or ":15432" in url:
        pytest.fail("시험은 로컬 시험 DB 에서만 실행합니다")
    import psycopg

    with psycopg.connect(url, autocommit=True) as connection:
        with connection.transaction(force_rollback=True):
            yield connection


def count(conn, table, paper_id):
    return conn.execute(
        f"SELECT count(*) FROM {table} WHERE paper_id = %s", (paper_id,)
    ).fetchone()[0]


def test_run_marks_paper_and_deletes_chunks_and_links(conn):
    papers = conn.execute("SELECT paper_id, doi, pmcid FROM paper ORDER BY paper_id").fetchall()
    target = next(p for p, d, _ in papers if d and count(conn, "paper_ingredient", p))

    def get(url, data=None):
        # 모든 논문을 찾은 것으로 하고 하나만 철회로 답한다
        items = [
            {"DOI": d, "updated-by": [{"type": "retraction"}] if p == target else []}
            for p, d, _ in papers
            if d
        ]
        return {"resultList": {"result": []}} if data else {"message": {"items": items}}

    kwargs = {"get": get}
    with pytest.raises(retractions.Blocked):
        retractions.run(conn, limit=0, **kwargs)
    assert count(conn, "paper_chunk", target) > 0

    assert retractions.run(conn, check_only=True, **kwargs)[1] is None
    assert count(conn, "paper_chunk", target) > 0

    changed = retractions.run(conn, **kwargs)[1]
    assert changed["papers"] == 1 and changed["chunks"] > 0 and changed["links"] > 0
    assert count(conn, "paper_chunk", target) == count(conn, "paper_ingredient", target) == 0
    status = conn.execute("SELECT review_status FROM paper WHERE paper_id = %s", (target,))
    assert status.fetchone()[0] == "retracted"
