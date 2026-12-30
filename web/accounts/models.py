"""회원 (ERD의 users 표). 회원 번호는 UUID다 (2026-12-30 팀 합의)."""

import uuid

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower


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
        PLANNING = "planning", "예비 창업"
        DEVELOPING = "developing", "제품 개발 중"
        OPERATING = "operating", "브랜드 운영 중"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    username = None
    first_name = None
    last_name = None
    email = models.EmailField("이메일", max_length=150, unique=True)
    name = models.CharField("이름 / 닉네임", max_length=50)
    brand = models.CharField("브랜드명", max_length=80, blank=True)
    export_country = models.CharField("관심 수출 국가", max_length=2, blank=True)
    stage = models.CharField("사업 진행 단계", max_length=20, choices=Stage, default=Stage.PLANNING)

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
