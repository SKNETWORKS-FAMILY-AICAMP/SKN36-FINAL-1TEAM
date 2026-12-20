"""캘린더 특징 (WORKLOG [17]). 정기 규칙으로 만든 공휴일 · 행사 일정만 쓴다.

- 공휴일: holidays 0.86, 국가 단위(subdiv 없음), observed=False, language="en_US"로 고정한다.
  국가별 **명시 허용 목록**에 있는 휴일만 쓴다. 이름 교집합은 후보를 찾는 데만 썼다.
  목록에도 제외 목록에도 없는 이름이 나오면 멈춘다(일반 명칭 추가 휴일이 자동으로 들어오지 않게).
- 행사: 고정일 · 요일 규칙으로 해마다 같은 방식으로 만들 수 있는 것만 쓴다.
- holidays 0.86은 2025-12 배포본이다. 결과는 "정기 규칙으로 재구성한 일정"이며,
  과거 각 시점에 공표된 정보만 썼다는 뜻은 아니다. 이슬람력 휴일 날짜는 라이브러리 추정값이다.

특징 (국가 × 맞힐 달 m):
- cal_holidays_m: 허용 공휴일의 고유 날짜 수 (같은 날 휴일이 여럿이면 1일)
- cal_events_m: m과 기간이 겹치는 허용 행사 수 (같은 행사는 1번)
- cal_events_next: 맞힐 달 다음 달(m+1)의 허용 행사 수. 기준월 o+1이 아니다.
특징은 맞힐 달의 일정만 보고 수출 실적은 쓰지 않는다(실적 누수 없음). 다만 과거 각 기준월에
그 일정이 실제로 공표돼 있었는지까지 복원한 것은 아니다.
"""

import datetime as dt
import importlib.metadata
import re
from collections.abc import Callable

import holidays
import pandas as pd
from dateutil.easter import easter

from export_forecast.data import COUNTRIES

HOLIDAYS_VERSION = "0.86"
HOLIDAY_OPTIONS = {"observed": False, "language": "en_US", "subdiv": None}
YEARS = range(2018, 2028)
ISO2 = {
    "DEU": "DE", "ESP": "ES", "FRA": "FR", "GBR": "GB", "IDN": "ID", "ITA": "IT", "JPN": "JP",
    "MEX": "MX", "MYS": "MY", "PHL": "PH", "SGP": "SG", "THA": "TH", "USA": "US", "VNM": "VN",
}  # fmt: skip
CALENDAR_FEATURES = ("cal_holidays_m", "cal_events_m", "cal_events_next")
ESTIMATED = " (estimated)"
# observed=True일 때만 생기는 대체 · 연장 휴일 이름. 원본 대조에서 "대체휴일"로 정책상 제외한다.
OBSERVED_PATTERNS = (
    r".* \(observed\)",
    r".* \(observed, estimated\)",
    r".* \(in lieu\)",
    r"Substitute Holiday",  # JPN 대체휴일
    r"National Holiday",  # JPN 국민의 휴일(휴일 사이에 낀 날)
    r"29 of Lunar New Year",  # VNM 설 연장
    r"Fifth Day of Lunar New Year",  # VNM 설 연장
)

FIXED = "고정일"
WEEKDAY = "요일 규칙"
EASTER = "부활절 기준"
LUNAR = "음력"
ISLAMIC = "이슬람력(라이브러리 추정 날짜)"
BUDDHIST = "불교력"
EQUINOX = "춘분·추분(천문 계산)"
BALINESE = "발리력(사카력 새해)"

# 국가 → 휴일 ID → (정기 규칙 근거, holidays가 쓰는 이름들). 이름이 바뀐 휴일은 한 ID로 묶는다.
ALLOWED_HOLIDAYS: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "DEU": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Good Friday": (EASTER, ("Good Friday",)),
        "Easter Monday": (EASTER, ("Easter Monday",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Ascension Day": (EASTER, ("Ascension Day",)),
        "Whit Monday": (EASTER, ("Whit Monday",)),
        "German Unity Day": (FIXED, ("German Unity Day",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
        "Second Day of Christmas": (FIXED, ("Second Day of Christmas",)),
    },
    "ESP": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Epiphany": (FIXED, ("Epiphany",)),
        "Good Friday": (EASTER, ("Good Friday",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Assumption Day": (FIXED, ("Assumption Day",)),
        "National Day": (FIXED, ("National Day",)),
        "All Saints' Day": (FIXED, ("All Saints' Day",)),
        "Constitution Day": (FIXED, ("Constitution Day",)),
        "Immaculate Conception": (FIXED, ("Immaculate Conception",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "FRA": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Easter Monday": (EASTER, ("Easter Monday",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Victory Day": (FIXED, ("Victory Day",)),
        "Ascension Day": (EASTER, ("Ascension Day",)),
        "Whit Monday": (EASTER, ("Whit Monday",)),
        "National Day": (FIXED, ("National Day",)),
        "Assumption Day": (FIXED, ("Assumption Day",)),
        "All Saints' Day": (FIXED, ("All Saints' Day",)),
        "Armistice Day": (FIXED, ("Armistice Day",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "GBR": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Good Friday": (EASTER, ("Good Friday",)),
        "May Day": (WEEKDAY + "(5월 첫 월요일, 2020은 법으로 미리 이동)", ("May Day",)),
        "Spring Bank Holiday": (
            WEEKDAY + "(5월 마지막 월요일, 2022는 법으로 미리 이동)",
            ("Spring Bank Holiday",),
        ),
        "Christmas Day": (FIXED, ("Christmas Day",)),
        "Boxing Day": (FIXED, ("Boxing Day",)),
    },
    "IDN": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Lunar New Year": (LUNAR, ("Lunar New Year",)),
        "Isra' and Mi'raj": (ISLAMIC, ("Isra' and Mi'raj",)),
        "Day of Silence": (BALINESE, ("Day of Silence",)),
        "Good Friday": (EASTER, ("Good Friday",)),
        "Easter Sunday": (EASTER + "(2024년부터 공휴일)", ("Easter Sunday",)),
        "International Labor Day": (FIXED, ("International Labor Day",)),
        "Ascension Day": (EASTER, ("Ascension Day",)),
        "Vesak Day": (BUDDHIST, ("Vesak Day",)),
        "Pancasila Day": (FIXED, ("Pancasila Day",)),
        "Eid al-Fitr": (ISLAMIC, ("Eid al-Fitr",)),
        "Eid al-Fitr Second Day": (ISLAMIC, ("Eid al-Fitr Second Day",)),
        "Eid al-Adha": (ISLAMIC, ("Eid al-Adha",)),
        "Islamic New Year": (ISLAMIC, ("Islamic New Year",)),
        "Independence Day": (FIXED, ("Independence Day",)),
        "Prophet's Birthday": (ISLAMIC, ("Prophet's Birthday",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "ITA": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Epiphany": (FIXED, ("Epiphany",)),
        "Easter Monday": (EASTER, ("Easter Monday",)),
        "Liberation Day": (FIXED, ("Liberation Day",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Republic Day": (FIXED, ("Republic Day",)),
        "Assumption Of Mary Day": (FIXED, ("Assumption Of Mary Day",)),
        "Saint Francis of Assisi": (
            FIXED + "(2026년부터 법정 공휴일)",
            ("Saint Francis of Assisi, Patron Saint of Italy",),
        ),
        "All Saints' Day": (FIXED, ("All Saints' Day",)),
        "National Unity Day": (FIXED, ("National Unity Day",)),
        "Immaculate Conception": (FIXED, ("Immaculate Conception",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
        "Saint Stephen's Day": (FIXED, ("Saint Stephen's Day",)),
    },
    "JPN": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Coming of Age Day": (WEEKDAY, ("Coming of Age Day",)),
        "Foundation Day": (FIXED, ("Foundation Day",)),
        "Emperor's Birthday": (
            FIXED + "(2019년은 즉위 전환으로 없음, 2020년부터 2/23)",
            ("Emperor's Birthday",),
        ),
        "Vernal Equinox Day": (EQUINOX, ("Vernal Equinox Day",)),
        "Showa Day": (FIXED, ("Showa Day",)),
        "Constitution Day": (FIXED, ("Constitution Day",)),
        "Greenery Day": (FIXED, ("Greenery Day",)),
        "Children's Day": (FIXED, ("Children's Day",)),
        "Marine Day": (WEEKDAY + "(2020·2021 올림픽 특례로 미리 이동)", ("Marine Day",)),
        "Mountain Day": (FIXED + "(2020·2021 올림픽 특례로 미리 이동)", ("Mountain Day",)),
        "Respect for the Aged Day": (WEEKDAY, ("Respect for the Aged Day",)),
        "Autumnal Equinox Day": (EQUINOX, ("Autumnal Equinox Day",)),
        "Sports Day": (
            WEEKDAY + "(2020년 이름 변경, 2020·2021 올림픽 특례로 미리 이동)",
            ("Sports Day", "Physical Education Day"),
        ),
        "Culture Day": (FIXED, ("Culture Day",)),
        "Labor Thanksgiving Day": (FIXED, ("Labor Thanksgiving Day",)),
    },
    "MEX": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Constitution Day": (WEEKDAY, ("Constitution Day",)),
        "Benito Juárez's birthday": (WEEKDAY, ("Benito Juárez's birthday",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Independence Day": (FIXED, ("Independence Day",)),
        "Revolution Day": (WEEKDAY, ("Revolution Day",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "MYS": {
        "Chinese New Year": (LUNAR, ("Chinese New Year",)),
        "Chinese New Year (Second Day)": (LUNAR, ("Chinese New Year (Second Day)",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Vesak Day": (BUDDHIST, ("Vesak Day",)),
        "Birthday of HM Yang di-Pertuan Agong": (
            WEEKDAY + "(재위 국왕에 따라 법으로 정함)",
            ("Birthday of HM Yang di-Pertuan Agong",),
        ),
        "Eid al-Fitr": (ISLAMIC, ("Eid al-Fitr",)),
        "Eid al-Fitr (Second Day)": (ISLAMIC, ("Eid al-Fitr (Second Day)",)),
        "Eid al-Adha": (ISLAMIC, ("Eid al-Adha",)),
        "Islamic New Year": (ISLAMIC, ("Islamic New Year",)),
        "National Day": (FIXED, ("National Day",)),
        "Malaysia Day": (FIXED, ("Malaysia Day",)),
        "Prophet Muhammad's Birthday": (ISLAMIC, ("Prophet Muhammad's Birthday",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "PHL": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Chinese New Year": (LUNAR + "(2023년은 지정 안 됨)", ("Chinese New Year",)),
        "EDSA People Power Revolution Anniversary": (
            FIXED + "(2024년부터 제외)",
            ("EDSA People Power Revolution Anniversary",),
        ),
        "Maundy Thursday": (EASTER, ("Maundy Thursday",)),
        "Good Friday": (EASTER, ("Good Friday",)),
        "Black Saturday": (EASTER, ("Black Saturday",)),
        "Day of Valor": (FIXED, ("Day of Valor",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Independence Day": (FIXED, ("Independence Day",)),
        "Ninoy Aquino Day": (FIXED, ("Ninoy Aquino Day",)),
        "National Heroes Day": (WEEKDAY, ("National Heroes Day",)),
        "All Saints' Day": (FIXED, ("All Saints' Day",)),
        "Bonifacio Day": (FIXED, ("Bonifacio Day",)),
        "Immaculate Conception": (FIXED + "(2019년부터)", ("Immaculate Conception",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
        "Rizal Day": (FIXED, ("Rizal Day",)),
        "New Year's Eve": (FIXED + "(2021·2022년은 지정 안 됨)", ("New Year's Eve",)),
        "Eid al-Fitr": (ISLAMIC, ("Eid al-Fitr",)),
        "Eid al-Adha": (ISLAMIC, ("Eid al-Adha",)),
    },
    "SGP": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Chinese New Year": (LUNAR, ("Chinese New Year",)),
        "Good Friday": (EASTER, ("Good Friday",)),
        "Labor Day": (FIXED, ("Labor Day",)),
        "Vesak Day": (BUDDHIST, ("Vesak Day",)),
        "Eid al-Fitr": (ISLAMIC, ("Eid al-Fitr",)),
        "Eid al-Adha": (ISLAMIC, ("Eid al-Adha",)),
        "National Day": (FIXED, ("National Day",)),
        "Deepavali": ("힌두력", ("Deepavali",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "THA": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "National Children's Day": (WEEKDAY, ("National Children's Day",)),
        "Makha Bucha": (BUDDHIST, ("Makha Bucha",)),
        "Chakri Memorial Day": (FIXED, ("Chakri Memorial Day",)),
        "Songkran Festival": (FIXED + "(2020년은 연기)", ("Songkran Festival",)),
        "National Labor Day": (FIXED, ("National Labor Day",)),
        "Coronation Day": (FIXED + "(2020년부터 연례 5/4)", ("Coronation Day",)),
        "Visakha Bucha": (BUDDHIST, ("Visakha Bucha",)),
        "HM Queen Suthida's Birthday": (FIXED + "(2019년부터)", ("HM Queen Suthida's Birthday",)),
        "Asarnha Bucha": (BUDDHIST, ("Asarnha Bucha",)),
        "Buddhist Lent Day": (BUDDHIST, ("Buddhist Lent Day",)),
        "HM King Maha Vajiralongkorn's Birthday": (
            FIXED,
            ("HM King Maha Vajiralongkorn's Birthday",),
        ),
        "HM Queen Sirikit The Queen Mother's Birthday": (
            FIXED,
            ("HM Queen Sirikit The Queen Mother's Birthday",),
        ),
        "National Mother's Day": (FIXED, ("National Mother's Day",)),
        "HM King Bhumibol Adulyadej Memorial Day": (
            FIXED + "(이름만 바뀜)",
            (
                "HM King Bhumibol Adulyadej Memorial Day",
                "HM King Bhumibol Adulyadej the Great Memorial Day",
            ),
        ),
        "HM King Chulalongkorn Memorial Day": (FIXED, ("HM King Chulalongkorn Memorial Day",)),
        "HM King Bhumibol Adulyadej's Birthday": (
            FIXED + "(이름만 바뀜)",
            (
                "HM King Bhumibol Adulyadej's Birthday",
                "HM King Bhumibol Adulyadej the Great's Birthday",
            ),
        ),
        "National Day": (FIXED, ("National Day",)),
        "National Father's Day": (FIXED, ("National Father's Day",)),
        "Constitution Day": (FIXED, ("Constitution Day",)),
        "New Year's Eve": (FIXED, ("New Year's Eve",)),
    },
    "USA": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Martin Luther King Jr. Day": (WEEKDAY, ("Martin Luther King Jr. Day",)),
        "Washington's Birthday": (WEEKDAY, ("Washington's Birthday",)),
        "Memorial Day": (WEEKDAY, ("Memorial Day",)),
        "Juneteenth": (FIXED + "(2021년부터)", ("Juneteenth National Independence Day",)),
        "Independence Day": (FIXED, ("Independence Day",)),
        "Labor Day": (WEEKDAY, ("Labor Day",)),
        "Columbus Day": (WEEKDAY, ("Columbus Day",)),
        "Veterans Day": (FIXED, ("Veterans Day",)),
        "Thanksgiving Day": (WEEKDAY, ("Thanksgiving Day",)),
        "Christmas Day": (FIXED, ("Christmas Day",)),
    },
    "VNM": {
        "New Year's Day": (FIXED, ("New Year's Day",)),
        "Lunar New Year's Eve": (LUNAR, ("Lunar New Year's Eve",)),
        "Lunar New Year": (LUNAR, ("Lunar New Year",)),
        "Second Day of Lunar New Year": (LUNAR, ("Second Day of Lunar New Year",)),
        "Third Day of Lunar New Year": (LUNAR, ("Third Day of Lunar New Year",)),
        "Fourth Day of Lunar New Year": (LUNAR, ("Fourth Day of Lunar New Year",)),
        "Hung Kings' Commemoration Day": (LUNAR, ("Hung Kings' Commemoration Day",)),
        "Liberation Day/Reunification Day": (FIXED, ("Liberation Day/Reunification Day",)),
        "International Labor Day": (FIXED, ("International Labor Day",)),
        "National Day": (FIXED, ("National Day",)),
    },
}

ONE_OFF = "일회성 행사"
ELECTION = "선거"
AD_HOC = "수시 공표(정기 규칙 미확인)"
# 국가 → 이름(정규식) → 제외 이유. 여기에도 허용 목록에도 없는 이름이 나오면 멈춘다.
EXCLUDED_HOLIDAYS: dict[str, dict[str, str]] = {
    "GBR": {
        r"Coronation of Charles III": ONE_OFF,
        r"Platinum Jubilee of Elizabeth II": ONE_OFF,
        r"State Funeral of Queen Elizabeth II": ONE_OFF,
    },
    "IDN": {r"General Election Day": ELECTION, r"Local Election Day": ELECTION},
    "JPN": {r"Emperor's Enthronement Day": ONE_OFF},
    "MEX": {r"Change of Federal Government": "정권 교체일(6년마다, 선거에 딸린 행사)"},
    "MYS": {
        r"Cuti Peristiwa": AD_HOC,
        r"Day of Installation of the 16th Yang di-Pertuan Agong": ONE_OFF,
        r"Eid al-Fitr \(additional holiday\)": AD_HOC,
        r"General election additional holiday": ELECTION,
    },
    "PHL": {
        r"Additional special \(non-working\) day": AD_HOC + " · 일반 명칭",
        r"All Saints' Day Eve": AD_HOC + " · 해마다 포고령으로 추가",
        r"Christmas Eve": AD_HOC + " · 해마다 포고령으로 추가",
        r"All Souls' Day": AD_HOC + " · 해마다 포고령으로 추가",
        r"Elections special \(non-working\) day": ELECTION,
    },
    "SGP": {r"Polling Day": ELECTION},
    "THA": {
        r"Bridge Public Holiday": AD_HOC + " · 내각이 수시 지정",
        r"HM King Maha Vajiralongkorn's Coronation Celebrations": ONE_OFF,
    },
    "VNM": {r"Day off \(substituted from .*\)": AD_HOC + " · 근무일 맞교환 공지"},
}


def holiday_lookup() -> dict[tuple[str, str], tuple[str, str]]:
    """(국가, holidays 이름) → (휴일 ID, 근거)."""
    lookup = {}
    for iso3, entries in ALLOWED_HOLIDAYS.items():
        for holiday_id, (basis, names) in entries.items():
            for name in names:
                lookup[(iso3, name)] = (holiday_id, basis)
    return lookup


def split_name(raw: str) -> list[tuple[str, bool]]:
    """결합 이름("A; B (estimated)")을 나누고 (추정 꼬리표 뺀 이름, 추정 여부)로 돌려준다."""
    parts = []
    for part in raw.split("; "):
        part = part.strip()
        estimated = part.endswith(ESTIMATED)
        parts.append((part.removesuffix(ESTIMATED), estimated))
    return parts


def is_observed(name: str) -> bool:
    return any(re.fullmatch(pattern, name) for pattern in OBSERVED_PATTERNS)


def classify(iso3: str, name: str, lookup=None) -> tuple[str, str | None, str]:
    """이름 하나 → ("allowed", 휴일 ID, 근거) / ("excluded", None, 이유). 모르는 이름은 예외."""
    lookup = holiday_lookup() if lookup is None else lookup
    if (iso3, name) in lookup:
        holiday_id, basis = lookup[(iso3, name)]
        return "allowed", holiday_id, basis
    for pattern, reason in EXCLUDED_HOLIDAYS.get(iso3, {}).items():
        if re.fullmatch(pattern, name):
            return "excluded", None, reason
    raise ValueError(
        f"허용·제외 목록에 없는 공휴일 이름입니다: {iso3} {name!r}. 목록을 검토하세요."
    )


def check_holidays_version() -> str:
    version = importlib.metadata.version("holidays")
    if version != HOLIDAYS_VERSION:
        raise RuntimeError(f"holidays {HOLIDAYS_VERSION}이 필요합니다(지금 {version}).")
    return version


def generate_holidays(years=YEARS) -> pd.DataFrame:
    """허용·제외 판정을 붙인 공휴일 표. 한 행 = (국가, 날짜, 이름 조각)."""
    check_holidays_version()
    lookup = holiday_lookup()
    rows = []
    for iso3 in COUNTRIES:
        calendar = holidays.country_holidays(ISO2[iso3], years=list(years), **HOLIDAY_OPTIONS)
        for day, raw in sorted(calendar.items()):
            for name, estimated in split_name(raw):
                status, holiday_id, note = classify(iso3, name, lookup)
                rows.append(
                    {"iso3": iso3, "date": day, "raw_name": raw, "name": name,
                     "is_estimated": estimated, "status": status, "holiday_id": holiday_id,
                     "note": note}
                )  # fmt: skip
    return pd.DataFrame(rows)


# ── 행사 ──────────────────────────────────────────────────────────────
ALL = tuple(COUNTRIES)
DOUBLE_DAY = ("IDN", "MYS", "PHL", "SGP", "THA", "VNM")
Rule = Callable[[int], tuple[dt.date, dt.date]]


def _day(month: int, day: int) -> Rule:
    return lambda y: (dt.date(y, month, day), dt.date(y, month, day))


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + dt.timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> dt.date:
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - dt.timedelta(days=1)
    return last - dt.timedelta(days=(last.weekday() - weekday) % 7)


def _black_friday(y: int) -> dt.date:
    return _nth_weekday(y, 11, 3, 4) + dt.timedelta(days=1)


def _single(fn: Callable[[int], dt.date]) -> Rule:
    return lambda y: (fn(y), fn(y))


def _fete_des_meres(y: int) -> dt.date:
    sunday = _last_weekday(y, 5, 6)
    pentecost = easter(y) + dt.timedelta(days=49)
    return _nth_weekday(y, 6, 6, 1) if sunday == pentecost else sunday


SUN = 6
# 원본 캘린더 이름 → (나라들, 규칙, 규칙 설명)
EVENT_RULES: dict[str, tuple[tuple[str, ...], Rule, str]] = {
    "Valentine's Day": (ALL, _day(2, 14), "2/14"),
    "Black Friday": (ALL, _single(_black_friday), "추수감사절(11월 넷째 목) 다음 날"),
    "Cyber Monday": (
        ALL,
        _single(lambda y: _black_friday(y) + dt.timedelta(days=3)),
        "Black Friday 다음 월요일",
    ),
    "9.9 메가 세일": (DOUBLE_DAY, _day(9, 9), "더블데이 9/9"),
    "10.10 메가 세일": (DOUBLE_DAY, _day(10, 10), "더블데이 10/10"),
    "11.11 메가 세일": (DOUBLE_DAY, _day(11, 11), "더블데이 11/11"),
    "12.12 메가 세일": (DOUBLE_DAY, _day(12, 12), "더블데이 12/12"),
    "Boxing Day 세일": (
        ("GBR",),
        lambda y: (dt.date(y, 12, 26), dt.date(y, 12, 31)),
        "12/26부터 연말까지",
    ),
    "Mother's Day": (
        ("DEU", "ITA", "JPN", "MYS", "PHL", "SGP", "USA"),
        _single(lambda y: _nth_weekday(y, 5, SUN, 2)),
        "5월 둘째 일요일",
    ),
    "Día de la Madre": (("ESP",), _single(lambda y: _nth_weekday(y, 5, SUN, 1)), "5월 첫째 일요일"),
    "Día de las Madres": (("MEX",), _day(5, 10), "5/10"),
    "Fête des Mères": (
        ("FRA",),
        _single(_fete_des_meres),
        "5월 마지막 일요일(오순절이면 6월 첫째 일요일)",
    ),
    "Mothering Sunday": (
        ("GBR",),
        _single(lambda y: easter(y) - dt.timedelta(days=21)),
        "부활절 3주 전 일요일",
    ),
    "Mother's Day (왕대비 탄신일)": (("THA",), _day(8, 12), "8/12"),
    "Hari Ibu (어머니날)": (("IDN",), _day(12, 22), "12/22"),
    "White Day": (("JPN",), _day(3, 14), "3/14"),
    "세계 여성의 날": (("VNM",), _day(3, 8), "3/8"),
    "베트남 여성의 날": (("VNM",), _day(10, 20), "10/20"),
}
EXCLUDED_EVENTS = {
    "Harbolnas (국가 온라인 쇼핑의 날)": "기간이 해마다 다르고 미확인",
    "Soldes d’hiver": "법정 세일 기간 규정의 연도별 변경을 확인하지 못함",
    "Soldes d’été": "법정 세일 기간 규정의 연도별 변경을 확인하지 못함",
}
# holidays 0.86 ES는 observed=True일 때 일요일에 겹친 공휴일을 지운다. 원본 파일은 observed=True로
# 만들어져 아래 6행이 없다. 우리는 observed=False라 센다. 이 집합 밖의 차이는 멈춘다.
SPAIN_SUNDAY_EXPLAINED = frozenset(
    {
        ("ESP", "2023-01-01", "New Year's Day"),
        ("ESP", "2024-12-08", "Immaculate Conception"),
        ("ESP", "2025-10-12", "National Day"),
        ("ESP", "2026-11-01", "All Saints' Day"),
        ("ESP", "2026-12-06", "Constitution Day"),
        ("ESP", "2027-08-15", "Assumption Day"),
    }
)
EXCLUDED_TIERS = {
    "공식 확인": "발표 시점과 연도별 일관성을 확보하지 못함",
    "과거 일정(출처 미대조)": "발표 시점과 연도별 일관성을 확보하지 못함",
    "예상": "발표 시점과 연도별 일관성을 확보하지 못함",
}


def generate_events(years=YEARS) -> pd.DataFrame:
    rows = []
    for event, (countries, rule, text) in EVENT_RULES.items():
        for year in years:
            start, end = rule(year)
            for iso3 in countries:
                rows.append(
                    {"iso3": iso3, "event": event, "start": start, "end": end, "rule": text}
                )
    return pd.DataFrame(rows)


# ── 월별 특징 ─────────────────────────────────────────────────────────
def monthly_calendar(holiday_rows: pd.DataFrame, events: pd.DataFrame, years=YEARS) -> pd.DataFrame:
    """국가 × 달의 공휴일 일수와 행사 수. 일정이 없는 달은 0이다."""
    months = pd.period_range(f"{min(years)}-01", f"{max(years)}-12", freq="M")
    grid = pd.MultiIndex.from_product([list(COUNTRIES), months], names=["country", "month"])

    allowed = holiday_rows[holiday_rows["status"] == "allowed"]
    days = allowed[["iso3", "date"]].drop_duplicates()
    holiday_count = (
        days.assign(month=pd.PeriodIndex(pd.to_datetime(days["date"]), freq="M"))
        .groupby(["iso3", "month"])
        .size()
    )

    spans = []
    for row in events.drop_duplicates(["iso3", "event", "start", "end"]).itertuples():
        for month in pd.period_range(row.start, row.end, freq="M"):
            spans.append((row.iso3, row.event, month))
    event_count = (
        pd.DataFrame(spans, columns=["iso3", "event", "month"])
        .drop_duplicates()
        .groupby(["iso3", "month"])
        .size()
    )

    table = pd.DataFrame(index=grid)
    table["holidays"] = holiday_count.rename_axis(["country", "month"]).reindex(grid, fill_value=0)
    table["events"] = event_count.rename_axis(["country", "month"]).reindex(grid, fill_value=0)
    return table.astype(int)


def add_calendar(table: pd.DataFrame, monthly: pd.DataFrame) -> pd.DataFrame:
    """학습 표(맞힐 달 month)에 캘린더 특징 3개를 붙인다. 범위 밖이면 멈춘다(0과 구분)."""
    out = table.copy()

    def look(column: str, months: pd.Series) -> pd.Series:
        key = pd.MultiIndex.from_arrays([out["country"], months])
        values = monthly[column].reindex(key)
        if values.isna().any():
            missing = key[values.isna().to_numpy()][:3].tolist()
            raise ValueError(f"캘린더에 없는 (국가, 달)입니다: {missing}")
        return values.to_numpy()

    out["cal_holidays_m"] = look("holidays", out["month"])
    out["cal_events_m"] = look("events", out["month"])
    out["cal_events_next"] = look("events", out["month"] + 1)
    return out


# ── 원본 캘린더와 대조 ────────────────────────────────────────────────
def reconcile(original: pd.DataFrame, holiday_rows: pd.DataFrame, events: pd.DataFrame) -> dict:
    """원본 캘린더(2023~2027)와 새로 만든 일정을 세 갈래로 대조한다.

    - 정책상 제외: 한국 · 대체휴일 · 제외 목록 · 제외 등급 → 이유별 건수만 기록
    - 유지: 허용 휴일 · 행사의 (국가, 날짜) 집합이 양쪽에서 같아야 한다
    - 설명되지 않는 차이: 예외로 멈춘다
    """
    lookup = holiday_lookup()
    years = sorted(pd.to_datetime(original["start"]).dt.year.unique())
    policy: dict[str, int] = {}

    def skip(reason: str) -> None:
        policy[reason] = policy.get(reason, 0) + 1

    kept_holidays, kept_events = set(), set()
    for row in original.itertuples():
        if row.iso3 not in COUNTRIES:
            skip(f"{row.iso3} 제외(14개국 밖)")
            continue
        if row.category == "공휴일":
            for name, _ in split_name(row.event):
                if is_observed(name):
                    skip("대체휴일(observed=False)")
                    continue
                status, holiday_id, note = classify(row.iso3, name, lookup)
                if status == "excluded":
                    skip(f"공휴일 제외: {note}")
                else:
                    kept_holidays.add((row.iso3, str(row.start), holiday_id))
            continue
        if row.tier in EXCLUDED_TIERS:
            skip(f"행사 제외 등급 {row.tier}")
        elif row.event in EXCLUDED_EVENTS:
            skip(f"행사 제외: {row.event}")
        elif row.event in EVENT_RULES:
            kept_events.add((row.iso3, row.event, str(row.start), str(row.end)))
        else:
            raise ValueError(f"규칙도 제외 이유도 없는 행사입니다: {row.iso3} {row.event!r}")

    in_years = pd.to_datetime(holiday_rows["date"]).dt.year.isin(years)
    mine = holiday_rows[in_years & (holiday_rows["status"] == "allowed")]
    new_holidays = {(r.iso3, str(r.date), r.holiday_id) for r in mine.itertuples()}
    ev_years = pd.to_datetime(events["start"]).dt.year.isin(years)
    new_events = {
        (r.iso3, r.event, str(r.start), str(r.end)) for r in events[ev_years].itertuples()
    }
    only_generated = sorted(new_holidays - kept_holidays)
    explained = [row for row in only_generated if row in SPAIN_SUNDAY_EXPLAINED]
    for _ in explained:
        skip("원본에 없는 ESP 일요일 공휴일(원본은 observed=True로 삭제)")
    problems = {
        "holidays_only_in_original": sorted(kept_holidays - new_holidays),
        "holidays_only_generated": [row for row in only_generated if row not in explained],
        "events_only_in_original": sorted(kept_events - new_events),
        "events_only_generated": sorted(new_events - kept_events),
    }
    if any(problems.values()):
        shown = {k: v[:5] for k, v in problems.items() if v}
        raise ValueError(f"원본 캘린더와 설명되지 않는 차이가 있습니다: {shown}")
    return {
        "years": [int(years[0]), int(years[-1])],
        "kept_holiday_rows": len(kept_holidays),
        "kept_event_rows": len(kept_events),
        "policy_excluded": dict(sorted(policy.items())),
        "explained_differences": [list(row) for row in explained],
    }
