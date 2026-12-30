"""표를 만드는 계정으로 마이그레이션할 때만 쓰는 설정.

서비스 설정에 참조 데이터 앱(refdata)을 더한다. refdata는 PostgreSQL 전용 SQL이라 서비스 설정에는
넣지 않는다(로그인 규칙 테스트가 SQLite로 돈다).
"""

import os

os.environ["DJANGO_DATABASE_ENABLED"] = "1"
os.environ["DATABASE_URL"] = os.environ["SCHEMA_DATABASE_URL"]

from .settings import *  # noqa: E402, F403

INSTALLED_APPS = [*INSTALLED_APPS, "refdata"]  # noqa: F405
