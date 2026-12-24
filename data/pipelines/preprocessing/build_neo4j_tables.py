"""DB 설계에 없지만 Neo4j 그래프에 필요한 값을 리뷰와 제조사 표에 붙여 따로 저장한다.

출력(정리 폴더/Neo4j용): reviews_neo4j.csv · manufacturers_neo4j.csv
근거 표(evidence_neo4j.csv)는 27_evidence_labels.py가 만든다.
"""

import hashlib
import os
import statistics
from collections import defaultdict

from _common import paths, rd, require, write

FOLDER = "Neo4j용"
MANUFACTURER_KEY_LENGTH = 10
MIN_REVIEWS = 30  # 이보다 적으면 나라 평균이 흔들려 보정하지 않는다(작업 중 정한 값, 팀 확인 필요)
REVIEW_COLS = [
    "site",
    "site_review_count",
    "site_rating_mean",
    "site_rating_sd",
    "rating_adjusted",
    "rating_adjusted_status",
]


def short_hash(text: str, length: int) -> str:
    """같은 값이면 다시 만들어도 같은 번호(보안용이 아님)"""
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:length]


def adjust_ratings(reviews: list[dict], country_names: dict[str, str]) -> list[dict]:
    """나라마다 후한 정도가 달라 나라 평균에서 얼마나 떨어졌는지로 바꾼다"""
    ratings: dict[str, list[float]] = defaultdict(list)
    for review in reviews:
        ratings[review["country"]].append(float(review["rating"]))
    stats = {c: (len(v), statistics.mean(v), statistics.pstdev(v)) for c, v in ratings.items()}
    rows = []
    for review in reviews:
        country = review["country"]
        count, mean, deviation = stats[country]
        enough = count >= MIN_REVIEWS and deviation > 0
        adjusted = f"{(float(review['rating']) - mean) / deviation:.4f}" if enough else ""
        values = (
            f"틱톡샵 {country_names.get(country, country)}",
            count,
            f"{mean:.4f}",
            f"{deviation:.4f}",
            adjusted,
            "계산" if enough else "데이터 부족",
        )
        rows.append({**review, **dict(zip(REVIEW_COLS, values, strict=True))})
    return rows


def manufacturer_table(rows: list[dict]) -> list[dict]:
    """사업자번호가 없는 업체는 이름으로 번호를 만든다"""
    result = []
    for row in rows:
        number = row["biz_no"] or short_hash(row["name"], MANUFACTURER_KEY_LENGTH)
        result.append({"manufacturer_key": f"MF-{number}", **row})
    require(len({r["manufacturer_key"] for r in result}) == len(result), "제조사 번호가 겹침")
    return result


def main() -> None:
    out = paths()["OUT"]
    folder = os.path.join(out, FOLDER)
    os.makedirs(folder, exist_ok=True)

    names = {r["country_code"]: r["name_ko"] for r in rd(os.path.join(out, "countries.csv"))}
    reviews = adjust_ratings(rd(os.path.join(out, "리뷰", "reviews_clean.csv")), names)
    write(os.path.join(folder, "reviews_neo4j.csv"), reviews, list(reviews[0]))

    makers = manufacturer_table(rd(os.path.join(out, "manufacturers.csv")))
    write(os.path.join(folder, "manufacturers_neo4j.csv"), makers, list(makers[0]))
    print(f"리뷰 {len(reviews)} · 제조사 {len(makers)}")


if __name__ == "__main__":
    main()
