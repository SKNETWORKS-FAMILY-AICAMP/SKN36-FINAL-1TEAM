"""review_topics.csv 생성 = 나라·제품 유형별 소비자 리뷰 주제 집계 (이슈 #165)

  python -X utf8 31_review_topic_table.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>]

20_review_topics.py가 만든 <결과 폴더>/리뷰/주제집계_상세.csv를 DB 표 모양으로 옮긴다.
숫자는 다시 세지 않는다.
리뷰 원문, 작성자, 상품명, 상점명은 읽지도 쓰지도 않는다(FastMoss는 가공 지표만 화면에 쓸 수 있음).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import (
    check_len,
    paths,
    rd,
    require,
    source_id,
    table_cols,
    today,
    update_record,
    write,
)

TABLE = "review_topics"
KINDS = {"세럼": "serum", "토너": "toner", "크림": "cream", "클렌저": "cleanser"}
TOTAL = "전체"  # 나라 전체 합계 행. 유형별 행을 더한 것이라 넣지 않는다
STATUSES = ("사용 가능", "데이터 부족")
# 주제가 아니라 나라·제품 유형마다 하나인 값. 주제끼리 다르면 비율의 분모가 어긋난다.
SHARED = ("text_count", "product_count", "top_product_pct", "status", "first_date", "last_date")


def check_counts(rows):
    """적재가 막히거나 시장 API가 켜지지 않을 값을 파일을 쓰기 전에 잡는다."""
    shared = {}
    for r in rows:
        where = (r["country_code"], r["product_type"], r["topic"])
        texts = int(r["text_count"])
        for column in ("praise_count", "complaint_count"):
            require(0 <= int(r[column]) <= texts, (f"{column}가 전체 글 수를 벗어남", where))
        values = tuple(r[column] for column in SHARED)
        require(
            shared.setdefault(where[:2], values) == values,
            ("같은 나라·제품 유형인데 글 수·상품 수·상태·기간이 주제마다 다름", where),
        )


def build(topics, sid):
    out = []
    for r in topics:
        if r["product_type"] == TOTAL:
            continue
        require(r["product_type"] in KINDS, ("모르는 제품 유형", r["product_type"]))
        require(
            r["data_status"] in STATUSES,
            ("분류가 끝나지 않은 칸", r["country"], r["product_type"], r["data_status"]),
        )
        row = {
            "country_code": r["country"],
            "product_type": KINDS[r["product_type"]],
            "topic": r["topic"],
            "praise_count": r["praise_n"],
            "complaint_count": r["complaint_n"],
            "text_count": r["texts"],
            "product_count": r["products"],
            "top_product_pct": r["top_product_pct"],
            "status": r["data_status"],
            "first_date": r["first_date"],
            "last_date": r["last_date"],
            "source_id": sid,
        }
        check_len(TABLE, row)
        out.append(row)
    keys = [(r["country_code"], r["product_type"], r["topic"]) for r in out]
    require(out and len(keys) == len(set(keys)), "집계가 비었거나 같은 주제가 두 번 있음")
    check_counts(out)
    return sorted(out, key=lambda r: (r["country_code"], r["product_type"], r["topic"]))


def main():
    out = paths()["OUT"]
    source = os.path.join(out, "리뷰", "주제집계_상세.csv")
    require(os.path.exists(source), f"20_review_topics.py를 먼저 실행하세요: {source}")
    topics = rd(source)
    rows = build(topics, source_id(name="FastMoss API"))
    write(os.path.join(out, f"{TABLE}.csv"), rows, table_cols(TABLE))
    update_record(
        TABLE,
        {
            "테이블": TABLE,
            "원본 파일": "리뷰/주제집계_상세.csv",
            "원본 행 수": len(topics),
            "결과 행 수": len(rows),
            "제외 행 수와 사유": f"나라 전체 합계 {len(topics) - len(rows)}행",
            "매칭률": "-",
            "결측(미확인) 수": 0,
            "사람 검수 필요 수": 0,
            "처리 일시": today,
        },
    )
    print(f"{TABLE}.csv: {len(rows)}행")


if __name__ == "__main__":
    main()
