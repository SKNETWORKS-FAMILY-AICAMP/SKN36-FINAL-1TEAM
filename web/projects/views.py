from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .models import Project
from .serializers import (
    BenchSerializer,
    ConditionHistorySerializer,
    ConditionUpdateSerializer,
    ProjectRenameSerializer,
    ProjectSerializer,
)
from .services import save_bench, update_conditions


class ProjectViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = ProjectSerializer
    lookup_value_converter = "uuid"

    def get_queryset(self):
        return Project.objects.owned_by(self.request.user).prefetch_related(
            "condition_versions", "bench_items"
        )

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def partial_update(self, request, pk=None):
        """제품 이름만 바꾼다. 조건은 conditions 주소를 쓴다."""
        project = self.get_object()
        serializer = ProjectRenameSerializer(project, data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(ProjectSerializer(serializer.save()).data)

    @action(detail=True, methods=["get", "put"])
    def conditions(self, request, pk=None):
        """GET: 조건 버전 이력 / PUT: 조건 변경"""
        project = self.get_object()
        if request.method == "GET":
            history = project.condition_versions.all()
            return Response(ConditionHistorySerializer(history, many=True).data)
        serializer = ConditionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        project = update_conditions(project, **serializer.validated_data)
        return Response(ProjectSerializer(project).data)

    @action(detail=True, methods=["get", "put"])
    def bench(self, request, pk=None):
        """GET: 실험대 조회 / PUT: 실험대 저장"""
        project = self.get_object()
        if request.method == "PUT":
            serializer = BenchSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            save_bench(project, serializer.validated_data)
            project = self.get_object()  # 저장 전에 읽어 둔 목록을 버리고 다시 읽는다
        data = ProjectSerializer(project).data
        return Response({"bench": data["bench"], "bench_ph": data["bench_ph"]})
