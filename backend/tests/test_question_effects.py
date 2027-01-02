import pytest

from backend.app.ai.retrieval.question_effects import question_effects


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("레티놀이 주름에 효과 있나요?", {"주름"}),
        ("건조하고 민감한 피부용 크림", {"보습", "진정"}),
        ("기미랑 색소 침착을 줄이는 성분", {"미백"}),
        ("붉고 예민한 지성 피부", {"진정", "피지"}),
        ("바르면 하얘지고 젊어져?", {"미백", "주름"}),
        ("UV 차단 세럼", {"자외선"}),
        ("여드름에 좋은 성분", {"피지"}),
        ("뾰루지 가라앉히는 성분", {"피지"}),
        ("블랙헤드랑 면포 줄이기", {"피지"}),
        ("모공, 각질, 장벽, 항산화", {"피지", "각질", "장벽", "항산화"}),
        ("붉은 피부에 괜찮아?", {"진정"}),
        ("피부가 따가운데 써도 돼?", {"진정"}),
        ("자극을 줄여 줘?", {"진정"}),
        ("염증에 좋아?", {"진정"}),
        ("트러블에 효과 있어?", {"피지"}),
        ("기름진 피부에 좋아?", {"피지"}),
        ("피부가 당겨", {"보습"}),
        ("피부가 환해져?", {"미백"}),
        ("거뭇한 피부", {"미백"}),
        ("화이트닝 돼?", {"미백"}),
        ("다크 스팟 줄어?", {"미백"}),
        ("색소가 옅어져?", {"미백"}),
        ("피부가 처졌어", {"주름"}),
        ("나이아신아마이드 넣어도 되나요?", set()),
        ("", set()),
    ],
)
def test_finds_effects(question: str, expected: set[str]) -> None:
    assert question_effects(question) == expected


@pytest.mark.parametrize(
    "question",
    [
        "가수분해 콜라겐이 뭐예요?",
        "특수분말 원료",
        "진정한 비건 브랜드",
        "유지성분 비율",
        "붉은토끼풀추출물이 뭐예요?",
        "색소를 넣어도 돼?",
        "자극적이지 않은 향",
        "담당기관이 어디예요?",
        "뒤처진 브랜드",
    ],
)
def test_ignores_words_inside_other_words(question: str) -> None:
    assert question_effects(question) == set()


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("건조하고 민감한 지성 피부인데 레티놀 주름에 좋아?", {"주름"}),
        ("민감성 피부에 레티놀 주름 효과 있어?", {"주름"}),
        ("지성인데 미백 되는 성분", {"미백"}),
        ("피부가 건조해서 그런데 각질에 좋아?", {"각질"}),
        ("지성 피부에 좋은 성분", {"피지"}),
        ("건조한 피부 톤 개선", {"보습", "미백"}),
        ("보습이랑 주름", {"보습", "주름"}),
    ],
)
def test_skin_state_is_not_the_asked_effect(question: str, expected: set[str]) -> None:
    assert question_effects(question) == expected
