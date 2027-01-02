"""② 성분 추천. 지금은 고정된 모의 후보를 순서대로 고른다. 후보는 코드가 고른다."""

# 실제 성분 번호와 겹치지 않는 모의 번호.
MOCK_CANDIDATES = ("MOCK-ING-001", "MOCK-ING-002", "MOCK-ING-003", "MOCK-ING-004")


def pick_addition(excluded: set[str]) -> str | None:
    """실험대에 있거나 규제에 걸린 성분을 뺀 첫 후보."""
    return next((item for item in MOCK_CANDIDATES if item not in excluded), None)
