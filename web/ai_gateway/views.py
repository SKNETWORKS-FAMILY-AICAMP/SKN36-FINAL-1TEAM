from datetime import timedelta

from accounts.models import User
from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from projects.models import Project
from projects.serializers import BenchItemSerializer, ConditionsSerializer
from rest_framework import serializers, status
from rest_framework.exceptions import Throttled
from rest_framework.response import Response
from rest_framework.views import APIView

from .client import AiServerError, run_ai
from .models import AiRun, AiUsage, ChatMessage

UNFINISHED = (AiRun.Status.PENDING, AiRun.Status.RUNNING)
# 화면 구분(feature) 중 대화를 남기는 것. 값은 대화 채널이다.
CHAT_CHANNELS = {AiRun.Feature.INGREDIENT: ChatMessage.Channel.LAB}
ANSWER_STATUSES = ("answered", "needs_clarification", "insufficient_evidence", "out_of_scope")
CHAT_HISTORY_LIMIT = 100


class AiRunSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="run_id", read_only=True)
    request_id = serializers.UUIDField()
    result = serializers.JSONField(source="output", read_only=True)
    message = serializers.CharField(max_length=2000)

    class Meta:
        model = AiRun
        fields = [
            "id",
            "request_id",
            "condition_version",
            "feature",
            "message",
            "status",
            "result",
            "created_at",
        ]
        read_only_fields = ["condition_version", "status", "created_at"]


def fail_abandoned_runs(project):
    """서버가 도중에 꺼지면 '실행 중'으로 남는다. 응답할 수 없는 시간이 지나면 실패로 바꾼다."""
    limit = timezone.now() - timedelta(seconds=settings.AI_RUN_ABANDONED_SECONDS)
    project.ai_runs.filter(status__in=UNFINISHED, created_at__lt=limit).update(
        status=AiRun.Status.FAILED
    )


def get_or_create_run(user, project, serializer):
    """같은 요청 번호면 기존 실행을, 처음이면 새 실행을 돌려준다. (실행, 새로 만들었는지)"""
    with transaction.atomic():
        # 버튼을 연달아 눌러도 회원별로 한 번에 하나씩 확인한다.
        User.objects.select_for_update().get(pk=user.pk)
        existing = project.ai_runs.filter(
            request_id=serializer.validated_data["request_id"]
        ).first()
        if existing:
            return existing, False
        usage, _ = AiUsage.objects.get_or_create(user=user, day=timezone.localdate())
        if usage.count >= settings.AI_DAILY_LIMIT:
            raise Throttled(
                detail="오늘 쓸 수 있는 AI 요청을 모두 썼어요. 내일 다시 이용해 주세요."
            )
        usage.count += 1
        usage.save(update_fields=["count"])
        version = project.current_condition.version
        run = serializer.save(project=project, condition_version=version)
        save_message(run, ChatMessage.Role.USER, run.message)
        return run, True


def save_message(run, role, content, answer_status=None):
    channel = CHAT_CHANNELS.get(run.feature)
    if channel:
        ChatMessage.objects.create(
            project_id=run.project_id,
            condition_version=run.condition_version,
            run=run,
            request_id=str(run.request_id),
            channel=channel,
            role=role,
            content=content,
            answer_status=answer_status,
        )


def save_answer(run, result):
    """검증을 통과해 돌아온 답변만 대화에 남긴다."""
    answer = result.get("answer")
    if not answer:
        return
    state = result.get("status")
    if state == "needs_approval":  # 제안을 담은 답변도 대화에서는 '답변'이다
        state = "answered"
    save_message(
        run, ChatMessage.Role.ASSISTANT, answer, state if state in ANSWER_STATUSES else None
    )


def change_status(run, before, after, **values):
    """그사이 실패로 끝난 실행은 되돌리지 않는다. 바뀌었으면 True."""
    changed = AiRun.objects.filter(pk=run.pk, status=before).update(status=after, **values)
    run.refresh_from_db()
    return bool(changed)


def run_response(run, created=False):
    if run.status == AiRun.Status.FAILED:
        return Response(
            {
                "detail": "AI 응답을 받지 못했어요. 잠시 후 다시 시도해 주세요.",
                "run_id": run.run_id,
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )
    code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    if run.status in UNFINISHED:
        code = status.HTTP_202_ACCEPTED
    return Response(AiRunSerializer(run).data, status=code)


def workbench(project):
    """FastAPI로 보내는 실험대. 성분 이름은 참조 DB를 읽는 FastAPI가 안다."""
    items = BenchItemSerializer(project.bench_items.all(), many=True).data
    return [
        {**item, "concentration_percent": _number(item["concentration_percent"])} for item in items
    ]


def _number(value):
    return None if value is None else float(value)


class ChatMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatMessage
        fields = [
            "message_id",
            "role",
            "content",
            "answer_status",
            "condition_version",
            "created_at",
        ]


class ProjectChatMessagesView(APIView):
    """GET ?channel=lab: 최근 대화를 오래된 것부터."""

    def get(self, request, project_id):
        project = get_object_or_404(Project.objects.owned_by(request.user), pk=project_id)
        channel = request.query_params.get("channel", ChatMessage.Channel.LAB)
        recent = project.chat_messages.filter(channel=channel).order_by("-message_id")
        messages = list(recent[:CHAT_HISTORY_LIMIT])[::-1]
        return Response(ChatMessageSerializer(messages, many=True).data)


class ProjectAiRunsView(APIView):
    """새 AI 기능을 만들 때 참고할 기본 흐름.

    소유자 확인 → 요청 번호 확인 → 실행 기록 생성 → FastAPI 계산 → Django가 결과 저장 → 응답
    """

    def get(self, request, project_id):
        project = get_object_or_404(Project.objects.owned_by(request.user), pk=project_id)
        fail_abandoned_runs(project)
        return Response(AiRunSerializer(project.ai_runs.all()[:50], many=True).data)

    def post(self, request, project_id):
        project = get_object_or_404(Project.objects.owned_by(request.user), pk=project_id)
        serializer = AiRunSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        fail_abandoned_runs(project)
        run, created = get_or_create_run(request.user, project, serializer)
        if not created:
            return run_response(run)

        condition = project.condition_versions.get(version=run.condition_version)
        if not change_status(run, AiRun.Status.PENDING, AiRun.Status.RUNNING):
            return run_response(run)
        try:
            # 이메일 같은 회원 정보는 연산 서버로 보내지 않는다.
            result = run_ai(
                {
                    "run_id": str(run.run_id),
                    "project_id": str(project.pk),
                    "condition_version": condition.version,
                    "feature": run.feature,
                    "message": run.message,
                    "conditions": ConditionsSerializer(condition).data,
                    "workbench": workbench(project),
                }
            )
            if change_status(run, AiRun.Status.RUNNING, AiRun.Status.SUCCESS, output=result):
                save_answer(run, result)
        except AiServerError:
            change_status(run, AiRun.Status.RUNNING, AiRun.Status.FAILED)
        return run_response(run, created=True)
