"""새로 받은 관세청 자료로 수출 표를 다시 만들어 지금 표와 견준다. DB에는 접속하지 않는다.

  python -X utf8 refresh_export_tables.py --data-dir <데이터 폴더>           ① 확인할 목록 만들기
  python -X utf8 refresh_export_tables.py --data-dir <데이터 폴더> --apply   ② 승인한 표만 반영

① 전처리데이터_수출확인/  새 자료로 만든 표와 승인할_변경.csv. 사람이 '승인' 칸에 O를 적는다
② 전처리데이터_수출반영/  지금 결과에 승인한 수출 표만 바꿔 넣고 검사까지 마친 표 전체

규칙
  - 원본데이터와 지금 결과 폴더(전처리데이터)는 읽기만 한다
  - 달마다 14개국이 모두 있어야 하므로 표 하나를 통째로 승인한다. 줄마다의 값은 달라진_줄.csv에 있다
  - ①을 다시 돌려도 내용이 같은 변경에 적은 승인은 남는다. 자료·표·코드가 모두 같으면 건너뛴다
"""

import os
from collections import Counter
from dataclasses import dataclass

from _approval_marks import MARK as MARK_COLUMN
from _common import (
    CLEANSER_HS,
    CUSTOMS_DIR,
    CUSTOMS_LAST_VARIABLE,
    EXPORT_HS,
    NEW_RAW_VARIABLE,
    TARGET_COUNTRIES,
    customs_file,
    customs_year_file,
    last_month_text,
    rd,
    today,
    write,
)
from _made_folder import MAKING, read_mark, replace_folder, write_mark
from _refresh import (
    DETAIL_FILE,
    INPUTS,
    NEW_RAW,
    NUMBER,
    REVIEW_FILE,
    SOURCES,
    Changes,
    approved_numbers,
    change_number,
    check_all_found,
    copy_file,
    differences,
    inputs_number,
    is_same_review,
    kind_of,
    read_marks,
    read_table,
    run_command,
    run_step,
    start_result,
    start_review,
    update_source,
    verify,
)
from _snapshots import KINDS, Row, finished_runs
from collect_customs import PERIOD, RUNS

REVIEW_DIR, RESULT_DIR = "전처리데이터_수출확인", "전처리데이터_수출반영"
MARK = "수출표_만든기록.json"
REVIEW_COLUMNS = [MARK_COLUMN, "표", "파일", "바뀐_내용", NUMBER]
DETAIL_COLUMNS = ["표", "구분", "나라", "지표", "달", "전", "후"]
KEYS = ("country_code", "metric", "dimension", "period")


@dataclass(frozen=True)
class Table:
    """수출 표 하나와 그 표를 만드는 전처리 단계"""

    file: str
    title: str
    hs: str
    script: str


EXPORT = Table("market_export.csv", "기초화장품 수출", EXPORT_HS, "04_market_export.py")
CLEANSER = Table("market_extra.csv", "클렌저 수출", CLEANSER_HS, "25_market_extra.py")
TABLES = (EXPORT, CLEANSER)


# ── 새로 받은 원본과 전처리 단계 ──
def received_files(raw_dir: str, table: Table) -> dict[str, str]:
    """{파일 이름: 가장 나중에 받은 파일}. 자동 수집은 바뀐 품목만 파일로 남긴다"""
    prefix = customs_year_file(table.hs, "").removesuffix(".csv")
    return {
        name: os.path.join(folder, name)
        for folder in finished_runs(os.path.join(raw_dir, RUNS))
        for name in os.listdir(folder)
        if name.startswith(prefix)
    }


def step_environment(new_raw: str, table: Table) -> dict[str, str]:
    """전처리 단계가 새 원본과 그 끝 달을 쓰게 하는 설정"""
    path = os.path.join(new_raw, CUSTOMS_DIR, customs_file(table.hs, TARGET_COUNTRIES))
    last = max(row[PERIOD] for row in rd(path))
    return {**os.environ, NEW_RAW_VARIABLE: new_raw, CUSTOMS_LAST_VARIABLE: last}


# ── 달라진 줄 ──
def table_changes(table: Table, base: str, folder: str) -> Changes:
    """{(나라, 지표, 품목, 달): (전, 후)}"""
    return differences(*(read_table(place, table.file, KEYS) for place in (base, folder)))


def table_number(table: Table, changes: Changes) -> str:
    return change_number(table.file, sorted(changes.items(), key=lambda item: item[0]))


def review_row(table: Table, changes: Changes) -> Row:
    kinds = Counter(kind_of(*pair) for pair in changes.values())
    months = sorted({after["period"] for before, after in changes.values() if before is None})
    texts = [f"{kind} {kinds[kind]}줄" for kind in KINDS if kinds[kind]]
    texts += [f"새 달: {', '.join(months)}"] if months else []
    row = {"표": table.title, "파일": table.file, "바뀐_내용": " · ".join(texts)}
    return {**row, NUMBER: table_number(table, changes)}


def detail_rows(table: Table, changes: Changes) -> list[Row]:
    rows = []
    for (country, metric, _, month), (before, after) in changes.items():
        values = {
            side: row["value"] if row else "" for side, row in (("전", before), ("후", after))
        }
        row = {"표": table.title, "구분": kind_of(before, after), "나라": country, "지표": metric}
        rows.append({**row, "달": month, **values})
    return rows


# ── ① 확인할 목록 ──
def make_review(folders: dict[str, str], target: str) -> None:
    received = {table: received_files(folders["RAW"], table) for table in TABLES}
    received = {table: files for table, files in received.items() if files}
    if not received:
        print("새로 받아 달라진 수출 자료가 없어 만들지 않았습니다")
        return
    base, making = folders["OUT"], target + MAKING
    inputs = inputs_number(base, (path for files in received.values() for path in files.values()))
    if is_same_review(target, MARK, inputs):
        return
    start_review(base, making, MARK)
    new_raw = os.path.join(making, NEW_RAW)
    marks, reviews, details, days = read_marks(target), [], [], {}
    for table, files in received.items():
        for name, path in files.items():
            copy_file(path, os.path.join(new_raw, CUSTOMS_DIR, name))
        run_step(table.script, [folders["BASE"], making], [], step_environment(new_raw, table))
        changes = table_changes(table, base, making)
        days[table.file] = max(os.path.basename(os.path.dirname(path)) for path in files.values())
        print(f"{table.title}: 달라진 줄 {len(changes)}")
        if changes:
            row = review_row(table, changes)
            reviews.append({MARK_COLUMN: marks.get(row[NUMBER], ""), **row})
            details += detail_rows(table, changes)
    write(os.path.join(making, REVIEW_FILE), reviews, REVIEW_COLUMNS, bom=True)
    write(os.path.join(making, DETAIL_FILE), details, DETAIL_COLUMNS, bom=True)
    record = {"끝남": True, "만든 날": today, "받은 날": days, INPUTS: inputs}
    write_mark(making, MARK, record)
    replace_folder(making, target, MARK)
    print(f"승인할 표 {len(reviews)}개: {os.path.join(target, REVIEW_FILE)}")


# ── ② 승인한 표만 반영 ──
def approved_tables(base: str, review: str, days: dict[str, str]) -> dict[Table, int]:
    """{승인한 표: 달라진 줄 수}. 승인한 뒤 지금 결과가 바뀌었으면 번호가 맞지 않아 멈춘다"""
    waiting, chosen = approved_numbers(review), {}
    for table in TABLES:
        changes = table_changes(table, base, review) if table.file in days else {}
        number = table_number(table, changes)
        if changes and number in waiting:
            waiting.remove(number)
            chosen[table] = len(changes)
    check_all_found(waiting)
    return chosen


def last_month_note(note: str, last: str) -> str:
    """출처 메모의 '마지막 달 …'을 새 끝 달로 바꾼다"""
    kept = [part for part in note.split(" / ") if not part.startswith("마지막 달 ")]
    return " / ".join([*kept, last_month_text(last)])


def apply_approved(folders: dict[str, str], review: str, target: str) -> None:
    base, making = folders["OUT"], target + MAKING
    days = read_mark(review, MARK)["받은 날"]
    chosen = approved_tables(base, review, days)
    if not chosen:
        print(f"승인한 표가 없어 만들지 않았습니다. {REVIEW_FILE}의 승인 칸에 O를 적으세요")
        return
    start_result(base, making, MARK)
    changed, environment = [table.file for table in chosen], dict(os.environ)
    for name in changed:
        copy_file(os.path.join(review, name), os.path.join(making, name))
    if EXPORT in chosen:
        # 검사가 수출 실적을 원본과 대조하므로 새 원본을 함께 넘긴다.
        # 출처표의 관세청 줄은 기초화장품 자료의 것이라 이 표를 승인했을 때만 고친다
        environment = step_environment(os.path.join(review, NEW_RAW), EXPORT)
        last = environment[CUSTOMS_LAST_VARIABLE]
        day = days[EXPORT.file]
        update_source(
            making, CUSTOMS_DIR, day, lambda row: last_month_note(row["check_note"], last)
        )
        changed.append(SOURCES)
    verify(folders, making, changed, environment)
    counts = {table.title: count for table, count in chosen.items()}
    write_mark(making, MARK, {"끝남": True, "만든 날": today, "반영한 줄": counts})
    replace_folder(making, target, MARK)
    print("반영한 줄: " + " · ".join(f"{title} {count}" for title, count in counts.items()))
    print(f"만든 폴더: {target}\n검사를 통과했습니다. DB에는 넣지 않았습니다")


def main() -> None:
    places = (REVIEW_DIR, RESULT_DIR, MARK)
    run_command(
        "새로 받은 관세청 자료로 수출 표를 만들어 견주기", places, make_review, apply_approved
    )


if __name__ == "__main__":
    main()
