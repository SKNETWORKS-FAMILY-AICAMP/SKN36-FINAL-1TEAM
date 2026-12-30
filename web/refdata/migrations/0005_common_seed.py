"""공통 표(country, jurisdiction, product_type)의 초기값."""

from django.db import migrations

from refdata.sqlfile import run_sql_file


class Migration(migrations.Migration):
    dependencies = [("refdata", "0004_service_links")]
    operations = [run_sql_file("0005_common_seed.sql", reverse_sql=migrations.RunSQL.noop)]
