"""관세청 월별 수출입(기초화장품·클렌저)을 다시 받아 새 달과 고쳐진 값을 찾는다. DB는 쓰지 않는다.

  python -X utf8 collect_customs.py --data-dir <데이터 폴더>

받는 곳: 공공데이터포털 '관세청_품목별 국가별 수출입실적(GW)'. 인증키는
환경변수 DATA_GO_KR_KEY, 없으면 <데이터 폴더>/_keys/data_go_kr.txt에서 읽는다.
명세에는 국가코드가 필수지만, 빼면 모든 국가를 한 번에 준다(2026-12-29 확인).
만드는 것: 원본데이터/관세청/관세청_자동/<실행일>/
  바뀐_내용.csv   새 달과 고쳐진 값
  customs_*.csv   달라진 품목만. 04·25번이 읽는 파일과 이름·형식·단위(천 달러, 톤)가 같다
  실행기록.json   품목마다 받은 줄 수, 달라진 수, 마지막 달
"""

import os
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date
from decimal import ROUND_HALF_DOWN, ROUND_HALF_UP, Decimal
from itertools import chain

from _common import (
    ALL_COUNTRIES,
    CLEANSER_HS,
    CUSTOMS_DIR,
    CUSTOMS_PERIOD,
    CUSTOMS_YEARS,
    EXPORT_HS,
    TARGET_COUNTRIES,
    check_months,
    customs_file,
    customs_year_file,
    in_years,
    paths,
    rd,
    require,
    today,
)
from _paper_api import ApiClient
from _snapshots import (
    Dataset,
    Row,
    check_size,
    compare,
    finished_today,
    print_summaries,
    read_previous,
    save_run,
    summary,
)

HOST, SUCCESS = "apis.data.go.kr", "00"
PATH = "/1220000/nitemtrade/getNitemtradeList"
KEY_VARIABLE, KEY_FILE = "DATA_GO_KR_KEY", os.path.join("_keys", "data_go_kr.txt")
RUNS = os.path.join(CUSTOMS_DIR, "관세청_자동")
INTERVAL_SECONDS = 0.5
ITEMS = {EXPORT_HS: "기초화장품 수출입", CLEANSER_HS: "클렌저 수출입"}
TOTAL, NO_VALUE = "총계", "-"
PERIOD, COUNTRY, ISO = "기간", "국가", "iso3"
# (응답의 이름, 연도별 파일의 열, 통합 파일의 열)
FIELDS = (
    ("year", PERIOD, PERIOD),
    ("statCdCntnKor1", COUNTRY, COUNTRY),
    ("hsCd", "HS코드", "HS코드"),
    ("statKor", "품목명", "품목명"),
    ("expWgt", "수출 중량", "수출중량_톤"),
    ("expDlr", "수출 금액", "수출금액_천달러"),
    ("impWgt", "수입 중량", "수입중량_톤"),
    ("impDlr", "수입 금액", "수입금액_천달러"),
    ("balPayments", "무역수지", "무역수지_천달러"),
)
# API는 kg과 달러로 준다. 톤은 소수 첫째 자리, 천 달러는 정수까지 쓴다
UNIT = 1000
DIGITS = {
    "expWgt": Decimal("0.1"),
    "expDlr": Decimal("1"),
    "impWgt": Decimal("0.1"),
    "impDlr": Decimal("1"),
    "balPayments": Decimal("1"),
}
WEIGHTS = ("expWgt", "impWgt")
YEAR_COLUMNS = [year_column for _, year_column, _ in FIELDS]
JOINED_COLUMNS = [PERIOD, ISO, *(joined for _, _, joined in FIELDS[1:])]


def service_key(base_dir: str) -> str:
    """주소용으로 바뀐 키(%2B 등)도 받는다. 요청할 때 다시 바꾸므로 원래 모양으로 돌려놓는다"""
    key = os.environ.get(KEY_VARIABLE, "").strip()
    path = os.path.join(base_dir, KEY_FILE)
    if not key and os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as f:
            key = f.read().strip()
    require(key, f"공공데이터포털 인증키가 없습니다: 환경변수 {KEY_VARIABLE} 또는 {path}")
    return urllib.parse.unquote(key)


def rounded(value: str, digits: Decimal, before: str) -> str:
    """kg·달러 → 톤·천 달러. 딱 절반이면 지난번 값을 그대로 쓴다

    관세청은 kg의 소수점까지 갖고 있고 API는 정수로 줄여서 준다. 그래서 1,550kg이 1.5톤인지
    1.6톤인지는 이 값만으로 알 수 없다. 통계 사이트에서 받은 지난번 값이 더 정확하다.
    """
    number = Decimal(value) / UNIT
    choices = {
        str(abs(made) if made == 0 else made)  # '-0'을 쓰지 않는다
        for made in (number.quantize(digits, way) for way in (ROUND_HALF_UP, ROUND_HALF_DOWN))
    }
    return before if before in choices else max(choices, key=lambda text: abs(Decimal(text)))


def year_rows(items: list[dict], previous: list[Row]) -> list[Row]:
    """응답을 연도별 파일의 줄로 바꾼다"""
    known = {(row[PERIOD], row[COUNTRY]): row for row in previous}
    rows = []
    for item in items:
        texts = {name: "" if item[name] == NO_VALUE else item[name] for name, _, _ in FIELDS}
        texts["year"] = texts["year"].replace(".", "-")
        before = known.get((texts["year"], texts["statCdCntnKor1"]), {})
        for name, column, _ in FIELDS:
            if name in DIGITS:
                texts[name] = rounded(item[name], DIGITS[name], before.get(column, ""))
        rows.append({column: texts[name] for name, column, _ in FIELDS})
    return rows


def check_total(items: list[dict], where: str) -> None:
    """첫 줄의 총계와 나머지 줄의 합이 같은지. 빠진 줄이 있으면 여기서 멈춘다"""
    require(items[0]["year"] == TOTAL, f"{where}: 첫 줄이 총계가 아닙니다")
    for name in DIGITS:
        gap = abs(sum(int(item[name]) for item in items[1:]) - int(items[0][name]))
        # 중량은 줄마다 정수로 줄여서 주므로 한 줄에 1kg까지는 어긋날 수 있다. 금액은 꼭 같아야 한다
        allowed = len(items) if name in WEIGHTS else 0
        require(gap <= allowed, f"{where}: 합계가 총계와 다릅니다({name} {gap})")


def read_year(client: ApiClient, key: str, hs: str, year: int) -> list[dict]:
    """한 해의 응답(첫 줄은 총계). 아직 자료가 없는 해는 빈 목록"""
    where = f"{ITEMS[hs]} {year}년"
    # 아직 발표하지 않은 달은 응답에 없다
    fields = {"serviceKey": key, "strtYymm": f"{year}01", "endYymm": f"{year}12", "hsSgn": hs}
    text = client.get(PATH, fields)
    try:
        answer = ET.fromstring(text)
    except ET.ParseError:
        answer = ET.Element("response")
    code = answer.findtext("header/resultCode", "XML 아님")
    require(code == SUCCESS, f"{where}: 관세청 서버가 오류로 답했습니다({code})")
    items = [{e.tag: (e.text or "").strip() for e in item} for item in answer.iter("item")]
    if not items:
        return []
    lost = [name for name, _, _ in FIELDS if name not in items[0]]
    require(not lost, f"{where}: 응답에 없는 항목이 있습니다 {lost}")
    check_total(items, where)
    require(all(item["hsCd"] == hs for item in items[1:]), f"{where}: 다른 품목이 섞였습니다")
    return items


def joined_rows(rows: list[Row], iso_of: dict[str, str]) -> list[Row]:
    """총계를 뺀 수출 자료 기간(CUSTOMS_YEARS)의 줄. 나라 코드는 대상 14개국에만 붙인다"""
    made = [
        {ISO: iso_of.get(row[COUNTRY], ""), **{joined: row[year] for _, year, joined in FIELDS}}
        for row in rows
        if row[PERIOD] != TOTAL and in_years(row[PERIOD], CUSTOMS_YEARS)
    ]
    return sorted(made, key=lambda row: (row[PERIOD], row[ISO], row[COUNTRY]))


def without_total(rows: list[Row]) -> list[Row]:
    return [row for row in rows if row[PERIOD] != TOTAL]


def last_month(rows: list[Row]) -> str:
    return max((row[PERIOD] for row in rows), default="")


def year_changes(dataset: Dataset, previous: list[Row], rows: list[Row]) -> list[Row]:
    old, new = without_total(previous), without_total(rows)
    check_size(dataset, old, new)
    shorter = last_month(new) < last_month(old)
    require(not shorter, f"{dataset.name}: 지난번에 있던 달이 없습니다({last_month(old)})")
    return compare(dataset, old, new)


def check_targets(joined: list[Row], targets: set[str]) -> None:
    """대상 14개국에 빠진 달이나 겹친 달이 없는지"""
    found = [
        (row[ISO], row[PERIOD])
        for row in joined
        if row[ISO] and row["수출금액_천달러"] and row["수출중량_톤"]
    ]
    check_months(found, targets, (f"{CUSTOMS_YEARS[0]}-01", last_month(joined)))


def item_files(hs: str, by_year: dict[int, list[Row]], joined: list[Row]) -> dict:
    """처음 모은 파일과 이름·형식이 같은 파일들"""
    files = {customs_year_file(hs, year): (rows, YEAR_COLUMNS) for year, rows in by_year.items()}
    files[customs_file(hs, ALL_COUNTRIES)] = (joined, JOINED_COLUMNS)
    targets = [row for row in joined if row[ISO]]
    files[customs_file(hs, TARGET_COUNTRIES)] = (targets, JOINED_COLUMNS)
    return files


def run(raw_dir: str, key: str) -> list[dict]:
    runs_dir = os.path.join(raw_dir, RUNS)
    known = rd(os.path.join(raw_dir, CUSTOMS_DIR, customs_file(EXPORT_HS, TARGET_COUNTRIES)))
    iso_of = {row[COUNTRY]: row[ISO] for row in known}
    last_year = min(date.fromisoformat(today).year, CUSTOMS_YEARS[1])
    known_year = int(CUSTOMS_PERIOD[1][:4])
    files, changes, summaries = {}, [], []
    with ApiClient(HOST, INTERVAL_SECONDS) as client:
        for hs, name in ITEMS.items():
            by_year, found = {}, []
            for year in range(CUSTOMS_YEARS[0], last_year + 1):
                dataset = Dataset(name, customs_year_file(hs, year), CUSTOMS_DIR, (PERIOD, COUNTRY))
                # 새해 자료는 처음 받을 때 지난번 파일이 없다
                previous = read_previous(raw_dir, runs_dir, dataset, optional=year > known_year)
                items = read_year(client, key, hs, year)
                if not items:
                    require(not previous, f"{name} {year}년: 지난번에 있던 자료가 없습니다")
                    continue
                by_year[year] = year_rows(items, previous)
                found += year_changes(dataset, previous, by_year[year])
            rows = list(chain.from_iterable(by_year.values()))
            joined = joined_rows(rows, iso_of)
            check_targets(joined, set(iso_of.values()))
            if found:
                files |= item_files(hs, by_year, joined)
            changes += found
            data = without_total(rows)
            summaries.append({**summary(name, data, found), "마지막 달": last_month(data)})
    print(f"저장: {save_run(runs_dir, files, changes, {'자료': summaries})}")
    return summaries


def main() -> None:
    folders = paths()
    if finished_today(os.path.join(folders["RAW"], RUNS)):
        print("관세청 자료는 오늘 이미 받았습니다")
        return
    print_summaries(run(folders["RAW"], service_key(folders["BASE"])))


if __name__ == "__main__":
    main()
