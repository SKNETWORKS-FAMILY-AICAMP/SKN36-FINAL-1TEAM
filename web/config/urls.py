from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path, re_path

from .views import react_app


def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("health/", health),
    path("admin/", admin.site.urls),
    # 누구나: 시장 인텔리전스 (Django 템플릿)
    path("", include("market.urls")),
    # 누구나: 로그인 · 회원가입 / 로그아웃
    path("accounts/", include("accounts.urls")),
    # 회원만: JSON API
    path("api/", include("accounts.api_urls")),
    path("api/", include("projects.urls")),
    path("api/", include("ai_gateway.urls")),
    # 회원만: React 화면. /app/ 아래 주소는 React Router가 나눈다.
    re_path(r"^app(?:/.*)?$", react_app, name="react-app"),
]
