"""표와 칸 이름은 ERD(data/pipelines/db_design/schema_spec.py)를 따른다.

API 이름은 api.py에서 바꾼다.
"""

import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from market.catalog import COUNTRY_CHOICES


class UserManager(BaseUserManager):
    use_in_migrations = True

    @classmethod
    def normalize_email(cls, email):
        # 대소문자만 다른 이메일로 두 번 가입하지 못하게 전부 소문자로 맞춘다.
        return (email or "").strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize_email(email))

    def create_user(self, email, password=None, **extra):
        if not email:
            raise ValueError("이메일이 필요해요.")
        user = self.model(email=self.normalize_email(email), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True)
        return self.create_user(email, password, **extra)


class User(AbstractUser):
    """이메일로 로그인하는 회원. 비회원(게스트)은 DB에 저장하지 않는다."""

    class Stage(models.TextChoices):
        PLANNING = "예비 창업", "예비 창업"
        DEVELOPING = "제품 개발 중", "제품 개발 중"
        OPERATING = "브랜드 운영 중", "브랜드 운영 중"

    username = None
    first_name = None
    last_name = None
    user_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField("이메일", max_length=255, unique=True)
    name = models.CharField("이름 / 닉네임", max_length=50)
    brand_name = models.CharField("브랜드명", max_length=100, blank=True)
    interest_countries = models.CharField(
        "관심 수출 국가", max_length=100, blank=True, choices=COUNTRY_CHOICES
    )
    business_stage = models.CharField(
        "사업 진행 단계", max_length=20, choices=Stage, default=Stage.PLANNING
    )
    # Django 관리자 화면이 쓰는 이름은 그대로 두고 DB 칸 이름만 ERD에 맞춘다.
    date_joined = models.DateTimeField("가입일", default=timezone.now, db_column="created_at")

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]
    objects = UserManager()

    class Meta:
        db_table = "users"
        constraints = [models.UniqueConstraint(Lower("email"), name="unique_email_ci")]

    def __str__(self):
        return self.email

    def get_full_name(self):
        return self.name

    def get_short_name(self):
        return self.name
