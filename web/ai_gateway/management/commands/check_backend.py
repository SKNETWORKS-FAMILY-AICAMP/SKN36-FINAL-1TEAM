from django.core.management.base import BaseCommand, CommandError

from ai_gateway.client import AiServerError, read_status


class Command(BaseCommand):
    help = "연산 서버(FastAPI)와의 연결, 내부 키, 데이터 기능의 준비 상태를 확인한다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--require-data", action="store_true", help="참조 DB를 읽지 못하면 실패로 끝낸다"
        )

    def handle(self, *args, **options):
        try:
            state = read_status()
        except AiServerError as exc:
            raise CommandError(f"연산 서버에 연결하지 못했습니다: {exc}") from exc
        if options["require_data"] and not state["data_ready"]:
            raise CommandError("연산 서버가 참조 DB의 자료를 읽지 못했습니다.")
        ready = "준비됨" if state["data_ready"] else "준비 중"
        self.stdout.write(f"연산 서버 연결: 정상 / 참조 자료: {ready}")
