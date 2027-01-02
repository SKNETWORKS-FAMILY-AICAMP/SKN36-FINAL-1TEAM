import json

import pytest

from data.pipelines.paper_automation import collect, screen


class Db:
    def __init__(self, papers=(), names=(("Niacinamide", "FC-ING-1"), ("물", "FC-ING-2"))):
        self.papers, self.names = papers, names

    def execute(self, query):
        return list(self.papers if "FROM paper" in query else self.names)


def queries(folder):
    (folder / "search_groups.csv").write_text(
        "group,source,purpose,query\nA,Europe PMC,x,{피부} AND {보습장벽}\nB,DOAJ,x,skin\n",
        encoding="utf-8",
    )
    (folder / "search_words.csv").write_text(
        "list_name,word\n피부,skin\n보습장벽,hydration\n", encoding="utf-8"
    )
    return folder


def item(paper_id, **values):
    return {
        "id": paper_id,
        "source": "MED",
        "title": "Niacinamide and skin hydration",
        "abstractText": "<p>Topical niacinamide improved skin hydration.</p>",
        "license": "cc by",
        "doi": f"10.1/{paper_id}",
    } | values


def source(items):
    def get(url, data=None):
        return {"resultList": {"result": items}}

    return get


def test_collect_dedupes_and_records_reasons(tmp_path):
    work = tmp_path / "work"
    items = [
        item("1"),
        item("2", doi="10.1/OLD"),
        item("3", title="Correction: skin hydration"),
        item("4", abstractText=""),
        item("5", abstractText="Skin hydration study.", title="Skin hydration"),
        item("6", license="cc by-nc"),
    ]
    db = Db(papers=[("old", "10.1/old", None)])
    args = (db, queries(tmp_path), work)
    result = collect.run(*args, since="2026-12-01", today="2027-01-01", get=source(items))
    assert (result["received"], result["new"], result["후보"]) == (6, 5, 1)
    assert [p["paper_id"] for p in collect.read_lines(work / "candidates.jsonl")] == ["1"]

    again = collect.run(*args, today="2027-01-08", get=source(items))
    # 초록 없던 논문만 다시 본다. 기간은 지난 성공일 14일 전부터다
    assert (again["since"], again["new"]) == ("2026-12-18", 1)
    assert len(collect.read_lines(work / "candidates.jsonl")) == 1


def test_first_run_needs_since_and_limit_writes_nothing(tmp_path):
    work = tmp_path / "work"
    args = (Db(), queries(tmp_path), work)
    with pytest.raises(collect.Blocked):
        collect.run(*args, get=source([]))
    with pytest.raises(collect.Blocked):
        collect.run(*args, since="2026-12-01", limit=0, get=source([item("1")]))
    assert not (work / "seen.jsonl").exists() and not (work / "state.json").exists()


def test_query_has_dates_licenses_and_only_europe_pmc(tmp_path):
    folder = queries(tmp_path)
    built = collect.build_queries(folder, collect.load_words(folder), "2026-12-01", "2027-01-01")
    assert list(built) == ["A"]
    assert "FIRST_IDATE:[2026-12-01 TO 2027-01-01]" in built["A"]
    assert 'LICENSE:"cc0"' in built["A"] and 'TITLE:"hydration"' in built["A"]


def test_screen_saves_each_answer_and_stops_at_limit(tmp_path):
    papers = [
        {"paper_id": str(n), "title": "t", "abstract": "a", "ingredients": {"x": []}}
        for n in range(3)
    ]
    collect.append_lines(tmp_path / "candidates.jsonl", papers)
    calls = []

    def call(text, key):
        calls.append(text)
        return json.dumps({"keep": True, "study": "human", "why": "ok"}), 1000, 100

    one = (len(screen.PROMPT) + len(screen.text_of(papers[0]))) * screen.PRICE_IN
    one += screen.MAX_OUTPUT_TOKENS * screen.PRICE_OUT
    first = screen.run(tmp_path, "k", limit_usd=one * 1.01, call=call)
    assert first["stopped_by_limit"] and first["kept"] == 1 and len(calls) == 1
    rest = screen.run(tmp_path, "k", limit_usd=1, call=call)
    assert (rest["pending"], rest["kept"]) == (2, 2)
    assert screen.pending(tmp_path) == []


@pytest.mark.parametrize("answer", ["", "yes", '{"keep": "true", "study": "human"}', "{}"])
def test_bad_answer_is_not_saved(answer):
    assert screen.parse(answer) is None
