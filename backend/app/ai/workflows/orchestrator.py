"""어떤 Agent를 어떤 순서로 부를지 규칙으로 정한다. 버튼 action이 질문 글보다 먼저다.

기능별 Agent 배정과 단어 목록은 초안이다.
"""

from dataclasses import dataclass

from backend.app.ai.schemas import Action, AnswerStatus, Feature, RunRequest
from backend.app.ai.workflows import question


@dataclass(frozen=True)
class Plan:
    steps: tuple[str, ...] = ()
    action: Action | None = None
    # 실행하지 않고 바로 답하는 경우(되묻기, 범위 밖).
    answer_status: AnswerStatus | None = None
    answer: str = ""
    # 직접 입력한 질문에서 찾은 효능과 성분 번호.
    effects: tuple[str, ...] = ()
    ingredient_ids: tuple[str, ...] = ()
    # 설명할 성분 (번호, 대표 이름).
    ingredients: tuple[tuple[str, str], ...] = ()


# 앞에 있는 규칙이 먼저다. "빼"처럼 짧은 말은 다른 낱말에 섞이지 않게 적는다.
INGREDIENT_RULES: tuple[tuple[Action | str, tuple[str, ...]], ...] = (
    (Action.REMOVE, ("빼줘", "빼고", "뺄", "빼면", "제거")),
    ("regulation", ("규제", "한도", "금지", "허용", "배합")),
    (Action.REVIEW, ("검토", "조합", "충돌", "같이 써", "실험", "a/b")),
    (Action.ADD, ("추천", "더할", "추가", "넣을", "좋은 성분")),
)
STEP_RULES: dict[Feature, tuple[tuple[str, tuple[str, ...]], ...]] = {
    Feature.PLANNING: (
        ("market", ("시장", "수출", "국가", "판매")),
        ("request", ("제조사", "제조 업체", "oem", "odm", "견적", "문의")),
    ),
    Feature.MARKETING: (
        ("strategy", ("기획", "전략", "컨셉", "타깃", "포지셔닝")),
        ("content", ("홍보", "광고", "문구", "콘텐츠", "sns")),
    ),
}

# 앞에서 말한 성분을 가리키는 말
REFERRING = ("그 성분", "그성분", "그 원료", "이 성분", "이성분", "그거", "그건", "그것", "방금")
WHICH_ONE = "어떤 성분을 말하는지 이름을 알려 주세요."
OUT_OF_SCOPE = "화장품 성분·기획·마케팅과 관련된 질문에 답할 수 있어요."


def make_plan(run: RunRequest) -> Plan:
    text = run.message.lower()
    if run.feature is Feature.INGREDIENT:
        return _ingredient_plan(run, text)
    if run.action is not None:
        return _clarify("성분 버튼은 성분 상담에서 사용해 주세요.")

    steps = tuple(step for step, words in STEP_RULES[run.feature] if _has(text, words))
    # "마케팅"만 말하면 전략이다. 문구를 달라고 하면 홍보 콘텐츠만 부른다.
    if not steps and run.feature is Feature.MARKETING and "마케팅" in text:
        steps = ("strategy",)
    if not steps:
        return Plan(answer_status=AnswerStatus.OUT_OF_SCOPE, answer=OUT_OF_SCOPE)
    # 홍보 문구는 만든 뒤에 광고 표현을 점검한다.
    if "content" in steps:
        steps = (*steps, "regulation")
    if {"market", "strategy"} & set(steps) and not _country(run):
        return _clarify("판매할 국가를 먼저 알려 주세요.")
    return Plan(steps=steps)


def _ingredient_plan(run: RunRequest, text: str) -> Plan:
    intent: Action | str | None = run.action or next(
        (name for name, words in INGREDIENT_RULES if _has(text, words)), None
    )
    effects = question.find_effects(text)
    if intent is None:
        mentions = question.lookup_mentions(run.message)
        if mentions:
            return _named_plan(run, mentions, effects)
        if mentions is not None and _has(text, REFERRING):
            return _referred_plan(run, effects)
        # 효능만 묻고 성분 이름이 없으면 "더할 성분 찾기" 버튼과 같은 길이다.
        # DB를 읽지 못했으면(None) 성분이 없다고 보지 않는다.
        if mentions is None or not effects:
            return Plan(answer_status=AnswerStatus.OUT_OF_SCOPE, answer=OUT_OF_SCOPE)
        intent = Action.ADD

    has_items = bool(run.bench and run.bench.items)
    if intent is Action.ADD:
        # 질문에 효능이 없으면 프로젝트의 목표 효능을 쓴다.
        if not effects and run.project and run.project.target_effects:
            effects = question.find_effects(" ".join(run.project.target_effects))
        if not effects:
            return _clarify("원하는 효능을 먼저 알려 주세요.")
        return Plan(steps=("ingredient", "regulation"), action=Action.ADD, effects=effects)
    if not has_items:
        return _clarify("실험대에 성분을 먼저 담아 주세요.")
    if intent == "regulation":
        return Plan(steps=("regulation",))
    if intent is Action.REMOVE:
        return Plan(steps=("ingredient",), action=Action.REMOVE)
    return Plan(steps=("regulation", "experiment"), action=Action.REVIEW)


def _named_plan(
    run: RunRequest, mentions: list[question.Mention], effects: tuple[str, ...]
) -> Plan:
    for mention in mentions:
        if len(mention.matches) > 1:
            names = ", ".join(name for _, name in mention.matches[:10])
            return _clarify(f"'{mention.text}'에 해당하는 성분이 여러 개예요: {names}")
    if len(mentions) > 2:
        return _clarify("성분은 한 번에 두 개까지 물어봐 주세요.")
    project = run.project
    if not (project and project.market_country and project.product_type):
        return _clarify("판매할 국가와 제품 유형을 먼저 알려 주세요.")
    ingredients = tuple(mention.matches[0] for mention in mentions)
    return Plan(
        steps=("consult",),
        effects=effects,
        ingredient_ids=tuple(key for key, _ in ingredients),
        ingredients=ingredients,
    )


def _referred_plan(run: RunRequest, effects: tuple[str, ...]) -> Plan:
    """ "그 성분"은 성분 이름이 마지막으로 나온 대화에서 찾는다. 여럿이면 되묻는다."""
    for message in reversed(run.history):
        mentions = question.lookup_mentions(message.content)
        if not mentions:
            continue
        if len(mentions) > 1:
            names = ", ".join(mention.text for mention in mentions[:10])
            return _clarify(f"어느 성분을 말하는지 알려 주세요: {names}")
        return _named_plan(run, mentions, effects)
    return _clarify(WHICH_ONE)


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)


def _country(run: RunRequest) -> str | None:
    return run.project.market_country if run.project else None


def _clarify(answer: str) -> Plan:
    return Plan(answer_status=AnswerStatus.NEEDS_CLARIFICATION, answer=answer)
