from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie


@never_cache
@login_required(redirect_field_name=None)
@ensure_csrf_cookie
def react_app(request):
    """로그인한 회원에게만 React 화면을 내려준다."""
    return render(request, "app.html")
