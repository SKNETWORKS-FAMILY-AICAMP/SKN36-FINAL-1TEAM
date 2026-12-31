-- Europe PMC에 없는 논문은 epmc_source를 'DOI'로 둔다.
ALTER TABLE paper DROP CONSTRAINT paper_epmc_source_check;
ALTER TABLE paper ADD CONSTRAINT paper_epmc_source_check CHECK (epmc_source IN ('MED', 'PPR', 'PMC', 'DOI'));

-- 번역·원문 확인용 칸. 모르면 비워 둔다.
ALTER TABLE paper_chunk
  ADD COLUMN translation_model varchar(60),
  ADD COLUMN is_abstract_only boolean,
  ADD COLUMN source_paragraphs smallint[];
