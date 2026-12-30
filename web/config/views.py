from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.exceptions import APIException
from rest_framework.views import APIView


@never_cache
@login_required(redirect_field_name=None)
@ensure_csrf_cookie
def react_app(request):
    """로그인한 회원에게만 React 화면을 내려준다."""
    return render(request, "app.html")


class NotReady(APIException):
    status_code = 503
    default_code = "not_ready"
    default_detail = "아직 준비 중인 기능이에요. 새 데이터베이스를 연결한 뒤 쓸 수 있어요."


class NotReadyView(APIView):
    """주소만 잡아 둔 API. 로그인은 그대로 확인하고(401) 회원에게는 503으로 답한다."""

    def not_ready(self, request, *args, **kwargs):
        raise NotReady

    get = post = put = patch = delete = not_ready
