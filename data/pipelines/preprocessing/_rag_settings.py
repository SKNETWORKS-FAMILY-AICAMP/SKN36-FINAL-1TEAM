"""논문 조각을 만들고 Neo4j에 넣는 단계(30번부터 load_neo4j_chunks까지)의 설정"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
INGREDIENT_NAMES = os.path.join(HERE, "rag_ingredient_names.csv")

# 임베딩과 색인 이름은 검색하는 쪽(백엔드)과 같아야 하므로 한 곳(backend.app.ai.retrieval)에만 둔다
REPO_DIR = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
if REPO_DIR not in sys.path:
    sys.path.append(REPO_DIR)

# 본문 XML 폴더(원본데이터/논문/ 아래). 같은 논문이 여러 곳에 있으면 앞의 것을 쓴다
XML_FOLDERS = (
    "fulltext_xml",
    "전체수집_2026-12-24/본문",
    "조합논문_추가_2026-12-23/fulltext_xml",
    "팀_추가",
    "../../추가수집_2026-12-24/성분보강/보관자료/본문",
    "추가수집_2026-12-25/본문",
    "국내학술지_2026-12-24/본문",
    "본문수집_MDPI_2026-12-25/본문",  # PDF에서 뽑아 초록이 없다. 초록은 아래 목록에서 읽는다
    "본문수집_작은학술지_2026-12-26/본문",  # 위와 같다
    "빈논문_본문_2026-12-27/본문",  # 본문도 초록도 없던 3편
)
# 초록이 든 목록. 앞 파일의 초록을 먼저 쓴다
ABSTRACT_LISTS = (
    "epmc_papers.csv",
    "combo_papers_pmc.csv",
    "epmc_exfoliation_papers.csv",
    "pmc_ingredient_supplement_caffeine_cholesterol.csv",
    "조합논문_추가_2026-12-23/combo_papers_added.csv",
    "조합논문_추가_2026-12-23/ingredient_papers_added.csv",
)
# 논문 번호가 아직 없던 때의 목록(한 줄에 JSON 하나). PMCID·PMID·DOI·제목 순으로 논문을 찾는다
ABSTRACT_RECORDS = ("추가수집_2026-12-25/작업기록/확인한논문.jsonl",)
# 본문도 초록도 공개되지 않아 검색할 수 없는 논문과 이유. 목록과 다르면 check_rag_chunks.py가 멈춘다
NO_TEXT_PAPERS = {
    "PMID39013659": "짧은 편지 글이라 초록이 없고 본문도 공개되지 않음(2026-12-27 확인)",
}

RAG_DIR = "RAG"  # 결과 폴더 아래
CHUNKS_FILE = "rag_chunks.csv"
LINKS_FILE = "evidence_chunk_link.csv"
PAPERS_FILE = "papers_check.csv"
UNLINKED_FILE = "unlinked.csv"

# 근거 카드에 원문을 그대로 보여 주므로 조각끼리 겹치게 만들지 않는다
DEFAULT_MAX_CHARS = 1000

# 원문 대조
SAMPLE_SIZE = 100
SAMPLE_SEED = 20261224


def rag_folder(out_dir: str, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """조각 파일 폴더. 시험할 때는 환경변수 FITCH_RAG_DIR로 바꾼다"""
    return os.environ.get("FITCH_RAG_DIR") or os.path.join(out_dir, RAG_DIR, str(max_chars))
