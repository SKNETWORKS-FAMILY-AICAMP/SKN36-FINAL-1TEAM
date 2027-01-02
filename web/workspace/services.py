"""프로젝트 · 조건 버전 · 실험대 저장. 소유자 확인을 마친 값만 받는다."""

from django.db import IntegrityError, transaction
from rest_framework.exceptions import APIException, ValidationError

from .models import BenchItem, Project, ProjectVersion
from .serializers import PRODUCT_CODES


class StaleCondition(APIException):
    status_code = 409
    default_code = "stale_condition"
    default_detail = "다른 곳에서 개발 조건이 바뀌었어요. 새로고침한 뒤 다시 저장해 주세요."


def _version_fields(conditions):
    return {
        "target_country": conditions["market_country"],
        "target_qty": conditions["quantity"],
        "budget_10k_krw": conditions["budget"],
        "volume_ml": conditions["volume_ml"],
        "launch_date": conditions["launch_date"],
    }


@transaction.atomic
def create_project(user, product_name, conditions):
    project = Project.objects.create(
        user=user,
        title=product_name,
        target_country=conditions["market_country"],
        product_type=PRODUCT_CODES[conditions["product_type"]],
    )
    ProjectVersion.objects.create(project=project, version=1, **_version_fields(conditions))
    return project


@transaction.atomic
def update_conditions(project, condition_version, conditions):
    """이전 조건을 남기고 새 버전을 만든다. 화면이 본 버전이 최신이 아니면 거절한다."""
    locked = Project.objects.select_for_update().get(pk=project.pk)
    if locked.current_version != condition_version:
        raise StaleCondition
    previous = locked.versions.get(version=condition_version)
    locked.current_version = condition_version + 1
    locked.target_country = conditions["market_country"]
    locked.product_type = PRODUCT_CODES[conditions["product_type"]]
    locked.save(update_fields=["current_version", "target_country", "product_type"])
    ProjectVersion.objects.create(
        project=locked,
        version=locked.current_version,
        extra_requirements=previous.extra_requirements,
        **_version_fields(conditions),
    )


def save_bench(project, data):
    try:
        with transaction.atomic():
            locked = Project.objects.select_for_update().get(pk=project.pk)
            if "bench_ph" in data:
                locked.bench_ph = data["bench_ph"]
                locked.save(update_fields=["bench_ph"])
            if "bench" in data:
                _replace_bench(locked, data["bench"])
    except IntegrityError as exc:
        # PostgreSQL에서는 성분 표에 없는 번호를 저장할 수 없다.
        raise ValidationError({"bench": ["저장할 수 없는 성분 번호가 있어요."]}) from exc


def _replace_bench(project, items):
    wanted = {item["ingredient_id"]: item for item in items}
    BenchItem.objects.filter(project=project).exclude(ingredient_id__in=wanted).delete()
    for ingredient_id, item in wanted.items():
        defaults = {}
        if "concentration_percent" in item:
            defaults["conc_pct"] = item["concentration_percent"]
        BenchItem.objects.update_or_create(
            project=project, ingredient_id=ingredient_id, defaults=defaults
        )
