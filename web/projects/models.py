"""표와 칸 이름은 ERD(data/pipelines/db_design/schema_spec.py)를 따른다.

API 이름은 serializers.py에서 바꾼다.
"""

import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from market.catalog import COUNTRY_CHOICES, PRODUCT_CHOICES


class ProjectQuerySet(models.QuerySet):
    def owned_by(self, user):
        """프로젝트는 반드시 이 메서드로 조회한다. 남의 프로젝트는 '없음'으로 처리된다."""
        return self.filter(user=user)


class Project(models.Model):
    project_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="projects"
    )
    title = models.CharField("제품 이름", max_length=100)
    # 실험대 조합 전체의 pH. 모르면 비워 둔다 (판정에서는 확인 필요).
    bench_ph = models.DecimalField(
        "실험대 pH", max_digits=4, decimal_places=2, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ProjectQuerySet.as_manager()

    class Meta:
        db_table = "projects"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def current_condition(self):
        return self.condition_versions.all()[0]  # 최신 버전이 맨 앞 (Meta.ordering)


class ProjectVersion(models.Model):
    """개발 조건. 고칠 때마다 새 버전을 만들고 이전 버전은 남긴다."""

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="condition_versions"
    )
    version = models.PositiveSmallIntegerField()
    target_country = models.CharField("판매 국가", max_length=3, choices=COUNTRY_CHOICES)
    # ERD에는 projects에만 있지만, 지난 조건의 제품 유형을 잃지 않도록 버전마다 남긴다.
    product_type = models.CharField("제품 유형", max_length=10, choices=PRODUCT_CHOICES)
    target_qty = models.PositiveIntegerField(
        "희망 생산 수량(개)", null=True, blank=True, validators=[MinValueValidator(1)]
    )
    budget_10k_krw = models.PositiveIntegerField(
        "예상 총예산(만원)", null=True, blank=True, validators=[MinValueValidator(1)]
    )
    volume_ml = models.PositiveIntegerField(
        "목표 용량(ml)", null=True, blank=True, validators=[MinValueValidator(1)]
    )
    launch_date = models.DateField("출시일", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_versions"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["project", "version"], name="unique_condition_version")
        ]

    def __str__(self):
        return f"{self.project} V{self.version}"


class BenchItem(models.Model):
    """실험대에 담은 성분. 성분 이름 · 규제 자료는 참조 DB에 있어 번호만 저장한다."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="bench_items")
    ingredient_id = models.CharField("성분 번호", max_length=10)
    conc_pct = models.DecimalField("농도(%)", max_digits=7, decimal_places=4, null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "bench_items"
        ordering = ["added_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["project", "ingredient_id"], name="unique_bench_item")
        ]
