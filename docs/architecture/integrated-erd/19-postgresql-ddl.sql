-- FIT:CH 최종 통합 PostgreSQL DDL 확정본 v4 (2026-12-30)
-- 서비스 DB에는 적용하지 않았다. v3는 임시 PostgreSQL 17에서 실행해 성공했다. v4에서 더한 ingredient_merge는 실행 전이다.
-- PostgreSQL 15 이상(UNIQUE NULLS NOT DISTINCT). 빈 시험 DB에서 확인한 뒤 Django 마이그레이션이나 SQL 중 하나로만 적용한다.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- 성분 이름 부분 검색
CREATE EXTENSION IF NOT EXISTS vector;  -- pgvector: 논문 벡터 검색
CREATE SCHEMA IF NOT EXISTS mock;  -- 시연용 데이터 전용

-- 규제 관할: 한 행 = 규제를 정하는 나라나 지역 1곳
CREATE TABLE jurisdiction (
  jurisdiction_code varchar(5) NOT NULL,
  name_ko varchar(40) NOT NULL UNIQUE,
  kind varchar(8) NOT NULL CHECK (kind IN ('country', 'bloc')),
  PRIMARY KEY (jurisdiction_code)
);
COMMENT ON TABLE jurisdiction IS 'EU와 ASEAN은 국가가 아니라서 국가 표에 넣으면 안 된다. 규제와 광고 규칙 두 표가 함께 참조하고, 국가 표가 소속 지역을 가리킨다.';

-- 국가: 한 행 = 국가 1개
CREATE TABLE country (
  country_code char(2) NOT NULL CHECK (country_code ~ '^[A-Z]{2}$'),
  iso3 char(3) NOT NULL UNIQUE CHECK (iso3 ~ '^[A-Z]{3}$'),
  name_ko varchar(40) NOT NULL,
  name_en varchar(60) NOT NULL,
  is_sales_market boolean DEFAULT false NOT NULL,
  bloc_code varchar(5) REFERENCES jurisdiction (jurisdiction_code) ON DELETE RESTRICT,
  PRIMARY KEY (country_code)
);
COMMENT ON TABLE country IS '여러 표와 소희 담당 데이터가 같은 국가 코드를 쓴다. 한국은 표에 있지만 판매 대상은 아니라는 사실을 한 곳에서 관리한다.';

-- 제품 유형: 한 행 = 제품 유형 1개
CREATE TABLE product_type (
  product_type_code varchar(20) NOT NULL CHECK (product_type_code ~ '^[a-z]+$'),
  name_ko varchar(20) NOT NULL UNIQUE,
  PRIMARY KEY (product_type_code)
);
COMMENT ON TABLE product_type IS '상품과 목업이 참조하고 소희 담당 데이터도 같은 코드를 쓸 예정이다. CHECK로 표마다 적으면 유형을 바꿀 때 양쪽 담당자의 표를 모두 고쳐야 한다.';

-- 데이터 출처: 한 행 = 제공 기관의 자료 1종(통계표, API, 조사 목록)
CREATE TABLE data_source (
  data_source_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  source_code varchar(50) NOT NULL UNIQUE,
  name varchar(200) NOT NULL,
  provider varchar(100) NOT NULL,
  source_kind varchar(20) NOT NULL CHECK (source_kind IN ('api', 'file', 'web', 'manual', 'mock')),
  reference_url text,
  document_ref varchar(100),
  update_cycle varchar(20) CHECK (update_cycle IN ('monthly', 'yearly', 'irregular', 'none')),
  allow_display boolean,
  allow_training boolean,
  allow_rag boolean,
  terms_note text,
  terms_checked_on date,
  PRIMARY KEY (data_source_id)
);
COMMENT ON TABLE data_source IS '이용 조건과 기관 정보는 파일마다가 아니라 자료 종류마다 정해진다. 파일에 적으면 같은 내용이 원본 파일마다 반복된다.';

-- 파이프라인 실행: 한 행 = 데이터 1종의 한 단계(수집·전처리·적재·그래프 반영)를 1번 실행
CREATE TABLE pipeline_run (
  pipeline_run_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  batch_id uuid NOT NULL,
  dataset_code varchar(50) NOT NULL,
  stage varchar(12) NOT NULL CHECK (stage IN ('collect', 'preprocess', 'load', 'graph_sync')),
  attempt smallint DEFAULT 1 NOT NULL CHECK (attempt >= 1),
  run_reason varchar(12) DEFAULT 'scheduled' NOT NULL CHECK (run_reason IN ('scheduled', 'manual', 'retry', 'correction')),
  parent_run_id bigint REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  status varchar(10) DEFAULT 'running' NOT NULL CHECK (status IN ('running', 'success', 'failed', 'skipped')),
  started_at timestamptz DEFAULT now() NOT NULL,
  finished_at timestamptz,
  input_count integer CHECK (input_count >= 0),
  duplicate_count integer CHECK (duplicate_count >= 0),
  excluded_count integer CHECK (excluded_count >= 0),
  held_count integer CHECK (held_count >= 0),
  clean_count integer CHECK (clean_count >= 0),
  loaded_count integer CHECK (loaded_count >= 0),
  input_version varchar(64),
  output_version varchar(64),
  code_version varchar(40),
  log_uri text,
  error_summary text,
  PRIMARY KEY (pipeline_run_id),
  UNIQUE (batch_id, dataset_code, stage, attempt),
  CHECK (status NOT IN ('success','failed') OR finished_at IS NOT NULL)
);
COMMENT ON TABLE pipeline_run IS '네 단계의 기록 항목이 거의 같아 한 표로 관리한다. 단계는 stage로, 앞뒤 관계는 parent_run_id로 구분한다.';
CREATE INDEX pipeline_run_ix1 ON pipeline_run (dataset_code, stage, started_at DESC);

-- 원본 파일: 한 행 = 받은 파일, API 응답, 원본 폴더 1개
CREATE TABLE source_file (
  source_file_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  data_source_id bigint NOT NULL REFERENCES data_source (data_source_id) ON DELETE RESTRICT,
  collect_run_id bigint REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  source_key varchar(120) NOT NULL UNIQUE,
  sha256 char(64),
  storage_uri text NOT NULL,
  request_params jsonb,
  collected_at timestamptz,
  PRIMARY KEY (source_file_id),
  UNIQUE (data_source_id, sha256)
);
COMMENT ON TABLE source_file IS '수치 하나가 어느 원본에서 왔는지 되짚고, 같은 파일을 두 번 적재하지 않게 막는다.';
CREATE INDEX source_file_ix1 ON source_file (data_source_id, collected_at);

-- 월별 수출입: 한 행 = 작성국 × 상대국 × 품목번호 × 월
CREATE TABLE trade_monthly (
  trade_monthly_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  reporter_country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  partner_country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  hs_code char(10) NOT NULL CHECK (hs_code ~ '^[0-9]{10}$'),
  trade_month date NOT NULL CHECK (EXTRACT(DAY FROM trade_month) = 1),
  export_usd numeric(18,0) NOT NULL CHECK (export_usd >= 0),
  export_kg numeric(18,3) NOT NULL CHECK (export_kg >= 0),
  import_usd numeric(18,0) NOT NULL CHECK (import_usd >= 0),
  import_kg numeric(18,3) NOT NULL CHECK (import_kg >= 0),
  source_unit varchar(20) NOT NULL CHECK (source_unit IN ('thousand_usd_tonne', 'usd_kg')),
  is_provisional boolean,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (trade_monthly_id),
  UNIQUE (reporter_country_code, partner_country_code, hs_code, trade_month),
  CHECK (reporter_country_code <> partner_country_code)
);
COMMENT ON TABLE trade_monthly IS '국가와 월마다 관측되는 통계다. 금액과 중량, 수출과 수입은 같은 원본 행의 값이라 한 표에 둔다.';
CREATE INDEX trade_monthly_ix1 ON trade_monthly (trade_month, partner_country_code);

-- 연도별 시장 규모: 한 행 = 출처 × 국가 × 연도 × 화장품 분류
CREATE TABLE market_size_yearly (
  market_size_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  data_source_id bigint NOT NULL REFERENCES data_source (data_source_id) ON DELETE RESTRICT,
  country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  stat_year smallint NOT NULL CHECK (stat_year BETWEEN 2000 AND 2100),
  category_label varchar(40) NOT NULL,
  value_native numeric(18,3) NOT NULL CHECK (value_native >= 0),
  published_unit varchar(20),
  unit_status varchar(12) DEFAULT 'unknown' NOT NULL CHECK (unit_status IN ('confirmed', 'screen_match', 'conflict', 'unknown')),
  value_musd numeric(18,3) CHECK (value_musd >= 0),
  value_basis varchar(10) CHECK (value_basis IN ('actual', 'estimate', 'forecast')),
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (market_size_id),
  UNIQUE (data_source_id, country_code, stat_year, category_label),
  CHECK (value_musd IS NULL OR unit_status = 'confirmed')
);
COMMENT ON TABLE market_size_yearly IS '월별 수출과 관측 단위가 다르고(연 단위, 화장품 분류) 단위 확정 상태도 따로 관리해야 한다.';

-- 검색 관심도: 한 행 = 요청 묶음 × 국가 × 검색어 × 기간
CREATE TABLE search_interest (
  search_interest_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  request_key varchar(30) NOT NULL,
  country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  keyword varchar(40) NOT NULL,
  keyword_lang varchar(5) NOT NULL CHECK (keyword_lang IN ('en', 'local')),
  keyword_kind varchar(8) NOT NULL CHECK (keyword_kind IN ('product', 'concern')),
  product_type_code varchar(20) REFERENCES product_type (product_type_code) ON DELETE RESTRICT,
  period_start date NOT NULL,
  period_end date NOT NULL,
  value smallint NOT NULL CHECK (value BETWEEN 0 AND 100),
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (search_interest_id),
  UNIQUE (request_key, country_code, keyword, period_start),
  CHECK (period_end >= period_start),
  CHECK (keyword_kind <> 'concern' OR product_type_code IS NULL)
);
COMMENT ON TABLE search_interest IS '주별 추이와 국가별 비교는 컬럼이 같고, 둘 다 같은 요청 안에서만 비교할 수 있다. 수집기와 갱신 책임도 같아 한 표에 둔다.';
CREATE INDEX search_interest_ix1 ON search_interest (country_code, keyword_kind, period_start);

-- 성분: 한 행 = 성분 1개
CREATE TABLE ingredient (
  ingredient_id varchar(13) NOT NULL CHECK (ingredient_id ~ '^FC-ING-[0-9]{6}$'),
  name_ko text NOT NULL,
  name_en text,
  cas_nos text[],
  cas_source varchar(6) CHECK (cas_source IN ('MFDS', 'CosIng')),
  kcia_codes text[],
  mfds_regl_codes text[],
  description_ko text,
  synonym_text text,
  is_restricted_only boolean DEFAULT false NOT NULL,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (ingredient_id),
  CHECK (cas_nos IS NULL OR cas_source IS NOT NULL)
);
COMMENT ON TABLE ingredient IS '모든 성분 자료가 이 번호로 만난다. PostgreSQL과 Neo4j가 같은 번호를 쓴다.';
CREATE INDEX ingredient_name_ko_trgm ON ingredient USING gin (name_ko gin_trgm_ops);
CREATE INDEX ingredient_name_en_trgm ON ingredient USING gin (name_en gin_trgm_ops);

-- 합쳐진 성분 번호: 한 행 = 사라진 옛 성분 번호 1개
CREATE TABLE ingredient_merge (
  old_ingredient_id varchar(13) NOT NULL CHECK (old_ingredient_id ~ '^FC-ING-[0-9]{6}$'),
  ingredient_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  merge_basis varchar(15) NOT NULL CHECK (merge_basis IN ('cas_approved', 'cosing_approved', 'manual')),
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (old_ingredient_id),
  CHECK (old_ingredient_id <> ingredient_id)
);
COMMENT ON TABLE ingredient_merge IS '같은 성분으로 확인돼 합치면 옛 번호가 성분 표에서 없어진다. 저장해 둔 실험이나 노트가 옛 번호로도 성분을 찾게 한다. 성분 표에 빈 행을 남기면 검색과 집계마다 빼야 해서 따로 둔다.';
CREATE INDEX ingredient_merge_ix1 ON ingredient_merge (ingredient_id);

-- 성분 다른 이름: 한 행 = 성분 × 다른 이름
CREATE TABLE ingredient_alias (
  ingredient_alias_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  ingredient_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  alias text NOT NULL,
  alias_key text NOT NULL,
  lang varchar(2) NOT NULL CHECK (lang IN ('ko', 'en')),
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (ingredient_alias_id),
  UNIQUE (ingredient_id, alias_key)
);
COMMENT ON TABLE ingredient_alias IS '한 성분에 이름이 여러 개고, 같은 이름을 여러 성분이 갖기도 한다. 배열로 두면 겹치는 이름을 찾아 되묻기 어렵다.';
CREATE INDEX ingredient_alias_ix1 ON ingredient_alias (alias_key);

-- 성분 규제: 한 행 = 관할 × 원문 조항 × 성분
CREATE TABLE ingredient_regulation (
  ingredient_regulation_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  content_key char(32) NOT NULL UNIQUE,
  ingredient_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  jurisdiction_code varchar(5) NOT NULL REFERENCES jurisdiction (jurisdiction_code) ON DELETE RESTRICT,
  list_type varchar(12) NOT NULL CHECK (list_type IN ('banned', 'restricted', 'allowed_list')),
  needs_verification boolean DEFAULT false NOT NULL,
  substance_name text NOT NULL,
  cas_text text,
  max_concentration text,
  product_scope text,
  conditions text,
  reference varchar(80),
  match_method varchar(15) NOT NULL CHECK (match_method IN ('name', 'alias', 'kor', 'eng', 'kcia', 'unmatched', 'manual', 'cas_approved', 'cosing_approved')),
  source_as_of varchar(10),
  review_status varchar(8) DEFAULT 'auto' NOT NULL CHECK (review_status IN ('auto', 'approved')),
  is_current boolean DEFAULT true NOT NULL,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (ingredient_regulation_id)
);
COMMENT ON TABLE ingredient_regulation IS '성분 하나에 관할과 조항이 여러 개다. 국가마다 복사하지 않고 관할로 한 번만 저장한다.';
CREATE INDEX ingredient_regulation_ix1 ON ingredient_regulation (ingredient_id, jurisdiction_code) WHERE is_current;

-- 광고 표현 규칙: 한 행 = 관할 × 원문 문구
CREATE TABLE ad_expression_rule (
  ad_expression_rule_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  jurisdiction_code varchar(5) NOT NULL REFERENCES jurisdiction (jurisdiction_code) ON DELETE RESTRICT,
  category varchar(20) NOT NULL,
  judgement varchar(15) NOT NULL CHECK (judgement IN ('prohibited', 'caution', 'allowed_example')),
  summary_ko varchar(100) NOT NULL,
  quote_original varchar(200) NOT NULL,
  source_page smallint CHECK (source_page >= 1),
  note text,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (ad_expression_rule_id),
  UNIQUE (jurisdiction_code, quote_original)
);
COMMENT ON TABLE ad_expression_rule IS '성분이 아니라 문구에 대한 규칙이라 성분 규제와 열쇠가 다르다.';

-- 전성분 제품: 한 행 = 바코드 1개
CREATE TABLE reference_product (
  barcode varchar(14) NOT NULL,
  name varchar(200),
  brand varchar(200),
  product_type_codes varchar(20)[] NOT NULL CHECK (product_type_codes <@ ARRAY['serum','toner','cream']::varchar(20)[]),
  country_codes char(2)[] NOT NULL,
  source_modified_on date,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (barcode)
);
COMMENT ON TABLE reference_product IS 'FastMoss 상품과 공통 식별자가 없어 합칠 수 없다. 전성분 참고 자료로만 쓴다.';

-- 제품 전성분: 한 행 = 제품 × 표기 순서
CREATE TABLE reference_product_ingredient (
  barcode varchar(14) NOT NULL REFERENCES reference_product (barcode) ON DELETE CASCADE,
  position smallint NOT NULL CHECK (position >= 1),
  raw_name text NOT NULL,
  ingredient_id varchar(13) REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  match_method varchar(15) NOT NULL CHECK (match_method IN ('exact_name', 'exact_alias', 'cleaned_name', 'cleaned_alias', 'part_name', 'part_alias', 'unmatched')),
  PRIMARY KEY (barcode, position)
);
COMMENT ON TABLE reference_product_ingredient IS '제품 하나에 성분이 여러 개고, 성분으로 제품을 거꾸로 찾아야 한다. 연결하지 못한 표기도 원문으로 남긴다.';
CREATE INDEX reference_product_ingredient_ix1 ON reference_product_ingredient (ingredient_id);

-- 논문: 한 행 = 논문 1편
CREATE TABLE paper (
  paper_id varchar(15) NOT NULL,
  epmc_source char(3) NOT NULL CHECK (epmc_source IN ('MED', 'PPR', 'PMC')),
  pmcid varchar(11),
  doi varchar(60) UNIQUE,
  pub_year smallint NOT NULL CHECK (pub_year BETWEEN 1900 AND 2100),
  title text NOT NULL,
  authors text,
  license varchar(20),
  is_review boolean DEFAULT false NOT NULL,
  has_human_terms boolean DEFAULT false NOT NULL,
  has_animal_terms boolean DEFAULT false NOT NULL,
  has_cell_terms boolean DEFAULT false NOT NULL,
  abstract_sha256 char(64) NOT NULL,
  review_status varchar(9) DEFAULT 'auto' NOT NULL CHECK (review_status IN ('auto', 'approved', 'retracted')),
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (paper_id)
);
COMMENT ON TABLE paper IS '논문 정보의 기준이다. 본문은 여기 두지 않고 paper_chunk 조각에 둔다.';

-- 논문·성분 검색 연결: 한 행 = 논문 × 성분
CREATE TABLE paper_ingredient (
  paper_id varchar(15) NOT NULL REFERENCES paper (paper_id) ON DELETE RESTRICT,
  ingredient_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  is_ambiguous_name boolean DEFAULT false NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (paper_id, ingredient_id)
);
COMMENT ON TABLE paper_ingredient IS '논문과 성분은 N:M이다. 그 이름으로 검색됐다는 뜻이며 효능 근거가 아니다.';
CREATE INDEX paper_ingredient_ix1 ON paper_ingredient (ingredient_id);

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

-- 성분 조합 근거: 한 행 = 근거 문장 × 성분 두 개
CREATE TABLE ingredient_pair_evidence (
  evidence_id char(12) NOT NULL,
  ingredient_a_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  ingredient_b_id varchar(13) NOT NULL REFERENCES ingredient (ingredient_id) ON DELETE RESTRICT,
  paper_id varchar(15) NOT NULL REFERENCES paper (paper_id) ON DELETE RESTRICT,
  relation_type varchar(12) NOT NULL CHECK (relation_type IN ('conflict', 'irritation', 'stability', 'absorption', 'synergy', 'combined_use')),
  sentence_en text NOT NULL,
  reviewed_on date,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (evidence_id),
  CHECK (ingredient_a_id < ingredient_b_id)
);
COMMENT ON TABLE ingredient_pair_evidence IS '조합 관계는 문장마다 논문과 뜻이 다르다. 성분 쌍 하나에 논문이 여러 편일 수 있다.';
CREATE INDEX ingredient_pair_evidence_ix1 ON ingredient_pair_evidence (ingredient_a_id, ingredient_b_id);
CREATE INDEX ingredient_pair_evidence_ix2 ON ingredient_pair_evidence (paper_id);

-- 상품: 한 행 = 플랫폼의 상품 1개
CREATE TABLE product (
  product_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  platform varchar(30) NOT NULL,
  external_product_id varchar(32) NOT NULL,
  country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  product_type_code varchar(20) NOT NULL REFERENCES product_type (product_type_code) ON DELETE RESTRICT,
  type_status varchar(15) DEFAULT 'auto' NOT NULL CHECK (type_status IN ('auto', 'human_verified')),
  title text NOT NULL,
  shop_external_id varchar(32),
  shop_name varchar(200),
  platform_category varchar(100),
  launch_date date,
  volume_value numeric(8,2) CHECK (volume_value > 0),
  volume_unit varchar(2) CHECK (volume_unit IN ('ml', 'g')),
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (product_id),
  UNIQUE (platform, external_product_id),
  CHECK ((volume_value IS NULL) = (volume_unit IS NULL))
);
COMMENT ON TABLE product IS '상품명과 유형은 거의 그대로지만 판매량은 달마다 바뀐다. 리뷰는 있는데 월별 지표가 없는 상품도 11개라 지표 표 하나로는 리뷰를 연결할 수 없다.';
CREATE INDEX product_ix1 ON product (country_code, product_type_code);

-- 상품 월별 지표: 한 행 = 상품 × 관측 월
CREATE TABLE product_monthly (
  product_monthly_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  product_id bigint NOT NULL REFERENCES product (product_id) ON DELETE RESTRICT,
  observed_month date NOT NULL CHECK (EXTRACT(DAY FROM observed_month) = 1),
  month_basis varchar(20) NOT NULL CHECK (month_basis IN ('labelled', 'same_sales')),
  currency char(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
  price_low numeric(14,2) CHECK (price_low >= 0),
  price_high numeric(14,2) CHECK (price_high >= 0),
  price_variant_count smallint CHECK (price_variant_count >= 1),
  units_sold integer NOT NULL CHECK (units_sold >= 0),
  gmv_native numeric(18,2) CHECK (gmv_native >= 0),
  gmv_status varchar(10) DEFAULT 'estimated' NOT NULL CHECK (gmv_status IN ('estimated', 'confirmed')),
  collected_at timestamptz,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (product_monthly_id),
  UNIQUE (product_id, observed_month),
  CHECK (price_low <= price_high),
  CHECK (num_nonnulls(price_low, price_high, price_variant_count) IN (0, 3))
);
COMMENT ON TABLE product_monthly IS '판매량은 달마다 새 값이 생긴다. 상품 표에 두면 지난달 값이 사라진다. 가격은 가장 최근 달만 넣는다. 지난달을 조회해도 가격은 조회한 날 값이 오기 때문이다.';
CREATE INDEX product_monthly_ix1 ON product_monthly (observed_month, units_sold DESC);

-- 상품 리뷰: 한 행 = 리뷰 1개
CREATE TABLE product_review (
  product_review_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  review_key char(24) NOT NULL UNIQUE,
  product_id bigint NOT NULL REFERENCES product (product_id) ON DELETE RESTRICT,
  rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
  review_date date NOT NULL,
  collected_at timestamptz,
  language_candidate varchar(10),
  text_length integer NOT NULL CHECK (text_length >= 0),
  is_low_rating_sample boolean DEFAULT false NOT NULL,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (product_review_id)
);
COMMENT ON TABLE product_review IS '상품 하나에 리뷰가 여러 개다. 국가와 제품 유형은 상품에서 알 수 있어 반복하지 않는다.';
CREATE INDEX product_review_ix1 ON product_review (product_id, review_date);

-- 제조사: 한 행 = 사업자 1곳(사업자등록번호)
CREATE TABLE manufacturer (
  manufacturer_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  business_number char(10) NOT NULL UNIQUE CHECK (business_number ~ '^[0-9]{10}$' AND business_number <> '0000000000'),
  company_name varchar(100) NOT NULL,
  country_code char(2) DEFAULT 'KR' NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (manufacturer_id)
);
COMMENT ON TABLE manufacturer IS '같은 이름의 다른 회사가 있어 사업자번호를 기준으로 삼아야 한다. 공장과 인증이 이 표를 참조한다.';
CREATE INDEX manufacturer_ix1 ON manufacturer (company_name);

-- 제조업 등록·공장: 한 행 = 제조업 등록번호 × 공장 주소
CREATE TABLE manufacturer_site (
  manufacturer_site_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  manufacturer_id bigint NOT NULL REFERENCES manufacturer (manufacturer_id) ON DELETE RESTRICT,
  registration_no varchar(10) NOT NULL,
  permit_date date NOT NULL,
  address_sigungu varchar(60),
  last_listed_on date NOT NULL,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (manufacturer_site_id),
  UNIQUE NULLS NOT DISTINCT (registration_no, address_sigungu)
);
COMMENT ON TABLE manufacturer_site IS '등록 65건은 공장이 2~4곳이고, 인증은 공장마다 받는다. 등록 정보(번호, 허가일)는 열이 두 개뿐이라 이 표에 함께 둔다.';
CREATE INDEX manufacturer_site_ix1 ON manufacturer_site (manufacturer_id);

-- 제조사 인증: 한 행 = 인증 종류 × 사업자 × 공장 주소
CREATE TABLE manufacturer_certification (
  certification_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  manufacturer_id bigint REFERENCES manufacturer (manufacturer_id) ON DELETE RESTRICT,
  manufacturer_site_id bigint REFERENCES manufacturer_site (manufacturer_site_id) ON DELETE RESTRICT,
  cert_type varchar(20) DEFAULT 'CGMP' NOT NULL,
  business_number char(10) NOT NULL CHECK (business_number ~ '^[0-9]{10}$'),
  listed_company_name varchar(100) NOT NULL,
  address_sigungu varchar(60),
  last_listed_on date NOT NULL,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (certification_id),
  UNIQUE NULLS NOT DISTINCT (cert_type, business_number, address_sigungu),
  CHECK (manufacturer_site_id IS NULL OR manufacturer_id IS NOT NULL)
);
COMMENT ON TABLE manufacturer_certification IS '등록과 다른 목록에서 따로 갱신된다. 공장을 못 찾은 5건과 회사를 못 찾은 1건도 버리지 않고 남겨야 한다.';
CREATE INDEX manufacturer_certification_ix1 ON manufacturer_certification (manufacturer_id);
CREATE INDEX manufacturer_certification_ix2 ON manufacturer_certification (manufacturer_site_id);

-- 제조사 조사·확인: 한 행 = 업체 × 확인일(한 번의 조사)
CREATE TABLE manufacturer_offer (
  manufacturer_offer_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  manufacturer_id bigint REFERENCES manufacturer (manufacturer_id) ON DELETE RESTRICT,
  listed_company_name varchar(100) NOT NULL,
  business_number char(10) CHECK (business_number ~ '^[0-9]{10}$'),
  business_number_basis varchar(30) CHECK (business_number_basis IN ('official_website', 'gmp_list_and_website_number', 'gmp_list_and_website_address', 'registry_name_and_address', 'registry_name_only', 'unknown')),
  review_decision varchar(10) CHECK (review_decision IN ('keep', 'exclude')),
  decision_reason varchar(100),
  company_role varchar(100),
  moq_min integer CHECK (moq_min >= 1),
  moq_condition text,
  product_type_codes varchar(20)[] CHECK (product_type_codes <@ ARRAY['serum','toner','cream']::varchar(20)[]),
  supported_forms_text text,
  contact_url text,
  evidence_url text,
  review_note text,
  checked_on date NOT NULL,
  is_company_confirmed boolean,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (manufacturer_offer_id),
  UNIQUE (listed_company_name, checked_on),
  CHECK (business_number_basis IS DISTINCT FROM 'registry_name_only' OR manufacturer_id IS NULL),
  CHECK (evidence_url IS NOT NULL OR decision_reason IS NOT NULL)
);
COMMENT ON TABLE manufacturer_offer IS '공식 등록이 아니라 홈페이지 조사와 담당자 판단이다. 같은 업체를 날짜마다 다시 확인하고, 등록된 회사와 연결되지 않은 업체도 있어 제조사 표에 섞지 않는다.';
CREATE INDEX manufacturer_offer_ix1 ON manufacturer_offer (manufacturer_id);

-- 마케팅 행사: 한 행 = 행사 × 국가 × 플랫폼 × 연도 × 그해 몇 번째
CREATE TABLE marketing_event (
  marketing_event_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  event_key varchar(150) NOT NULL,
  event_name varchar(150) NOT NULL,
  country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  platform varchar(30) DEFAULT 'ALL' NOT NULL,
  event_year smallint NOT NULL CHECK (event_year BETWEEN 2000 AND 2100),
  occurrence_no smallint DEFAULT 1 NOT NULL CHECK (occurrence_no >= 1),
  category varchar(20) CHECK (category IN ('public_holiday', 'shopping', 'gift_season')),
  start_date date,
  end_date date,
  evidence_status varchar(40) NOT NULL CHECK (evidence_status IN ('OFFICIAL_RANGE_PAST', 'OFFICIAL_START_ONLY_END_UNVERIFIED', 'RECURRING_RULE_NOT_OFFICIAL', 'THIRD_PARTY_HOLIDAY_UNVERIFIED', 'THIRD_PARTY_HOLIDAY_ESTIMATED', 'ESTIMATED_NOT_CONFIRMED', 'PRESS_DATES_MENTIONED_NOT_OFFICIAL', 'SOURCE_UNVERIFIED', 'NOT_ANNOUNCED', 'NO_SOURCE_DATA', 'NOT_PARTICIPATING_CLAIM')),
  official_url text,
  reference_urls text[],
  checked_on date,
  is_held boolean,
  prep_hint text,
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  source_locator varchar(120) NOT NULL,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  updated_at timestamptz DEFAULT now() NOT NULL,
  PRIMARY KEY (marketing_event_id),
  UNIQUE (event_key, country_code, platform, event_year, occurrence_no),
  CHECK (start_date <= end_date),
  CHECK (evidence_status NOT LIKE 'OFFICIAL\_%' OR (official_url IS NOT NULL AND checked_on IS NOT NULL))
);
COMMENT ON TABLE marketing_event IS '1,552건 중 1,546건이 이미 한 국가의 행사다. 국가와 플랫폼마다 날짜와 공식 확인 상태가 달라질 수 있어 한 행에 하나씩 둔다.';
CREATE INDEX marketing_event_ix1 ON marketing_event (country_code, start_date);
CREATE INDEX marketing_event_ix2 ON marketing_event (platform, start_date);

-- 목업 상황: 한 행 = 국가 × 제품 유형 × 상황
CREATE TABLE mock.radar_scenario (
  radar_scenario_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  product_type_code varchar(20) NOT NULL REFERENCES product_type (product_type_code) ON DELETE RESTRICT,
  scenario_code varchar(40) NOT NULL CHECK (scenario_code IN ('radar_normal', 'radar_promo_season', 'radar_competitor_launch')),
  scenario_name varchar(40) NOT NULL,
  description text NOT NULL,
  mock_product_name varchar(60) NOT NULL,
  channel_claim varchar(60) NOT NULL,
  initial_stock integer NOT NULL CHECK (initial_stock >= 0),
  initial_review_count integer NOT NULL CHECK (initial_review_count >= 0),
  lead_time_days smallint NOT NULL CHECK (lead_time_days >= 1),
  reorder_point integer NOT NULL CHECK (reorder_point >= 0),
  events jsonb DEFAULT '[]'::jsonb NOT NULL,
  radar_scores jsonb NOT NULL,
  is_mock boolean DEFAULT true NOT NULL CHECK (is_mock),
  source_file_id bigint NOT NULL REFERENCES source_file (source_file_id) ON DELETE RESTRICT,
  load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  PRIMARY KEY (radar_scenario_id),
  UNIQUE (country_code, product_type_code, scenario_code)
);
COMMENT ON TABLE mock.radar_scenario IS '시장 42개의 정보는 상품명과 채널 정도라 별도 표로 나누지 않고 상황에 함께 둔다. 값이 고정된 시연 파일이라 갱신 문제가 없다.';

-- 목업 주간 값: 한 행 = 상황 × 주차
CREATE TABLE mock.radar_week (
  radar_scenario_id bigint NOT NULL REFERENCES mock.radar_scenario (radar_scenario_id) ON DELETE CASCADE,
  week_no smallint NOT NULL CHECK (week_no BETWEEN 1 AND 8),
  week_start date NOT NULL,
  sales integer NOT NULL CHECK (sales >= 0),
  forecast_sales integer NOT NULL CHECK (forecast_sales >= 1),
  lost_sales integer NOT NULL CHECK (lost_sales >= 0),
  stock integer NOT NULL CHECK (stock >= 0),
  inbound integer NOT NULL CHECK (inbound >= 0),
  ordered integer NOT NULL CHECK (ordered >= 0),
  on_order integer NOT NULL CHECK (on_order >= 0),
  rating numeric(2,1) NOT NULL CHECK (rating BETWEEN 1 AND 5),
  review_count integer NOT NULL CHECK (review_count >= 0),
  PRIMARY KEY (radar_scenario_id, week_no)
);
COMMENT ON TABLE mock.radar_week IS '상황 하나에 8주 값이 있는 시계열이다.';

-- 국가별 성분 규제. 관할 단위로 저장한 조항을 그 국가와 소속 지역 기준으로 펼친다
CREATE VIEW v_regulation_by_country AS
SELECT c.country_code, r.ingredient_id, r.jurisdiction_code, r.list_type, r.needs_verification,
       r.max_concentration, r.product_scope, r.conditions, r.reference, r.source_as_of, r.ingredient_regulation_id
FROM country c
JOIN ingredient_regulation r ON r.jurisdiction_code IN (c.country_code, c.bloc_code)
WHERE c.is_sales_market AND r.is_current;

-- 최근 6개월 수출액, 14개국 안의 순위, 최근 3개월 전년 동기 대비 성장률
CREATE VIEW v_export_summary AS
WITH m AS (SELECT max(trade_month) AS last_month FROM trade_monthly WHERE reporter_country_code = 'KR'),
s AS (
  SELECT t.partner_country_code AS country_code, t.hs_code, m.last_month,
    sum(t.export_usd) FILTER (WHERE t.trade_month > m.last_month - interval '6 months') AS export_6m_usd,
    sum(t.export_usd) FILTER (WHERE t.trade_month > m.last_month - interval '3 months') AS export_3m_usd,
    sum(t.export_usd) FILTER (WHERE t.trade_month > m.last_month - interval '15 months' AND t.trade_month <= m.last_month - interval '12 months') AS export_3m_prev_usd
  FROM trade_monthly t CROSS JOIN m
  WHERE t.reporter_country_code = 'KR'
  GROUP BY t.partner_country_code, t.hs_code, m.last_month)
SELECT country_code, hs_code, last_month, export_6m_usd,
  rank() OVER (PARTITION BY hs_code ORDER BY export_6m_usd DESC) AS rank_6m,
  (export_3m_usd / nullif(export_3m_prev_usd, 0) - 1) * 100 AS yoy_3m_pct
FROM s;

-- 국가·유형·통화·월·용량별 가격 분위수. 단일 가격 상품만 쓴다. 표본 수를 함께 보여야 한다
CREATE VIEW v_price_band AS
SELECT p.country_code, p.product_type_code, m.currency, m.observed_month, p.volume_value, p.volume_unit, count(*) AS sample_count,
  percentile_cont(0.25) WITHIN GROUP (ORDER BY m.price_low) AS p25,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY m.price_low) AS median,
  percentile_cont(0.75) WITHIN GROUP (ORDER BY m.price_low) AS p75
FROM product_monthly m JOIN product p USING (product_id)
WHERE m.price_low = m.price_high
GROUP BY p.country_code, p.product_type_code, m.currency, m.observed_month, p.volume_value, p.volume_unit;

-- 국가 안에서 제품 유형별 판매량 비중. 받은 상품 표본 안의 비중이다
CREATE VIEW v_product_sales_share AS
SELECT p.country_code, m.observed_month, p.product_type_code, sum(m.units_sold) AS units_sold,
  sum(m.units_sold)::numeric / nullif(sum(sum(m.units_sold)) OVER (PARTITION BY p.country_code, m.observed_month), 0) AS share
FROM product_monthly m JOIN product p USING (product_id)
GROUP BY p.country_code, m.observed_month, p.product_type_code;

-- 국가·유형별 별점 분포. 낮은 별점만 골라 받은 리뷰는 뺀다
CREATE VIEW v_review_rating AS
SELECT p.country_code, p.product_type_code, r.rating, count(*) AS review_count
FROM product_review r JOIN product p USING (product_id)
WHERE NOT r.is_low_rating_sample
GROUP BY p.country_code, p.product_type_code, r.rating;

-- 추천할 수 있는 제조사. 업체마다 가장 최근의 담당자 확인만 보고, 유지로 판단했고 등록된 회사와 사업자번호로 이어진 곳만 남긴다
CREATE VIEW v_manufacturer_candidate AS
SELECT o.manufacturer_id, m.company_name, o.listed_company_name, o.moq_min, o.moq_condition,
  o.product_type_codes, o.supported_forms_text, o.contact_url, o.checked_on,
  EXISTS (SELECT 1 FROM manufacturer_certification c WHERE c.manufacturer_id = o.manufacturer_id AND c.cert_type = 'CGMP') AS is_cgmp_listed
FROM (SELECT DISTINCT ON (listed_company_name) * FROM manufacturer_offer
      WHERE review_decision IS NOT NULL
      ORDER BY listed_company_name, checked_on DESC) o
JOIN manufacturer m USING (manufacturer_id)
WHERE o.review_decision = 'keep'
  AND EXISTS (SELECT 1 FROM manufacturer_site s WHERE s.manufacturer_id = o.manufacturer_id);

COMMIT;
