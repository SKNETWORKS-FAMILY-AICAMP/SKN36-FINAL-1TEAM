"""자동 수집이 함께 쓰는 함수: 실행 폴더, 지난번 파일 찾기, 바뀐 줄 비교, 기록

실행일마다 폴더를 하나 만든다. 바뀐 자료만 파일로 남기고 바뀌지 않은 자료는 기록에만 적는다.
원본데이터의 기존 파일, 정리 폴더, DB는 고치지 않는다.
"""

import json
import os
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from _common import rd, require, today, write

RECORD_FILE = "실행기록.json"  # 끝까지 마친 실행에만 있다
CHANGES_FILE = "바뀐_내용.csv"
CHANGE_COLUMNS = ["자료", "구분", "항목", "바뀐_내용"]
ADDED, REMOVED, CHANGED = "추가", "삭제", "변경"
KINDS = (ADDED, REMOVED, CHANGED)
RETRIEVED = "retrieved"  # 받은 날을 적은 열. 견줄 때 뺀다
MIN_KEPT_SHARE = 0.9  # 이보다 많이 줄면 서버 문제일 수 있어 저장하지 않는다
TEXT_LENGTH = 300
CONTEXT_LENGTH = 30

Row = dict[str, str]


@dataclass(frozen=True)
class Dataset:
    """비교할 자료 하나. keys는 같은 항목인지 알아보는 열, names는 함께 보여 줄 열"""

    name: str
    file: str
    original: str  # 처음 모은 파일의 폴더(원본데이터 기준)
    keys: tuple[str, ...]
    names: tuple[str, ...] = ()
    labels: dict[str, str] = field(default_factory=dict)  # {열: 보고서에 쓸 이름}

    @property
    def shown(self) -> tuple[str, ...]:
        return (*self.keys, *self.names)

    def label(self, column: str) -> str:
        return self.labels.get(column, column)


def finished_runs(runs_dir: str) -> list[str]:
    """끝까지 마친 실행 폴더, 오래된 순서"""
    if not os.path.isdir(runs_dir):
        return []
    folders = [os.path.join(runs_dir, name) for name in sorted(os.listdir(runs_dir))]
    return [folder for folder in folders if os.path.isfile(os.path.join(folder, RECORD_FILE))]


def read_previous(raw_dir: str, runs_dir: str, dataset: Dataset, optional: bool = False) -> list:
    """가장 최근에 저장한 파일의 줄. 자동 수집에서 바뀐 적이 없으면 처음 모은 파일

    optional이면 지난 파일이 없을 때 빈 목록(새해 자료처럼 처음 받는 것)
    """
    for folder in reversed(finished_runs(runs_dir)):
        path = os.path.join(folder, dataset.file)
        if os.path.isfile(path):
            return rd(path)
    path = os.path.join(raw_dir, dataset.original, dataset.file)
    if optional and not os.path.isfile(path):
        return []
    require(os.path.isfile(path), f"비교할 지난 파일이 없습니다: {path}")
    return rd(path)


def _counts(rows: list[Row], columns: list[str]) -> Counter:
    return Counter(tuple((row[column] or "").strip() for column in columns) for row in rows)


def _shorten(text: str, start: int = 0) -> str:
    """긴 글은 start 근처만 보인다. 전체 글은 저장한 자료 파일에 있다"""
    begin = max(0, start - CONTEXT_LENGTH) if len(text) > TEXT_LENGTH else 0
    part = " ".join(text[begin : begin + TEXT_LENGTH].split())
    return ("…" if begin else "") + part + ("…" if begin + TEXT_LENGTH < len(text) else "")


def _difference(before: str, after: str) -> str:
    start = len(os.path.commonprefix([before, after]))
    return f"{_shorten(before, start) or '(빈칸)'} → {_shorten(after, start) or '(빈칸)'}"


def compare(dataset: Dataset, old: list[Row], new: list[Row]) -> list[Row]:
    """지난번과 달라진 줄. 줄 순서가 바뀐 것은 세지 않고, 완전히 같은 줄은 개수까지 본다"""
    require(new, f"{dataset.name}: 받은 줄이 없습니다")
    columns = [column for column in (old or new)[0] if column != RETRIEVED]
    lost = [column for column in columns if column not in new[0]]
    require(not lost, f"{dataset.name}: 사라진 열이 있습니다 {lost}")
    before, after = _counts(old, columns), _counts(new, columns)

    positions = [columns.index(key) for key in dataset.keys]
    groups: dict[tuple, tuple[list, list]] = defaultdict(lambda: ([], []))
    for side, rows in enumerate((before - after, after - before)):
        for values in rows.elements():
            groups[tuple(values[i] for i in positions)][side].append(values)

    changes = []
    for _, (removed, added) in sorted(groups.items()):
        if len(removed) == len(added) == 1:
            pairs = zip(columns, removed[0], added[0], strict=True)
            texts = [f"{dataset.label(c)}: {_difference(a, b)}" for c, a, b in pairs if a != b]
            changes.append(_change(dataset, CHANGED, columns, added[0], texts))
            continue
        for kind, rows in ((REMOVED, removed), (ADDED, added)):
            for values in rows:
                pairs = zip(columns, values, strict=True)
                texts = [
                    f"{dataset.label(c)}: {_shorten(v)}"
                    for c, v in pairs
                    if v and c not in dataset.shown
                ]
                changes.append(_change(dataset, kind, columns, values, texts))
    return changes


def _change(
    dataset: Dataset, kind: str, columns: list[str], values: tuple, texts: list[str]
) -> Row:
    """보고서 한 줄. 값 앞에 열 이름을 붙여 외부 글이 엑셀에서 수식으로 실행되지 않게 한다"""
    row = dict(zip(columns, values, strict=True))
    shown = [f"{dataset.label(c)}: {_shorten(row[c])}" for c in dataset.shown]
    cells = (dataset.name, kind, " / ".join(shown), " | ".join(texts))
    return dict(zip(CHANGE_COLUMNS, cells, strict=True))


def check_size(dataset: Dataset, old: list[Row], new: list[Row]) -> None:
    enough = len(new) >= len(old) * MIN_KEPT_SHARE
    require(enough, f"{dataset.name}: 받은 줄이 너무 많이 줄었습니다({len(old)} → {len(new)})")


def finished_today(runs_dir: str) -> bool:
    return os.path.isfile(os.path.join(runs_dir, today, RECORD_FILE))


def summary(name: str, rows: list[Row], changes: list[Row]) -> dict:
    kinds = Counter(change["구분"] for change in changes)
    return {"자료": name, "받은 줄": len(rows), **{kind: kinds[kind] for kind in KINDS}}


def save_run(
    runs_dir: str, files: dict[str, tuple[list[Row], list[str]]], changes: list[Row], record: dict
) -> str:
    """바뀐 자료와 목록을 저장한다. 기록은 맨 마지막에 써서, 중간에 멈춘 실행은 다음에 다시 한다"""
    folder = os.path.join(runs_dir, today)
    os.makedirs(folder, exist_ok=True)
    for name, (rows, columns) in files.items():
        write(os.path.join(folder, name), rows, columns, bom=True)
    write(os.path.join(folder, CHANGES_FILE), changes, CHANGE_COLUMNS, bom=True)
    with open(os.path.join(folder, RECORD_FILE), "w", encoding="utf-8") as f:
        json.dump({"실행일": today, **record}, f, ensure_ascii=False, indent=1)
    return folder


def print_summaries(summaries: list[dict]) -> None:
    for row in summaries:
        print(" · ".join(f"{name} {value}" for name, value in row.items()))
