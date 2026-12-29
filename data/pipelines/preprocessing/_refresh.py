"""새로 받은 자료로 표를 다시 만들어 견주고, 승인한 것만 반영할 때 함께 쓰는 함수

refresh_export_tables.py(관세청)와 refresh_mfds_tables.py(식약처)가 쓴다.
① 확인 폴더에 새 표와 승인할_변경.csv를 만든다 → 사람이 '승인' 칸에 O를 적는다
② 반영 폴더에 지금 결과를 복사하고 승인한 것만 바꾼다
원본데이터와 지금 결과 폴더(전처리데이터)는 읽기만 한다.
"""

import argparse
import hashlib
import json
import os
import shutil
from collections.abc import Callable, Iterable

from _approval_marks import APPROVED, REJECTED, mark_of, read_review
from _common import (
    HERE,
    LOG_DIR,
    NEO4J_DIR,
    RECORD_NAME,
    CheckError,
    paths,
    rd,
    require,
    write,
)
from _made_folder import is_ours, read_mark, remove_made, write_mark
from _run_script import run_quietly, script_command
from _snapshots import ADDED, CHANGED, REMOVED, Row

Changes = dict[tuple, tuple[Row | None, Row | None]]
REVIEW_FILE, DETAIL_FILE = "승인할_변경.csv", "달라진_줄.csv"
NUMBER = "번호"
NEW_RAW = "_새원본"
INPUTS = "입력_번호"
SOURCES = "sources.csv"


# ── 폴더와 전처리 단계 ──
def run_step(
    script: str, folders: list[str], options: Iterable[str], environment: dict[str, str]
) -> None:
    """folders: [데이터 폴더, 결과 폴더]. 실패하면 마지막 오류 줄만 보이고 멈춘다"""
    print(f"  {script}", flush=True)
    ok, text = run_quietly(script_command(script, *folders, options), environment)
    if not ok:
        raise SystemExit(f"{script}에서 멈췄습니다: {text}")


def copy_file(source: str, target: str) -> None:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copyfile(source, target)


def csv_names(folder: str, inside: str = "") -> list[str]:
    names = os.listdir(os.path.join(folder, inside))
    return [os.path.join(inside, name) for name in names if name.endswith(".csv")]


def _start(base: str, making: str, mark: str, names: list[str]) -> None:
    remove_made(making, mark)
    os.makedirs(making)
    write_mark(making, mark, {"끝남": False})
    for name in names:
        copy_file(os.path.join(base, name), os.path.join(making, name))


def inputs_number(base: str, received: Iterable[str]) -> str:
    """받은 파일, 지금 표, 전처리 코드가 모두 같으면 같은 번호. 하나라도 바뀌면 달라진다"""
    code = [name for name in os.listdir(HERE) if name.endswith((".py", ".csv"))]
    files = [os.path.join(HERE, name) for name in code]
    files += [os.path.join(base, name) for name in csv_names(base)]
    digest = hashlib.sha256("\n".join(sorted(received)).encode("utf-8"))
    for path in sorted(files):
        with open(path, "rb") as f:
            digest.update(hashlib.file_digest(f, "sha256").digest())
    return digest.hexdigest()[:12]


def is_same_review(target: str, mark: str, inputs: str) -> bool:
    """지난번에 같은 입력으로 만든 목록이 있는지. 같으면 몇 분 걸리는 단계를 다시 돌리지 않는다"""
    listed = os.path.isfile(os.path.join(target, REVIEW_FILE))
    same = listed and is_ours(target, mark) and read_mark(target, mark).get(INPUTS) == inputs
    if same:
        print(f"지난번과 같은 자료라 목록을 다시 만들지 않았습니다: {target}")
    return same


def start_review(base: str, making: str, mark: str) -> None:
    """확인 폴더. 전처리 단계가 지난 기록도 읽으므로 기록 폴더까지 복사한다"""
    _start(base, making, mark, [*csv_names(base), *csv_names(base, LOG_DIR)])


def start_result(base: str, making: str, mark: str) -> None:
    """반영 폴더. DB에 넣을 표와 처리 기록을 복사한다"""
    _start(base, making, mark, [*csv_names(base), *csv_names(base, NEO4J_DIR), RECORD_NAME])


def verify(folders: dict[str, str], making: str, changed: list[str], environment: dict) -> None:
    options = ["--base-dir", folders["OUT"], "--changed", ",".join(changed)]
    run_step("verify_outputs.py", [folders["BASE"], making], options, environment)


# ── 달라진 줄 ──
def read_table(folder: str, file: str, keys: tuple[str, ...]) -> dict[tuple, Row]:
    rows = rd(os.path.join(folder, file))
    found = {tuple(row[key] for key in keys): row for row in rows}
    require(len(found) == len(rows), f"{file}: {', '.join(keys)}가 같은 줄이 둘 이상입니다")
    return found


def differences(old: dict[tuple, Row], new: dict[tuple, Row]) -> Changes:
    """{열쇠: (전, 후)}. 없는 쪽은 None"""
    pairs = {key: (old.get(key), new.get(key)) for key in dict.fromkeys([*old, *new])}
    return {key: pair for key, pair in pairs.items() if pair[0] != pair[1]}


def kind_of(before: Row | None, after: Row | None) -> str:
    if before is None:
        return ADDED
    return REMOVED if after is None else CHANGED


def change_number(*content: object) -> str:
    """내용이 같으면 같은 번호. 승인한 내용이 그대로인지 알아본다"""
    text = json.dumps(content, ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# ── 승인 칸 ──
def read_marks(folder: str) -> dict[str, str]:
    """{번호: 승인 칸}. O·X·빈칸이 아니면 멈춘다"""
    path, found = os.path.join(folder, REVIEW_FILE), {}
    for line, row in enumerate(read_review(path) if os.path.isfile(path) else [], 2):
        mark = mark_of(row)
        allowed = mark in (*APPROVED, *REJECTED)
        require(allowed, f"{line}번째 줄의 승인 칸은 O나 X만 씁니다: {mark}")
        found[row[NUMBER]] = mark
    return found


def approved_numbers(folder: str) -> set[str]:
    return {number for number, mark in read_marks(folder).items() if mark in APPROVED}


def check_all_found(left: set[str]) -> None:
    require(not left, "승인한 뒤 지금 결과가 바뀌었습니다. --apply 없이 다시 돌려 확인하세요")


# ── 출처표 ──
def update_source(folder: str, name: str, day: str, note: Callable[[Row], str]) -> None:
    """이름이 name으로 시작하는 출처의 확인한 날과 메모를 바꾼다. note: 바꾸기 전 줄 → 새 메모"""
    path = os.path.join(folder, SOURCES)
    rows = rd(path)
    found = [row for row in rows if row["name"].startswith(name)]
    require(len(found) == 1, f"출처표에서 '{name}' 줄을 하나로 찾지 못했습니다")
    found[0].update(check_note=note(found[0]), checked_at=day)
    write(path, rows, list(rows[0]))


# ── 실행 ──
def check_places(mark: str, base: str, *targets: str) -> None:
    require(not is_ours(base, mark), "--out-dir에는 지금 결과 폴더(전처리데이터)를 주세요")
    for target in targets:
        free = not os.path.exists(target) or is_ours(target, mark)
        require(free, f"이 코드가 만든 폴더가 아니라 바꾸지 않습니다: {target}")


def run_command(
    description: str,
    places: tuple[str, str, str],
    make_review: Callable[[dict[str, str], str], None],
    apply_approved: Callable[[dict[str, str], str, str], None],
) -> None:
    """두 코드의 명령줄. places: (확인 폴더, 반영 폴더, 기록 파일)의 이름"""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--data-dir", help="원본데이터가 들어 있는 폴더(또는 FITCH_DATA_DIR)")
    parser.add_argument("--out-dir", help="지금 결과 폴더(또는 FITCH_OUT_DIR). 읽기만 한다")
    parser.add_argument("--apply", action="store_true", help="승인한 것만 바꾼 폴더를 만든다")
    args = parser.parse_args()
    folders = paths()
    review_dir, result_dir, mark = places
    review, target = (os.path.join(folders["BASE"], name) for name in (review_dir, result_dir))
    try:
        check_places(mark, folders["OUT"], review, target)
        if args.apply:
            require(is_ours(review, mark), "확인할 목록이 없습니다. --apply 없이 먼저 돌리세요")
            apply_approved(folders, review, target)
        else:
            make_review(folders, review)
    except CheckError as error:  # 사람이 고칠 곳이라 오류 위치 대신 안내만 보여 준다
        raise SystemExit(str(error)) from None
