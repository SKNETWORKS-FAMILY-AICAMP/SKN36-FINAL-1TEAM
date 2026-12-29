"""Europe PMC 검색과 PMC 본문 받기. 연결은 스레드마다 하나를 재사용하고 요청 간격을 지킨다."""

import http.client
import json
import re
import threading
import time
import urllib.parse
from collections.abc import Iterator

SEARCH_HOST, SEARCH_PATH = "www.ebi.ac.uk", "/europepmc/webservices/rest/searchPOST"
BODY_HOST, BODY_PATH = "eutils.ncbi.nlm.nih.gov", "/entrez/eutils/efetch.fcgi"
HEADERS = {
    "User-Agent": "Mozilla/5.0 research-client",
    "Content-Type": "application/x-www-form-urlencoded",
}
TIMEOUT_SECONDS = 240  # 본문 100편 묶음은 답이 오기까지 2분을 넘기도 한다
MAX_ATTEMPTS = 5
FIRST_WAIT_SECONDS = 3
RETRY_STATUS = {429, 500, 502, 503, 504}  # 잠시 뒤 다시 하면 되는 오류. 400·404 등은 바로 멈춘다
SEARCH_INTERVAL_SECONDS = 0.3
BODY_INTERVAL_SECONDS = 1.0  # NCBI 기준(키 없이 초당 3회)보다 느리게
SEARCH_PAGE_SIZE = 200
BODY_BATCH_SIZE = 100
AUTHORS_LENGTH = 300

ARTICLE = re.compile(r"<article\b(?!-).*?</article>(?=\s*(?:<article\b|</pmc-articleset>))", re.S)
ARTICLE_ID = re.compile(r'<article-id[^>]*pub-id-type="pmc(?:id|aid)?"[^>]*>(?:PMC)?(\d+)')
FRONT_LENGTH = 20_000  # 논문 번호는 앞부분에만 찾는다(참고문헌의 번호와 섞이지 않게)


class RequestFailed(Exception):
    """재시도해도 답을 받지 못했거나 서버가 거부함"""


class ApiClient:
    """한 서버에 보내는 요청. with 문으로 써서 연결을 닫는다"""

    def __init__(self, host: str, interval_seconds: float) -> None:
        self.host = host
        self.interval = interval_seconds
        self._local = threading.local()
        self._lock = threading.Lock()
        self._connections: list[http.client.HTTPSConnection] = []
        self._next_time = 0.0

    def __enter__(self) -> "ApiClient":
        return self

    def __exit__(self, *_: object) -> None:
        for connection in self._connections:
            connection.close()

    def _connection(self) -> http.client.HTTPSConnection:
        if not hasattr(self._local, "connection"):
            connection = http.client.HTTPSConnection(self.host, timeout=TIMEOUT_SECONDS)
            self._local.connection = connection
            with self._lock:
                self._connections.append(connection)
        return self._local.connection

    def _wait_turn(self) -> None:
        """모든 스레드를 합쳐 요청 간격을 지킨다"""
        with self._lock:
            start = max(time.monotonic(), self._next_time)
            self._next_time = start + self.interval
        time.sleep(max(0.0, start - time.monotonic()))

    def _send(self, path: str, body: str | None) -> tuple[int, bytes]:
        connection = self._connection()
        method = "GET" if body is None else "POST"
        try:
            connection.request(method, path, body, HEADERS)
            response = connection.getresponse()
            return response.status, response.read()
        except (OSError, http.client.HTTPException):
            connection.close()  # 끊긴 연결을 버린다. 다음 요청 때 같은 객체가 다시 연결한다
            raise

    def post(self, path: str, fields: dict[str, str]) -> str:
        return self._request(path, urllib.parse.urlencode(fields))

    def get(self, path: str, fields: dict[str, str]) -> str:
        return self._request(f"{path}?{urllib.parse.urlencode(fields)}", None)

    def _request(self, path: str, body: str | None) -> str:
        """실패 이유에 주소를 넣지 않는다. GET 주소에는 인증키가 들어 있을 수 있다"""
        reason = ""
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                time.sleep(FIRST_WAIT_SECONDS * 2 ** (attempt - 1))
            self._wait_turn()
            try:
                status, content = self._send(path, body)
            except (OSError, http.client.HTTPException) as error:
                reason = type(error).__name__
                continue
            if status == http.client.OK:
                return content.decode("utf-8", "ignore")
            reason = f"HTTP {status}"
            if status not in RETRY_STATUS:
                break
        raise RequestFailed(reason)


def _paper(item: dict) -> dict:
    journal = (item.get("journalInfo") or {}).get("journal") or {}
    return {
        "paper_id": item.get("pmcid", ""),
        "pmid": item.get("pmid", ""),
        "doi": item.get("doi", ""),
        "year": item.get("pubYear", ""),
        "title": item.get("title", ""),
        "journal": journal.get("title", ""),
        "authors": item.get("authorString", "")[:AUTHORS_LENGTH],
        "license": (item.get("license") or "").lower(),
        "pub_types": "; ".join((item.get("pubTypeList") or {}).get("pubType", [])),
        "abstract": item.get("abstractText", ""),
    }


def search(client: ApiClient, query: str) -> Iterator[dict]:
    """검색 결과를 끝까지 받는다"""
    cursor = "*"
    while True:
        fields = {
            "query": query,
            "format": "json",
            "resultType": "core",
            "pageSize": str(SEARCH_PAGE_SIZE),
            "cursorMark": cursor,
        }
        page = json.loads(client.post(SEARCH_PATH, fields))
        items = page["resultList"]["result"]
        yield from map(_paper, items)
        following = page.get("nextCursorMark")
        if not following or following == cursor or len(items) < SEARCH_PAGE_SIZE:
            return
        cursor = following


def split_articles(xml: str) -> dict[str, str]:
    """묶음 응답을 {논문 번호: 논문 XML}로"""
    articles = {}
    for article in ARTICLE.findall(xml):
        number = ARTICLE_ID.search(article[:FRONT_LENGTH])
        if number:
            articles["PMC" + number[1]] = article
    return articles


def fetch_bodies(client: ApiClient, paper_ids: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """({논문 번호: 본문 XML}, {논문 번호: 받지 못한 이유})"""
    numbers = ",".join(pid.removeprefix("PMC") for pid in paper_ids)
    try:
        articles = split_articles(
            client.post(BODY_PATH, {"db": "pmc", "id": numbers, "retmode": "xml"})
        )
    except RequestFailed as error:
        return {}, dict.fromkeys(paper_ids, str(error))
    bodies = {pid: articles[pid] for pid in paper_ids if "<body" in articles.get(pid, "")}
    failed = {
        pid: "본문 비공개(초록만)" if pid in articles else "응답에 없음"
        for pid in paper_ids
        if pid not in bodies
    }
    return bodies, failed
