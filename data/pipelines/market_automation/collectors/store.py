"""받은 원본의 저장. 한 폴더가 수집 1회이고, 끝난 폴더에는 collection.json 이 있다.

같은 폴더로 다시 실행하면 이미 받은 응답은 다시 부르지 않는다.
"""

import csv
import datetime
import hashlib
import json

KST = datetime.timezone(datetime.timedelta(hours=9))
RECORD = "collection.json"


def fetch(folder, name, call):
    """responses/<name> 이 있으면 그대로 쓰고, 없으면 받아서 저장한다."""
    path = folder / "responses" / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(call())
        part.replace(path)  # 받다가 끊긴 파일이 정상 파일로 남지 않게 한다
    return path.read_bytes()


def write_extract(path, columns, rows):
    """전처리가 읽는 CSV. 응답 값을 바꾸지 않고 열 이름만 맞춘다."""
    part = path.with_name(path.name + ".part")
    with part.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
    part.replace(path)


def finish(folder, dataset, request, files, warnings=()):
    """수집 기록을 남긴다. files 는 {파일 이름: 행 수}다."""
    record = {
        "dataset": dataset,
        "collected_at": datetime.datetime.now(KST).isoformat(timespec="seconds"),
        "request": request,  # 인증키는 넣지 않는다
        "files": {
            name: {
                "rows": rows,
                "sha256": hashlib.sha256((folder / name).read_bytes()).hexdigest(),
            }
            for name, rows in files.items()
        },
        "warnings": list(warnings),
    }
    part = folder / (RECORD + ".part")
    part.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    part.replace(folder / RECORD)
    return record


def read_record(folder):
    path = folder / RECORD
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
