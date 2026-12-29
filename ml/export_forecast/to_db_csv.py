"""T-07 예측 파일을 강민지님 DB 적재 형식으로 바꾼다. WORKLOG [25].

실행 (ml 폴더에서):
    uv run python -m export_forecast.to_db_csv

- 원본 두 파일(12/19 생성)은 읽기만 한다. 다시 예측하지 않고 숫자도 바꾸지 않는다.
- 바꾸는 것은 열 이름 5개와 unit 값(천달러 → usd_k, 같은 천 달러를 표기만 바꿈)뿐이다.
- 범위(lower/upper)는 원본 파일의 경험적 10~90% 범위를 그대로 옮긴다(WORKLOG [12]·[13]).
- MA3는 공식 예측, seas_half(B안)는 검증된 대체안이 아닌 실험안이다.
- 두 파일을 모두 검사한 뒤에만 쓰고, 결과 폴더가 이미 있으면 멈춘다(덮어쓰지 않음).
"""

import argparse
import csv
import hashlib
import io
import json
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from export_forecast.data import COUNTRIES, FIRST_MONTH, LAST_MONTH

CODE_DIR = Path(__file__).resolve().parent

SOURCE_COLUMNS = [
    "country", "month", "horizon", "actual", "pred", "pred_low", "pred_high",
    "unit", "model_version", "base_period", "created_at",
]  # fmt: skip
RENAME = {
    "country": "country_code",
    "month": "period",
    "pred": "value",
    "pred_low": "lower_value",
    "pred_high": "upper_value",
}
OUTPUT_COLUMNS = [RENAME.get(c, c) for c in SOURCE_COLUMNS]
SOURCE_UNIT, OUTPUT_UNIT = "천달러", "usd_k"
ACTUAL_VERSION = "actual"
BASE_PERIOD = str(LAST_MONTH)  # 예측에 쓴 마지막 실적 월(강민지님 확인)
HORIZONS = (1, 2, 3)


@dataclass(frozen=True)
class Job:
    source: Path
    output_name: str
    method: str  # model_version 앞부분(예: moving_average_3 → moving_average_3_h1_o2026-11)
    role: str


JOBS = (
    Job(
        Path("outputs/seasonal/forecast_tl07_extended.csv"),
        f"forecast_ma3_o{BASE_PERIOD}.csv",
        "moving_average_3",
        "공식 예측(MA3, 1~3개월 같은 값). 범위: WORKLOG [12] 경험적 10~90%",
    ),
    Job(
        Path("outputs/seasonal_v2/forecast_tl07_extended.csv"),
        f"forecast_seas_half_o{BASE_PERIOD}.csv",
        "seas_half",
        "실험안(B안 seas_half, 검증된 대체안 아님). 범위: WORKLOG [13] 경험적 10~90%",
    ),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    """BOM이 있어도 읽는다. 값은 문자열 그대로 둔다(자릿수가 바뀌지 않게)."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != SOURCE_COLUMNS:
            raise ValueError(f"{path}: 열이 예상과 다릅니다: {reader.fieldnames}")
        return list(reader)


def convert(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    out = []
    for row in rows:
        new = {RENAME.get(k, k): v for k, v in row.items()}
        if new["unit"] == SOURCE_UNIT:
            new["unit"] = OUTPUT_UNIT
        out.append(new)
    return out


def _number(value: str) -> Decimal | None:
    """빈 값은 None. NaN·무한대·숫자 아님은 ValueError."""
    if value == "":
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"숫자가 아닙니다: {value!r}") from None
    if not number.is_finite():
        raise ValueError(f"유한한 숫자가 아닙니다: {value!r}")
    return number


def expected_keys() -> tuple[set, set]:
    months = [str(m) for m in pd.period_range(FIRST_MONTH, LAST_MONTH, freq="M")]
    actual = {(c, m, "0") for c in COUNTRIES for m in months}
    forecast = {(c, str(LAST_MONTH + h), str(h)) for c in COUNTRIES for h in HORIZONS}
    return actual, forecast


def check(source: list[dict], output: list[dict], method: str) -> list[str]:
    """문제 목록(비면 통과)."""
    problems: list[str] = []
    if len(source) != len(output):
        return [f"행 수가 다릅니다: {len(source)} → {len(output)}"]
    # 원본과 셀 대조: 열 이름과 unit만 바뀌어야 한다
    for i, (src, out) in enumerate(zip(source, output, strict=True)):
        if list(out) != OUTPUT_COLUMNS:
            problems.append(f"{i}행: 열 순서가 다릅니다")
            continue
        for col in SOURCE_COLUMNS:
            want = OUTPUT_UNIT if col == "unit" and src[col] == SOURCE_UNIT else src[col]
            if out[RENAME.get(col, col)] != want:
                problems.append(f"{i}행 {col}: 원본과 다릅니다")
    if problems:
        return problems

    want_actual, want_forecast = expected_keys()
    keys = [(r["country_code"], r["period"], r["horizon"]) for r in output]
    if len(keys) != len(set(keys)):
        problems.append("국가·기간·horizon 중복이 있습니다")
    actual_rows = [r for r in output if r["horizon"] == "0"]
    forecast_rows = [r for r in output if r["horizon"] != "0"]
    if {(r["country_code"], r["period"], r["horizon"]) for r in actual_rows} != want_actual:
        problems.append("실적 행이 14개국 × 2023-01~2026-11과 다릅니다")
    if {(r["country_code"], r["period"], r["horizon"]) for r in forecast_rows} != want_forecast:
        problems.append("예측 행이 14개국 × 2026-12~2027-02(h1~3)와 다릅니다")

    for r in output:
        where = f"{r['country_code']} {r['period']} h{r['horizon']}"
        if r["unit"] != OUTPUT_UNIT:
            problems.append(f"{where}: unit이 {OUTPUT_UNIT}가 아닙니다")
        if r["base_period"] != BASE_PERIOD:
            problems.append(f"{where}: base_period가 {BASE_PERIOD}가 아닙니다")
        if not r["created_at"]:
            problems.append(f"{where}: created_at이 비었습니다")
        try:
            actual = _number(r["actual"])
            value, low, high = (_number(r[k]) for k in ("value", "lower_value", "upper_value"))
        except ValueError as exc:
            problems.append(f"{where}: {exc}")
            continue
        if r["horizon"] == "0":
            if r["model_version"] != ACTUAL_VERSION:
                problems.append(f"{where}: 실적 행 model_version이 {ACTUAL_VERSION}가 아닙니다")
            if actual is None:
                problems.append(f"{where}: 실적 값이 비었습니다")
            if (value, low, high) != (None, None, None):
                problems.append(f"{where}: 실적 행에 예측·범위 값이 있습니다")
        else:
            version = f"{method}_h{r['horizon']}_o{BASE_PERIOD}"
            if r["model_version"] != version:
                problems.append(f"{where}: model_version이 {version}가 아닙니다")
            if actual is not None:
                problems.append(f"{where}: 예측 행에 실적 값이 있습니다")
            if None in (value, low, high):
                problems.append(f"{where}: 예측·범위 값이 비었습니다")
            elif not (0 < low <= value <= high):
                problems.append(f"{where}: 0 < lower ≤ value ≤ upper가 아닙니다")
    return problems


def to_text(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=OUTPUT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", *args], cwd=CODE_DIR, capture_output=True, text=True, check=True
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build(jobs: tuple[Job, ...] = JOBS) -> dict[str, tuple[Job, list[dict], str]]:
    """모든 파일을 변환·검사한다. 하나라도 실패하면 아무것도 쓰지 않도록 예외를 낸다."""
    built = {}
    versions: dict[str, set] = {}
    for job in jobs:
        source = read_rows(job.source)
        output = convert(source)
        problems = check(source, output, job.method)
        if problems:
            raise ValueError(f"{job.source} 검사 실패:\n" + "\n".join(problems[:20]))
        versions[job.output_name] = {r["model_version"] for r in output} - {ACTUAL_VERSION}
        built[job.output_name] = (job, output, to_text(output))
    names = list(versions)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            if versions[a] & versions[b]:
                raise ValueError(f"{a}와 {b}의 model_version이 겹칩니다")
    return built


def write(built: dict, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=False)  # 이미 있으면 멈춘다(덮어쓰기 방지)
    files = {}
    for name, (job, rows, text) in built.items():
        data = text.encode("utf-8")  # BOM 없음
        with (out / name).open("xb") as file:
            file.write(data)
        source_bytes = job.source.read_bytes()
        forecast = [r for r in rows if r["horizon"] != "0"]
        files[name] = {
            "role": job.role,
            "rows": len(rows),
            "actual_rows": len(rows) - len(forecast),
            "forecast_rows": len(forecast),
            "model_versions": sorted({r["model_version"] for r in forecast}),
            "sha256": _sha256(data),
            "source": {
                "path": job.source.as_posix(),
                "sha256": _sha256(source_bytes),
                "created_at": sorted({r["created_at"] for r in rows}),
            },
        }
    manifest = {
        "purpose": "T-07 예측을 강민지님 DB 적재 형식으로 변환(열 이름·unit 표기만 변경)",
        "rename": RENAME,
        "unit": {SOURCE_UNIT: OUTPUT_UNIT, "note": "같은 천 달러, 값은 나누지 않음"},
        "base_period": BASE_PERIOD,
        "country_code": "ISO3 원본 그대로(DB도 ISO3로 받음, 강민지님 12/22 확인)",
        "encoding": "UTF-8, BOM 없음",
        "files": files,
        "converter": {
            "git_commit": _git("rev-parse", "HEAD"),
            "git_dirty_files": _git("status", "--porcelain", "--", ".").splitlines(),
            "converted_at": datetime.now(UTC).isoformat(),
        },
    }
    with (out / "manifest.json").open("x", encoding="utf-8") as file:  # 마지막에 쓴다
        json.dump(manifest, file, ensure_ascii=False, indent=1)
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("outputs/tl07_db"))
    args = parser.parse_args(argv)
    if args.out.exists():
        raise SystemExit(f"{args.out}가 이미 있습니다. 덮어쓰지 않습니다.")
    manifest = write(build(), args.out)
    for name, info in manifest["files"].items():
        print(f"{name}: {info['rows']}행(실적 {info['actual_rows']} · 예측 "
              f"{info['forecast_rows']}) {info['model_versions']}")  # fmt: skip
    print(f"저장: {args.out}")


if __name__ == "__main__":
    main()
