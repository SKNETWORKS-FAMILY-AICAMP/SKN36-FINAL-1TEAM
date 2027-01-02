"""실험 노트 · 노트 폴더 · A/B 비교 저장 규칙. 소유자 확인을 마친 Project만 받는다.

저장은 프로젝트 행을 잠근 뒤 한다. 조건 변경 · 실험대 저장(workspace.services)도 같은 행을
잠그므로, 노트가 기록하는 조건 · 실험대는 저장하는 순간의 최신 값이다.
"""

import logging
import uuid

from django.db import IntegrityError, transaction
from django.db.models import Max, OuterRef, Q, Subquery
from market.catalog import PRODUCTS
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from workspace.models import LabAbTest, LabNote, NoteFolder, Project

logger = logging.getLogger(__name__)

EMPTY_BENCH = "실험대에 성분을 먼저 담아 주세요."  # 화면의 기존 안내와 같다


VERSION_UNIQUE = "lab_notes_version_uq"  # (experiment_id, experiment_version)
STALE = "다른 곳에서 먼저 고친 노트예요. 최신 내용을 다시 불러와 주세요."
NOT_IN_PROJECT = "이 프로젝트에 없는 실험이에요."
DUPLICATE_FOLDER = "다른 폴더 이름을 입력해 주세요."


class CodedConflict(APIException):
    """409 본문: {"detail": 문구, "code": 구분 값}. 화면이 문구 대신 code로 분기할 수 있게 준다.

    detail을 먼저 둔다. 화면 공용 api()는 본문의 첫 글자 값을 메시지로 쓰므로 code가
    메시지로 잡히지 않는다.
    """

    status_code = status.HTTP_409_CONFLICT

    def __init__(self):
        super().__init__({"detail": self.default_detail, "code": self.default_code})


class Conflict(CodedConflict):
    """고치려는 노트보다 새 버전이 이미 있다(버전 검사 · DB 유일 제약 둘 다)."""

    default_code = "note_changed"
    default_detail = STALE


class ConditionChanged(CodedConflict):
    """화면이 보던 조건 버전으로 새 노트를 만들려 했는데 그 사이 조건이 바뀌었다."""

    default_code = "condition_changed"
    default_detail = "개발 조건이 바뀌었어요. 최신 조건을 확인한 뒤 다시 저장해 주세요."


class UsedInAbTest(CodedConflict):
    default_code = "used_in_ab_test"
    default_detail = "A/B 비교에 쓰인 실험은 지울 수 없어요. 비교 기록을 먼저 지워 주세요."


class FinalNote(CodedConflict):
    default_code = "final_note"
    default_detail = "확정한 실험은 지울 수 없어요."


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


def save_note(project, data):
    """새 실험이면 버전 1, experiment_id가 있으면 그 실험의 다음 버전을 새 행으로 저장한다.

    잠금 덕분에 버전 충돌은 보통 _edit의 버전 검사에서 409가 된다. 그래도 같은 버전이 DB에
    먼저 들어갔으면 lab_notes_version_uq 위반만 409로 바꾼다. 다른 제약 위반은 그대로 올린다.
    """
    try:
        with transaction.atomic():
            return _save_note(project, data)
    except IntegrityError as exc:
        if _is_version_clash(exc):
            raise Conflict from exc
        raise


def _is_version_clash(exc):
    constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
    if constraint is not None:  # PostgreSQL은 제약 이름을 알려 준다
        return constraint == VERSION_UNIQUE
    # SQLite: "UNIQUE constraint failed: lab_notes.experiment_id, lab_notes.experiment_version"
    text = str(exc)
    return "lab_notes.experiment_id" in text and "lab_notes.experiment_version" in text


def _save_note(project, data):
    project = Project.objects.select_for_update().get(pk=project.pk)
    if data.get("experiment_id") is None:
        return _create(project, data)
    return _edit(project, data)


def _create(project, data):
    """새 실험은 잠근 뒤 다시 읽은 조건 · 실험대로 snapshot을 만든다. 실험 번호는 차례로 붙인다.

    화면이 보던 조건 버전이 잠근 뒤의 현재 조건 버전과 다르면 아무것도 저장하지 않는다.
    """
    if project.current_version != data["condition_version"]:
        raise ConditionChanged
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


def _edit(project, data):
    """지금 조건 · 실험대는 읽지 않는다. snapshot · 조건 버전 · 실험 번호 · 종류 · run은 그대로."""
    latest = (
        project.notes.filter(experiment_id=data["experiment_id"])
        .order_by("-experiment_version")
        .first()
    )
    if latest is None:
        raise ValidationError({"experiment_id": [NOT_IN_PROJECT]})
    if latest.experiment_version != data["experiment_version"]:
        raise Conflict
    if "folder_id" in data:
        folder_id = getattr(_folder(project, data["folder_id"]), "pk", None)
    else:
        folder_id = latest.folder_id
    return LabNote.objects.create(
        project=project,
        folder_id=folder_id,
        title=data["title"],
        note_kind=latest.note_kind,
        experiment_id=latest.experiment_id,
        experiment_no=latest.experiment_no,
        experiment_version=latest.experiment_version + 1,
        condition_version=latest.condition_version,
        snapshot=latest.snapshot,
        content=data["content"],
        run_id=latest.run_id,
        source_ids=data.get("source_ids", latest.source_ids),
        used_fact_ids=data.get("used_fact_ids", latest.used_fact_ids),
    )


def folders(project):
    """이 프로젝트의 노트 폴더. 만든 순서대로."""
    return project.note_folders.order_by("created_at", "pk")


@transaction.atomic
def create_folder(project, data):
    """같은 프로젝트에 같은 이름이 있으면 거절한다. DB 유일 제약이 없어 프로젝트를 잠근 뒤 본다.

    이 API를 거친 동시 생성만 막는다. 잠그지 않는 다른 쓰기 경로까지 막지는 않는다.
    """
    locked = Project.objects.select_for_update().get(pk=project.pk)
    if locked.note_folders.filter(name=data["name"]).exists():
        raise ValidationError({"name": [DUPLICATE_FOLDER]})
    return NoteFolder.objects.create(project=locked, name=data["name"], color=data["color"])


@transaction.atomic
def delete_experiment(project, experiment_id):
    """한 실험의 모든 버전을 지운다. 어느 버전이든 다른 기록이 가리키면 지우지 않는다.

    Django 삭제 동작으로 note_a · note_b(RESTRICT)는 막히지만 c_note · final_note(SET_NULL)는
    조용히 비워지므로, 프로젝트를 잠근 뒤 참조를 먼저 확인한다. 가리키는 기록이 어느 프로젝트에
    있든 막는다. A/B 비교 저장 · C 적용 · final_note 지정도 같은 잠금을 따라야 이 검사가 유효하다.
    """
    locked = Project.objects.select_for_update().get(pk=project.pk)
    note_ids = list(
        locked.notes.filter(experiment_id=experiment_id).values_list("note_id", flat=True)
    )
    if not note_ids:
        raise NotFound
    used = Q(note_a__in=note_ids) | Q(note_b__in=note_ids) | Q(c_note__in=note_ids)
    if LabAbTest.objects.filter(used).exists():
        raise UsedInAbTest
    if Project.objects.filter(final_note__in=note_ids).exists():
        raise FinalNote
    LabNote.objects.filter(note_id__in=note_ids).delete()


def ab_tests(project):
    """이 프로젝트의 A/B 비교 기록. 최신순이고, 같은 시각이면 나중에 만든 기록이 먼저다."""
    return project.ab_tests.order_by("-created_at", "-ab_id")


@transaction.atomic
def delete_ab_test(project, ab_id):
    """비교 기록만 지운다. A · B · C 노트는 기록이 가리키던 대상이라 그대로 남는다.

    실험 삭제와 같은 프로젝트 잠금 안에서 지운다.
    """
    locked = Project.objects.select_for_update().get(pk=project.pk)
    deleted, _ = locked.ab_tests.filter(pk=ab_id).delete()
    if not deleted:
        raise NotFound
