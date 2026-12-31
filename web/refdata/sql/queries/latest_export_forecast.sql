-- 화면에 쓸 수출 예측: 끝까지 저장된 묶음 하나를 먼저 고르고, 그 묶음의 행만 읽는다.
-- 값: model_version, hs_code, country_code(NULL이면 14개국 전체). 나라별로 최신 행을 따로 고르지 않는다.
WITH latest AS (
  SELECT m.forecast_run_id
  FROM market_indicators m
  JOIN pipeline_run r ON r.pipeline_run_id = m.forecast_run_id
  LEFT JOIN country c ON c.country_code = m.country_code AND c.is_sales_market
  WHERE r.dataset_code = 'export_forecast' AND r.stage = 'load' AND r.status = 'success'
  GROUP BY m.forecast_run_id
  HAVING bool_and(m.model_version = %(model_version)s AND m.hs_code = %(hs_code)s)
    -- 판매 대상 국가마다 1~3개월이 모두 있다(같은 국가·개월은 UNIQUE가 막는다)
    AND count(*) = 3 * (SELECT count(*) FROM country WHERE is_sales_market)
    AND count(*) = count(c.country_code)
    AND count(DISTINCT (m.base_period, m.created_at, m.input_load_run_id, m.input_sha256)) = 1
  ORDER BY max(m.base_period) DESC, max(m.created_at) DESC, m.forecast_run_id DESC
  LIMIT 1
)
SELECT m.forecast_run_id, m.country_code, m.period, m.base_period, m.horizon, m.value,
       m.lower_value, m.upper_value, m.unit, m.model_version, m.created_at,
       m.input_load_run_id, m.input_sha256
FROM market_indicators m
JOIN latest USING (forecast_run_id)
WHERE %(country_code)s::text IS NULL OR m.country_code = %(country_code)s::text
ORDER BY m.country_code, m.horizon;
