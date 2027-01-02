"""시장 지표(TL-06): 국가별 수출액 비교와 제품 유형별 판매 비중.

화면 API와 Agent가 함께 쓴다. 없는 값은 0으로 채우지 않고 None으로 둔다.
검색 관심도와 리뷰는 이용 조건 확인 전, 가격대는 표본이 적어 넣지 않았다.
"""

from datetime import date
from typing import Any, Literal

import psycopg
from pydantic import BaseModel

from backend.app.domains.market.exports import HS_CODE
from backend.app.domains.sources import Source, read_sources

# 14개국 자료가 모두 있는 달은 지금 이 달뿐이다. 이전 달은 일부 제품 유형만 받아
# 비중이 100%로 나오기도 한다. 새 달을 적재하면 국가와 유형이 고르게 있는지 보고 바꾼다.
SALES_SHARE_MONTH = date(2026, 11, 1)
SALES_SHARE_NOTICE = (
    "수집한 TikTok Shop 상품 안의 판매량 비중입니다. 그 나라 전체의 시장 점유율이 아닙니다."
)

# 달이 빠지면 합계가 작게 나오므로 달 수도 센다.
EXPORT_SQL = """
SELECT c.country_code, c.name_ko, v.last_month, v.export_6m_usd, v.rank_6m, v.yoy_3m_pct,
       coalesce(t.months_6m = 6, false) AS has_6m,
       coalesce(t.months_3m = 3 AND t.months_3m_prev = 3, false) AS has_yoy,
       coalesce(t.file_ids, '{}') AS file_ids
FROM country c
LEFT JOIN v_export_summary v ON v.country_code = c.country_code AND v.hs_code = %(hs_code)s
LEFT JOIN LATERAL (
  SELECT count(*) FILTER (WHERE trade_month > v.last_month - interval '6 months') AS months_6m,
         count(*) FILTER (WHERE trade_month > v.last_month - interval '3 months') AS months_3m,
         count(*) FILTER (WHERE trade_month > v.last_month - interval '15 months'
                            AND trade_month <= v.last_month - interval '12 months')
           AS months_3m_prev,
         array_agg(DISTINCT source_file_id) AS file_ids
  FROM trade_monthly
  WHERE reporter_country_code = 'KR' AND partner_country_code = c.country_code
    AND hs_code = %(hs_code)s AND trade_month > v.last_month - interval '15 months'
) t ON true
WHERE c.is_sales_market
ORDER BY v.rank_6m NULLS LAST, c.country_code
"""
COUNTRY_SQL = "SELECT name_ko FROM country WHERE country_code = %s AND is_sales_market"
SHARE_SQL = """
SELECT k.product_type_code, k.name_ko, v.units_sold, v.share,
       coalesce(p.product_count, 0) AS product_count, coalesce(p.file_ids, '{}') AS file_ids
FROM product_type k
LEFT JOIN v_product_sales_share v
  ON v.product_type_code = k.product_type_code AND v.country_code = %(country_code)s
 AND v.observed_month = %(month)s
LEFT JOIN (
  SELECT product_type_code, count(*) AS product_count,
         array_agg(DISTINCT m.source_file_id) AS file_ids
  FROM product_monthly m JOIN product USING (product_id)
  WHERE country_code = %(country_code)s AND observed_month = %(month)s
  GROUP BY product_type_code
) p ON p.product_type_code = k.product_type_code
ORDER BY v.share DESC NULLS LAST, k.product_type_code
"""

Status = Literal["available", "unavailable"]


class CountryExport(BaseModel):
    country_code: str
    country_name: str
    # 최근 6개월 중 빠진 달이 있으면 None
    export_6m_usd: int | None
    # 한 나라라도 6개월이 다 없으면 순위를 매기지 않는다.
    rank_6m: int | None
    # 최근 3개월 합계의 전년 같은 기간 대비 증감률(%)
    yoy_3m_pct: float | None


class ExportComparison(BaseModel):
    status: Status
    hs_code: str = HS_CODE
    unit: Literal["USD"] = "USD"
    last_month: str | None  # YYYY-MM
    countries: list[CountryExport]
    sources: list[Source]


class ProductTypeShare(BaseModel):
    product_type: str
    name: str
    # 수집한 상품이 없으면 unavailable이고 값은 None이다. 판매가 0이라는 뜻이 아니다.
    status: Status
    share_pct: float | None
    units_sold: int | None
    product_count: int


class SalesShare(BaseModel):
    status: Status
    country_code: str
    country_name: str
    month: str
    product_count: int
    items: list[ProductTypeShare]
    notice: str = SALES_SHARE_NOTICE
    sources: list[Source]


def read_export_comparison(conn: psycopg.Connection[Any]) -> ExportComparison:
    """판매 대상 국가의 최근 6개월 수출액, 순위, 증감률."""
    rows = conn.execute(EXPORT_SQL, {"hs_code": HS_CODE}).fetchall()
    last_month = next((row["last_month"] for row in rows if row["last_month"]), None)
    ranked = all(row["has_6m"] for row in rows)
    return ExportComparison(
        status="available" if any(row["has_6m"] for row in rows) else "unavailable",
        last_month=f"{last_month:%Y-%m}" if last_month else None,
        countries=[
            CountryExport(
                country_code=row["country_code"],
                country_name=row["name_ko"],
                export_6m_usd=row["export_6m_usd"] if row["has_6m"] else None,
                rank_6m=row["rank_6m"] if ranked else None,
                yoy_3m_pct=_rounded(row["yoy_3m_pct"]) if row["has_yoy"] else None,
            )
            for row in rows
        ],
        sources=read_sources(conn, {i for row in rows for i in row["file_ids"]}),
    )


def read_sales_share(conn: psycopg.Connection[Any], country_code: str) -> SalesShare | None:
    """그 나라 안에서만 비교한다. 판매 대상 국가가 아니면 None이다."""
    country = conn.execute(COUNTRY_SQL, (country_code,)).fetchone()
    if country is None:
        return None
    rows = conn.execute(
        SHARE_SQL, {"country_code": country_code, "month": SALES_SHARE_MONTH}
    ).fetchall()
    return SalesShare(
        status="available" if any(row["share"] is not None for row in rows) else "unavailable",
        country_code=country_code,
        country_name=country["name_ko"],
        month=f"{SALES_SHARE_MONTH:%Y-%m}",
        product_count=sum(row["product_count"] for row in rows),
        items=[
            ProductTypeShare(
                product_type=row["product_type_code"],
                name=row["name_ko"],
                status="available" if row["share"] is not None else "unavailable",
                share_pct=_rounded(row["share"] * 100) if row["share"] is not None else None,
                units_sold=row["units_sold"],
                product_count=row["product_count"],
            )
            for row in rows
        ],
        sources=read_sources(conn, {i for row in rows for i in row["file_ids"]}),
    )


def _rounded(value: Any) -> float | None:
    return None if value is None else round(float(value), 1)
