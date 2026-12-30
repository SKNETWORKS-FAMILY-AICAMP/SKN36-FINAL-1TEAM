from django.conf import settings
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .forms import SignupForm


def members_closed(request, template, form):
    """회원 DB가 없을 때 화면은 그대로 보여 주고 제출만 막는다. 입력값은 읽지 않는다."""
    status = 503 if request.method == "POST" else 200
    return render(request, template, {"form": form, "members_closed": True}, status=status)


class MemberLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def dispatch(self, request, *args, **kwargs):
        if not settings.DATABASE_ENABLED:
            return members_closed(request, self.template_name, self.form_class(request))
        return super().dispatch(request, *args, **kwargs)

    def get_redirect_url(self):
        # 어디서 로그인하든 첫 화면은 워크스페이스다 (LOGIN_REDIRECT_URL).
        return ""


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def signup(request):
    if not settings.DATABASE_ENABLED:
        return members_closed(request, "accounts/signup.html", SignupForm())
    if request.user.is_authenticated:
        return redirect("/app/workspace")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("/app/workspace")
    return render(request, "accounts/signup.html", {"form": form})
