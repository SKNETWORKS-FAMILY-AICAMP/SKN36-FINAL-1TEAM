"""논문 검색의 공용 설정. 적재(data/pipelines)와 검색(백엔드)이 같은 값을 쓰도록 여기에만 둔다."""

from dataclasses import dataclass

VECTOR_INDEX = "chunk_embedding"
KEYWORD_INDEX = "chunk_content"
KEYWORD_ANALYZER = "english"  # 논문이 영어라 어미를 떼고 견준다
# 참조 데이터 PostgreSQL(core/reference_db.py)과 같은 길이로 둔다
NEO4J_CONNECT_TIMEOUT_SECONDS = 5
NEO4J_QUERY_TIMEOUT_SECONDS = 30
# 끊겼을 때 다시 시도하는 시간. 부르는 쪽 대기(기본 10초, core/team_api.py)보다 짧게 둔다
NEO4J_RETRY_SECONDS = 3


@dataclass(frozen=True)
class EmbedModel:
    """임베딩 모델 하나. 모델이나 앞말을 바꾸면 모든 조각의 벡터를 다시 만들어야 한다"""

    name: str
    dimensions: int
    max_tokens: int
    query_prefix: str
    passage_prefix: str
    source: str


EMBED_MODEL = EmbedModel(
    name="multilingual-e5-small",
    dimensions=384,
    max_tokens=512,
    query_prefix="query: ",
    passage_prefix="passage: ",
    source="huggingface.co/intfloat/multilingual-e5-small (MIT)",
)
