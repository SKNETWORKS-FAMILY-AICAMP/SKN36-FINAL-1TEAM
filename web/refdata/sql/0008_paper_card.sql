-- 논문 정리 카드: 한 행 = 논문 1편에서 원문과 맞춰 본 결과 1개. sLLM이 답할 때 읽는 근거다.
CREATE TABLE paper_card (
  -- 논문 번호-순서. 카드를 고르는 코드가 뒤의 숫자로 순서를 정한다.
  card_no varchar(20) NOT NULL CHECK (card_no ~ '^.+-[0-9]+$'),
  paper_id varchar(15) NOT NULL,
  chunk_no smallint NOT NULL,
  ingredient_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  ingredient_name text NOT NULL CHECK (ingredient_name <> ''),
  subject text NOT NULL CHECK (subject <> ''),
  dose text NOT NULL CHECK (dose <> ''),
  duration text NOT NULL CHECK (duration <> ''),
  result text NOT NULL CHECK (result <> ''),
  direction varchar(6) NOT NULL CHECK (direction IN ('좋아짐', '일부 좋아짐', '엇갈림', '차이 없음', '일부 나빠짐', '나빠짐')),
  effects varchar(3)[] NOT NULL CHECK (cardinality(effects) > 0 AND effects <@ ARRAY['항산화','주름','미백','보습','장벽','진정','피지','각질','자외선']::varchar(3)[]),
  -- 사람 = 사람이 원문과 맞춰 봄, AI = AI만 맞춰 봄
  reviewed_by varchar(50) NOT NULL CHECK (reviewed_by IN ('사람', 'AI')),
  reviewed_on date NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (card_no),
  -- 철회된 논문의 조각을 지우면 그 조각에서 나온 카드도 함께 지워진다.
  FOREIGN KEY (paper_id, chunk_no) REFERENCES paper_chunk (paper_id, chunk_no) ON DELETE CASCADE
);
COMMENT ON TABLE paper_card IS '논문 정리 카드. 원문과 맞춰 본 것만 넣는다. reviewed_by가 사람이면 사람이, AI면 AI만 맞춰 본 카드다.';
CREATE INDEX paper_card_ix1 ON paper_card (paper_id, chunk_no);

GRANT SELECT, INSERT, UPDATE, DELETE ON paper_card TO fitch_loader;
GRANT SELECT ON paper_card TO fitch_reader;
