"""실험 노트 · A/B 비교 저장 규칙. 소유자 확인을 마친 Project만 받는다.

저장은 프로젝트 행을 잠근 뒤 한다. 조건 변경 · 실험대 저장(workspace.services)도 같은 행을
잠그므로, 노트가 기록하는 조건 · 실험대는 저장하는 순간의 최신 값이다.
"""

import logging
import uuid

from django.db import transaction
from django.db.models import Max, OuterRef, Subquery
from market.catalog import PRODUCTS
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from workspace.models import LabNote, NoteFolder, Project

logger = logging.getLogger(__name__)

EMPTY_BENCH = "실험대에 성분을 먼저 담아 주세요."  # 화면의 기존 안내와 같다


class SaveFailed(APIException):
    """있어야 할 서버 데이터가 없거나 서로 맞지 않는다. 사용자가 고칠 수 있는 문제가 아니다."""

    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_code = "save_failed"
    default_detail = "문제가 생겨 저장하지 못했어요. 잠시 뒤 다시 시도해 주세요."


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


def _number(value):
    """Decimal을 JSON 숫자로. 비어 있으면 null 그대로 둔다."""
    return None if value is None else float(value)


def _current_condition(project):
    """지금 조건 버전의 행. 없거나 프로젝트와 국가가 다르면 고치지 않고 멈춘다."""
    condition = project.versions.filter(version=project.current_version).first()
    if condition is None or condition.target_country != project.target_country:
        logger.error(
            "노트 저장 중단: 현재 조건 행이 없거나 맞지 않음 project=%s current_version=%s "
            "condition_country=%s project_country=%s",
            project.pk,
            project.current_version,
            getattr(condition, "target_country", None),
            project.target_country,
        )
        raise SaveFailed
    return condition


def build_snapshot(project, condition, bench):
    """노트에 영구 저장하는 모양. 화면 응답(workspace.serializers)과 따로 고정한다."""
    return {
        "condition_version": condition.version,
        "conditions": {
            "market_country": condition.target_country,
            "product_type": PRODUCTS[project.product_type],
            "quantity": condition.target_qty,
            "budget": condition.budget_10k_krw,  # 만 원
            "volume_ml": condition.volume_ml,
            "launch_date": condition.launch_date.isoformat() if condition.launch_date else None,
        },
        "bench": [
            {"ingredient_id": item.ingredient_id, "concentration_percent": _number(item.conc_pct)}
            for item in bench
        ],
        "bench_ph": _number(project.bench_ph),
    }


def _folder(project, folder_id):
    if folder_id is None:
        return None
    folder = NoteFolder.objects.filter(project=project, pk=folder_id).first()
    if folder is None:
        raise ValidationError({"folder_id": ["이 프로젝트에 없는 폴더예요."]})
    return folder


@transaction.atomic
def save_note(project, data):
    """새 실험을 버전 1로 저장한다. 실험 번호는 프로젝트 안에서 차례로 붙인다."""
    project = Project.objects.select_for_update().get(pk=project.pk)
    bench = list(project.bench_items.order_by("added_at", "pk"))
    if not bench:
        raise ValidationError({"bench": [EMPTY_BENCH]})
    condition = _current_condition(project)
    last_no = project.notes.aggregate(n=Max("experiment_no"))["n"] or 0
    return LabNote.objects.create(
        project=project,
        folder=_folder(project, data.get("folder_id")),
        title=data["title"],
        note_kind=LabNote.Kind.NOTE,
        experiment_id=uuid.uuid4(),
        experiment_no=last_no + 1,
        experiment_version=1,
        condition_version=condition.version,
        snapshot=build_snapshot(project, condition, bench),
        content=data["content"],
        source_ids=data.get("source_ids", []),
        used_fact_ids=data.get("used_fact_ids", []),
    )
