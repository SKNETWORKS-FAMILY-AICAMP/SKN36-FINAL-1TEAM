"""원문 해시가 맞는 조합 전문 검수 8건을 전달한다. 사람 승인은 하지 않는다."""

import json
import xml.etree.ElementTree as ET

from ..common.artifacts import artifact_path
from ..common.files import read_csv, write_csv
from ..common.paper_metadata import verified_metadata
from ..common.paths import CONFIG, ROOT, latest_delivery
from .erd_review import fingerprint


def main(*, check=False):
    papers = {row["paper_id"]: row for row in read_csv(latest_delivery() / "paper.csv")}
    sources = verified_metadata(papers)
    decisions = json.loads((CONFIG / "combo_fulltext_review.json").read_text(encoding="utf-8"))
    results = []
    for row in read_csv(artifact_path("combo_evidence_candidates.csv")):
        decision = decisions.get(row["evidence_id"])
        if not decision or row["paper_id"] not in sources:
            continue
        source = sources[row["paper_id"]]
        if (
            decision["paper_id"] != row["paper_id"]
            or decision["source_sha256"] != source["source_sha256"]
        ):
            raise ValueError("검수 설정의 논문·원문 해시 불일치")
        article = ET.parse(ROOT / source["source_file"]).getroot()
        body = article.find("body")
        if body is None:
            raise ValueError("검수 전문 본문 없음")
        text = " ".join("".join(body.itertext()).split()).casefold()
        if not all(term.casefold() in text for term in decision["required_terms"]):
            raise ValueError("검수한 원문 용어를 확인하지 못함")
        results.append(
            {
                **row,
                "input_sha256": fingerprint(row),
                "source_file": source["source_file"],
                "source_sha256": source["source_sha256"],
                "source_url": source["source_url"],
                "fulltext_result": decision["fulltext_result"],
                "corrected_ai_check": decision["corrected_ai_check"],
                "sections_checked": decision["sections_checked"],
                "reason_ko": decision["reason_ko"],
                "review_status": "auto",
            }
        )
    print(f"조합 전문 검수 {len(results)}건 / 논문 {len({row['paper_id'] for row in results})}편")
    if not check and results:
        write_csv(
            artifact_path("combo_fulltext_review.csv"),
            list(results[0]),
            [list(row.values()) for row in results],
        )
