"""실험 노트 API. 남의 프로젝트는 없는 것처럼 404로 답한다(workspace.api.own_project)."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from workspace.api import own_project

from . import services
from .serializers import (
    AbTestSerializer,
    FolderSerializer,
    FolderWriteSerializer,
    NoteSerializer,
    NoteWriteSerializer,
)


class NoteListView(APIView):
    def get(self, request, project_id):
        project = own_project(request, project_id)
        return Response(NoteSerializer(services.latest_notes(project), many=True).data)

    def post(self, request, project_id):
        project = own_project(request, project_id)
        serializer = NoteWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        note = services.save_note(project, serializer.validated_data)
        return Response(NoteSerializer(note).data, status=status.HTTP_201_CREATED)


class FolderListView(APIView):
    def get(self, request, project_id):
        project = own_project(request, project_id)
        return Response(FolderSerializer(services.folders(project), many=True).data)

    def post(self, request, project_id):
        project = own_project(request, project_id)
        serializer = FolderWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        folder = services.create_folder(project, serializer.validated_data)
        return Response(FolderSerializer(folder).data, status=status.HTTP_201_CREATED)


class ExperimentView(APIView):
    """화면의 "이 실험 기록을 삭제할까요?" 카드는 experiment_id로 구분하므로 실험 단위로 지운다."""

    def delete(self, request, project_id, experiment_id):
        project = own_project(request, project_id)
        services.delete_experiment(project, experiment_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class AbTestListView(APIView):
    def get(self, request, project_id):
        project = own_project(request, project_id)
        return Response(AbTestSerializer(services.ab_tests(project), many=True).data)


class AbTestView(APIView):
    """비교 기록 삭제. 실험 삭제가 409(used_in_ab_test)일 때 화면이 안내하는 "비교 기록 지우기"."""

    def delete(self, request, project_id, ab_id):
        project = own_project(request, project_id)
        services.delete_ab_test(project, ab_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
