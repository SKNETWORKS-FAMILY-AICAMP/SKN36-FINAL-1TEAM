-- 수출 예측: 한 행 = 예측 실행 × 국가 × 1~3개월 뒤. 한 번의 예측은 14개국 × 3개월 = 42행이다.
-- 실적은 trade_monthly에만 둔다. 저장·조회 규칙은 docs/architecture/integrated-erd/23-export-forecast-contract.md
CREATE TABLE market_indicators (
  indicator_id bigint GENERATED ALWAYS AS IDENTITY NOT NULL,
  forecast_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  country_code char(2) NOT NULL REFERENCES country (country_code) ON DELETE RESTRICT,
  hs_code char(10) NOT NULL CHECK (hs_code ~ '^[0-9]{10}$'),
  base_period date NOT NULL CHECK (EXTRACT(DAY FROM base_period) = 1),
  horizon smallint NOT NULL CHECK (horizon BETWEEN 1 AND 3),
  period date NOT NULL,
  value numeric(18,0) NOT NULL CHECK (value >= 0 AND value < 'NaN'),
  lower_value numeric(18,0),
  upper_value numeric(18,0),
  unit varchar(10) NOT NULL CHECK (unit = 'USD'),
  model_version varchar(50) NOT NULL CHECK (model_version <> ''),
  input_load_run_id bigint NOT NULL REFERENCES pipeline_run (pipeline_run_id) ON DELETE RESTRICT,
  input_sha256 char(64) NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
  created_at timestamptz NOT NULL,
  PRIMARY KEY (indicator_id),
  UNIQUE (forecast_run_id, country_code, horizon),
  CHECK (period = (base_period + make_interval(months => horizon::integer))::date),
  CHECK (num_nulls(lower_value, upper_value) IN (0, 2)),
  CHECK (lower_value >= 0 AND lower_value <= value AND value <= upper_value AND upper_value < 'NaN'),
  CHECK (forecast_run_id <> input_load_run_id)
);
COMMENT ON TABLE market_indicators IS 'ML 수출 예측만 둔다. 실적은 정정되면 바뀌고 예측은 실행마다 쌓이므로 trade_monthly와 나눈다. 고치거나 지우지 않는다.';

-- 예측 실행 역할: 입력을 읽고 예측과 자기 실행 이력을 더하기만 한다. 고치거나 지우지 못한다.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fitch_forecaster') THEN
    CREATE ROLE fitch_forecaster NOLOGIN;
  END IF;
END $$;
GRANT USAGE ON SCHEMA public TO fitch_forecaster;
GRANT SELECT ON country, data_source, source_file, trade_monthly TO fitch_forecaster;
GRANT SELECT, INSERT ON pipeline_run, market_indicators TO fitch_forecaster;
GRANT SELECT ON market_indicators TO fitch_reader, fitch_loader;
