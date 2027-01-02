"""회원이 만드는 서비스 데이터. 참조 데이터(성분, 국가 등)는 refdata 마이그레이션이 만든다.

ingredient_id, country_code, product_type, manufacturer_id는 참조 표의 번호를 그대로 담는다.
DB의 외래 키는 refdata 마이그레이션이 PostgreSQL에만 추가한다(테스트용 SQLite에는 참조 표가 없다).
"""

import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

PRODUCT_TYPES = [("serum", "세럼"), ("toner", "토너"), ("cream", "크림")]


def uuid_key():
    return models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)


def optional(model, **kwargs):
    """가리키던 행이 지워지면 비우는 연결."""
    return models.ForeignKey(
        model, models.SET_NULL, null=True, blank=True, related_name="+", **kwargs
    )


class Project(models.Model):
    project_id = uuid_key()
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="projects")
    title = models.CharField("제품명", max_length=100)
    target_country = models.CharField(max_length=2)
    product_type = models.CharField(max_length=20, choices=PRODUCT_TYPES)
    skin_concerns = models.JSONField(default=list, blank=True)
    target_effects = models.JSONField(default=list, blank=True)
    final_note = optional("LabNote")
    bench_ph = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(14)],
    )
    current_version = models.PositiveSmallIntegerField(default=1)
    last_step = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "projects"


def project_link(name):
    return models.ForeignKey(Project, models.CASCADE, related_name=name)


class ProjectVersion(models.Model):
    project = project_link("versions")
    version = models.PositiveSmallIntegerField()
    target_country = models.CharField(max_length=2)
    target_qty = models.PositiveIntegerField(null=True, blank=True)
    budget_10k_krw = models.PositiveIntegerField(null=True, blank=True)
    volume_ml = models.PositiveIntegerField(null=True, blank=True)
    launch_date = models.DateField(null=True, blank=True)
    extra_requirements = models.TextField(blank=True)
    analysis = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "project_versions"
        constraints = [
            models.UniqueConstraint(fields=["project", "version"], name="project_versions_uq")
        ]


class BenchItem(models.Model):
    project = project_link("bench_items")
    ingredient_id = models.CharField(max_length=13)
    conc_pct = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "bench_items"
        constraints = [
            models.UniqueConstraint(fields=["project", "ingredient_id"], name="bench_items_uq"),
            models.CheckConstraint(
                condition=Q(conc_pct__gte=0, conc_pct__lte=100) | Q(conc_pct__isnull=True),
                name="bench_items_conc_range",
            ),
        ]


class AiRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        RUNNING = "running"
        SUCCESS = "success"
        FAILED = "failed"

    class Actor(models.TextChoices):
        ORCHESTRATOR = "orchestrator"
        MARKET = "market"
        INGREDIENT = "ingredient"
        REGULATION = "regulation"
        EXPERIMENT = "experiment"
        REQUEST = "request"
        STRATEGY = "strategy"
        CONTENT = "content"
        RULE_ENGINE = "rule_engine"
        SLLM = "sllm"
        VALIDATOR = "validator"
        API = "api"

    run_id = uuid_key()
    # 게스트의 진출 추천은 회원 없이 남긴다. 프로젝트를 지워도 비용 집계를 위해 줄은 남는다.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.CASCADE, null=True, blank=True, related_name="ai_runs"
    )
    project = optional(Project)
    parent_run = optional("self")
    condition_version = models.PositiveSmallIntegerField(null=True, blank=True)
    # 화면이 만든 요청 번호. 같은 번호로 다시 오면 새로 실행하지 않는다. 하위 실행은 비운다.
    request_id = models.UUIDField(null=True, blank=True)
    actor = models.CharField(max_length=20, choices=Actor)
    workflow = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    input = models.JSONField(null=True, blank=True)
    output = models.JSONField(null=True, blank=True)
    validation_result = models.JSONField(null=True, blank=True)
    tools_called = models.JSONField(null=True, blank=True)
    model = models.CharField(max_length=80, blank=True)
    adapter_version = models.CharField(max_length=80, blank=True)
    prompt_version = models.CharField(max_length=80, blank=True)
    tokens_in = models.PositiveIntegerField(null=True, blank=True)
    tokens_out = models.PositiveIntegerField(null=True, blank=True)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ai_runs"
        constraints = [
            models.UniqueConstraint(fields=["project", "request_id"], name="unique_run_request")
        ]


class ChatMessage(models.Model):
    class Channel(models.TextChoices):
        LAB = "lab", "랩실"
        DOCUMENT = "document", "기획서"

    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"

    class AnswerStatus(models.TextChoices):
        ANSWERED = "answered"
        NEEDS_CLARIFICATION = "needs_clarification"
        INSUFFICIENT_EVIDENCE = "insufficient_evidence"
        OUT_OF_SCOPE = "out_of_scope"
        # 모델 답이 형식·인용 검사에 걸려 보여 주지 않고 안내 문장으로 답했다.
        HELD = "held"

    message_id = models.BigAutoField(primary_key=True)
    project = project_link("messages")
    condition_version = models.PositiveSmallIntegerField()
    run = optional(AiRun)
    request_id = models.CharField(max_length=64, null=True, blank=True)
    channel = models.CharField(max_length=10, choices=Channel)
    role = models.CharField(max_length=10, choices=Role)
    content = models.TextField()
    sources = models.JSONField(null=True, blank=True)
    answer_status = models.CharField(max_length=25, choices=AnswerStatus, blank=True)
    used_fact_ids = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chat_messages"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "request_id", "role"],
                condition=Q(request_id__isnull=False),
                name="chat_messages_request_uq",
            )
        ]


class AiUsage(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="ai_usage")
    day = models.DateField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "ai_usage"
        constraints = [models.UniqueConstraint(fields=["user", "day"], name="ai_usage_uq")]


class NoteFolder(models.Model):
    folder_id = models.AutoField(primary_key=True)
    project = project_link("note_folders")
    name = models.CharField(max_length=60)
    color = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "note_folders"


class LabNote(models.Model):
    class Kind(models.TextChoices):
        NOTE = "note", "일반 노트"
        C_APPLIED = "c_applied", "적용한 C"

    note_id = uuid_key()
    project = project_link("notes")
    folder = optional(NoteFolder)
    title = models.CharField(max_length=100)
    note_kind = models.CharField(max_length=10, choices=Kind, default=Kind.NOTE)
    experiment_id = models.UUIDField(default=uuid.uuid4)
    experiment_no = models.PositiveSmallIntegerField()
    experiment_version = models.PositiveSmallIntegerField(default=1)
    condition_version = models.PositiveSmallIntegerField()
    snapshot = models.JSONField()
    content = models.JSONField(default=dict, blank=True)
    run = optional(AiRun)
    source_ids = models.JSONField(default=list, blank=True)
    used_fact_ids = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "lab_notes"
        constraints = [
            models.UniqueConstraint(
                fields=["experiment_id", "experiment_version"], name="lab_notes_version_uq"
            )
        ]


class LabAbTest(models.Model):
    ab_id = models.AutoField(primary_key=True)
    project = project_link("ab_tests")
    note_a = models.ForeignKey(LabNote, models.RESTRICT, related_name="+")
    note_b = models.ForeignKey(LabNote, models.RESTRICT, related_name="+")
    snapshot = models.JSONField()
    eval_total_a = models.PositiveIntegerField()
    positive_a = models.PositiveIntegerField()
    eval_total_b = models.PositiveIntegerField()
    positive_b = models.PositiveIntegerField()
    is_demo = models.BooleanField(default=False)
    result = models.JSONField()
    c_note = optional(LabNote)
    run = optional(AiRun)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "lab_ab_tests"
        constraints = [
            models.CheckConstraint(
                condition=Q(positive_a__lte=F("eval_total_a"), positive_b__lte=F("eval_total_b")),
                name="lab_ab_tests_positive",
            )
        ]


class Document(models.Model):
    class DocType(models.TextChoices):
        PRODUCT = "product", "상품 기획서"
        MARKETING = "marketing", "마케팅 기획서"

    document_id = models.AutoField(primary_key=True)
    project = project_link("documents")
    doc_type = models.CharField(max_length=10, choices=DocType)
    doc_key = models.UUIDField(default=uuid.uuid4)
    title = models.CharField(max_length=100)
    version = models.PositiveSmallIntegerField(default=1)
    condition_version = models.PositiveSmallIntegerField()
    run = optional(AiRun)
    content = models.JSONField()
    changed_items = models.JSONField(null=True, blank=True)
    needs_review = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "documents"
        constraints = [
            models.UniqueConstraint(fields=["doc_key", "version"], name="documents_version_uq")
        ]


class SavedDocument(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "임시"
        FINAL = "final", "확정"

    saved_id = uuid_key()
    project = project_link("saved_documents")
    saved_key = models.UUIDField(default=uuid.uuid4)
    title = models.CharField(max_length=100)
    version = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT)
    condition_version = models.PositiveSmallIntegerField()
    # 저장 문서가 가리키는 작업본은 지울 수 없다.
    product_doc = models.ForeignKey(
        Document, models.RESTRICT, null=True, blank=True, related_name="+"
    )
    marketing_doc = models.ForeignKey(
        Document, models.RESTRICT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "saved_documents"
        constraints = [
            models.UniqueConstraint(fields=["saved_key", "version"], name="saved_documents_uq")
        ]


class ManufacturerMatch(models.Model):
    match_id = models.AutoField(primary_key=True)
    document = models.ForeignKey(Document, models.CASCADE, related_name="manufacturer_matches")
    manufacturer_id = models.BigIntegerField()
    moq_status = models.CharField(max_length=20)
    reasons = models.TextField()
    inquiry_subject = models.CharField(max_length=200, blank=True)
    inquiry_body = models.TextField(blank=True)
    needs_review = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "manufacturer_matches"
