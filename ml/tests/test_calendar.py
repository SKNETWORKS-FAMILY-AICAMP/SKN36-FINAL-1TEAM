"""[17] 캘린더 특징: 허용 목록 · 집계 · 누수 · 원본 대조 · 재현 검사."""

import datetime as dt

import numpy as np
import pandas as pd
import pytest

from export_forecast import calendar_features as cf
from export_forecast import horizon as hz
from export_forecast import run_calendar as rc
from export_forecast.data import COUNTRIES
from export_forecast.features import NUMERIC_FEATURES
from export_forecast.models import lgbm_matrix, ridge_trainer

YEARS = range(2024, 2026)


def holiday_frame(rows):
    return pd.DataFrame(
        [
            {"iso3": iso3, "date": dt.date.fromisoformat(day), "raw_name": name, "name": name,
             "is_estimated": False, "status": status, "holiday_id": name, "note": ""}
            for iso3, day, name, status in rows
        ]
    )  # fmt: skip


def event_frame(rows):
    return pd.DataFrame(
        [
            {"iso3": iso3, "event": name, "start": dt.date.fromisoformat(start),
             "end": dt.date.fromisoformat(end), "rule": ""}
            for iso3, name, start, end in rows
        ]
    )  # fmt: skip


def test_country_mapping_is_the_14_countries_without_kor():
    assert set(cf.ISO2) == set(COUNTRIES)
    assert "KOR" not in cf.ISO2
    assert set(cf.ALLOWED_HOLIDAYS) == set(COUNTRIES)


def test_holidays_version_is_pinned():
    assert cf.check_holidays_version() == cf.HOLIDAYS_VERSION


def test_combined_names_are_split_and_estimated_flag_kept():
    parts = cf.split_name("Labor Day; Vesak Day (estimated)")
    assert parts == [("Labor Day", False), ("Vesak Day", True)]


def test_generic_additional_holiday_is_not_allowed_and_unknown_name_stops():
    status, holiday_id, _ = cf.classify("PHL", "Additional special (non-working) day")
    assert status == "excluded" and holiday_id is None
    with pytest.raises(ValueError, match="목록에 없는"):
        cf.classify("PHL", "Some New Special Day")


def test_coronation_is_judged_by_country_not_by_word():
    assert cf.classify("THA", "Coronation Day")[0] == "allowed"
    assert cf.classify("GBR", "Coronation of Charles III")[0] == "excluded"


def test_renamed_holidays_share_one_id():
    assert cf.classify("JPN", "Physical Education Day")[1] == "Sports Day"
    assert cf.classify("JPN", "Sports Day")[1] == "Sports Day"


def test_generated_holidays_only_14_countries_and_no_observed_names():
    rows = cf.generate_holidays()
    assert set(rows["iso3"]) == set(COUNTRIES)
    assert not rows["name"].map(cf.is_observed).any()
    assert set(rows["status"]) == {"allowed", "excluded"}


def test_event_rules_dates():
    events = cf.generate_events(range(2023, 2026))

    def first(name, iso3, year):
        row = events[(events["event"] == name) & (events["iso3"] == iso3)
                     & (pd.to_datetime(events["start"]).dt.year == year)]  # fmt: skip
        return str(row["start"].iloc[0])

    assert first("Black Friday", "USA", 2025) == "2025-11-28"
    assert first("Cyber Monday", "USA", 2025) == "2025-12-01"
    assert first("Fête des Mères", "FRA", 2023) == "2023-06-04"  # 오순절과 겹침
    assert first("Fête des Mères", "FRA", 2025) == "2025-05-25"
    assert first("Mothering Sunday", "GBR", 2025) == "2025-03-30"
    assert "KOR" not in set(events["iso3"])
    assert not set(events["event"]) & set(cf.EXCLUDED_EVENTS)


def test_monthly_counts_dedupe_and_cover_boundaries():
    holidays_ = holiday_frame([
        ("USA", "2024-02-29", "Leap", "allowed"),          # 윤일
        ("USA", "2024-02-29", "Other", "allowed"),         # 같은 날 두 휴일 → 1일
        ("USA", "2024-03-31", "MonthEnd", "allowed"),      # 월말
        ("USA", "2024-03-15", "Bridge", "excluded"),       # 제외 → 세지 않음
    ])  # fmt: skip
    events = event_frame([
        ("JPN", "Long", "2024-12-30", "2025-01-02"),       # 연도 경계
        ("JPN", "Long", "2024-12-30", "2025-01-02"),       # 중복 행 → 1번
        ("JPN", "Span", "2024-01-30", "2024-03-02"),       # 세 달에 걸침
    ])  # fmt: skip
    monthly = cf.monthly_calendar(holidays_, events, YEARS)
    assert monthly.loc[("USA", pd.Period("2024-02", "M")), "holidays"] == 1
    assert monthly.loc[("USA", pd.Period("2024-03", "M")), "holidays"] == 1
    for month, expected in [("2024-01", 1), ("2024-02", 1), ("2024-03", 1), ("2024-04", 0),
                            ("2024-12", 1), ("2025-01", 1)]:  # fmt: skip
        assert monthly.loc[("JPN", pd.Period(month, "M")), "events"] == expected
    assert len(monthly) == 14 * 24 and (monthly.loc["DEU"] == 0).all().all()


def test_add_calendar_uses_target_month_and_next_month_and_stops_outside_range():
    events = event_frame([("USA", "Nov", "2024-11-29", "2024-11-29")])
    monthly = cf.monthly_calendar(holiday_frame([]).reindex(columns=["iso3", "date", "status"]),
                                  events, YEARS)  # fmt: skip
    table = pd.DataFrame({"country": ["USA", "USA"],
                          "month": pd.PeriodIndex(["2024-10", "2024-11"], freq="M")})  # fmt: skip
    out = cf.add_calendar(table, monthly)
    assert out["cal_events_m"].tolist() == [0, 1]
    assert out["cal_events_next"].tolist() == [1, 0]
    late = pd.DataFrame({"country": ["USA"], "month": pd.PeriodIndex(["2025-12"], freq="M")})
    with pytest.raises(ValueError, match="캘린더에 없는"):
        cf.add_calendar(late, monthly)  # 다음 달(2026-01)이 범위 밖 → 0이 아니라 멈춤


@pytest.mark.parametrize("h", hz.HORIZONS)
def test_calendar_features_do_not_depend_on_values_after_origin(series, h):
    monthly = cf.monthly_calendar(cf.generate_holidays(), cf.generate_events())
    base = cf.add_calendar(hz.build_horizon_table(series, h), monthly)
    changed = series.copy()
    changed.loc[changed["month"] >= pd.Period("2026-01", "M"), "value"] *= 10
    moved = cf.add_calendar(hz.build_horizon_table(changed, h), monthly)
    origin = pd.Period("2025-12", "M")
    left = base[base["origin_month"] <= origin][list(cf.CALENDAR_FEATURES)]
    right = moved[moved["origin_month"] <= origin][list(cf.CALENDAR_FEATURES)]
    pd.testing.assert_frame_equal(left.reset_index(drop=True), right.reset_index(drop=True))


def test_default_features_unchanged_and_calendar_is_used_when_given(series):
    table = cf.add_calendar(
        hz.build_horizon_table(series, 1),
        cf.monthly_calendar(cf.generate_holidays(), cf.generate_events()),
    )
    assert list(lgbm_matrix(table).columns) == [*NUMERIC_FEATURES, "month_of_year", "country"]
    with_cal = lgbm_matrix(table, rc.WITH_CALENDAR)
    assert list(with_cal.columns)[-4:-2] == ["cal_events_m", "cal_events_next"]
    rows = hz.labeled(table)
    plain = ridge_trainer(1.0)(rows)(rows)
    calendar = ridge_trainer(1.0, rc.WITH_CALENDAR)(rows)(rows)
    assert not np.allclose(plain, calendar)


def original_calendar():
    return pd.DataFrame(
        [
            ("USA", "Thanksgiving Day", "2024-11-28", "2024-11-28", "공휴일", "공휴일"),
            ("USA", "Veterans Day (observed)", "2023-11-10", "2023-11-10", "공휴일", "공휴일"),
            ("KOR", "Seollal", "2024-02-10", "2024-02-10", "공휴일", "공휴일"),
            ("USA", "Black Friday", "2024-11-29", "2024-11-29", "쇼핑 행사", "시즌 규칙"),
            ("USA", "Amazon Prime Day", "2024-07-16", "2024-07-17", "쇼핑 행사", "공식 확인"),
        ],
        columns=["iso3", "event", "start", "end", "category", "tier"],
    )


def test_reconcile_three_way():
    holidays_ = holiday_frame([("USA", "2024-11-28", "Thanksgiving Day", "allowed")])
    events = event_frame([("USA", "Black Friday", "2024-11-29", "2024-11-29")])
    report = cf.reconcile(original_calendar(), holidays_, events)
    assert report["kept_holiday_rows"] == 1 and report["kept_event_rows"] == 1
    assert report["policy_excluded"]["대체휴일(observed=False)"] == 1
    assert report["policy_excluded"]["KOR 제외(14개국 밖)"] == 1
    assert report["policy_excluded"]["행사 제외 등급 공식 확인"] == 1

    extra = holiday_frame([("USA", "2024-11-28", "Thanksgiving Day", "allowed"),
                           ("USA", "2024-07-04", "Independence Day", "allowed")])  # fmt: skip
    with pytest.raises(ValueError, match="설명되지 않는 차이"):
        cf.reconcile(original_calendar(), extra, events)


def test_reproduction_check_passes_on_equal_and_stops_on_gap():
    names = ["ridge_a1", "moving_average_3"]
    rows = [
        (1, "2025-06", country, name, 100.0, 90.0 + i)
        for i, country in enumerate(["USA", "JPN"])
        for name in names
    ]
    frame = pd.DataFrame(rows, columns=["horizon", "month", "country", "model", "actual", "pred"])
    original_models, original_baselines = rc.MODELS, rc.BASELINES
    try:
        rc.MODELS, rc.BASELINES = ("ridge_a1",), ["moving_average_3"]
        assert rc.check_reproduction(frame, frame.copy())["max_abs_gap_pred"] == 0
        shifted = frame.copy()
        shifted.loc[shifted.index[0], "pred"] += 1e-8
        with pytest.raises(SystemExit, match="재현 실패"):
            rc.check_reproduction(frame, shifted)
    finally:
        rc.MODELS, rc.BASELINES = original_models, original_baselines


def test_existing_settings_refuses_rerun(tmp_path):
    (tmp_path / "settings.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="이미 실행"):
        rc.main(["--data", "missing.csv", "--out", str(tmp_path)])


# ── R25: 스페인 예외 · 예측 표 검사 · 판정 경계 · 실행 순서 ─────────────────────


def test_spain_exception_is_exactly_the_observed_difference():
    import holidays

    diff = set()
    for year in range(2023, 2028):
        plain = holidays.country_holidays("ES", years=year, observed=False, language="en_US")
        observed = holidays.country_holidays("ES", years=year, observed=True, language="en_US")
        for day in set(plain) - set(observed):
            diff.add(("ESP", str(day), cf.classify("ESP", plain[day])[1]))
    assert diff == set(cf.SPAIN_SUNDAY_EXPLAINED)


def test_spain_exception_does_not_allow_another_sunday():
    original = pd.DataFrame(
        [("ESP", "Epiphany", "2023-01-06", "2023-01-06", "공휴일", "공휴일")],
        columns=["iso3", "event", "start", "end", "category", "tier"],
    )
    events = event_frame([]).reindex(columns=["iso3", "event", "start", "end"])
    known = holiday_frame(
        [("ESP", "2023-01-06", "Epiphany", "allowed"),
         ("ESP", "2023-01-01", "New Year's Day", "allowed")]
    )  # fmt: skip
    known["holiday_id"] = ["Epiphany", "New Year's Day"]
    report = cf.reconcile(original, known, events)
    assert report["explained_differences"] == [["ESP", "2023-01-01", "New Year's Day"]]

    moved = known.copy()
    moved.loc[1, "date"] = dt.date(2023, 1, 8)  # 다른 일요일
    with pytest.raises(ValueError, match="설명되지 않는 차이"):
        cf.reconcile(original, moved, events)


def fake_grid(months, pred=lambda i: 100.0 + i):
    rows = []
    i = 0
    for h in hz.HORIZONS:
        for name in rc.all_names():
            for country in COUNTRIES:
                for month in months:
                    i += 1
                    rows.append((h, month - h, month, country, name, 100.0, pred(i)))
    return pd.DataFrame(
        rows, columns=["horizon", "origin_month", "month", "country", "model", "actual", "pred"]
    )


def test_check_grid_rejects_missing_duplicate_and_bad_values():
    months = pd.period_range("2025-06", "2025-07", freq="M")
    good = fake_grid(months)
    rc.check_grid(good, months, "합성")
    with pytest.raises(SystemExit, match="행 키"):
        rc.check_grid(good.iloc[1:], months, "합성")
    with pytest.raises(SystemExit, match="행 키"):
        rc.check_grid(pd.concat([good, good.iloc[:1]]), months, "합성")
    bad = good.copy()
    bad.loc[0, "pred"] = np.nan
    with pytest.raises(SystemExit, match="빈 값"):
        rc.check_grid(bad, months, "합성")
    with pytest.raises(SystemExit, match="비어"):
        rc.check_values(good.iloc[:0], "합성")


def make_scores(cal_wape=0.18, cal_ex=0.20, cal_halves=(0.17, 0.19)):
    index = pd.MultiIndex.from_tuples(
        [(h, n) for h in hz.HORIZONS for n in rc.all_names()], names=["horizon", "model"]
    )
    scores = pd.DataFrame(
        {"wape": 0.20, "wape_ex_usa": 0.20, "wape_country_mean": 0.22}, index=index
    )
    halves = pd.DataFrame({"a": 0.20, "b": 0.20}, index=index)
    for h in hz.HORIZONS:
        scores.loc[(h, "ridge_a1_cal"), ["wape", "wape_ex_usa"]] = [cal_wape, cal_ex]
        halves.loc[(h, "ridge_a1_cal"), ["a", "b"]] = list(cal_halves)
    return scores, halves


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, rc.PASS),
        ({"cal_wape": 0.195}, rc.FAIL),  # 전체 개선 0.5%p
        ({"cal_halves": (0.17, 0.20)}, rc.FAIL),  # 뒤 반기 동점
        ({"cal_halves": (0.21, 0.15)}, rc.FAIL),  # 앞 반기 나빠짐
        ({"cal_ex": 0.2150}, rc.FAIL),  # 미국 제외 1.5%p 나빠짐
        ({"cal_ex": 0.2050}, rc.PASS),  # 미국 제외 0.5%p 나빠짐은 허용
    ],
)
def test_decide_boundaries(kwargs, expected):
    decisions = rc.decide(*make_scores(**kwargs))
    assert decisions["h1_ridge_a1"]["verdict"] == expected
    assert decisions["h1_lgbm_l15"]["verdict"] == rc.FAIL  # 캘린더 있음 = 없음


def run_main_with_fakes(tmp_path, monkeypatch, csv_path, reproduction_fails):
    from export_forecast.run import file_sha256
    from export_forecast.run_final import TEST_MONTHS, VALID_MONTHS

    out, ref = tmp_path / "out", tmp_path / "ref"
    ref.mkdir()
    (ref / "settings.json").write_text(
        f'{{"data_sha256": "{file_sha256(csv_path)}"}}', encoding="utf-8"
    )
    fake_grid(VALID_MONTHS).to_csv(ref / "dev_predictions.csv", index=False)
    calendar = tmp_path / "calendar.csv"
    original_calendar().to_csv(calendar, index=False)

    calls = []

    def fake_predict(series, monthly, months, rounds_log):
        if months[0] == TEST_MONTHS[0]:
            assert (out / "decisions.json").exists(), "판정 저장 전에 참고 구간을 계산함"
            calls.append("reference")
            return fake_grid(TEST_MONTHS)
        calls.append("dev")
        return fake_grid(VALID_MONTHS)

    def fake_reproduction(predictions, reference):
        if reproduction_fails:
            raise SystemExit("[11] 재현 실패: 합성")
        return {"rows": 0}

    monkeypatch.setattr(rc, "predict", fake_predict)
    monkeypatch.setattr(rc, "check_reproduction", fake_reproduction)
    monkeypatch.setattr(cf, "reconcile", lambda *a: {"years": [2023, 2027]})
    argv = ["--data", str(csv_path), "--calendar", str(calendar), "--reference", str(ref),
            "--out", str(out), "--first-month", "2023-01"]  # fmt: skip
    return out, calls, argv


def test_main_saves_decisions_before_reference(tmp_path, monkeypatch, csv_path):
    out, calls, argv = run_main_with_fakes(tmp_path, monkeypatch, csv_path, False)
    rc.main(argv)
    assert calls == ["dev", "reference"]
    assert (out / "decisions.json").exists() and (out / "reference_scores.csv").exists()


def test_main_stops_before_reference_when_reproduction_fails_and_refuses_rerun(
    tmp_path, monkeypatch, csv_path
):
    out, calls, argv = run_main_with_fakes(tmp_path, monkeypatch, csv_path, True)
    with pytest.raises(SystemExit, match="재현 실패"):
        rc.main(argv)
    assert calls == ["dev"]
    assert not (out / "decisions.json").exists()
    assert not (out / "reference_predictions.csv").exists()
    with pytest.raises(SystemExit, match="이미 실행"):
        rc.main(argv)
