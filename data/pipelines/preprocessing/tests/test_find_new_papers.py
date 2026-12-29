"""find_new_papers.py: 새 논문만 고르기, 승인 목록 나누기, 중간에 멈춘 실행(가짜 검색으로 확인)"""

import csv
import json
import os
from datetime import date

import find_new_papers as new
import pytest
from _common import CheckError
from _paper_api import RequestFailed
from _paper_library import COLLECTION, EARLIER_XML, SEARCH_FILE

INGREDIENTS = [
    {"inci_name": "NIACINAMIDE", "name_ko": "나이아신아마이드", "ingredient_id": "ING1"},
    {"inci_name": "RETINOL", "name_ko": "레티놀", "ingredient_id": "ING2"},
]
LICENSE = (
    '<permissions><license href="https://creativecommons.org/licenses/by/4.0/"/></permissions>'
)
RESULT = "Topical niacinamide significantly improved skin hydration in human volunteers."
BACKGROUND = "Niacinamide is widely used in cosmetics to improve skin hydration and barrier."


def paper(pid, **changed):
    base = {
        **{"paper_id": pid, "pmid": "", "doi": f"10.1/{pid}", "year": "2026", "journal": "J"},
        **{"title": "Topical niacinamide cream for skin hydration", "authors": "Kim A"},
        **{"license": "cc by", "pub_types": "Journal Article", "abstract": ""},
    }
    return {**base, **changed}


def body(license_xml=LICENSE):
    return (
        f"<article><front>{license_xml}</front><body>"
        f'<sec sec-type="intro"><p>{BACKGROUND}</p></sec>'
        f'<sec sec-type="results"><p>{RESULT}</p></sec></body></article>'
    )


def accepted(pid, **changed):
    row = {"paper_id": pid, "title": "t", "doi": f"10.1/{pid}", "url": "", "year": "2024"}
    return {**row, **changed}


def rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def papers_dir(tmp_path):
    for name in (COLLECTION, *EARLIER_XML):
        (tmp_path / name).mkdir(parents=True)
    seen = json.dumps([paper("PMC1")])
    (tmp_path / COLLECTION / SEARCH_FILE).write_text(seen, encoding="utf-8")
    return tmp_path


@pytest.fixture
def web(monkeypatch):
    """가짜 Europe PMC. found는 검색 결과, bodies는 본문, asked는 본문을 요청한 논문"""

    class Web:
        found, bodies, asked, query = [], {}, [], ""

    fake = Web()

    def search_all(targets, is_wanted):
        fake.query = next(iter(targets.values()))
        return [p for p in fake.found if is_wanted(p["license"], p["year"])]

    def download(library, paper_ids):
        fake.asked = list(paper_ids)
        for pid in set(paper_ids) & fake.bodies.keys():
            with open(os.path.join(library.xml_dir, f"{pid}.xml"), "w", encoding="utf-8") as f:
                f.write(fake.bodies[pid])
        return 0, {pid: "응답에 없음" for pid in paper_ids if pid not in fake.bodies}

    monkeypatch.setattr(new, "search_all", search_all)
    monkeypatch.setattr(new, "download", download)
    monkeypatch.setattr(new, "check_retractions", lambda papers: [])
    monkeypatch.setattr(new, "extract_all", extract_here)
    return fake


def extract_here(library, papers, rules):
    """작업 프로세스를 띄우지 않고 같은 추출을 한다"""
    from _paper_extract import IngredientMatcher, extract

    matcher = IngredientMatcher({"niacinamide": "NIACINAMIDE", "retinol": "RETINOL"}, rules)
    return [extract(p, library.read_xml(p["paper_id"]), matcher) for p in papers]


def run_on(monkeypatch, papers_dir, day, since=None):
    monkeypatch.setattr(new, "today", day)
    record = new.run(str(papers_dir), [accepted("PMC2")], INGREDIENTS, since)
    return record, papers_dir / new.RUNS / day


def test_only_unseen_papers_are_downloaded(papers_dir, web, monkeypatch):
    same_doi = paper("PMC9", doi="https://doi.org/10.1/pmc2")  # 정리 파일의 PMC2와 같은 DOI
    web.found = [paper("PMC1"), paper("PMC2"), same_doi, paper("PMC3")]
    web.bodies = {"PMC3": body()}
    record, _ = run_on(monkeypatch, papers_dir, "2027-01-05")
    assert web.asked == ["PMC3"]
    assert record["처음 보는 논문"] == 1


def test_direct_result_goes_to_review_and_the_rest_keeps_a_reason(papers_dir, web, monkeypatch):
    web.found, web.bodies = [paper("PMC3")], {"PMC3": body()}
    _, folder = run_on(monkeypatch, papers_dir, "2027-01-05")
    review, rest = rows(folder / new.REVIEW_FILE), rows(folder / new.REST_FILE)
    assert [r["문장"] for r in review] == [RESULT]
    assert (review[0]["승인"], review[0]["ingredient_id"]) == ("", "ING1")
    assert {r["문장"]: r["뺀_이유"] for r in rest}[BACKGROUND] == "문장 성격: 배경·인용"


def test_body_license_is_checked_again(papers_dir, web, monkeypatch):
    closed = LICENSE.replace("/by/", "/by-nc/")
    web.found, web.bodies = [paper("PMC3")], {"PMC3": body(closed)}
    _, folder = run_on(monkeypatch, papers_dir, "2027-01-05")
    assert rows(folder / new.REVIEW_FILE) == []
    assert rows(folder / new.NEW_PAPERS_FILE)[0]["제외_이유"] == "본문 라이선스가 CC BY·CC0 아님"


def test_next_run_starts_after_the_last_and_retries_missing_bodies(papers_dir, web, monkeypatch):
    web.found, web.bodies = [paper("PMC3"), paper("PMC4")], {"PMC3": body()}
    run_on(monkeypatch, papers_dir, "2027-01-05")
    record, _ = run_on(monkeypatch, papers_dir, "2027-01-12")
    assert record["since"] == "2027-01-05"
    assert web.asked == ["PMC4"]


def test_stopped_run_is_not_counted_as_seen(papers_dir, web, monkeypatch):
    web.found, web.bodies = [paper("PMC3")], {"PMC3": body()}

    def fail(papers):
        raise RequestFailed("HTTP 500")

    with monkeypatch.context() as broken:
        broken.setattr(new, "check_retractions", fail)
        with pytest.raises(RequestFailed):
            run_on(broken, papers_dir, "2027-01-05")
    record, _ = run_on(monkeypatch, papers_dir, "2027-01-12")
    assert record["since"] == new.FIRST_SINCE
    assert (web.asked, record["승인할 후보"]) == (["PMC3"], 1)


def test_finished_run_is_not_overwritten(papers_dir, web, monkeypatch):
    web.found, web.bodies = [paper("PMC3")], {"PMC3": body()}
    _, folder = run_on(monkeypatch, papers_dir, "2027-01-05")
    (folder / new.REVIEW_FILE).write_text("사람이 채운 목록", encoding="utf-8")
    with pytest.raises(CheckError, match="이미 마쳤습니다"):
        run_on(monkeypatch, papers_dir, "2027-01-05")
    assert (folder / new.REVIEW_FILE).read_text(encoding="utf-8") == "사람이 채운 목록"


def test_no_new_paper_still_finishes(papers_dir, web, monkeypatch):
    record, folder = run_on(monkeypatch, papers_dir, "2027-01-05")
    assert record["승인할 후보"] == 0
    assert (folder / new.RECORD_FILE).exists() and rows(folder / new.REVIEW_FILE) == []


def test_paper_after_the_paper_period_is_found_and_marked(papers_dir, web, monkeypatch):
    web.found = [paper("PMC3", year="2028"), paper("PMC4", year="2022")]
    web.bodies = {"PMC3": body(), "PMC4": body()}
    _, folder = run_on(monkeypatch, papers_dir, "2027-01-05")
    assert web.asked == ["PMC3"]
    assert rows(folder / new.REVIEW_FILE)[0]["논문_기간"] == "밖(2027년 뒤)"


def test_search_overlaps_the_last_run():
    condition = new.date_condition(date(2027, 1, 5), date(2027, 1, 12))
    assert condition.startswith("FIRST_IDATE:[2026-11-06 TO 2027-01-12] AND ")
    assert "PUB_YEAR" not in condition and 'LICENSE:"cc by"' in condition


def test_retraction_check_reports_retracted_and_missing(monkeypatch):
    answers = [
        paper("PMC1", pub_types="Retracted Publication; Journal Article"),
        paper("PMC2"),
        paper("", doi="10.1/ABC", pub_types="Retracted Publication"),
        paper("PMC8", pmid="77", doi=""),
    ]
    asked = []

    def fake_search(client, query):
        asked.append(query)
        return answers

    monkeypatch.setattr(new, "search", fake_search)
    used = [accepted("PMC1"), accepted("PMC2"), accepted("DOIx", doi="10.1/abc")]
    used += [accepted("PMID77", doi=""), accepted("PMC5")]
    found = {r["paper_id"]: r["상태"] for r in new.check_retractions(used)}
    assert found == {"PMC1": new.RETRACTED, "DOIx": new.RETRACTED, "PMC5": new.NOT_FOUND}
    assert 'DOI:"10.1/abc"' in asked[0] and "(EXT_ID:77 AND SRC:MED)" in asked[0]


@pytest.mark.parametrize("text", ["=1+1", "+a", "-a", "@a"])
def test_outside_text_is_not_a_formula(text):
    safe = new.excel_text(text)
    assert safe == f"'{text}"
    assert new.sentence_key(safe) == new.sentence_key(text)


def test_title_tags_are_removed():
    assert new.title_text("&lt;i&gt;Centella&lt;/i&gt; and <b>skin</b>") == "Centella and skin"


def test_pmc_paper_is_also_looked_up_by_doi():
    assert new.paper_query(accepted("PMC1")) == 'PMCID:PMC1 OR DOI:"10.1/PMC1"'
    assert new.paper_query(accepted("PMC1", doi="")) == "PMCID:PMC1"


def test_wrong_mark_in_last_run_does_not_stop_the_search(papers_dir, web, monkeypatch):
    """승인한 논문은 철회 확인에 들어가고, 승인 칸의 잘못은 다음 찾기를 막지 않는다"""
    web.found = [paper("PMC3"), paper("PMC4")]
    web.bodies = {"PMC3": body(), "PMC4": body()}
    _, folder = run_on(monkeypatch, papers_dir, "2027-01-05")
    marked = rows(folder / new.REVIEW_FILE)
    assert [r["후보번호"] for r in marked] == ["C001", "C002"]
    marked[0]["승인"], marked[1]["승인"] = "O", "승인"
    new.write(str(folder / new.REVIEW_FILE), marked, new.COLUMNS, bom=True)
    checked = []
    monkeypatch.setattr(new, "check_retractions", lambda papers: checked.extend(papers) or [])
    run_on(monkeypatch, papers_dir, "2027-01-12")
    assert [p["paper_id"] for p in checked] == ["PMC2", marked[0]["paper_id"]]
