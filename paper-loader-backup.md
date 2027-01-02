# 논문 적재 코드 백업 (커밋하지 않음)

208번에서 뺀 부분이다. 원래 `data/pipelines/ingredient_loading/`에 있었다.

```python
def abstract_hash(abstract):
    """PostgreSQL 과 Neo4j 가 같은 값을 써야 하므로 그래프 동기화도 이 함수를 쓴다."""
    return hashlib.sha256(abstract.encode("utf-8")).hexdigest()

def papers(records):
    return [
        {
            "paper_id": r["paper_id"],
            "epmc_source": re.search(r"/article/([A-Z]{3})/", r["url"])[1],
            "pmcid": blank(r["pmcid"]),
            "doi": blank(r["doi"]),
            "pub_year": int(r["year"]),
            "title": r["title"],
            "authors": blank(r["authors"]),
            "license": blank(r["license"]),
            "is_review": r["is_review"] == "Y",
            "has_human_terms": r["study_human"] == "Y",
            "has_animal_terms": r["study_animal"] == "Y",
            "has_cell_terms": r["study_cell"] == "Y",
            "abstract_sha256": abstract_hash(r["abstract"]),
            "review_status": r["review_status"],
        }
        for r in records
    ]


def paper_ingredients(records):
    return [
        {
            "paper_id": r["paper_id"],
            "ingredient_id": r["ingredient_id"],
            "is_ambiguous_name": r["ambiguous_name"] == "Y",
        }
        for r in records
    ]

def load_paper(context, cur, run_id):
    records = context.read("paper.csv")
    links = context.read("paper_ingredient.csv")
    file_id = context.file_id(cur, "EUROPEPMC", context.relative("paper.csv"))
    rows = stamp(transforms.papers(records), source_file_id=file_id, load_run_id=run_id)
    written = db.upsert(cur, "paper", rows, ["paper_id"], keep=("load_run_id", "source_file_id"))
    link_rows = stamp(transforms.paper_ingredients(links), load_run_id=run_id)
    db.delete_missing(cur, "paper_ingredient", link_rows, ["paper_id", "ingredient_id"], "paper_id")
    written += db.upsert(cur, "paper_ingredient", link_rows, ["paper_id", "ingredient_id"])
    return len(records) + len(links), written

```
