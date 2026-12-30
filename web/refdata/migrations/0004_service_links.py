"""서비스 표에서 참조 표로 가는 외래 키와 서비스 접속 권한."""

from django.db import migrations

from refdata.sqlfile import run_sql_file


class Migration(migrations.Migration):
    dependencies = [
        ("refdata", "0003_paper_chunk"),
        ("workspace", "0001_initial"),
        ("admin", "0003_logentry_add_action_flag_choices"),
        ("sessions", "0001_initial"),
    ]
    operations = [run_sql_file("0004_service_links.sql")]
