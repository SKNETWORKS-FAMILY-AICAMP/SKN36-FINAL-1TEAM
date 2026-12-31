"""적재 전 검증. 전처리 결과 폴더와 DB 에 이미 있는 값을 비교한다. 아무것도 쓰지 않는다.

결과는 PASS / WARNING(적재함, 사람이 볼 것) / BLOCKED(적재하지 않음) / NOT_RUN(비교할 DB 없음)이다.
메시지에는 건수와 코드만 넣고 행의 내용은 넣지 않는다.
"""

import datetime
import json
from collections import Counter, defaultdict
from decimal import Decimal

from data.pipelines.market_loading import db, transforms
from data.pipelines.market_preprocessing.common.normalization import COUNTRIES, PRODUCT_NAMES
from data.pipelines.market_preprocessing.common.validation import months_between

from .trade_changes import ML_MONTHS, ROUNDED, USD_ROUNDING

MARKETS = {c["iso2"] for c in COUNTRIES}
TYPES = set(PRODUCT_NAMES)
PASS, WARNING, BLOCKED, NOT_RUN = "PASS", "WARNING", "BLOCKED", "NOT_RUN"
PRIVATE = {"review_text", "review_id", "username", "author", "email"}


class Report:
    def __init__(self):
        self.checks = []

    def add(self, name, status, detail=""):
        self.checks.append({"check": name, "status": status, "detail": detail})

    def require(self, name, ok, detail=""):
        self.add(name, PASS if ok else BLOCKED, "" if ok else detail)

    def notice(self, name, ok, detail=""):
        self.add(name, PASS if ok else WARNING, "" if ok else detail)

    def of(self, status):
        return [c for c in self.checks if c["status"] == status]

    @property
    def blocked(self):
        return bool(self.of(BLOCKED))

    def summary(self, status):
        return "; ".join(f"{c['check']}: {c['detail']}" for c in self.of(status))


class Data:
    """전처리 결과 폴더."""

    request = None  # 수집기로 받은 자료면 요청 조건

    def __init__(self, root):
        self.root = root

    def json(self, name):
        path = self.root / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def rows(self, name):
        with (self.root / name).open(encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]


def run_checks(report, data, inputs):
    """전처리가 끝까지 돌았고, 그 뒤에 결과 파일이 바뀌지 않았는지."""
    manifest = data.json("manifest.json")
    evidence, log = data.json("evidence.json"), data.json("execution_log.json")
    missing = [n for n in inputs if not (data.root / n).is_file()]
    report.require("입력 파일", not missing, f"없음: {', '.join(missing)}")
    if not (manifest and evidence and log):
        report.add("전처리 기록", BLOCKED, "manifest, evidence, execution_log 가 필요합니다")
        return False
    stopped = log["stopped_processors"]
    report.require("전처리 완료", not stopped, f"멈춘 처리기: {', '.join(stopped)}")
    checks = evidence["quality"]["checks"] + evidence["extended_quality"]["checks"]
    failed = [c["check"] for c in checks if not c["pass"]]
    report.require("전처리 품질 검사", not failed, f"실패: {', '.join(failed[:5])}")
    changed = []
    for name in inputs:
        path = data.root / name
        table = manifest["tables"].get(path.stem)
        if path.is_file() and (not table or table["sha256"] != db.file_sha256(path)):
            changed.append(path.stem)
    report.require("결과 파일 무변경", not changed, f"기록과 다름: {', '.join(changed)}")
    return not missing


def duplicates(rows, *keys):
    return sum(n - 1 for n in Counter(tuple(r[k] for k in keys) for r in rows).values() if n > 1)


def in_scope(report, rows, *, country="country", kind=None):
    outside = {r[country] for r in rows} - MARKETS
    report.require("국가 범위", not outside, f"14개국 밖: {sorted(map(str, outside))}")
    if kind:
        other = {r[kind] for r in rows} - TYPES
        report.require("제품 유형 범위", not other, f"3종 밖: {sorted(map(str, other))}")


def customs(report, data, config, conn, today):
    rows = data.rows("datasets/trade_monthly_staging.jsonl")
    if not rows:
        return report.add("행 수", BLOCKED, "정상 행이 없습니다")
    in_scope(report, rows)
    report.require(
        "고유 키", not duplicates(rows, "country", "month", "hs_code"), "국가·월·품목 중복"
    )
    units = {(r["source_amount_unit"], r["source_weight_unit"]) for r in rows}
    report.require("단위", units <= transforms.TRADE_UNITS.keys(), f"처음 보는 단위: {units}")
    # DB 는 소수를 오류 없이 반올림하고, ML 은 달러 정수만 받는다
    amounts = [Decimal(r[f"{flow}_amount_usd"]) for r in rows for flow in ("export", "import")]
    fractions = sum(a != a.to_integral_value() for a in amounts)
    report.require("달러 정수", not fractions, f"소수가 있는 금액 {fractions}개")
    months = {r["month"] for r in rows}
    report.require("날짜 범위", max(months) < f"{today:%Y-%m}", "이번 달이나 미래의 월이 있음")
    # 2023-01~2026-11 의 47개월은 14개국이 빠짐없이 있었다. 비어 있으면 덜 받은 것이다
    seen = {(r["country"], r["month"]) for r in rows}
    gaps = [
        f"{c} {m}"
        for m in months_between(min(months), max(months))
        for c in sorted(MARKETS)
        if (c, m) not in seen
    ]
    report.require("국가·월 완전성", not gaps, f"빠짐 {len(gaps)}개: {', '.join(gaps[:5])}")
    recent = set(sorted(months)[-ML_MONTHS:])
    empty = sorted(
        f"{r['country']} {r['month']}"
        for r in rows
        if r["month"] in recent and Decimal(r["export_amount_usd"]) <= 0
    )
    report.notice("ML 입력", not empty, f"최근 달의 수출이 0이라 예측할 수 없음: {empty[:5]}")
    start, end = (data.request or {}).get("start"), (data.request or {}).get("end")
    if start:
        report.require(
            "받은 기간", min(months) <= start, f"{start}부터 물었는데 {min(months)}부터 옴"
        )
        report.notice(
            "최신 월", max(months) >= end, f"{end} 자료가 아직 없음. 최신은 {max(months)}"
        )
    if conn is None:
        return report.add("기존 값과 비교", NOT_RUN, "DB 접속 없음")
    known = {
        (country, month): (usd, unit)
        for country, month, usd, unit in conn.execute(
            "SELECT partner_country_code, to_char(trade_month, 'YYYY-MM'), export_usd, source_unit "
            "FROM trade_monthly WHERE reporter_country_code = 'KR' AND hs_code = %s",
            (rows[0]["hs_code"],),
        )
    }
    if start:
        lost = [k for k in known if start <= k[1] <= end and k not in seen]
        report.require("기존 달 유지", not lost, f"DB 에 있는데 응답에 없는 값 {len(lost)}개")
    both = [r for r in rows if (r["country"], r["month"]) in known]
    if not both:
        return report.add("기존 값과 비교", PASS, "겹치는 달 없음")
    totals, revised = defaultdict(lambda: [Decimal(0), Decimal(0)]), 0
    for r in both:
        old, unit = known[r["country"], r["month"]]
        new = Decimal(r["export_amount_usd"])
        totals[r["month"]][0] += old
        totals[r["month"]][1] += new
        # CSV 는 천 달러로 반올림된 값이라 500달러까지는 같은 값이다
        revised += abs(new - old) > (USD_ROUNDING if unit == ROUNDED else 0)
    limit = Decimal(str(config["max_total_ratio"]))
    jumps = [m for m, (old, new) in totals.items() if not old / limit <= new <= old * limit]
    report.require("급격한 변화", not jumps, f"같은 달 합계가 {limit}배 넘게 다름: {sorted(jumps)}")
    report.notice("정정된 값", not revised, f"겹치는 {len(both)}개 가운데 {revised}개가 달라짐")


def manufacturers(report, data, config, conn, today):
    sites = data.rows("datasets/manufacturer_sites_staging.jsonl")
    certs = data.rows("datasets/manufacturer_certifications_staging.jsonl")
    offers = data.rows("datasets/manufacturer_manual_evidence_staging.jsonl")
    offers += data.rows("datasets/manufacturer_reviews_staging.jsonl")
    if not sites and not offers:
        return report.add("행 수", BLOCKED, "정상 행이 없습니다")
    report.require(
        "고유 키",
        not duplicates(sites, "registration_id", "site_address")
        and not duplicates(offers, "company_name", "checked_at"),
        "등록번호·주소나 업체·확인일 중복",
    )
    broken = sum(not r["permit_date"] or not r["retrieved_at"] for r in sites)
    report.require("필수 값", not broken, f"허가일이나 확인일이 없는 등록 {broken}개")
    long = sum(len(r["site_address"] or "") > 60 for r in sites + certs)
    report.require("주소 형식", not long, f"시군구보다 긴 주소 {long}개")
    if offers:
        unknown = sum(r["moq_native"] is None for r in offers)
        report.notice("MOQ", not unknown, f"공개 MOQ 를 모르는 업체 {unknown}개(빈 값으로 적재)")
    if not sites:
        return None
    # 등록 목록을 받았는데 인증이 하나도 없으면 GMP 응답에 사업자번호가 없는 경우다
    report.notice("GMP 인증", bool(certs), "연결할 사업자번호가 없어 인증을 갱신하지 않음")
    if conn is None:
        return report.add("기존 값과 비교", NOT_RUN, "DB 접속 없음")
    known = defaultdict(set)
    for number, address in conn.execute(
        "SELECT registration_no, address_sigungu FROM manufacturer_site "
        "WHERE last_listed_on = (SELECT max(last_listed_on) FROM manufacturer_site)"
    ):
        known[number].add(address)
    if not known:
        return report.add("기존 값과 비교", PASS, "기존 등록 없음")
    before, floor = sum(map(len, known.values())), config["min_row_ratio"]
    report.require(
        "급격한 감소",
        len(sites) >= before * floor,
        f"지난 목록 {before}개에서 {len(sites)}개로 줄어듦",
    )
    shared = [r for r in sites if r["registration_id"] in known]
    same = sum((r["site_address"] or None) in known[r["registration_id"]] for r in shared)
    # 주소는 고유 키다. 표기 방식이 바뀐 채 넣으면 공장이 모두 두 번씩 생긴다
    report.require(
        "주소 표기",
        not shared or same >= len(shared) * floor,
        f"같은 등록 {len(shared)}개 가운데 주소가 같은 것이 {same}개뿐",
    )


def fastmoss(report, data, config, conn, today):
    months = data.rows("datasets/fastmoss_products_staging.jsonl")
    products = data.rows("datasets/product_master_staging.jsonl")
    if not products or not months:
        return report.add("행 수", BLOCKED, "정상 행이 없습니다")
    in_scope(report, products, kind="product_type")
    report.require(
        "고유 키",
        not duplicates(products, "platform", "product_id")
        and not duplicates(months, "product_id", "snapshot_key"),
        "상품이나 상품·월 중복",
    )
    unlabelled = sum(not r["period_candidate"] for r in months)
    report.require("관측 월", not unlabelled, f"월을 모르는 행 {unlabelled}개")
    if unlabelled:
        return None
    newest = max(r["period_candidate"] for r in months)
    report.require("날짜 범위", newest <= f"{today:%Y-%m}", "미래의 월이 있음")
    currencies = defaultdict(set)
    for r in months:
        currencies[r["country"]].add(r["currency"])
    if conn is not None:
        for country, currency in conn.execute(
            "SELECT DISTINCT p.country_code, m.currency FROM product_monthly m "
            "JOIN product p USING (product_id)"
        ):
            currencies[country].add(currency)
    mixed = sorted(c for c, found in currencies.items() if len(found) > 1)
    report.require("통화", not mixed, f"한 국가에 통화가 둘 이상: {mixed}")
    report.notice("판매금액 통화", False, "현지 통화로 추정한 값이라 gmv_status 를 estimated 로 둠")
    path = "datasets/consumer_review_metadata.jsonl"
    if (data.root / path).is_file():
        reviews(report, data.rows(path), today)
    if conn is None:
        return report.add("기존 값과 비교", NOT_RUN, "DB 접속 없음")
    last = conn.execute(
        "SELECT to_char(max(observed_month), 'YYYY-MM') FROM product_monthly"
    ).fetchone()[0]
    # 전처리는 입력에서 가장 최근 달의 가격만 쓴다. 지난달 파일만 넣으면 그 가격이 틀린다
    report.require(
        "가장 최근 달 포함",
        last is None or newest >= last,
        f"DB 는 {last}까지 있는데 입력은 {newest}까지. 최근 달 파일도 함께 넣어야 함",
    )


def reviews(report, rows, today):
    leaked = {k for r in rows for k in r} & PRIVATE
    report.require("리뷰 개인정보", not leaked, f"저장하면 안 되는 열: {sorted(leaked)}")
    usable = [r for r in rows if r["analysis_status"] == transforms.USABLE_REVIEW]
    bad = sum(
        not 1 <= int(Decimal(str(r["rating"]))) <= 5 or r["review_date"] > str(today)
        for r in usable
    )
    report.require("리뷰 별점·날짜", not bad, f"범위를 벗어난 리뷰 {bad}개")
    report.require("리뷰 고유 키", not duplicates(usable, "review_key"), "리뷰 중복")


def market_size(report, data, config, conn, today):
    rows = data.rows("datasets/market_size_staging.jsonl")
    if not rows:
        return report.add("행 수", BLOCKED, "정상 행이 없습니다")
    in_scope(report, rows)
    found = {
        (r["source_id"], r["source_row"], r["source_column"]): r["verification_status"]
        for r in data.rows("datasets/market_size_unit_candidates.jsonl")
    }
    places = [(r["source_id"], r["source_row"], r["source_column"]) for r in rows]
    unknown = sum(found.get(p) not in transforms.UNIT_STATUS for p in places)
    report.require("단위 근거", not unknown, f"화면과 대조하지 않은 값 {unknown}개")
    report.require("연도", all(2000 <= r["year"] <= today.year for r in rows), "범위 밖 연도")
    report.notice("단위 확정", False, "단위가 확정되지 않아 value_musd 를 비워 둠")


def marketing_calendar(report, data, config, conn, today):
    rows = data.rows("datasets/marketing_event_occurrences.jsonl")
    if not rows:
        return report.add("행 수", BLOCKED, "정상 행이 없습니다")
    in_scope(report, rows)
    keys = ("event_key", "country", "platform", "year", "occurrence_no")
    report.require("고유 키", not duplicates(rows, *keys), "행사 중복")
    backwards = sum(bool(r["start"] and r["end"]) and r["start"] > r["end"] for r in rows)
    report.require("날짜 순서", not backwards, f"끝이 시작보다 빠른 행사 {backwards}개")
    official = [r for r in rows if r["state"].startswith("OFFICIAL_")]
    bare = sum(not (r["official_source_url"] and r["checked_at"]) for r in official)
    report.require("공식 출처", not bare, f"주소나 확인일이 없는 공식 행사 {bare}개")
    report.notice(
        "공식 확인", len(official) == len(rows), f"공식 확인 {len(official)} / 전체 {len(rows)}"
    )


def radar_mock(report, data, config, conn, today):
    names = ("markets", "scenarios", "weeks")
    rows = [r for n in names for r in data.rows(f"mock_datasets/radar_mock_{n}.jsonl")]
    report.require("목업 표시", rows and all(r["is_mock"] is True for r in rows), "표시 없는 행")


CHECKS = {
    "customs": customs,
    "manufacturers": manufacturers,
    "manufacturer_survey": manufacturers,
    "fastmoss": fastmoss,
    "market_size": market_size,
    "marketing_calendar": marketing_calendar,
    "radar_mock": radar_mock,
}
SOURCES = {
    "customs": ["customs_trade"],
    "manufacturers": ["mfds_business", "mfds_cgmp"],
    "manufacturer_survey": ["manufacturer_survey", "manufacturer_review"],
    "fastmoss": ["fastmoss_product", "fastmoss_review"],
    "market_size": ["khiss_country_total", "khiss_type_us", "khiss_type_jp", "khiss_type_fr"],
    "marketing_calendar": ["marketing_calendar"],
    "radar_mock": ["radar_mock"],
}


def permission(report, name, conn):
    """이용 허용을 사람이 확인했는지. 금지로 적혀 있으면 넣지 않는다."""
    if conn is None:
        return report.add("이용 조건", NOT_RUN, "DB 접속 없음")
    found = dict(
        conn.execute(
            "SELECT source_code, allow_display FROM data_source WHERE source_code = ANY(%s)",
            (SOURCES[name],),
        ).fetchall()
    )
    denied = sorted(code for code, allowed in found.items() if allowed is False)
    unchecked = sorted(code for code in SOURCES[name] if found.get(code) is None)
    report.require("이용 금지 아님", not denied, f"표시가 금지된 출처: {denied}")
    report.notice("이용 조건", not unchecked, f"data_source 에 확인 기록 없음: {unchecked}")


def validate(name, root, inputs, config, conn=None, today=None, request=None):
    report, data = Report(), Data(root)
    data.request = request
    today = today or datetime.date.today()
    if run_checks(report, data, inputs):
        CHECKS[name](report, data, config, conn, today)
        permission(report, name, conn)
    return report
