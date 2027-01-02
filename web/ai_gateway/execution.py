"""성분 상담 실행: 프로젝트 문맥을 담아 연산 서버를 부르고 대화를 남긴다.

실행 기록(ai_runs), 사용 횟수, 중복 실행 방지는 아직 없다.
"""

import uuid

from django.db import transaction
from workspace.models import ChatMessage

from .client import run_ai

# 연산 서버에 함께 보내는 직전 대화 수. 팀에서 정하기 전의 임시 값이다.
HISTORY_LIMIT = 6


def _number(value):
    return None if value is None else float(value)


def build_payload(project, run_id, data):
    """소유자 확인을 마친 프로젝트만 받는다. 값이 없으면 None이다."""
    recent = list(
        project.messages.filter(channel=ChatMessage.Channel.LAB).order_by("-message_id")[
            :HISTORY_LIMIT
        ]
    )[::-1]
    answers = [m for m in recent if m.role == ChatMessage.Role.ASSISTANT]
    return {
        "run_id": str(run_id),
        "feature": data["feature"],
        "action": data["action"],
        "message": data["message"],
        "project": {
            "condition_version": project.current_version,
            "market_country": project.target_country,
            "product_type": project.product_type,
            "skin_concerns": project.skin_concerns,
            "target_effects": project.target_effects,
        },
        "bench": {
            "ph": _number(project.bench_ph),
            "items": [
                {"ingredient_id": item.ingredient_id, "conc_pct": _number(item.conc_pct)}
                for item in project.bench_items.order_by("added_at", "pk")
            ],
        },
        "history": [{"role": m.role, "content": m.content} for m in recent],
        "previous_fact_ids": answers[-1].used_fact_ids if answers else [],
    }


@transaction.atomic
def _save_messages(project, data, result):
    """같은 요청 번호로 다시 와도 대화는 한 번만 남는다. 모의 결과는 남기지 않는다."""
    rows = {
        ChatMessage.Role.USER: {"content": data["message"]},
        ChatMessage.Role.ASSISTANT: {
            "content": result["answer"],
            "sources": result["sources"],
            "answer_status": result["answer_status"],
            "used_fact_ids": result["used_fact_ids"],
        },
    }
    for role, values in rows.items():
        ChatMessage.objects.get_or_create(
            project=project,
            request_id=str(data["request_id"]),
            role=role,
            defaults={
                "channel": ChatMessage.Channel.LAB,
                "condition_version": project.current_version,
                **values,
            },
        )


def execute(project, data):
    """화면에 돌려줄 값. 연산 서버에 닿지 못하면 AiServerError다."""
    run_id = uuid.uuid4()
    response = run_ai(build_payload(project, run_id, data))
    if response["status"] == "success" and not response["mock"]:
        _save_messages(project, data, response["result"])
    return {
        "run_id": str(run_id),
        **{key: response.get(key) for key in ("status", "mock", "result", "error")},
    }
