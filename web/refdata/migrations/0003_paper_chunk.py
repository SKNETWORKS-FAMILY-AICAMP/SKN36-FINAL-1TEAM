"""v4.1: pgvector와 논문 초록 조각 표. 서버에 vector 확장이 있어야 한다."""

from django.db import migrations

from refdata.sqlfile import run_sql_file


class Migration(migrations.Migration):
    dependencies = [("refdata", "0002_roles")]
    operations = [run_sql_file("0003_paper_chunk.sql", reverse_sql="DROP TABLE paper_chunk;")]
