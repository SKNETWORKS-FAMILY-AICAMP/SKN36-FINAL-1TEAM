import uuid

from django.db import models


class AiRun(models.Model):
    """AI 실행 1건. 프로젝트 ID · 조건 버전 · 실행 ID를 함께 남긴다."""

    class Feature(models.TextChoices):
        INGREDIENT = "ingredient", "성분 연구"
        PLANNING = "planning", "기획"
        MARKETING = "marketing", "마케팅"

    class Status(models.TextChoices):
        RUNNING = "running", "실행 중"
        SUCCEEDED = "succeeded", "완료"
        FAILED = "failed", "실패"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project", on_delete=models.CASCADE, related_name="ai_runs"
    )
    condition_version = models.PositiveIntegerField()
    feature = models.CharField(max_length=20, choices=Feature)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=Status, default=Status.RUNNING)
    result = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
