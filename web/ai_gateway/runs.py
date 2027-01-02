"""AI 실행 기록(ai_runs)과 하루 사용 횟수(ai_usage).

횟수는 실행을 시작할 때 1 늘리고, 실패로 끝나면 돌려준다.
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from workspace.models import AiRun, AiUsage

Status = AiRun.Status
# 서버가 중간에 꺼지면 running으로 남는다. 가장 바깥 제한(60초)이 지나면 끝나지 않을 실행이다.
STALE_AFTER = timedelta(seconds=90)
INTERRUPTED = {"code": "interrupted", "message": "답변을 만들다가 멈췄어요. 다시 질문해 주세요."}


class DailyLimitExceeded(Exception):
    pass


def _usage(run):
    """실행을 시작한 날(한국 시간)의 사용 횟수."""
    return AiUsage.objects.filter(user=run.user_id, day=timezone.localdate(run.created_at))


def _charge(run):
    AiUsage.objects.get_or_create(user=run.user, day=timezone.localdate(run.created_at))
    # 확인과 증가를 한 문장으로 해서 동시에 와도 한도를 넘지 않는다.
    if not _usage(run).filter(count__lt=settings.AI_DAILY_LIMIT).update(count=F("count") + 1):
        raise DailyLimitExceeded


@transaction.atomic
def start(project, request_id, run_id, payload):
    """(실행, 새로 만들었는지). 같은 번호가 이미 있으면 기존 실행을 돌려주고 횟수를 쓰지 않는다.

    한도를 넘으면 DailyLimitExceeded이고 기록도 남지 않는다.
    """
    run, created = AiRun.objects.get_or_create(
        project=project,
        request_id=request_id,
        defaults={
            "run_id": run_id,
            "user": project.user,
            "condition_version": project.current_version,
            "actor": AiRun.Actor.ORCHESTRATOR,
            "workflow": payload["feature"],
            "status": Status.RUNNING,
            # 직전 대화는 chat_messages에 있어 다시 저장하지 않는다.
            "input": {k: v for k, v in payload.items() if k not in ("run_id", "history")},
        },
    )
    if created:
        _charge(run)
    return run, created


@transaction.atomic
def finish(run, status, **values):
    """실행 중일 때만 끝낸다. 이미 끝난 실행이면 아무것도 바꾸지 않고 False다."""
    running = AiRun.objects.filter(pk=run.pk, status=Status.RUNNING)
    if not running.update(status=status, **values):
        return False
    if status == Status.FAILED:
        _usage(run).filter(count__gt=0).update(count=F("count") - 1)
    return True


def fail(run, error, **values):
    output = {"mock": False, "result": None, "error": error}
    return finish(run, Status.FAILED, output=output, error=error["code"], **values)


def close_stale(user):
    """중간에 끊긴 실행을 실패로 바꾸고 횟수를 돌려준다."""
    limit = timezone.now() - STALE_AFTER
    for run in AiRun.objects.filter(user=user, status=Status.RUNNING, created_at__lt=limit):
        fail(run, INTERRUPTED)


def save_steps(run, trace):
    """Agent별 하위 실행. 첫 단계인 orchestrator는 run 자신이라 뺀다."""
    AiRun.objects.bulk_create(
        AiRun(
            user_id=run.user_id,
            project_id=run.project_id,
            parent_run=run,
            condition_version=run.condition_version,
            actor=step["actor"],
            workflow=run.workflow,
            status=step["status"],
            latency_ms=step["latency_ms"],
        )
        for step in trace
        if step["actor"] != AiRun.Actor.ORCHESTRATOR
    )
