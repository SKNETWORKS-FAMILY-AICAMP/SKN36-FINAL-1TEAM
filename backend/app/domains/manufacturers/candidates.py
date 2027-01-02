"""제조사 추천 후보(TL-09)를 읽어 희망 조건과 비교한다. 화면 API와 Agent가 함께 쓴다."""

from typing import Any

import psycopg
from pydantic import BaseModel

from backend.app.domains.manufacturers.matching import Candidate, Offer, ProductType, rank
from backend.app.domains.sources import Source, read_sources

# 후보를 고르는 기준은 View에 있다. 출처를 알려고 조사 행을 다시 잇는다.
OFFER_SQL = """
SELECT v.manufacturer_id, v.company_name, v.moq_min, v.moq_condition, v.supported_forms_text,
       v.contact_url, v.checked_on, v.is_cgmp_listed, o.source_file_id
FROM v_manufacturer_candidate v
JOIN manufacturer_offer o USING (listed_company_name, checked_on)
"""


class ManufacturerSearch(BaseModel):
    product_type: ProductType
    quantity: int | None
    total: int
    candidates: list[Candidate]
    sources: list[Source]


def find_manufacturers(
    conn: psycopg.Connection[Any], product_type: ProductType, quantity: int | None = None
) -> ManufacturerSearch:
    """후보 전체를 추천 순서로 준다. 몇 곳을 보여 줄지는 부르는 쪽이 정한다."""
    rows = conn.execute(OFFER_SQL).fetchall()
    candidates = rank([Offer.model_validate(row) for row in rows], product_type, quantity)
    return ManufacturerSearch(
        product_type=product_type,
        quantity=quantity,
        total=len(candidates),
        candidates=candidates,
        sources=read_sources(conn, {row["source_file_id"] for row in rows}),
    )
