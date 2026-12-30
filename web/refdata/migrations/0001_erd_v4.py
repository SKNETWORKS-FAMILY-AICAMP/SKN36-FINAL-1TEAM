"""통합 ERD v4: 표 29개, View 6개. 되돌리기는 만들지 않았다."""

from django.db import migrations

from refdata.sqlfile import run_sql_file


class Migration(migrations.Migration):
    dependencies = []
    operations = [run_sql_file("0001_erd_v4.sql")]
