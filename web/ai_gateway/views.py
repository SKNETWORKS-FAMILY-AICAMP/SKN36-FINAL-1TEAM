from django.shortcuts import get_object_or_404
from projects.models import Project
from projects.serializers import ConditionsSerializer
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .client import AiServerError, run_ai
from .models import AiRun


class AiRunSerializer(serializers.ModelSerializer):
    message = serializers.CharField(max_length=2000)

    class Meta:
        model = AiRun
        fields = ["id", "condition_version", "feature", "message", "status", "result", "created_at"]
        read_only_fields = ["id", "condition_version", "status", "result", "created_at"]


class ProjectAiRunsView(APIView):
    """새 AI 기능을 만들 때 참고할 기본 흐름.

    소유자 확인 → 실행 기록 생성 → FastAPI 계산 → Django가 결과 저장 → 응답
    """

    def get(self, request, project_id):
        project = get_object_or_404(Project.objects.owned_by(request.user), pk=project_id)
        return Response(AiRunSerializer(project.ai_runs.all()[:50], many=True).data)

    def post(self, request, project_id):
        project = get_object_or_404(Project.objects.owned_by(request.user), pk=project_id)
        serializer = AiRunSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        condition = project.current_condition
        run = serializer.save(project=project, condition_version=condition.version)

        try:
            # 이메일 같은 회원 정보는 연산 서버로 보내지 않는다.
            run.result = run_ai(
                {
                    "run_id": str(run.id),
                    "project_id": str(project.pk),
                    "condition_version": condition.version,
                    "feature": run.feature,
                    "message": run.message,
                    "conditions": ConditionsSerializer(condition).data,
                }
            )
        except AiServerError:
            run.status = AiRun.Status.FAILED
            run.save(update_fields=["status"])
            return Response(
                {
                    "detail": "AI 응답을 받지 못했어요. 잠시 후 다시 시도해 주세요.",
                    "run_id": run.id,
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        run.status = AiRun.Status.SUCCEEDED
        run.save(update_fields=["status", "result"])
        return Response(AiRunSerializer(run).data, status=status.HTTP_201_CREATED)
