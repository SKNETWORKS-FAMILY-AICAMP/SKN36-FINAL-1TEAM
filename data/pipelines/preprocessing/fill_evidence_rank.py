"""evidence.csv의 쓰는 순서(evidence_rank) 칸을 Neo4j용/evidence_neo4j.csv의 값으로 채움

27이 끝에서 부른다. 27을 다시 돌릴 수 없는 결과(다른 곳에서 근거를 합친 파일)는 이 파일만 돌린다.
성분 API(TL-03)가 DB에서 이 칸을 읽어 1·2만 쓴다. 여러 번 돌려도 결과가 같다.
"""

import os

from _common import paths, rd, require, table_cols, write
from _evidence_reading import evidence_key

RANK = "evidence_rank"


def with_rank(evidence: list[dict], neo4j: list[dict]) -> list[dict]:
    """근거 번호로 맞춘다. 두 파일의 근거가 다르면 멈춘다"""
    ranks = {r["evidence_key"]: r[RANK] for r in neo4j if r["in_evidence_csv"] == "true"}
    keys = [evidence_key(r) for r in evidence]
    different = set(keys) ^ ranks.keys()
    require(not different, ("evidence_neo4j.csv와 근거가 다름", len(different)))
    rows = [{**r, RANK: ranks[key]} for r, key in zip(evidence, keys, strict=True)]
    wrong = [r["paper_id"] for r in rows if (r["evidence_type"] == "efficacy") != bool(r[RANK])]
    require(not wrong, ("효능 근거에만 순서가 있어야 함", wrong[:5]))
    return rows


def main() -> None:
    out = paths()["OUT"]
    path = os.path.join(out, "evidence.csv")
    rows = with_rank(rd(path), rd(os.path.join(out, "Neo4j용", "evidence_neo4j.csv")))
    write(path, rows, table_cols("evidence"))
    print(f"evidence.csv {len(rows)}행에 쓰는 순서를 채움")


if __name__ == "__main__":
    main()
