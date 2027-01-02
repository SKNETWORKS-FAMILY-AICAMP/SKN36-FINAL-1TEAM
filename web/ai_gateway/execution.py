"""성분 상담 실행: 프로젝트 문맥을 담아 연산 서버를 부르고 기록과 대화를 남긴다."""

import uuid
from time import perf_counter

from django.db import transaction
from workspace.models import ChatMessage

from . import runs
from .client import AiServerError, run_ai

# 연산 서버에 함께 보내는 직전 대화 수. 팀에서 정하기 전의 임시 값이다.
HISTORY_LIMIT = 6
UNAVAILABLE = {
    "code": "ai_unavailable",
    "message": "AI 서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",
}
INTERNAL_ERROR = {"code": "internal_error", "message": "AI 분석 중 문제가 생겼어요."}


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


def _save_messages(run, project, data, result):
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
                "run": run,
                "channel": ChatMessage.Channel.LAB,
                "condition_version": project.current_version,
                **values,
            },
        )


def _save_response(run, project, data, response, latency_ms):
    """기록과 대화를 함께 저장한다. 그사이 중단으로 처리된 실행이면 저장하지 않는다."""
    usage = response.get("usage") or {}
    error = response.get("error")
    saved = runs.finish(
        run,
        response["status"],
        output={"mock": response["mock"], "result": response.get("result"), "error": error},
        error=(error or {}).get("code", ""),
        latency_ms=latency_ms,
        tokens_in=usage.get("tokens_in"),
        tokens_out=usage.get("tokens_out"),
        **{k: usage.get(k) or "" for k in ("model", "adapter_version", "prompt_version")},
    )
    if not saved:
        return
    runs.save_steps(run, response.get("trace") or [])
    if response["status"] == "success" and not response["mock"]:
        _save_messages(run, project, data, response["result"])


def _screen_data(run):
    output = run.output or {}
    return {
        "run_id": str(run.run_id),
        "status": run.status,
        **{key: output.get(key) for key in ("mock", "result", "error")},
    }


def execute(project, data):
    """화면에 돌려줄 값. 같은 요청 번호면 다시 실행하지 않고 기존 실행의 상태를 돌려준다.

    연산 서버에 닿지 못하면 AiServerError, 하루 횟수를 다 썼으면 DailyLimitExceeded다.
    """
    runs.close_stale(project.user)
    run_id = uuid.uuid4()
    payload = build_payload(project, run_id, data)
    run, created = runs.start(project, data["request_id"], run_id, payload)
    if not created:
        return _screen_data(run)

    started = perf_counter()

    def latency_ms():
        return round((perf_counter() - started) * 1000)

    try:
        response = run_ai(payload)
        with transaction.atomic():
            _save_response(run, project, data, response, latency_ms())
    except AiServerError:
        runs.fail(run, UNAVAILABLE, latency_ms=latency_ms())
        raise
    except Exception:
        # 답의 모양이 다르거나 저장하지 못했다. 실행 중으로 남지 않게 끝낸다.
        runs.fail(run, INTERNAL_ERROR, latency_ms=latency_ms())
        raise
    run.refresh_from_db()
    return _screen_data(run)
