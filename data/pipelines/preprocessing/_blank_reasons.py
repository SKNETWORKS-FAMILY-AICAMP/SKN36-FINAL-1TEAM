"""결과 표의 빈칸을 세고 이유가 없는 빈칸을 찾는다 (verify_outputs.py에서 사용).

blank_reasons.csv 한 줄 = 한 표·한 열에서 같은 이유로 빈 행 묶음
  row_filter: 어느 행인지. 비우면 모든 행. '열=값1|값2'처럼 적고 '&'로 잇는다.
              빈칸은 '열=', 값이 있음은 '열!='
  rows      : 빈칸 수. 실제와 다르면 실패하므로 새로 생긴 빈칸이 묻히지 않는다
  status    : 해당 없음(원래 비는 칸) · 찾지 못함(찾았지만 자료 없음) · 확인 필요(다시 봐야 함)
"""

import os
from collections import Counter
from collections.abc import Collection

from _common import CheckError, rd, require

Row = dict[str, str]
REASONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blank_reasons.csv")
NOT_APPLICABLE, NOT_FOUND, TO_CHECK = "해당 없음", "찾지 못함", "확인 필요"
STATUSES = (NOT_APPLICABLE, NOT_FOUND, TO_CHECK)
EMPTY = ("", "{}", "[]")  # 빈 배열·빈 JSON도 빈칸으로 센다
EXAMPLES = 3


def is_blank(value: str) -> bool:
    return value.strip() in EMPTY


def _matches(row: Row, row_filter: str) -> bool:
    for part in filter(None, row_filter.split("&")):
        column, _, values = part.partition("=")
        if column.endswith("!"):
            require(not values, ("'열!=' 뒤에는 값을 적지 않음", row_filter))
            if is_blank(row[column[:-1]]):
                return False
        elif ("" if is_blank(row[column]) else row[column]) not in values.split("|"):
            return False
    return True


def read_reasons(path: str = REASONS) -> list[Row]:
    reasons = rd(path)
    for reason in reasons:
        require(
            reason["status"] in STATUSES and reason["reason"].strip() and reason["rows"].isdigit(),
            ("상태·이유·행 수가 잘못됨", reason),
        )
    return reasons


def _check_column(
    name: str, column: str, blanks: list[Row], reasons: list[Row], count_rows: bool
) -> list[str]:
    errors, found, missing, twice = [], Counter(), [], 0
    for row in blanks:
        hits = [n for n, r in enumerate(reasons) if _matches(row, r["row_filter"])]
        found.update(hits)
        twice += len(hits) > 1
        if not hits:
            missing.append(row)
    if missing:
        examples = [next(iter(row.values())) for row in missing[:EXAMPLES]]
        errors.append(f"{name}: {column} 이유 없는 빈칸 {len(missing)}행 (예: {examples})")
    if twice:
        errors.append(f"{name}: {column} 이유가 둘 이상인 빈칸 {twice}행")
    for n, reason in enumerate(reasons):
        if count_rows and found[n] != int(reason["rows"]):
            where = reason["row_filter"] or "모든 행"
            errors.append(
                f"{name}: {column} 빈칸 수가 다름 ({where}: 적힌 {reason['rows']}행, "
                f"실제 {found[n]}행) — 원인을 확인하고 blank_reasons.csv를 고칠 것"
            )
    return errors


def check_blanks(
    data: dict[str, list[Row]], reasons: list[Row], grown: Collection[str] = ()
) -> tuple[list[str], list[str]]:
    """(실패 목록, 표마다 센 결과). 행이 없는 표는 다른 검사가 알리므로 건너뛴다

    grown: 새 논문을 더한 표. 빈칸의 이유는 보되 적힌 행 수와는 견주지 않는다"""
    errors, notes = [], []
    for name in sorted({r["file"] for r in reasons} - data.keys()):
        errors.append(f"blank_reasons.csv: 검사하지 않는 파일 {name}")
    for name, rows in data.items():
        if not rows:
            continue
        mine = [r for r in reasons if r["file"] == name]
        unknown = {r["column"] for r in mine} - rows[0].keys()
        if unknown:
            errors.append(f"blank_reasons.csv: {name}에 없는 열 {sorted(unknown)}")
        total = 0
        for column in rows[0]:
            blanks = [row for row in rows if is_blank(row[column])]
            total += len(blanks)
            try:
                errors += _check_column(
                    name,
                    column,
                    blanks,
                    [r for r in mine if r["column"] == column],
                    name not in grown,
                )
            except (CheckError, KeyError) as error:
                errors.append(f"blank_reasons.csv: {name} {column}의 row_filter가 잘못됨 {error}")
        kinds = Counter()
        for reason in mine:
            kinds[reason["status"]] += int(reason["rows"])
        detail = " · ".join(f"{s} {kinds[s]:,}" for s in STATUSES if kinds[s])
        notes.append(f"{name} 빈칸 {total:,}개" + (f" (적힌 이유: {detail})" if detail else ""))
    return errors, notes
