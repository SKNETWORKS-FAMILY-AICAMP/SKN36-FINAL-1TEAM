"""적재·조회·목업 조회 권한을 나눈다."""

from django.db import migrations

from refdata.sqlfile import run_sql_file


class Migration(migrations.Migration):
    dependencies = [("refdata", "0001_erd_v4")]
    operations = [run_sql_file("0002_roles.sql")]
