"""Recompute the date rules quoted by the delivered calendar. A match proves arithmetic only."""

import re
from datetime import date, timedelta


def nth_weekday(year, month, weekday, n):
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def last_weekday(year, month, weekday):
    day = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return day - timedelta(days=(day.weekday() - weekday) % 7)


def black_friday(year):
    return nth_weekday(year, 11, 3, 4) + timedelta(days=1)


def winter_sale(year):
    second = nth_weekday(year, 1, 2, 2)
    return second if second.day <= 12 else second - timedelta(days=7)


def summer_sale(year):
    last = last_weekday(year, 6, 2)
    return last if last.day <= 28 else last - timedelta(days=7)


def expected_range(key, year):
    four_weeks = timedelta(days=27)
    ranges = {
        "black_friday": lambda: (black_friday(year), black_friday(year)),
        "cyber_monday": lambda: (black_friday(year) + timedelta(days=3),) * 2,
        "winter_soldes": lambda: (winter_sale(year), winter_sale(year) + four_weeks),
        "summer_soldes": lambda: (summer_sale(year), summer_sale(year) + four_weeks),
        "valentine's day": lambda: (date(year, 2, 14),) * 2,
        "mother's day": lambda: (nth_weekday(year, 5, 6, 2),) * 2,
        "boxing_day": lambda: (date(year, 12, 26), date(year, 12, 31)),
        "harbolnas": lambda: (date(year, 12, 10), date(year, 12, 12)),
    }
    double = re.fullmatch(r"(\d{1,2})\.(\d{1,2}) 메가 세일", key)
    if double:
        return (date(year, int(double[1]), int(double[2])),) * 2
    return ranges[key]() if key in ranges else None


def rule_check(row):
    """Only meaningful for rows whose source says 'date rule'."""
    expected = expected_range(row["event_key"], row["year"])
    if expected is None or row["start"] is None:
        return "NOT_CHECKED"
    return "MATCH" if (row["start"], row["end"]) == tuple(map(str, expected)) else "MISMATCH"
