from rest_framework.authentication import SessionAuthentication


class SessionAuthentication401(SessionAuthentication):
    """로그인이 풀리면 403 대신 401을 돌려줘 React가 로그인 화면으로 보낼 수 있게 한다."""

    def authenticate_header(self, request):
        return "Session"
