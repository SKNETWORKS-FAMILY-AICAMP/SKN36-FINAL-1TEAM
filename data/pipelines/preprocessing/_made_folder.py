"""코드가 만든 결과 폴더를 안전하게 지우고 바꾸는 함수. 기록 파일이 있는 폴더만 건드린다"""

import json
import os
import shutil

from _common import require

MAKING, OLD = "_만드는중", "_이전"


def is_ours(folder: str, mark: str) -> bool:
    return os.path.isfile(os.path.join(folder, mark))


def write_mark(folder: str, mark: str, record: dict) -> None:
    with open(os.path.join(folder, mark), "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)


def read_mark(folder: str, mark: str) -> dict:
    with open(os.path.join(folder, mark), encoding="utf-8") as f:
        return json.load(f)


def remove_made(folder: str, mark: str) -> None:
    """이 코드가 만든 폴더만 지운다"""
    if os.path.isdir(folder):
        require(is_ours(folder, mark), f"이 코드가 만든 폴더가 아니라 지우지 않습니다: {folder}")
        shutil.rmtree(folder)


def replace_folder(making: str, target: str, mark: str) -> None:
    """다 만든 뒤에 이름을 바꾼다. 바꾸지 못하면 전에 만든 폴더를 되돌린다"""
    old = target + OLD
    remove_made(old, mark)
    if os.path.isdir(target):
        os.replace(target, old)
    try:
        os.replace(making, target)
    except OSError:
        if os.path.isdir(old):
            os.replace(old, target)
        raise
    remove_made(old, mark)
