from pathlib import Path

from django.db import migrations

SQL_DIR = Path(__file__).resolve().parent / "sql"


def run_sql_file(name, reverse_sql=None):
    sql = (SQL_DIR / name).read_text(encoding="utf-8")
    return migrations.RunSQL(sql, reverse_sql=reverse_sql)
