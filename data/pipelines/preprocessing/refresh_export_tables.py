"""새로 받은 관세청 자료로 수출 표를 다시 만들어 지금 표와 견준다. DB에는 접속하지 않는다.

  python -X utf8 refresh_export_tables.py --data-dir <데이터 폴더>           ① 확인할 목록 만들기
  python -X utf8 refresh_export_tables.py --data-dir <데이터 폴더> --apply   ② 승인한 표만 반영

① 전처리데이터_수출확인/  새 자료로 만든 표와 승인할_변경.csv. 사람이 '승인' 칸에 O를 적는다
② 전처리데이터_수출반영/  지금 결과에 승인한 수출 표만 바꿔 넣고 검사까지 마친 표 전체

규칙
  - 원본데이터와 지금 결과 폴더(전처리데이터)는 읽기만 한다
  - 달마다 14개국이 모두 있어야 하므로 표 하나를 통째로 승인한다. 줄마다의 값은 달라진_줄.csv에 있다
  - ①을 다시 돌려도 내용이 같은 변경에 적은 승인은 남는다
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass

from _common import (
    EXPORT_HS,
    HERE,
    CheckError,
    customs_file,
    paths,
    rd,
    require,
    today,
    write,
)
from _made_folder import MAKING, is_ours, read_mark, remove_made, replace_folder, write_mark
from _new_papers import APPROVED, REJECTED, read_review
from _snapshots import ADDED, CHANGED, KINDS, REMOVED, finished_runs
from collect_customs import CLEANSER_HS, FOLDER, PERIOD, RUNS

Row = dict[str, str]
Changes = dict[tuple, tuple[Row | None, Row | None]]
REVIEW_DIR, RESULT_DIR = "전처리데이터_수출확인", "전처리데이터_수출반영"
MARK = "수출표_만든기록.json"
REVIEW_FILE, DETAIL_FILE = "승인할_변경.csv", "달라진_줄.csv"
REVIEW_COLUMNS = ["승인", "표", "파일", "바뀐_내용", "번호"]
DETAIL_COLUMNS = ["표", "구분", "나라", "지표", "달", "전", "후"]
NEW_RAW = "_새원본"
RECORD_NAME = os.path.join("_기록", "전처리_기록.csv")
NEO4J_DIR = "Neo4j용"
SOURCES, CUSTOMS_SOURCE = "sources.csv", "관세청"
KEYS = ("country_code", "metric", "dimension", "period")
YEAR_END = 12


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
    return {
        name: os.path.join(folder, name)
        for folder in finished_runs(os.path.join(raw_dir, RUNS))
        for name in os.listdir(folder)
        if name.startswith(f"customs_{table.hs}_")
    }


def step_environment(new_raw: str, table: Table) -> dict[str, str]:
    """전처리 단계가 새 원본과 그 끝 달을 쓰게 하는 설정"""
    path = os.path.join(new_raw, FOLDER, customs_file(table.hs, "14countries"))
    last = max(row[PERIOD] for row in rd(path))
    return {**os.environ, "FITCH_NEW_RAW": new_raw, "FITCH_CUSTOMS_LAST": last}


def run_step(script: str, folders: list[str], options: list[str], environment: dict) -> None:
    print(f"  {script}", flush=True)
    data_dir, out_dir = folders
    command = [sys.executable, "-X", "utf8", os.path.join(HERE, script)]
    command += ["--data-dir", data_dir, "--out-dir", out_dir, *options]
    done = subprocess.run(
        command, env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if done.returncode:
        lines = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise SystemExit(f"{script}에서 멈췄습니다: {lines[-1] if lines else '이유 없음'}")


def copy_files(source: str, target: str, names: list[str]) -> None:
    for name in names:
        path = os.path.join(target, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copyfile(os.path.join(source, name), path)


def csv_names(folder: str, inside: str = "") -> list[str]:
    names = os.listdir(os.path.join(folder, inside))
    return [os.path.join(inside, name) for name in names if name.endswith(".csv")]


def start_folder(base: str, making: str, names: list[str]) -> None:
    remove_made(making, MARK)
    os.makedirs(making)
    write_mark(making, MARK, {"끝남": False})
    copy_files(base, making, names)


# ── 달라진 줄 ──
def read_table(folder: str, table: Table) -> dict[tuple, Row]:
    rows = rd(os.path.join(folder, table.file))
    found = {tuple(row[key] for key in KEYS): row for row in rows}
    require(len(found) == len(rows), f"{table.file}: 같은 나라·지표·달이 두 번 있습니다")
    return found


def table_changes(table: Table, base: str, folder: str) -> Changes:
    """{(나라, 지표, 품목, 달): (전, 후)}. 없는 쪽은 None"""
    old, new = read_table(base, table), read_table(folder, table)
    pairs = {key: (old.get(key), new.get(key)) for key in dict.fromkeys([*old, *new])}
    return {key: pair for key, pair in pairs.items() if pair[0] != pair[1]}


def kind_of(before: Row | None, after: Row | None) -> str:
    if before is None:
        return ADDED
    return REMOVED if after is None else CHANGED


def change_number(table: Table, changes: Changes) -> str:
    """내용이 같으면 같은 번호. 승인한 내용이 그대로인지 알아본다"""
    text = json.dumps([table.file, sorted(changes.items(), key=lambda item: item[0])])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def review_row(table: Table, changes: Changes) -> Row:
    kinds = Counter(kind_of(*pair) for pair in changes.values())
    months = sorted({after["period"] for before, after in changes.values() if before is None})
    texts = [f"{kind} {kinds[kind]}줄" for kind in KINDS if kinds[kind]]
    texts += [f"새 달: {', '.join(months)}"] if months else []
    row = {"표": table.title, "파일": table.file, "바뀐_내용": " · ".join(texts)}
    return {**row, "번호": change_number(table, changes)}


def detail_rows(table: Table, changes: Changes) -> list[Row]:
    rows = []
    for (country, metric, _, month), (before, after) in changes.items():
        values = {
            side: row["value"] if row else "" for side, row in (("전", before), ("후", after))
        }
        row = {"표": table.title, "구분": kind_of(before, after), "나라": country, "지표": metric}
        rows.append({**row, "달": month, **values})
    return rows


def read_marks(folder: str) -> dict[str, str]:
    """{번호: 승인 칸}. O·X·빈칸이 아니면 멈춘다"""
    path, found = os.path.join(folder, REVIEW_FILE), {}
    for number, row in enumerate(read_review(path) if os.path.isfile(path) else [], 2):
        mark = (row.get("승인") or "").strip().upper()
        require(
            mark in (*APPROVED, *REJECTED), f"{number}번째 줄의 승인 칸은 O나 X만 씁니다: {mark}"
        )
        found[row["번호"]] = mark
    return found


# ── ① 확인할 목록 ──
def make_review(folders: dict[str, str], target: str) -> None:
    received = {table: received_files(folders["RAW"], table) for table in TABLES}
    received = {table: files for table, files in received.items() if files}
    if not received:
        print("새로 받아 달라진 수출 자료가 없어 만들지 않았습니다")
        return
    base, making = folders["OUT"], target + MAKING
    start_folder(base, making, [*csv_names(base), *csv_names(base, "_기록")])
    new_raw = os.path.join(making, NEW_RAW)
    os.makedirs(os.path.join(new_raw, FOLDER))
    marks, reviews, details, days = read_marks(target), [], [], {}
    for table, files in received.items():
        for name, path in files.items():
            shutil.copyfile(path, os.path.join(new_raw, FOLDER, name))
        places = [folders["BASE"], making]
        run_step(table.script, places, [], step_environment(new_raw, table))
        changes = table_changes(table, base, making)
        days[table.file] = max(os.path.basename(os.path.dirname(path)) for path in files.values())
        print(f"{table.title}: 달라진 줄 {len(changes)}")
        if changes:
            row = review_row(table, changes)
            reviews.append({"승인": marks.get(row["번호"], ""), **row})
            details += detail_rows(table, changes)
    write(os.path.join(making, REVIEW_FILE), reviews, REVIEW_COLUMNS, bom=True)
    write(os.path.join(making, DETAIL_FILE), details, DETAIL_COLUMNS, bom=True)
    write_mark(making, MARK, {"끝남": True, "만든 날": today, "받은 날": days})
    replace_folder(making, target, MARK)
    print(f"승인할 표 {len(reviews)}개: {os.path.join(target, REVIEW_FILE)}")


# ── ② 승인한 표만 반영 ──
def approved_tables(base: str, review: str, days: dict[str, str]) -> dict[Table, int]:
    """{승인한 표: 달라진 줄 수}. 승인한 뒤 지금 결과가 바뀌었으면 번호가 맞지 않아 멈춘다"""
    waiting = {number for number, mark in read_marks(review).items() if mark in APPROVED}
    chosen = {}
    for table in TABLES:
        changes = table_changes(table, base, review) if table.file in days else {}
        number = change_number(table, changes)
        if changes and number in waiting:
            waiting.remove(number)
            chosen[table] = len(changes)
    require(not waiting, "승인한 뒤 지금 결과가 바뀌었습니다. --apply 없이 다시 돌려 확인하세요")
    return chosen


def last_month_note(note: str, last: str) -> str:
    """출처 메모의 '마지막 달 …'을 새 끝 달로 바꾼다"""
    year, month = last.split("-")
    text = f"마지막 달 {last}"
    if int(month) != YEAR_END:
        text += f" · {year}년은 {int(month)}개월치라 연 합계를 다른 해와 비교 금지"
    kept = [part for part in note.split(" / ") if not part.startswith("마지막 달 ")]
    return " / ".join([*kept, text])


def update_source(folder: str, day: str, last: str) -> None:
    """출처표의 관세청 줄은 기초화장품 자료의 것이다. 그 표를 승인했을 때만 부른다"""
    path = os.path.join(folder, SOURCES)
    rows = rd(path)
    found = [row for row in rows if row["name"].startswith(CUSTOMS_SOURCE)]
    require(len(found) == 1, "출처표에서 관세청 줄을 하나로 찾지 못했습니다")
    found[0]["checked_at"] = day
    found[0]["check_note"] = last_month_note(found[0]["check_note"], last)
    write(path, rows, list(rows[0]))


def apply_approved(folders: dict[str, str], review: str, target: str) -> None:
    require(is_ours(review, MARK), "확인할 목록이 없습니다. --apply 없이 먼저 돌리세요")
    base, making = folders["OUT"], target + MAKING
    days = read_mark(review, MARK)["받은 날"]
    chosen = approved_tables(base, review, days)
    if not chosen:
        print(f"승인한 표가 없어 만들지 않았습니다. {REVIEW_FILE}의 승인 칸에 O를 적으세요")
        return
    start_folder(base, making, [*csv_names(base), *csv_names(base, NEO4J_DIR), RECORD_NAME])
    copy_files(review, making, [table.file for table in chosen])
    changed, environment = [table.file for table in chosen], dict(os.environ)
    if EXPORT in chosen:
        # 검사가 수출 실적을 원본과 대조하므로 새 원본을 함께 넘긴다
        environment = step_environment(os.path.join(review, NEW_RAW), EXPORT)
        update_source(making, days[EXPORT.file], environment["FITCH_CUSTOMS_LAST"])
        changed.append(SOURCES)
    checks = ["--base-dir", base, "--changed", ",".join(changed)]
    run_step("verify_outputs.py", [folders["BASE"], making], checks, environment)
    counts = {table.title: count for table, count in chosen.items()}
    write_mark(making, MARK, {"끝남": True, "만든 날": today, "반영한 줄": counts})
    replace_folder(making, target, MARK)
    print("반영한 줄: " + " · ".join(f"{title} {count}" for title, count in counts.items()))
    print(f"만든 폴더: {target}\n검사를 통과했습니다. DB에는 넣지 않았습니다")


def check_places(base: str, *targets: str) -> None:
    require(not is_ours(base, MARK), "--out-dir에는 지금 결과 폴더(전처리데이터)를 주세요")
    for target in targets:
        free = not os.path.exists(target) or is_ours(target, MARK)
        require(free, f"이 코드가 만든 폴더가 아니라 바꾸지 않습니다: {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description="새로 받은 관세청 자료로 수출 표를 만들어 견주기")
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="지금 결과 폴더(또는 FITCH_OUT_DIR). 읽기만 한다")
    parser.add_argument("--apply", action="store_true", help="승인한 표만 바꾼 폴더를 만든다")
    args = parser.parse_args()
    folders = paths()
    review, target = (os.path.join(folders["BASE"], name) for name in (REVIEW_DIR, RESULT_DIR))
    try:
        check_places(folders["OUT"], review, target)
        if args.apply:
            apply_approved(folders, review, target)
        else:
            make_review(folders, review)
    except CheckError as error:  # 사람이 고칠 곳이라 오류 위치 대신 안내만 보여 준다
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
