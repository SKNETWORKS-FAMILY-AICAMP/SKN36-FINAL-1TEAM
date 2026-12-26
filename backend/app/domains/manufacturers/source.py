"""PostgreSQL의 제조사 표(`manufacturers`)나 가상 제조사 샘플을 읽는다.

표는 data/pipelines/preprocessing/load_postgres.py가 넣는다.
서버를 켤 때 한 번 읽으므로 DB를 다시 적재하면 서버도 다시 켠다.
"""

import json
from pathlib import Path

from psycopg.rows import dict_row

from backend.app.core.reference_db import read_only_connection
from backend.app.domains.manufacturers.matching import RECOMMENDED_VENDOR_TYPE
from backend.app.domains.manufacturers.models import Manufacturer

SAMPLE_PATH = Path(__file__).parents[4] / "data/fixtures/manufacturers/sample_manufacturers.json"
# 열 이름은 Manufacturer의 필드와 같다. 추천에 쓰지 않는 사업자번호(biz_no)는 읽지 않는다.
MANUFACTURERS_SQL = """
    SELECT manufacturer_id, name, vendor_type, mfds_registered, cgmp, public_moq,
           moq_condition, formulations, official_inquiry_url, checked_at
    FROM manufacturers ORDER BY manufacturer_id
"""


def read_manufacturers(url: str) -> list[Manufacturer]:
    with read_only_connection(url) as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(MANUFACTURERS_SQL).fetchall()
    manufacturers = [Manufacturer.model_validate(row) for row in rows]
    # 추천할 곳이 없는 채로 켜지면 빈 목록이 정상 결과처럼 보이므로 서버를 켜지 않는다.
    if not any(row.vendor_type == RECOMMENDED_VENDOR_TYPE for row in manufacturers):
        raise RuntimeError("제조사 자료가 비어 있습니다. 적재를 확인해주세요.")
    return manufacturers


def load_sample(path: Path = SAMPLE_PATH) -> list[Manufacturer]:
    rows = json.loads(path.read_text(encoding="utf-8"))["manufacturers"]
    return [Manufacturer.model_validate(row) for row in rows]
