from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path, re_path

from .views import NotReadyView, react_app


def health(request):
    """웹 서버가 켜져 있는지만 알린다. 데이터 기능의 준비 여부와는 관계없다."""
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("health/", health),
    # 누구나: 시장 인텔리전스 (Django 템플릿)
    path("", include("market.urls")),
    # 누구나: 로그인 · 회원가입 / 로그아웃
    path("accounts/", include("accounts.urls")),
    # 회원만: JSON API
    path("api/", include("accounts.api_urls")),
    path("api/projects/", include("workspace.api_urls")),
    path("api/projects/", include("experiments.urls")),
    # AI 실행처럼 아직 만들지 않은 주소는 준비 중이라고 답한다.
    re_path(r"^api/projects/(?:.*)$", NotReadyView.as_view()),
    # 회원만: React 화면. /app/ 아래 주소는 React Router가 나눈다.
    re_path(r"^app(?:/.*)?$", react_app, name="react-app"),
]
if settings.DATABASE_ENABLED:
    urlpatterns.insert(1, path("admin/", admin.site.urls))
