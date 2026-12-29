"""사람이 채운 '승인' 칸을 읽는 공통 함수. 새 논문 후보와 표의 바뀐 내용이 함께 쓴다"""

import csv

from _common import require

MARK = "승인"
APPROVED, REJECTED = ("O", "ㅇ", "○"), ("", "X")
ENCODINGS = ("utf-8-sig", "cp949")


def read_review(path: str) -> list[dict]:
    """엑셀에서 'CSV UTF-8'이 아닌 'CSV'로 저장하면 cp949가 된다. 둘 다 읽는다"""
    for encoding in ENCODINGS:
        try:
            with open(path, encoding=encoding, newline="") as f:
                return list(csv.DictReader(f))
        except UnicodeDecodeError:
            continue
    require(False, f"글자를 읽을 수 없습니다. 'CSV UTF-8'로 다시 저장하세요: {path}")
    return []


def mark_of(row: dict) -> str:
    """승인 칸의 글자. 소문자와 앞뒤 빈칸은 같은 것으로 본다"""
    return (row.get(MARK) or "").strip().upper()
