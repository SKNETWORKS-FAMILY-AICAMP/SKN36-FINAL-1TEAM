"""논문 정리 카드 표."""

from django.db import migrations

from refdata.sqlfile import run_sql_file

# 카드가 들어 있으면 되돌리지 않는다.
REVERSE_SQL = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM paper_card) THEN
    RAISE EXCEPTION 'paper_card에 카드가 있어 표를 지우지 않습니다';
  END IF;
END $$;
DROP TABLE paper_card;
"""


class Migration(migrations.Migration):
    dependencies = [("refdata", "0007_market_indicators")]
    operations = [run_sql_file("0008_paper_card.sql", reverse_sql=REVERSE_SQL)]
