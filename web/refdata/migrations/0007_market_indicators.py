"""수출 예측 결과 표와 예측 실행 역할."""

from django.db import migrations, models

from refdata.sqlfile import run_sql_file

# 쌓인 예측이 있으면 되돌리지 않는다. 역할은 다른 DB도 쓸 수 있어 남긴다.
REVERSE_SQL = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM market_indicators) THEN
    RAISE EXCEPTION 'market_indicators에 예측이 있어 표를 지우지 않습니다';
  END IF;
END $$;
DROP TABLE market_indicators;
REVOKE ALL ON country, data_source, source_file, trade_monthly, pipeline_run FROM fitch_forecaster;
REVOKE ALL ON SCHEMA public FROM fitch_forecaster;
"""


class Migration(migrations.Migration):
    dependencies = [("refdata", "0006_paper_doi_chunk_columns")]
    operations = [
        run_sql_file("0007_market_indicators.sql", reverse_sql=REVERSE_SQL),
        # managed=False라 DB에는 아무것도 하지 않는다. 표는 위의 SQL이 만든다.
        migrations.CreateModel(
            name="MarketIndicator",
            fields=[
                ("indicator_id", models.BigAutoField(primary_key=True, serialize=False)),
                ("forecast_run_id", models.BigIntegerField()),
                ("country_code", models.CharField(max_length=2)),
                ("hs_code", models.CharField(max_length=10)),
                ("base_period", models.DateField()),
                ("horizon", models.SmallIntegerField()),
                ("period", models.DateField()),
                ("value", models.DecimalField(decimal_places=0, max_digits=18)),
                ("lower_value", models.DecimalField(decimal_places=0, max_digits=18, null=True)),
                ("upper_value", models.DecimalField(decimal_places=0, max_digits=18, null=True)),
                ("unit", models.CharField(max_length=10)),
                ("model_version", models.CharField(max_length=50)),
                ("input_load_run_id", models.BigIntegerField()),
                ("input_sha256", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField()),
            ],
            options={
                "db_table": "market_indicators",
                "managed": False,
                "default_permissions": (),
            },
        ),
    ]
