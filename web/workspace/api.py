"""프로젝트 · 실험대 · 대화 API. 남의 프로젝트는 없는 것처럼 404로 답한다."""

from ai_gateway import execution
from ai_gateway.client import AiServerError
from ai_gateway.runs import DailyLimitExceeded
from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import serializers, services
from .models import ChatMessage, Project


class AiUnavailable(APIException):
    status_code = 502
    default_code = "ai_unavailable"
    default_detail = execution.UNAVAILABLE["message"]


class DailyLimit(APIException):
    status_code = 429
    default_code = "daily_limit"
    default_detail = (
        f"오늘 쓸 수 있는 AI 질문 {settings.AI_DAILY_LIMIT}번을 모두 썼어요. "
        "내일 다시 질문해 주세요."
    )


def own_projects(request):
    return Project.objects.filter(user=request.user).prefetch_related("versions", "bench_items")


def own_project(request, project_id):
    project = own_projects(request).filter(pk=project_id).first()
    if project is None:
        raise NotFound("프로젝트를 찾을 수 없어요.")
    return project


def validated(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class ProjectListView(APIView):
    def get(self, request):
        projects = own_projects(request).order_by("-created_at")
        return Response([serializers.project_data(p) for p in projects])

    def post(self, request):
        data = validated(serializers.ProjectCreateSerializer, request)
        project = services.create_project(request.user, **data)
        created = own_project(request, project.pk)
        return Response(serializers.project_data(created), status=status.HTTP_201_CREATED)


class ProjectDetailView(APIView):
    def get(self, request, project_id):
        return Response(serializers.project_data(own_project(request, project_id)))


class ConditionsView(APIView):
    def put(self, request, project_id):
        project = own_project(request, project_id)
        data = validated(serializers.ConditionsUpdateSerializer, request)
        services.update_conditions(project, **data)
        return Response(serializers.project_data(own_project(request, project_id)))


class BenchView(APIView):
    def get(self, request, project_id):
        return Response(serializers.bench_data(own_project(request, project_id)))

    def put(self, request, project_id):
        project = own_project(request, project_id)
        services.save_bench(project, validated(serializers.BenchSerializer, request))
        return Response(serializers.bench_data(own_project(request, project_id)))


class ChatMessageView(APIView):
    def get(self, request, project_id):
        project = own_project(request, project_id)
        channel = request.query_params.get("channel", ChatMessage.Channel.LAB)
        if channel not in ChatMessage.Channel.values:
            raise ValidationError({"channel": ["lab 또는 document 여야 해요."]})
        messages = project.messages.filter(channel=channel).order_by("message_id")
        return Response([serializers.message_data(m) for m in messages])


class AiRunView(APIView):
    def post(self, request, project_id):
        project = own_project(request, project_id)
        data = validated(serializers.AiRunSerializer, request)
        try:
            return Response(execution.execute(project, data))
        except AiServerError as exc:
            raise AiUnavailable from exc
        except DailyLimitExceeded as exc:
            raise DailyLimit from exc
