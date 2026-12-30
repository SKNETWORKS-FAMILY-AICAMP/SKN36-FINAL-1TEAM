"""데이터 폴더 위치. 원본과 결과는 저장소 밖에 두고 FITCH_INGREDIENT_ROOT 로 알려 준다."""

import datetime
import os
import pathlib
import sys

PACKAGE = pathlib.Path(__file__).resolve().parent.parent
CONFIG = PACKAGE / "config"

if not os.environ.get("FITCH_INGREDIENT_ROOT"):
    sys.exit("데이터 폴더를 지정하세요: --data-root 옵션 또는 FITCH_INGREDIENT_ROOT 환경변수")
ROOT = pathlib.Path(os.environ["FITCH_INGREDIENT_ROOT"]).resolve()
if any((folder / ".git").exists() for folder in (ROOT, *ROOT.parents)):
    sys.exit(f"데이터 폴더는 Git 저장소 밖에 있어야 합니다: {ROOT}")
OUT = ROOT / "전처리"


def latest(folder):
    """수집일 폴더 중 가장 최근 것."""
    return max(p for p in folder.iterdir() if p.is_dir())


def relative(path):
    return path.relative_to(ROOT).as_posix()


def latest_delivery():
    """현재 평면 배치를 우선하고 기존 날짜별 전달 폴더도 읽는다."""
    if (OUT / "ingredient.csv").is_file():
        return OUT
    return latest(OUT / "전달")


def delivery_folder():
    """기존 배치를 유지하면서 결과를 저장한다."""
    if (OUT / "ingredient.csv").is_file():
        return OUT
    return OUT / "전달" / datetime.date.today().isoformat()
