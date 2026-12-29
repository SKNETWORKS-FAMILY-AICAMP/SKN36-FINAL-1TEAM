"""식약처 공공데이터 5종을 다시 받아 지난번과 달라진 줄을 찾는다. DB에는 접속하지 않는다.

  python -X utf8 collect_mfds.py --data-dir <데이터 폴더>

인증키는 _data_portal.py가 읽는다. 화면과 기록에 적지 않는다.
식약처 자료는 연도별이 아니라 지금 등록된 전체 목록이라 받을 때마다 끝까지 받는다.
만드는 것: 원본데이터/성분효능/식약처_자동/<실행일>/
  바뀐_내용.csv   추가·삭제·변경된 줄
  mfds_*.csv      달라진 자료만, 처음 모은 파일과 같은 형식
  실행기록.json   자료마다 받은 줄 수와 달라진 수
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from _common import paths, require, today
from _data_portal import HOST, SUCCESS, service_key
from _paper_api import ApiClient
from _snapshots import (
    RETRIEVED,
    Dataset,
    Row,
    check_size,
    compare,
    finished_today,
    print_summaries,
    read_previous,
    save_run,
    summary,
)

ROOT = "/1471000"
RUNS = os.path.join("성분효능", "식약처_자동")
INGREDIENT_DIR, MAKER_DIR = os.path.join("성분효능", "식약처_API"), "제조사"
# 처음 모은 파일의 이름. 전처리(03·05·09)가 이 이름으로 읽는다
MATERIALS, RESTRICTED, BY_COUNTRY, MAKERS, CGMP = (
    "mfds_ingredient_info.csv",
    "mfds_restricted_ingredients.csv",
    "mfds_restricted_by_country.csv",
    "mfds_cosmetic_business_list.csv",
    "mfds_cgmp_certified_sites.csv",
)
PAGE_SIZE = 500
WORKERS = 4
INTERVAL_SECONDS = 0.2
LABELS = {
    "INGR_KOR_NAME": "한글 이름",
    "INGR_STD_NAME": "표준 이름",
    "INGR_ENG_NAME": "영문 이름",
    "CAS_NO": "CAS 번호",
    "ORIGIN_MAJOR_KOR_NAME": "기원",
    "INGR_SYNONYM": "다른 이름",
    "REGULATE_TYPE": "규제 구분",
    "COUNTRY_NAME": "국가",
    "NOTICE_INGR_NAME": "고시 이름",
    "PROVIS_ATRCL": "단서 조항",
    "LIMIT_COND": "제한 조건",
    "REGL_CODE": "규제 번호",
    "INGR_CODE": "성분 번호",
    "INDUTY": "업종",
    "ENTP_SEQ": "업체 번호",
    "ENTP_NAME": "업체 이름",
    "ENTP_PERMIT_DATE": "등록일",
    "FACTORY_ADDR": "소재지",
    "MFTR_ADDR": "소재지",
    "MAKE_MATERIAL_FLAG": "인증 구분",
    "BIZRNO": "사업자번호",
}


@dataclass(frozen=True)
class Source:
    path: str
    dataset: Dataset


def _source(path: str, name: str, file: str, folder: str, keys: str, names: str = "") -> Source:
    """keys·names는 빈칸으로 나눈 열 이름"""
    dataset = Dataset(name, file, folder, tuple(keys.split()), tuple(names.split()), LABELS)
    return Source(f"{ROOT}/{path}", dataset)


SOURCES = (
    _source(
        "CsmtcsIngdCpntInfoService01/getCsmtcsIngdCpntInfoService01",
        "화장품 원료",
        MATERIALS,
        INGREDIENT_DIR,
        keys="INGR_KOR_NAME",
    ),
    _source(
        "CsmtcsUseRstrcInfoService/getCsmtcsUseRstrcInfoService",
        "사용제한 성분",
        RESTRICTED,
        INGREDIENT_DIR,
        keys="INGR_STD_NAME COUNTRY_NAME NOTICE_INGR_NAME",
    ),
    _source(
        "CsmtcsUseRstrcInfoService/getCsmtcsUseRstrcNatnInfoService",
        "국가별 규제 성분",
        BY_COUNTRY,
        INGREDIENT_DIR,
        keys="REGL_CODE",
        names="COUNTRY_NAME NOTICE_INGR_NAME",
    ),
    _source(
        "CsmtcsMfcrtrInfoService02/getCsmtcsMfcrtrInfoList02",
        "화장품 제조업체",
        MAKERS,
        MAKER_DIR,
        keys="ENTP_SEQ",
        names="ENTP_NAME",
    ),
    _source(
        "CsmtcsGmpStbltCompInfo/getCsmtcsGmpStbltCompInfo",
        "CGMP 적합 업체",
        CGMP,
        MAKER_DIR,
        keys="BIZRNO MFTR_ADDR",
        names="ENTP_NAME",
    ),
)


def read_page(client: ApiClient, source: Source, key: str, page: int) -> tuple[int, list[Row]]:
    """(전체 줄 수, 이 쪽의 줄)"""
    fields = {"serviceKey": key, "pageNo": page, "numOfRows": PAGE_SIZE, "type": "json"}
    text = client.get(source.path, fields)
    try:
        answer = json.loads(text)
    except json.JSONDecodeError:
        answer = {}  # 키 오류나 하루 한도 초과는 JSON이 아닌 글로 온다
    code = answer.get("header", {}).get("resultCode", "JSON 아님")
    require(code == SUCCESS, f"{source.dataset.name}: 식약처 서버가 오류로 답했습니다({code})")
    body = answer["body"]
    items = [item.get("item", item) for item in body.get("items") or []]
    rows = [{name: value or "" for name, value in item.items()} for item in items]
    return int(body["totalCount"]), rows


def read_all(client: ApiClient, pool: ThreadPoolExecutor, source: Source, key: str) -> list[Row]:
    total, rows = read_page(client, source, key, 1)
    pages = range(2, -(-total // PAGE_SIZE) + 1)
    for page_total, page_rows in pool.map(lambda n: read_page(client, source, key, n), pages):
        require(page_total == total, f"{source.dataset.name}: 받는 동안 자료가 바뀌었습니다")
        rows += page_rows
    complete = len(rows) == total
    require(complete, f"{source.dataset.name}: 전체 {total}줄 중 {len(rows)}줄만 받았습니다")
    return rows


def run(raw_dir: str, key: str) -> list[dict]:
    runs_dir = os.path.join(raw_dir, RUNS)
    files, changes, summaries = {}, [], []
    with (
        ApiClient(HOST, INTERVAL_SECONDS) as client,
        ThreadPoolExecutor(WORKERS) as pool,
    ):
        for source in SOURCES:
            dataset = source.dataset
            old = read_previous(raw_dir, runs_dir, dataset)
            new = read_all(client, pool, source, key)
            check_size(dataset, old, new)
            found = compare(dataset, old, new)
            if found:
                dated = [{**row, RETRIEVED: today} for row in new]
                files[dataset.file] = (dated, list(dated[0]))
            changes += found
            summaries.append(summary(dataset.name, new, found))
    print(f"저장: {save_run(runs_dir, files, changes, {'자료': summaries})}")
    return summaries


def main() -> None:
    folders = paths()
    if finished_today(os.path.join(folders["RAW"], RUNS)):
        print("식약처 자료는 오늘 이미 받았습니다")
        return
    print_summaries(run(folders["RAW"], service_key(folders["BASE"])))


if __name__ == "__main__":
    main()
