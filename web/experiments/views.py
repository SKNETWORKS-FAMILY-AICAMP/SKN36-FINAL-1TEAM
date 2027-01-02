"""실험 노트 API. 남의 프로젝트는 없는 것처럼 404로 답한다(workspace.api.own_project)."""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from workspace.api import own_project

from . import services
from .serializers import NoteSerializer, NoteWriteSerializer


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
