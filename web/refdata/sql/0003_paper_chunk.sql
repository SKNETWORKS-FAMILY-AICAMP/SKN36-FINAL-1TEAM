CREATE EXTENSION IF NOT EXISTS vector;

-- 논문 조각: 한 행 = 논문 1편의 조각 1개 (pgvector)
CREATE TABLE paper_chunk (
  paper_id varchar(15) NOT NULL REFERENCES paper (paper_id) ON DELETE CASCADE,
  chunk_no smallint NOT NULL CHECK (chunk_no >= 0),
  label varchar(20) NOT NULL CHECK (label IN ('abstract', 'introduction', 'methods', 'results', 'results_discussion', 'discussion', 'conclusion', 'other', 'table', 'figure_caption', 'reference', 'author', 'copyright', 'keyword', 'notice')),
  section_title text,
  text_ko text NOT NULL,
  text_en text NOT NULL,
  embedding halfvec(512),
  embed_model varchar(60),
  source_sha256 char(64) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (paper_id, chunk_no),
  CHECK ((embedding IS NULL) = (embed_model IS NULL))
);
COMMENT ON TABLE paper_chunk IS '논문 근거 검색용 조각. 원본 XML이 바뀌면 다시 만들고, 철회된 논문의 조각은 지운다. 검색에 쓰지 않는 조각은 벡터를 비운다.';
CREATE INDEX paper_chunk_embedding_ix ON paper_chunk USING hnsw (embedding halfvec_cosine_ops);
CREATE INDEX paper_chunk_text_ix ON paper_chunk USING gin (to_tsvector('english', text_en));
COMMENT ON TABLE paper IS '논문 정보의 기준이다. 본문은 여기 두지 않고 paper_chunk 조각에 둔다.';

GRANT SELECT, INSERT, UPDATE, DELETE ON paper_chunk TO fitch_loader;
GRANT SELECT ON paper_chunk TO fitch_reader;
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON paper_chunk FROM %I', r);
    END IF;
  END LOOP;
END $$;
