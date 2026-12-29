from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import APIException

from .models import BenchItem, Project, ProjectVersion
from .serializers import ConditionsSerializer


class ConditionVersionConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "조건이 변경되었습니다. 최신 프로젝트를 조회하세요."


@transaction.atomic
def update_conditions(project, condition_version, conditions):
    """조건이 바뀌면 새 버전을 만든다. 지난 버전을 보고 보낸 요청은 409로 거절한다."""
    # 동시에 고쳐도 버전 번호가 겹치지 않게 프로젝트 행을 잠근다.
    project = Project.objects.select_for_update().get(pk=project.pk)
    current = project.current_condition
    if current.version != condition_version:
        raise ConditionVersionConflict
    # 보내지 않은 선택 항목은 비운 것으로 본다 (조건 전체를 바꾸는 요청).
    values = {
        field.source: conditions.get(field.source)
        for field in ConditionsSerializer().fields.values()
    }
    if any(getattr(current, field) != value for field, value in values.items()):
        ProjectVersion.objects.create(project=project, version=current.version + 1, **values)
    return project


@transaction.atomic
def save_bench(project, values):
    """보낸 항목만 바꾼다. 계속 담겨 있는 성분은 담은 시각을 남긴다."""
    project = Project.objects.select_for_update().get(pk=project.pk)
    if "bench_ph" in values:
        project.bench_ph = values["bench_ph"]
        project.save(update_fields=["bench_ph"])
    if "bench" in values:
        ids = [item["ingredient_id"] for item in values["bench"]]
        project.bench_items.exclude(ingredient_id__in=ids).delete()
        for item in values["bench"]:
            BenchItem.objects.update_or_create(
                project=project,
                ingredient_id=item["ingredient_id"],
                defaults={"conc_pct": item.get("conc_pct")},
            )
