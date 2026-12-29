"""새 논문을 붙인 표가 붙이기 전 값을 그대로 담고 있는지 본다 (verify_outputs.py --base-dir)"""

PAPERS, EVIDENCE, INGREDIENTS, RELATED = (
    "papers.csv",
    "evidence.csv",
    "ingredients.csv",
    "ingredient_related.csv",
)
GROWN = (PAPERS, EVIDENCE, INGREDIENTS, RELATED)  # 새 논문을 붙이면 달라질 수 있는 표
GRADED = ("effect_codes", "effect_basis")  # 13이 논문을 다시 세어 고치는 칸


def without_grades(row: dict) -> dict:
    return {column: value for column, value in row.items() if column not in GRADED}


def changed_rows(name: str, before: list[dict], after: list[dict]) -> list[str]:
    """붙이는 일이 아닌데 바뀐 곳. 논문·근거는 뒤에 더하기만, 성분은 효능 칸만 바뀔 수 있다"""
    if name in (PAPERS, EVIDENCE):
        same = after[: len(before)] == before
    elif name == INGREDIENTS:
        same = list(map(without_grades, before)) == list(map(without_grades, after))
    else:
        same = before == after
    return [] if same else [f"{name}: 새 논문을 붙이면서 전에 있던 값이 바뀌거나 빠짐"]
