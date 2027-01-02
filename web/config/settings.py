"""Django 설정. 환경마다 다른 값은 모두 환경 변수로 받는다 (.env.example 참고)."""

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes"}


def env_list(name):
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


DEBUG = env_bool("DJANGO_DEBUG")
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
INTERNAL_API_KEY = os.environ.get("INTERNAL_API_KEY", "")

# 예시 값이나 빈 값으로 서버에 배포하는 실수를 막는다.
for _name, _value in (("DJANGO_SECRET_KEY", SECRET_KEY), ("INTERNAL_API_KEY", INTERNAL_API_KEY)):
    if not _value or (not DEBUG and _value.startswith("dev-only")):
        raise ImproperlyConfigured(f"{_name} 값을 새로 만들어 넣어 주세요.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")
# 예: https://xxxx.cloudfront.net (프로토콜까지 적는다)
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# 서버는 공용 PostgreSQL에 연결한다. 로컬은 이 값을 켤 때만 연결하고, 꺼져 있으면 DATABASE_URL이
# 있어도 연결하지 않는다.
DATABASE_ENABLED = env_bool("DJANGO_DATABASE_ENABLED")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_vite",
    "accounts",
    "workspace",
    "experiments",
    "market",
    "ai_gateway",
]
if DATABASE_ENABLED:  # 관리자 화면은 DB가 있어야 쓸 수 있다
    INSTALLED_APPS.insert(0, "django.contrib.admin")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- 데이터베이스 ---
if DATABASE_ENABLED:
    if not os.environ.get("DATABASE_URL"):
        raise ImproperlyConfigured("DATABASE_URL 값이 필요해요.")
    DATABASES = {"default": dj_database_url.config(conn_max_age=60, conn_health_checks=True)}
else:
    DATABASES = {}  # 실수로 DB를 쓰는 코드가 있으면 연결하지 않고 오류가 난다
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- 로그인 · 세션 ---
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "/app/workspace"
LOGOUT_REDIRECT_URL = "/"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{name}"}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

# 세션은 DB에 저장한다. 유지 기간은 팀에서 아직 정하지 않아 Django 기본값(14일)을 쓴다.
# DB가 없을 때는 로그인을 받지 않으므로 세션도 만들지 않는다. 서명 쿠키 방식은 예전 서비스의
# 로그인 쿠키를 가진 방문자가 왔을 때 DB를 찾지 않고 비회원으로 처리하려고 쓴다.
SESSION_ENGINE = (
    "django.contrib.sessions.backends.db"
    if DATABASE_ENABLED
    else "django.contrib.sessions.backends.signed_cookies"
)
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
# HTTPS가 아니면 브라우저가 Secure 쿠키를 보내지 않는다. 로컬(http)에서만 끈다.
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env_bool("DJANGO_COOKIE_SECURE", not DEBUG)
# Nginx가 항상 덮어쓰는 값이라 믿을 수 있다. 화면에 넣는 주소가 http로 나가지 않게 한다.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# --- API: 따로 풀어 주지 않으면 모두 로그인 필요 ---
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.SessionAuthentication401"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

# --- 연산 서버(FastAPI, backend/) ---
AI_SERVER_URL = os.environ.get("AI_SERVER_URL", "http://backend:8001")
# 안쪽이 먼저 끝나야 한다: FastAPI 45초 < Django 50초 < gunicorn · Nginx · CloudFront 60초
AI_TIMEOUT_SECONDS = 50
# 회원 한 명이 하루(한국 시간 0시 기준)에 실행할 수 있는 횟수. 실패한 실행은 세지 않는다.
AI_DAILY_LIMIT = 30

# --- 정적 파일 · React ---
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
FRONTEND_DIST = BASE_DIR / "frontend_dist"
STATICFILES_DIRS = [BASE_DIR / "static"] + ([FRONTEND_DIST] if FRONTEND_DIST.exists() else [])
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Vite가 이미 파일 이름에 해시를 붙이므로 Manifest 저장소는 쓰지 않는다.
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
DJANGO_VITE = {
    "default": {
        "dev_mode": env_bool("VITE_DEV_MODE"),
        "dev_server_host": "localhost",
        "dev_server_port": 5173,
        "manifest_path": FRONTEND_DIST / "manifest.json",
    }
}

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
