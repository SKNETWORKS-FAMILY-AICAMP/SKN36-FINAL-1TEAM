"""실험 노트 · A/B 비교 저장 규칙. 소유자 확인을 마친 Project만 받는다."""

from django.db.models import OuterRef, Subquery
from workspace.models import LabNote


def latest_notes(project):
    """실험마다 가장 높은 버전 하나. 최근에 저장 · 편집한 실험이 먼저 온다.

    최고 버전도 같은 프로젝트 안에서만 찾는다. 다른 프로젝트의 행이 내 목록을 가리지 않게.
    """
    newest = (
        LabNote.objects.filter(
            project_id=OuterRef("project_id"), experiment_id=OuterRef("experiment_id")
        )
        .order_by("-experiment_version")
        .values("experiment_version")[:1]
    )
    return project.notes.filter(experiment_version=Subquery(newest)).order_by(
        "-created_at", "-experiment_no", "-note_id"
    )
