from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from .forms import SignupForm


class MemberLoginView(LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_redirect_url(self):
        # 어디서 로그인하든 첫 화면은 워크스페이스다 (LOGIN_REDIRECT_URL).
        return ""


@never_cache
def signup(request):
    if request.user.is_authenticated:
        return redirect("/app/workspace")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("/app/workspace")
    return render(request, "accounts/signup.html", {"form": form})
