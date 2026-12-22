from backend.app.ai.agents.lab import LabResult
from backend.app.domains.experiments.comparison import ExperimentComparison
from backend.app.domains.experiments.experiment_c import ExperimentCDraft


def asks_about_comparison(message: str) -> bool:
    question = message.casefold()
    return any(
        phrase in question
        for phrase in (
            "a/b",
            "두 실험",
            "차이",
            "응답률",
            "긍정 응답",
            "사용감",
            "몇 명",
            "%p",
            "어느 쪽",
            "왜",
            "이유",
        )
    )


def explain_comparison(comparison: ExperimentComparison, message: str) -> LabResult:
    a = comparison.a
    b = comparison.b
    only_a = ", ".join(comparison.only_a) or "없음"
    only_b = ", ".join(comparison.only_b) or "없음"
    parts = [f"{a.name}에만 있는 성분은 {only_a}, {b.name}에만 있는 성분은 {only_b}입니다."]
    if a.evaluation is not None and b.evaluation is not None:
        parts.append(
            f"긍정 응답은 A가 {a.evaluation.participants}명 중 {a.evaluation.positive_responses}명"
            f"({comparison.a_rate_pct:.1f}%), B는 {b.evaluation.participants}명 중 "
            f"{b.evaluation.positive_responses}명({comparison.b_rate_pct:.1f}%)입니다. "
            f"긍정 응답률 차이(B−A)는 {comparison.difference_pp:+.1f}%p입니다."
        )
        if "왜" in message or "이유" in message:
            parts.append(
                "각 긍정 응답 수를 평가 인원으로 나눠 응답률을 계산했어요. "
                "이 기록만으로는 어떤 성분이 사용감에 영향을 줬는지 판단할 수 없어요."
            )
    else:
        parts.append(
            "A와 B의 평가 인원과 긍정 응답 수가 모두 있어야 응답률 차이를 계산할 수 있습니다."
        )

    comparison_is_sample = a.data_mode == "sample" or b.data_mode == "sample"
    prefix = "[시연용 샘플] " if comparison_is_sample else ""
    return LabResult(
        answer=prefix + " ".join(parts),
        data_mode="sample" if comparison_is_sample else "recorded",
        ingredients=[],
    )


def asks_for_c_draft(message: str) -> bool:
    question = message.casefold()
    mentions_c = "실험 c" in question or "c 초안" in question or "실험c" in question
    return mentions_c and any(word in question for word in ("초안", "제안", "만들"))


def explain_c_draft(
    comparison: ExperimentComparison | None, draft: ExperimentCDraft | None
) -> LabResult:
    if draft is not None:
        prefix = "[시연용 샘플] " if draft.data_mode == "sample" else ""
        ingredients = ", ".join(draft.ingredients)
        return LabResult(
            answer=(
                f"{prefix}실험 C 초안으로 {ingredients} 조합을 제안해요. {draft.reason} "
                "초안을 확인한 뒤 실험대에 적용할 수 있어요."
            ),
            data_mode=draft.data_mode,
            ingredients=[],
        )
    if comparison is None:
        answer = "실험 C 초안을 만들려면 현재 조건에서 실험 A와 B를 먼저 비교해주세요."
    elif comparison.difference_pp is None:
        answer = "실험 C의 기준 조합을 고르려면 A와 B의 사용감 평가값을 모두 입력해주세요."
    else:
        answer = "두 실험의 표시 응답률 차이가 0.0%p여서 기준 조합을 자동으로 고르기 어려워요."
    return LabResult(answer=answer, ingredients=[])
