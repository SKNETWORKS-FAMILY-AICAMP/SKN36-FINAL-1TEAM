"""표와 칸 이름은 ERD(data/pipelines/db_design/schema_spec.py)를 따른다.

API 이름은 views.py에서 바꾼다.
ERD의 actor · workflow · input 등은 FastAPI와 주고받는 형식(#143)이 확정되면 추가한다.
"""

import uuid

from django.conf import settings
from django.db import models


class AiRun(models.Model):
    """AI 실행 1건. 프로젝트 ID · 조건 버전 · 실행 ID를 함께 남긴다."""

    class Feature(models.TextChoices):
        INGREDIENT = "ingredient", "성분 연구"
        PLANNING = "planning", "기획"
        MARKETING = "marketing", "마케팅"

    class Status(models.TextChoices):
        PENDING = "pending", "대기"
        RUNNING = "running", "실행 중"
        SUCCESS = "success", "완료"
        FAILED = "failed", "실패"

    run_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project", on_delete=models.CASCADE, related_name="ai_runs"
    )
    # 화면이 만든 요청 번호. 같은 번호로 다시 오면 새로 실행하지 않는다.
    request_id = models.UUIDField(null=True, editable=False)
    condition_version = models.PositiveSmallIntegerField()
    feature = models.CharField(max_length=20, choices=Feature)
    message = models.TextField()
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    output = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ai_runs"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["project", "request_id"], name="unique_run_request")
        ]


class AiUsage(models.Model):
    """회원이 하루에 쓴 AI 요청 수. 프로젝트를 지워도 줄지 않게 실행 기록과 따로 센다."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "ai_usage"
        constraints = [models.UniqueConstraint(fields=["user", "day"], name="unique_usage_day")]
