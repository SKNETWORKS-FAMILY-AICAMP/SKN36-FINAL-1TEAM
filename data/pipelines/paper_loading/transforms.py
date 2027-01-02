"""논문 전달 파일(CSV)의 행을 통합 ERD v5 표의 행으로 바꾼다. DB 에 접속하지 않는다."""

PAPER_COLUMNS = (
    "paper_id",
    "epmc_source",
    "pmcid",
    "doi",
    "pub_year",
    "title",
    "authors",
    "license",
    "is_review",
    "has_human_terms",
    "has_animal_terms",
    "has_cell_terms",
    "abstract_sha256",
    "review_status",
)
CHUNK_COLUMNS = (
    "paper_id",
    "chunk_no",
    "label",
    "section_title",
    "text_ko",
    "text_en",
    "embedding",
    "embed_model",
    "source_sha256",
    "translation_model",
    "is_abstract_only",
    "source_paragraphs",
)
LINK_COLUMNS = ("paper_id", "ingredient_id", "is_ambiguous_name")
CARD_COLUMNS = (
    "card_no",
    "paper_id",
    "chunk_no",
    "ingredient_id",
    "ingredient_name",
    "subject",
    "dose",
    "duration",
    "result",
    "direction",
    "reviewed_by",
    "reviewed_on",
)


def pick(record, columns):
    """정해진 열만 남기고 빈 문자열은 NULL 로 둔다.

    참/거짓, 배열({1,2}), 벡터([0.1,...])는 문자열 그대로 PostgreSQL 이 읽는다.
    """
    return {name: record[name] if record[name] != "" else None for name in columns}


def paper(record):
    return pick(record, PAPER_COLUMNS)


def chunk(record):
    return pick(record, CHUNK_COLUMNS)


def link(record):
    return pick(record, LINK_COLUMNS)


def card(record):
    """효능은 쉼표로 이어져 있어 목록으로 나눈다. 허용 값은 표의 제약이 검사한다."""
    effects = [effect.strip() for effect in record["effects"].split(",")]
    return {**pick(record, CARD_COLUMNS), "effects": effects}
