# 수출 예측(ML T-07) CSV → PostgreSQL market_indicators 예측 행 적재 (이슈 #34)
# 실행(load_postgres.py로 관세청 실적을 먼저 넣은 뒤):
#   python -X utf8 load_forecast.py --file <예측 CSV> [--psql "<psql 명령>"]
#   --psql : 접속 명령(load_postgres.py와 같음)
# 규칙:
#   - 공식 예측(MA3)만 넣음. 실험안을 넣을지는 팀 결정 전
#   - 파일의 실적 행(horizon 0)은 넣지 않고 DB 관세청 실적과 대조만 함. 하나라도 다르면 멈춤
#   - 예측 범위(lower_value·upper_value)도 넣음. 비었거나 하한 ≤ 예측 ≤ 상한이 아니면 멈춤
#   - 같은 모델·기준월은 지우고 다시 넣음(중복 없음). 다른 기준월의 예측은 남김
#   - 한 트랜잭션: 하나라도 실패하면 아무것도 바뀌지 않음
import csv
import os
import re
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I에서도 _common을 찾게
from _common import _arg, require

COLS = [
    "country_code",
    "period",
    "horizon",
    "actual",
    "value",
    "lower_value",
    "upper_value",
    "unit",
    "model_version",
    "base_period",
    "created_at",
]
OFFICIAL_MODEL = "moving_average_3"  # 모델 버전 = <모델>_h<예측 기간>_o<기준월>
UNIT = "usd_k"
HORIZONS = (1, 2, 3)
INSERT_COLS = [
    "country_code",
    "metric",
    "dimension",
    "period",
    "value",
    "lower_value",
    "upper_value",
    "unit",
    "model_version",
    "base_period",
    "horizon",
    "created_at",
    "source_id",
]


def add_months(ym, n):
    y, m = map(int, ym.split("-"))
    y, m = divmod(y * 12 + m - 1 + n, 12)
    return f"{y:04}-{m + 1:02}"


def amount(text, where):
    try:
        v = Decimal(text)
    except InvalidOperation:
        v = None
    require(v is not None and v.is_finite() and v >= 0, f"{where}: 금액이 아닌 값 {text!r}")
    return v


def utc(text):
    """시간대가 있는 시각 → DB(TIMESTAMP)에 넣을 UTC 글자"""
    t = datetime.fromisoformat(text)
    require(t.tzinfo is not None, f"created_at에 시간대가 없음: {text}")
    return t.astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def read_forecast(path):
    """(실적 {(국가, 월): 값}, 예측 행 목록, 기준월). 형식이 다르면 멈춤"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames == COLS, f"열이 다름: {reader.fieldnames}")
        rows = list(reader)
    bases = {r["base_period"] for r in rows}
    require(
        len(bases) == 1 and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", next(iter(bases))),
        f"기준월이 하나가 아니거나 형식이 다름: {bases}",
    )
    base = bases.pop()
    actual, forecast = {}, {}
    for line, r in enumerate(rows, start=2):  # 1번째 줄은 머리글
        key = (r["country_code"], r["period"])
        where = f"{line}번째 줄 {key[0]} {key[1]}"
        require(
            re.fullmatch(r"[A-Z]{3}", key[0]) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key[1]),
            f"국가·월 형식이 다름: {where}",
        )
        require(r["unit"] == UNIT, f"{where}: 단위가 {UNIT}가 아님({r['unit']})")
        require(key not in actual and key not in forecast, f"{where}: 중복")
        if r["horizon"] == "0":
            actual[key] = amount(r["actual"], where)
            continue
        require(r["horizon"] in map(str, HORIZONS), f"{where}: horizon {r['horizon']!r}")
        require(
            r["period"] == add_months(base, int(r["horizon"])),
            f"{where}: 기준월 {base} + {r['horizon']}개월이 아님",
        )
        want = f"{OFFICIAL_MODEL}_h{r['horizon']}_o{base}"
        require(
            r["model_version"] == want, f"{where}: 공식 예측({want})이 아님({r['model_version']})"
        )
        value = amount(r["value"], where)
        lower = amount(r["lower_value"], f"{where} 하한")
        upper = amount(r["upper_value"], f"{where} 상한")
        require(
            lower <= value <= upper,
            f"{where}: 하한 ≤ 예측 ≤ 상한이 아님({lower}, {value}, {upper})",
        )
        forecast[key] = {
            "country_code": key[0],
            "metric": "export_value",
            "period": key[1],
            "value": str(value),
            "lower_value": str(lower),
            "upper_value": str(upper),
            "unit": UNIT,
            "model_version": want,
            "base_period": base,
            "horizon": r["horizon"],
            "created_at": utc(r["created_at"]),
        }
    countries = {c for c, _ in actual}
    require(actual and max(m for _, m in actual) == base, f"마지막 실적 월이 기준월({base})이 아님")
    require(
        set(forecast) == {(c, add_months(base, h)) for c in countries for h in HORIZONS},
        "국가마다 1~3개월 예측이 모두 있어야 함",
    )
    return actual, list(forecast.values()), base


def script(actual, forecast, base):
    """psql에 넣을 SQL. 값은 read_forecast에서 형식을 확인한 것만 들어온다"""
    act = ",\n".join(f"('{c}', '{m}', {v})" for (c, m), v in actual.items())
    cols = [c for c in INSERT_COLS if c not in ("dimension", "source_id")]
    fc = ",\n".join("(" + ", ".join(f"'{r[c]}'" for c in cols) + ")" for r in forecast)
    actual_where = "metric = 'export_value' AND model_version IS NULL"
    return f"""\\set ON_ERROR_STOP on
SET client_encoding = UTF8;
CREATE TEMP TABLE _actual (country_code CHAR(3), period VARCHAR(10), value NUMERIC) ON COMMIT DROP;
INSERT INTO _actual VALUES
{act};
DO $$
DECLARE n INT;
BEGIN
  SELECT count(*) INTO n FROM _actual a
  FULL JOIN (SELECT * FROM market_indicators WHERE {actual_where}) d USING (country_code, period)
  WHERE a.value IS DISTINCT FROM d.value OR d.unit IS DISTINCT FROM '{UNIT}';
  IF n > 0 THEN RAISE EXCEPTION 'DB 관세청 실적과 다른 행 %개. 예측을 넣지 않음', n; END IF;
  SELECT count(DISTINCT (dimension, source_id)) INTO n FROM market_indicators WHERE {actual_where};
  IF n <> 1 THEN RAISE EXCEPTION '관세청 실적의 HS 코드·출처가 하나가 아님(%개)', n; END IF;
END $$;
DELETE FROM market_indicators
WHERE metric = 'export_value' AND base_period = '{base}'
  AND starts_with(model_version, '{OFFICIAL_MODEL}_h');
INSERT INTO market_indicators ({", ".join(cols)}, dimension, source_id)
SELECT f.country_code, f.metric, f.period, f.value::numeric,
       f.lower_value::numeric, f.upper_value::numeric, f.unit, f.model_version, f.base_period,
       f.horizon::smallint, f.created_at::timestamp, s.dimension, s.source_id
FROM (VALUES
{fc}
) AS f ({", ".join(cols)})
CROSS JOIN (SELECT DISTINCT dimension, source_id FROM market_indicators WHERE {actual_where}) s;
"""


def main():
    path = _arg("--file")
    require(path, "--file <예측 CSV>가 필요함")
    actual, forecast, base = read_forecast(path)
    psql = shlex.split(_arg("--psql") or "psql")
    done = subprocess.run(
        psql + ["-q", "-1", "-v", "ON_ERROR_STOP=1", "-f", "-"],
        input=script(actual, forecast, base).encode("utf-8"),
    )
    if done.returncode != 0:
        raise SystemExit("적재 실패 — 바뀐 것 없음(한 트랜잭션). 위 psql 오류를 확인하세요")
    print(f"실적 {len(actual)}행 일치 · 예측 {len(forecast)}행 적재 완료 (기준월 {base})")


if __name__ == "__main__":
    main()
