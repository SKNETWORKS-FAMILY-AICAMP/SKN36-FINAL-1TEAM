"""하루 AI 사용 횟수 표의 이름을 ERD(2026-12-29)에 맞춘다."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("ai_gateway", "0004_match_erd")]

    operations = [migrations.AlterModelTable(name="aiusage", table="ai_usage")]
