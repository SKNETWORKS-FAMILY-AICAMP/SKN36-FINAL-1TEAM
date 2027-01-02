from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError


class Command(BaseCommand):
    help = "회원과 로그인 세션 표를 읽을 수 있는지 확인한다. 아무것도 저장하지 않는다."

    def handle(self, *args, **options):
        if not settings.DATABASE_ENABLED:
            raise CommandError("DB가 꺼져 있습니다(DJANGO_DATABASE_ENABLED).")
        try:
            get_user_model().objects.exists()
            Session.objects.exists()
        except DatabaseError as exc:
            # 오류 글에는 접속 정보가 섞일 수 있어 종류만 보여 준다.
            raise CommandError(f"서비스 DB를 읽지 못했습니다: {type(exc).__name__}") from None
        self.stdout.write("서비스 DB 연결: 정상")
