import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from market.catalog import COUNTRIES, PRODUCTS


class ProjectQuerySet(models.QuerySet):
    def owned_by(self, user):
        """프로젝트는 반드시 이 메서드로 조회한다. 남의 프로젝트는 '없음'으로 처리된다."""
        return self.filter(owner=user)


class Project(models.Model):
    project_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="projects"
    )
    product_name = models.CharField("제품 이름", max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ProjectQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.product_name

    @property
    def current_condition(self):
        return self.condition_versions.all()[0]  # 최신 버전이 맨 앞 (Meta.ordering)


class ProjectCondition(models.Model):
    """개발 조건. 고칠 때마다 새 버전을 만들고 이전 버전은 남긴다."""

    project = models.ForeignKey(
        Project, on_delete=models.CASCADE, related_name="condition_versions"
    )
    version = models.PositiveIntegerField()
    market_country = models.CharField("판매 국가", max_length=2, choices=list(COUNTRIES.items()))
    product_type = models.CharField(
        "제품 유형", max_length=20, choices=[(name, name) for name in PRODUCTS.values()]
    )
    quantity = models.PositiveIntegerField(
        "희망 생산 수량(개)", null=True, blank=True, validators=[MinValueValidator(1)]
    )
    budget = models.PositiveIntegerField(
        "예상 총예산(만원)", null=True, blank=True, validators=[MinValueValidator(1)]
    )
    volume_ml = models.PositiveIntegerField(
        "목표 용량(ml)", null=True, blank=True, validators=[MinValueValidator(1)]
    )
    launch_date = models.DateField("출시일", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["project", "version"], name="unique_condition_version")
        ]

    def __str__(self):
        return f"{self.project} V{self.version}"
