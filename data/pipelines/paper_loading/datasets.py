"""논문 4종(논문 정보, 조각, 성분 연결, 정리 카드)의 적재 순서와 방법."""

import csv
import gzip
import hashlib
import itertools
from collections import Counter

from data.pipelines.ingredient_loading import db

from . import transforms

csv.field_size_limit(10**8)

PAPER_FILE = "paper_2442.csv"
CHUNK_FILE = "paper_chunk.csv.gz"
LINK_FILE = "paper_ingredient.csv"
CARD_FILE = "cards.csv"
BATCH = 5000  # 조각은 벡터가 커서 나눠 넣는다
# 이 열만 다르면 같은 값으로 보고 쓰지 않는다
KEEP = ("load_run_id", "source_file_id")
# 이용 허용 여부는 확인한 사람이 DB 에서 채운다
SOURCE = {
    "source_code": "EUROPEPMC",
    "name": "Europe PMC·DOI 논문",
    "provider": "Europe PMC 및 각 출판사",
    "source_kind": "file",
    "update_cycle": "irregular",
    "terms_note": "CC BY 논문만 적재. 화면에 출처 표시 필요",
}


class Context:
    """전달받은 폴더."""

    def __init__(self, root):
        self.root = root

    def read(self, name):
        opener = gzip.open if name.endswith(".gz") else open
        with opener(self.root / name, "rt", encoding="utf-8-sig", newline="") as handle:
            yield from csv.DictReader(handle)

    def version(self, *names):
        digest = hashlib.sha256()
        for name in names:
            digest.update(db.file_sha256(self.root / name).encode())
        return digest.hexdigest()


def source_key(name, sha256):
    """같은 이름으로 새 파일이 와도 겹치지 않게 해시를 붙인다."""
    return f"{name}@{sha256[:12]}"


def file_id(context, cur, name):
    data_source_id = db.register_source(cur, SOURCE)
    sha256 = db.file_sha256(context.root / name)
    cur.execute(
        "SELECT source_file_id FROM source_file WHERE data_source_id = %s AND sha256 = %s",
        (data_source_id, sha256),
    )
    found = cur.fetchone()
    if found:
        return found[0]
    cur.execute(
        "INSERT INTO source_file (data_source_id, source_key, sha256, storage_uri) "
        "VALUES (%s, %s, %s, %s) RETURNING source_file_id",
        (data_source_id, source_key(name, sha256), sha256, name),
    )
    return cur.fetchone()[0]


def retracted(cur):
    """철회 확인이 뺀 논문. 전달 파일을 다시 넣어도 되살리지 않는다."""
    cur.execute("SELECT paper_id FROM paper WHERE review_status = 'retracted'")
    return {row[0] for row in cur.fetchall()}


def load_paper(context, cur, run_id):
    source_file_id = file_id(context, cur, PAPER_FILE)
    rows = [
        {**transforms.paper(r), "source_file_id": source_file_id, "load_run_id": run_id}
        for r in context.read(PAPER_FILE)
    ]
    skip = retracted(cur)
    rows = [r for r in rows if r["paper_id"] not in skip]
    return len(rows), db.upsert(cur, "paper", rows, ["paper_id"], keep=KEEP)


def load_paper_chunk(context, cur, run_id):
    skip = retracted(cur)
    records = (r for r in context.read(CHUNK_FILE) if r["paper_id"] not in skip)
    papers, numbers, written = [], [], 0
    while batch := list(itertools.islice(records, BATCH)):
        rows = [{**transforms.chunk(r), "load_run_id": run_id} for r in batch]
        written += db.upsert(cur, "paper_chunk", rows, ["paper_id", "chunk_no"])
        papers += [r["paper_id"] for r in rows]
        numbers += [int(r["chunk_no"]) for r in rows]
        print(f"  조각 {len(papers):,}개 처리", flush=True)
    # 다시 만든 논문에서 사라진 조각은 지운다
    cur.execute(
        "DELETE FROM paper_chunk c WHERE c.paper_id = ANY(%(papers)s) AND NOT EXISTS ("
        "SELECT 1 FROM unnest(%(papers)s::text[], %(numbers)s::int[]) AS n(paper_id, chunk_no) "
        "WHERE n.paper_id = c.paper_id AND n.chunk_no = c.chunk_no)",
        {"papers": papers, "numbers": numbers},
    )
    return len(papers), written + cur.rowcount


def load_paper_ingredient(context, cur, run_id):
    file_id(context, cur, LINK_FILE)  # 받은 파일의 해시를 남긴다(표에는 파일 번호 칸이 없다)
    skip = retracted(cur)
    rows = [
        {**transforms.link(r), "load_run_id": run_id}
        for r in context.read(LINK_FILE)
        if r["paper_id"] not in skip
    ]
    key = ["paper_id", "ingredient_id"]
    written = db.upsert(cur, "paper_ingredient", rows, key)
    # 다시 받은 논문에서 빠진 연결은 지운다
    written += db.delete_missing(cur, "paper_ingredient", rows, key, "paper_id")
    return len(rows), written


def load_paper_card(context, cur, run_id):
    file_id(context, cur, CARD_FILE)
    rows = [{**transforms.card(r), "load_run_id": run_id} for r in context.read(CARD_FILE)]
    if not rows:
        raise ValueError(f"{CARD_FILE} 에 카드가 없습니다")
    unreviewed = [r["card_no"] for r in rows if not (r["reviewed_by"] and r["reviewed_on"])]
    if unreviewed:
        raise ValueError(f"검수자나 검수일이 없는 카드: {', '.join(map(str, unreviewed))}")
    counts = Counter(r["card_no"] for r in rows)
    repeated = [card_no for card_no, count in counts.items() if count > 1]
    if repeated:
        raise ValueError(f"겹친 카드 번호: {', '.join(map(str, repeated))}")
    # 철회된 논문은 조각이 없어 카드도 넣을 수 없다
    skip = retracted(cur)
    rows = [r for r in rows if r["paper_id"] not in skip]
    written = db.upsert(cur, "paper_card", rows, ["card_no"])
    # 파일이 쓸 카드 전체다. 파일에서 뺀 카드는 표에서도 지운다
    cur.execute("DELETE FROM paper_card WHERE card_no <> ALL(%s)", ([r["card_no"] for r in rows],))
    return len(rows), written + cur.rowcount


# 순서가 있다: 조각과 성분 연결은 논문이 먼저, 연결은 성분도, 카드는 조각과 성분이 먼저 있어야 한다
DATASETS = {
    "paper": (load_paper, (PAPER_FILE,)),
    "paper_chunk": (load_paper_chunk, (CHUNK_FILE,)),
    "paper_ingredient": (load_paper_ingredient, (LINK_FILE,)),
    "paper_card": (load_paper_card, (CARD_FILE,)),
}
# 카드는 논문과 따로 전달받으므로 --only 로 고를 때만 넣는다
DEFAULT = ("paper", "paper_chunk", "paper_ingredient")
