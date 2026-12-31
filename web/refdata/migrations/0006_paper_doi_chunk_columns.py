"""paper에 DOI 구분, paper_chunk에 번역 모델·초록만 여부·원문 문단 번호."""

from django.db import migrations

from refdata.sqlfile import run_sql_file

# DOI 논문이 들어 있으면 되돌리기는 제약 조건에서 멈춘다.
REVERSE_SQL = """
ALTER TABLE paper DROP CONSTRAINT paper_epmc_source_check;
ALTER TABLE paper ADD CONSTRAINT paper_epmc_source_check
  CHECK (epmc_source IN ('MED', 'PPR', 'PMC'));
ALTER TABLE paper_chunk DROP COLUMN translation_model, DROP COLUMN is_abstract_only,
  DROP COLUMN source_paragraphs;
"""


class Migration(migrations.Migration):
    dependencies = [("refdata", "0005_common_seed")]
    operations = [run_sql_file("0006_paper_doi_chunk_columns.sql", reverse_sql=REVERSE_SQL)]
