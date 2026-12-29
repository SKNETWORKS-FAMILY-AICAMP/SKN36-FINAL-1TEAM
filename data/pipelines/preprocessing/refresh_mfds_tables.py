"""새로 받은 식약처 자료로 규제·제조사 표를 다시 만들어 지금 표와 견준다. DB에는 접속하지 않는다.

  python -X utf8 refresh_mfds_tables.py --data-dir <데이터 폴더>           ① 확인할 목록 만들기
  python -X utf8 refresh_mfds_tables.py --data-dir <데이터 폴더> --apply   ② 승인한 줄만 반영

① 전처리데이터_식약처확인/  새 자료로 만든 표와 승인할_변경.csv. 사람이 '승인' 칸에 O를 적는다
② 전처리데이터_식약처반영/  지금 결과에 승인한 줄만 바꿔 넣고 검사까지 마친 표 전체

규칙
  - 원본데이터와 지금 결과 폴더(전처리데이터)는 읽기만 한다
  - 달라진 줄을 한 줄씩 승인한다. '영향' 칸에 규제 판정이 바뀌는 줄인지 적는다
  - ①을 다시 돌려도 내용이 같은 변경에 적은 승인은 남는다. 자료·표·코드가 모두 같으면 건너뛴다
  - 화장품 원료 정보는 성분 번호와 효능·근거·별칭 표에 이어져 있어 반영하지 않고 알리기만 한다
"""

import os
from dataclasses import dataclass

from _approval_marks import MARK as MARK_COLUMN
from _common import HERE, NEW_RAW_VARIABLE, rd, today, write
from _made_folder import MAKING, read_mark, replace_folder, write_mark
from _refresh import (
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
from _snapshots import Row, finished_runs
from apply_regulation_fixes import recount
from collect_mfds import BY_COUNTRY, CGMP, MAKERS, MATERIALS, RESTRICTED, RUNS
from collect_mfds import SOURCES as RECEIVED

REVIEW_DIR, RESULT_DIR = "전처리데이터_식약처확인", "전처리데이터_식약처반영"
MARK = "식약처표_만든기록.json"
REVIEW_COLUMNS = [MARK_COLUMN, "표", "구분", "대상", "바뀐_내용", "영향", NUMBER]
COUNTRIES = "countries.csv"
MFDS_SOURCE = "식약처 공공데이터 OpenAPI"
EXTRA_DIR = "추가수집_2026-12-24"  # 05 뒤에 붙이는 규제 추가분(데이터 폴더 아래)
# 규제 판정에 쓰는 칸. 이 칸이 그대로면 설명만 바뀐 것이다
JUDGED = (
    *("ingredient_id", "jurisdiction_code", "list_type", "status", "product_scope"),
    *("max_conc_pct", "leave_on_max_pct", "rinse_off_max_pct", "basis_factor"),
)


@dataclass(frozen=True)
class Table:
    """다시 만들 표 하나. raw 중 하나라도 새로 받았으면 steps를 차례로 돌린다"""

    file: str
    title: str
    key: str
    names: tuple[str, ...]  # 승인 목록에서 무엇인지 알아보는 열
    raw: tuple[str, ...]
    steps: tuple[str, ...]


ADDITIONS = "apply_regulation_additions.py"
REGULATIONS = Table(
    "regulations.csv",
    "규제",
    key="reg_id",
    names=("jurisdiction_code", "raw_name"),
    raw=(RESTRICTED, BY_COUNTRY),
    steps=(
        "05_regulations.py",
        ADDITIONS,
        "apply_regulation_fixes.py",
        "apply_regulation_links.py",
    ),
)
MANUFACTURERS = Table(
    "manufacturers.csv",
    "제조사",
    key="name",
    names=("name",),
    raw=(MAKERS, CGMP),
    steps=("09_manufacturers.py",),
)
TABLES = (REGULATIONS, MANUFACTURERS)
# 국내 금지 성분이 달라지면 효능 등급도 달라질 수 있어 규제를 반영한 뒤 다시 돌린다
AFTER_REGULATIONS = ("13_paper_effects.py", "22_related_ingredients.py")


# ── 새로 받은 원본과 전처리 단계 ──
def received_files(raw_dir: str) -> dict[str, str]:
    """{파일 이름: 가장 나중에 받은 파일}. 자동 수집은 바뀐 자료만 파일로 남긴다"""
    names = {source.dataset.file for source in RECEIVED}
    return {
        name: os.path.join(folder, name)
        for folder in finished_runs(os.path.join(raw_dir, RUNS))
        for name in names.intersection(os.listdir(folder))
    }


def received_day(path: str) -> str:
    return os.path.basename(os.path.dirname(path))


def step_options(script: str, base_dir: str) -> list[str]:
    """규제 추가분은 README '실행'과 같은 순서로 붙인다"""
    if script != ADDITIONS:
        return []
    extra = os.path.join(base_dir, EXTRA_DIR)
    pairs = (
        (os.path.join(extra, "13개국규제"), "sources_추가분.csv", "regulations_추가분.csv"),
        (
            os.path.join(extra, "미국규제"),
            "sources_추가분_연방.csv",
            "regulations_추가분_연방.csv",
        ),
        (HERE, "regulation_added_sources.csv", "regulation_added.csv"),
    )
    options = []
    for folder, *names in pairs:
        options += ["--addition", *(os.path.join(folder, name) for name in names)]
    return options


# ── 달라진 줄 ──
def content(table: Table, before: Row | None, after: Row | None) -> str:
    if before and after:
        columns = [column for column in after if before[column] != after[column]]
        texts = [f"{c}: {before[c] or '(빈칸)'} → {after[c] or '(빈칸)'}" for c in columns]
    else:
        known = (table.key, *table.names)
        row = after or before
        texts = [f"{c}: {value}" for c, value in row.items() if value and c not in known]
    return " | ".join(texts)


def effect_of(table: Table, before: Row | None, after: Row | None) -> str:
    """승인하기 전에 무엇을 볼지"""
    if table is not REGULATIONS:
        return "값이 바뀜"
    if before and after:
        judged = any(before[column] != after[column] for column in JUDGED)
        return "규제 판정이 바뀜 · 원문 확인" if judged else "설명만 바뀜"
    row = after or before
    linked = "성분에 이어진 줄" if row["ingredient_id"] else "성분에 이어지지 않은 줄"
    return f"규제가 {'생김' if after else '없어짐'} · {linked} · 원문 확인"


def review_rows(table: Table, changes: Changes) -> list[Row]:
    rows = []
    for key, (before, after) in changes.items():
        names = " / ".join((after or before)[name] for name in table.names)
        row = {"표": table.title, "구분": kind_of(before, after), "대상": names}
        row |= {"바뀐_내용": content(table, before, after)}
        row |= {"영향": effect_of(table, before, after)}
        rows.append({**row, NUMBER: change_number(table.file, key, before, after)})
    return rows


def merged(old: dict[tuple, Row], changes: Changes) -> list[Row]:
    """지금 표에 승인한 변경만 넣는다. 줄 순서는 그대로 두고 새 줄은 뒤에 붙인다"""
    after = {**old, **{key: new for key, (_, new) in changes.items()}}
    return [row for row in after.values() if row is not None]


# ── ① 확인할 목록 ──
def make_review(folders: dict[str, str], target: str) -> None:
    received = received_files(folders["RAW"])
    if MATERIALS in received:
        day = received_day(received[MATERIALS])
        print(f"화장품 원료 정보가 바뀌었습니다({day}). 반영하지 않으니 바뀐_내용.csv를 보세요")
    tables = [table for table in TABLES if received.keys() & set(table.raw)]
    if not tables:
        print("새로 받아 달라진 규제·제조사 자료가 없어 만들지 않았습니다")
        return
    base, making = folders["OUT"], target + MAKING
    inputs = inputs_number(base, received.values())
    if is_same_review(target, MARK, inputs):
        return
    start_review(base, making, MARK)
    new_raw = os.path.join(making, NEW_RAW)
    folder_of = {source.dataset.file: source.dataset.original for source in RECEIVED}
    environment = {**os.environ, NEW_RAW_VARIABLE: new_raw}
    marks, reviews, days = read_marks(target), [], {}
    for table in tables:
        files = {name: received[name] for name in table.raw if name in received}
        for name, path in files.items():
            copy_file(path, os.path.join(new_raw, folder_of[name], name))
        days[table.file] = max(map(received_day, files.values()))
        for script in table.steps:
            options = step_options(script, folders["BASE"])
            run_step(script, [folders["BASE"], making], options, environment)
        old, new = (read_table(folder, table.file, (table.key,)) for folder in (base, making))
        rows = review_rows(table, differences(old, new))
        reviews += [{MARK_COLUMN: marks.get(row[NUMBER], ""), **row} for row in rows]
        print(f"{table.title}: 달라진 줄 {len(rows)}")
    write(os.path.join(making, REVIEW_FILE), reviews, REVIEW_COLUMNS, bom=True)
    record = {"끝남": True, "만든 날": today, "받은 날": days, INPUTS: inputs}
    write_mark(making, MARK, record)
    replace_folder(making, target, MARK)
    print(f"승인할 변경 {len(reviews)}개: {os.path.join(target, REVIEW_FILE)}")


# ── ② 승인한 줄만 반영 ──
def update_countries(folder: str, old: list[Row], new: list[Row]) -> bool:
    """국가표 문구에 적힌 규제 건수를 다시 센다. 바뀐 나라가 있었는지 돌려준다"""
    path = os.path.join(folder, COUNTRIES)
    rows = rd(path)
    changed = recount(rows, old, new)
    if changed:
        write(path, rows, list(rows[0]))
    return changed


def apply_approved(folders: dict[str, str], review: str, target: str) -> None:
    base, making = folders["OUT"], target + MAKING
    days = read_mark(review, MARK)["받은 날"]
    waiting, chosen = approved_numbers(review), {}
    for table in TABLES:
        if table.file not in days:
            continue
        old, new = (read_table(folder, table.file, (table.key,)) for folder in (base, review))
        numbers = {
            key: change_number(table.file, key, *pair)
            for key, pair in differences(old, new).items()
        }
        picked = {key: (old.get(key), new.get(key)) for key, n in numbers.items() if n in waiting}
        waiting -= {numbers[key] for key in picked}
        if picked:
            chosen[table] = (old, picked)
    check_all_found(waiting)
    if not chosen:
        print(f"승인한 줄이 없어 만들지 않았습니다. {REVIEW_FILE}의 승인 칸에 O를 적으세요")
        return

    start_result(base, making, MARK)
    changed = [SOURCES]
    for table, (old, picked) in chosen.items():
        before, after = list(old.values()), merged(old, picked)
        write(os.path.join(making, table.file), after, list(before[0]))
        changed.append(table.file)
        if table is REGULATIONS and update_countries(making, before, after):
            changed.append(COUNTRIES)
    day = max(days[table.file] for table in chosen)
    update_source(
        making, MFDS_SOURCE, day, lambda row: row["check_note"].replace(row["checked_at"], day)
    )
    environment = dict(os.environ)
    for script in AFTER_REGULATIONS if REGULATIONS in chosen else ():
        run_step(script, [folders["BASE"], making], [], environment)
    verify(folders, making, changed, environment)
    counts = {table.title: len(picked) for table, (_, picked) in chosen.items()}
    write_mark(making, MARK, {"끝남": True, "만든 날": today, "반영한 줄": counts})
    replace_folder(making, target, MARK)
    print("반영한 줄: " + " · ".join(f"{title} {count}" for title, count in counts.items()))
    print(f"만든 폴더: {target}\n검사를 통과했습니다. DB에는 넣지 않았습니다")


def main() -> None:
    places = (REVIEW_DIR, RESULT_DIR, MARK)
    run_command(
        "새로 받은 식약처 자료로 규제·제조사 표를 만들어 견주기",
        places,
        make_review,
        apply_approved,
    )


if __name__ == "__main__":
    main()
