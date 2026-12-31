# ruff: noqa: E501  (긴 한국어 안내 문구)
"""CSV 읽기·쓰기, .env 읽기, 수집기록 남기기."""

import csv
import os
import sys

from .artifacts import resolve_read_path
from .paths import ROOT, relative


def read_csv(path):
    path = resolve_read_path(path)
    if not path.exists():
        sys.exit(f"{relative(path)} 가 없습니다. ingredients 를 먼저 실행하세요.")
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_csv(path, header, lines):
    """엑셀에서 열리는 UTF-8. 임시 파일에 쓴 뒤 바꿔 넣는다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(lines)
    temp.replace(path)


def env(name):
    """.env 의 값. 없으면 빈 문자열. 값은 출력하지 않는다."""
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == name:
                return value.strip().strip("\"'")
    return os.environ.get(name, "")  # 서버에는 .env 가 없고 환경변수로 받는다


def record(row):
    """수집기록.csv 에 한 줄 더한다.
    열: 원천, 국가, 파일, 원본URL, 요청조건, 수집일시, 데이터기준일, 받은건수, 전체건수, 라이선스, 비고
    """
    with (ROOT / "수집기록.csv").open("a", encoding="utf-8", newline="") as file:
        csv.writer(file).writerow(row)
