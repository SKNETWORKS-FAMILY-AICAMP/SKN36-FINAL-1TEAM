"""공식 공개 원문 메타데이터 검수표. 승인·효능 판정은 바꾸지 않는다."""

from ..common.artifacts import artifact_path
from ..common.files import read_csv, write_csv
from ..common.paper_metadata import verified_metadata
from ..common.paths import latest_delivery


def main(*, check=False):
    papers = {row["paper_id"]: row for row in read_csv(latest_delivery() / "paper.csv")}
    metadata = verified_metadata(papers)
    rows = [
        {
            "paper_id": key,
            "pmcid": papers[key]["pmcid"],
            **result,
            "metadata_check": "SOURCE_VERIFIED",
            "reuse_approval": "",
            "review_status": "auto",
        }
        for key, result in metadata.items()
    ]
    print(f"논문 공개 원문 {len(rows)}편 식별·제목·해시 검증")
    if not check and rows:
        write_csv(
            artifact_path("paper_original_review.csv"),
            list(rows[0]),
            [list(row.values()) for row in rows],
        )
