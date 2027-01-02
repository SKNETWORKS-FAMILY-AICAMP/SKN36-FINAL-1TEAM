"""적재한 논문을 Europe PMC·Crossref 와 대조해 철회된 논문을 검색에서 뺀다.

철회: paper.review_status 를 retracted 로 바꾸고 조각과 성분 연결을 지운다. paper 행은 남긴다.
우려 표명·부분 철회: 바꾸지 않고 알리기만 한다.
"""

import collections
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

EPMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/searchPOST"
CROSSREF_URL = "https://api.crossref.org/works"
HEADERS = {"User-Agent": "paper-retraction-check"}
DATASET = "paper_retraction"
EPMC_BATCH, CROSSREF_BATCH = 100, 50
# 이보다 적게 찾으면 응답이나 해석이 잘못된 것으로 본다
MIN_MATCHED = 0.9
# "Withdrawal syndrome ..." 같은 주제어 제목은 걸리지 않게 표시 형태만 본다
TITLE_MARK = re.compile(
    r"^\s*((retracted|withdrawn)( article)?\s*[:\]]|\[(retracted|withdrawn))", re.I
)

RETRACTED, CONCERN = "retracted", "concern"


class Blocked(RuntimeError):
    """사람이 확인해야 한다. DB 는 바꾸지 않았다."""


class Unavailable(RuntimeError):
    """조회에 실패했다. 다시 실행하면 될 수 있다."""


def fetch(url, data=None, *, opener=urllib.request.urlopen, sleep=time.sleep):
    for attempt in range(1, 4):
        try:
            with opener(urllib.request.Request(url, data, HEADERS), timeout=90) as response:
                return json.load(response)
        except (OSError, ValueError) as error:
            if attempt == 3:
                code = error.code if isinstance(error, urllib.error.HTTPError) else ""
                raise Unavailable(
                    f"조회 실패 {urllib.parse.urlsplit(url).netloc} {code}"
                ) from error
            sleep(5 * attempt)


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start : start + size]


def epmc_search(query, get):
    """Europe PMC 검색 결과를 끝까지 돌려준다."""
    cursor = "*"
    while True:
        body = urllib.parse.urlencode(
            {
                "query": query,
                "format": "json",
                "resultType": "core",
                "pageSize": 1000,
                "cursorMark": cursor,
            }
        ).encode()
        page = get(EPMC_URL, body)
        results = page["resultList"]["result"]
        yield from results
        following = page.get("nextCursorMark")
        if not results or not following or following == cursor:
            return
        cursor = following


def epmc_records(field, values, get):
    for group in batches(values, EPMC_BATCH):
        yield from epmc_search(" OR ".join(f'{field}:"{value}"' for value in group), get)


def crossref_records(dois, get):
    # 쉼표가 든 DOI 는 묶어 보내는 조건을 깨뜨려 한 건씩 묻는다
    plain = [doi for doi in dois if "," not in doi]
    for group in batches(plain, CROSSREF_BATCH):
        query = urllib.parse.urlencode(
            {"filter": ",".join(f"doi:{doi}" for doi in group), "rows": CROSSREF_BATCH}
        )
        yield from get(f"{CROSSREF_URL}?{query}")["message"]["items"]
    for doi in sorted(set(dois) - set(plain)):
        yield get(f"{CROSSREF_URL}/{urllib.parse.quote(doi)}")["message"]


def judge_epmc(record):
    """(판정, 이유) 목록."""
    found = []
    for kind in record.get("pubTypeList", {}).get("pubType", []):
        if kind.lower() == "retracted publication":
            found.append((RETRACTED, f"Europe PMC 유형: {kind}"))
    for note in record.get("commentCorrectionList", {}).get("commentCorrection", []):
        kind = note.get("type", "").lower()
        # "Retraction of" 는 이 글이 철회 공지라는 뜻이고, 공지도 검색에 나오면 안 된다
        if kind in ("retraction in", "retraction of"):
            found.append((RETRACTED, f"Europe PMC 알림: {note['type']}"))
        elif "concern" in kind or "partial retraction" in kind or "withdraw" in kind:
            found.append((CONCERN, f"Europe PMC 알림: {note['type']}"))
    if TITLE_MARK.match(record.get("title", "")):
        found.append((RETRACTED, "Europe PMC 제목의 철회 표시"))
    return found


def judge_crossref(item):
    found = []
    for update in item.get("updated-by", []):
        kind = update.get("type", "").lower()
        if kind in ("retraction", "withdrawal", "removal"):
            found.append((RETRACTED, f"Crossref: {kind} {update.get('DOI', '')}".rstrip()))
        elif kind in ("expression_of_concern", "partial_retraction"):
            found.append((CONCERN, f"Crossref: {kind} {update.get('DOI', '')}".rstrip()))
    if any(TITLE_MARK.match(title) for title in item.get("title", [])):
        found.append((RETRACTED, "Crossref 제목의 철회 표시"))
    return found


def check(papers, get=fetch):
    """papers: (paper_id, doi, pmcid, title) 목록. DB 를 쓰지 않는다."""
    by_doi = {doi.lower(): paper_id for paper_id, doi, _, _ in papers if doi}
    by_pmcid = {pmcid: paper_id for paper_id, _, pmcid, _ in papers if pmcid}
    hits = collections.defaultdict(set)
    in_epmc, in_crossref = set(), set()

    for record in epmc_records("DOI", sorted(by_doi), get):
        paper_id = by_doi.get(record.get("doi", "").lower())
        if paper_id:
            in_epmc.add(paper_id)
            hits[paper_id].update(judge_epmc(record))
    missing = sorted(pmcid for pmcid, paper_id in by_pmcid.items() if paper_id not in in_epmc)
    for record in epmc_records("PMCID", missing, get):
        paper_id = by_pmcid.get(record.get("pmcid", ""))
        if paper_id:
            in_epmc.add(paper_id)
            hits[paper_id].update(judge_epmc(record))
    for item in crossref_records(sorted(by_doi), get):
        paper_id = by_doi.get(item.get("DOI", "").lower())
        if paper_id:
            in_crossref.add(paper_id)
            hits[paper_id].update(judge_crossref(item))

    titles = {paper_id: title for paper_id, _, _, title in papers}
    found = {RETRACTED: {}, CONCERN: {}}
    for paper_id, reasons in hits.items():
        if not reasons:
            continue
        level = RETRACTED if any(kind == RETRACTED for kind, _ in reasons) else CONCERN
        found[level][paper_id] = {"title": titles[paper_id], "why": sorted(w for _, w in reasons)}
    return {
        "checked": len(papers),
        "matched": len(in_epmc | in_crossref),
        "unmatched": sorted(set(titles) - in_epmc - in_crossref),
        **found,
    }


def apply(conn, paper_ids, *, reason="manual", code_version=None):
    """철회 논문을 표시하고 조각과 성분 연결을 지운다. 한 트랜잭션이고 실행 이력을 남긴다."""
    paper_ids = sorted(paper_ids)
    with conn.transaction():
        run_id = conn.execute(
            "INSERT INTO pipeline_run (batch_id, dataset_code, stage, run_reason, code_version) "
            "VALUES (%s, %s, 'load', %s, %s) RETURNING pipeline_run_id",
            (uuid.uuid4(), DATASET, reason, code_version),
        ).fetchone()[0]
        marked = conn.execute(
            "UPDATE paper SET review_status = 'retracted', load_run_id = %s "
            "WHERE paper_id = ANY(%s) AND review_status <> 'retracted'",
            (run_id, paper_ids),
        ).rowcount
        chunks = conn.execute(
            "DELETE FROM paper_chunk WHERE paper_id = ANY(%s)", (paper_ids,)
        ).rowcount
        links = conn.execute(
            "DELETE FROM paper_ingredient WHERE paper_id = ANY(%s)", (paper_ids,)
        ).rowcount
        conn.execute(
            "UPDATE pipeline_run SET status = 'success', finished_at = now(), "
            "input_count = %s, loaded_count = %s WHERE pipeline_run_id = %s",
            (len(paper_ids), marked, run_id),
        )
    return {"papers": marked, "chunks": chunks, "links": links}


def run(conn, *, check_only=False, limit=20, get=fetch, reason="manual", code_version=None):
    """conn 은 autocommit 이어야 한다. (대조 결과, 바꾼 건수 또는 None)."""
    papers = conn.execute(
        "SELECT paper_id, doi, pmcid, title FROM paper WHERE review_status <> 'retracted' "
        "ORDER BY paper_id"
    ).fetchall()
    result = check(papers, get)
    if papers and result["matched"] < len(papers) * MIN_MATCHED:
        raise Blocked(f"{len(papers)}편 중 {result['matched']}편만 찾았습니다")
    retracted = result[RETRACTED]
    if len(retracted) > limit:
        raise Blocked(f"철회 표시가 {len(retracted)}편으로 상한 {limit}편을 넘습니다")
    if check_only or not retracted:
        return result, None
    return result, apply(conn, retracted, reason=reason, code_version=code_version)
