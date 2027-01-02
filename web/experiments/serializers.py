"""실험 노트 API의 응답 모양.

snapshot · 실험 번호 · 버전 · 조건 버전은 서버가 정한다. 요청에 넣어도 쓰지 않는다.
"""

from rest_framework import serializers
from workspace.models import LabNote


class NoteSerializer(serializers.ModelSerializer):
    folder_id = serializers.IntegerField(allow_null=True, read_only=True)
    run_id = serializers.UUIDField(allow_null=True, read_only=True)

    class Meta:
        model = LabNote
        fields = [
            "note_id",
            "folder_id",
            "title",
            "note_kind",
            "experiment_id",
            "experiment_no",
            "experiment_version",
            "condition_version",
            "snapshot",
            "content",
            "source_ids",
            "used_fact_ids",
            "run_id",
            "created_at",
        ]
        read_only_fields = fields
