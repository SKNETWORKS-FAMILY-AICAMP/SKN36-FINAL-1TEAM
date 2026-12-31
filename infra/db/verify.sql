-- 스키마와 권한을 확인한다. 값을 바꾸지 않는다. db.sh verify와 복원 시험이 함께 쓴다.
-- 표, 컬럼, 제약, 인덱스 수는 ERD v5 기준이다. 새 마이그레이션으로 바뀌면 이 숫자도 고친다.
WITH
t AS (
  SELECT c.oid, n.nspname, c.relname, format('%I.%I', n.nspname, c.relname) AS name,
         c.relname IN ('users', 'projects', 'project_versions', 'bench_items', 'ai_runs', 'chat_messages', 'ai_usage',
           'note_folders', 'lab_notes', 'lab_ab_tests', 'documents', 'saved_documents', 'manufacturer_matches') AS service
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind = 'r' AND n.nspname IN ('public', 'mock')
    AND c.relname NOT LIKE 'django\_%' AND c.relname NOT LIKE 'auth\_%' AND c.relname NOT LIKE 'users\_%'
),
n AS (
  SELECT t.*, (xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM ' || name, false, true, '')))[1]::text::bigint AS rows
  FROM t
),
con AS (SELECT contype, convalidated FROM pg_constraint WHERE conrelid IN (SELECT oid FROM t)),
idx AS (SELECT i.indisvalid, a.amname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am a ON a.oid = c.relam
        WHERE i.indrelid IN (SELECT oid FROM t)),
w(p) AS (VALUES ('INSERT, UPDATE, DELETE')),
r(item, actual, expected) AS (
  SELECT 'PostgreSQL 버전', split_part(current_setting('server_version'), '.', 1), '17'
  UNION ALL SELECT '확장 vector, pg_trgm', (SELECT count(*) FROM pg_extension WHERE extname IN ('vector', 'pg_trgm'))::text, '2'
  UNION ALL SELECT '참조 표', (SELECT count(*) FROM t WHERE NOT service)::text, '31'
  UNION ALL SELECT '서비스 표', (SELECT count(*) FROM t WHERE service)::text, '13'
  UNION ALL SELECT 'View', (SELECT count(*) FROM pg_views WHERE schemaname IN ('public', 'mock') AND viewname LIKE 'v\_%')::text, '6'
  UNION ALL SELECT '컬럼', (SELECT count(*) FROM pg_attribute WHERE attrelid IN (SELECT oid FROM t) AND attnum > 0 AND NOT attisdropped)::text, '504'
  UNION ALL SELECT 'PK', (SELECT count(*) FROM con WHERE contype = 'p')::text, '44'
  UNION ALL SELECT 'FK', (SELECT count(*) FROM con WHERE contype = 'f')::text, '110'
  UNION ALL SELECT 'UNIQUE', (SELECT count(*) FROM con WHERE contype = 'u')::text, '32'
  UNION ALL SELECT 'CHECK', (SELECT count(*) FROM con WHERE contype = 'c')::text, '143'
  UNION ALL SELECT '검증되지 않은 제약', (SELECT count(*) FROM con WHERE NOT convalidated)::text, '0'
  UNION ALL SELECT '인덱스', (SELECT count(*) FROM idx)::text, '129'
  UNION ALL SELECT '벡터(HNSW) 인덱스', (SELECT count(*) FROM idx WHERE amname = 'hnsw')::text, '1'
  UNION ALL SELECT '깨진 인덱스', (SELECT count(*) FROM idx WHERE NOT indisvalid)::text, '0'
  UNION ALL SELECT '기준값(관할/국가/제품 유형)', (SELECT string_agg(rows::text, '/' ORDER BY relname = 'product_type', relname = 'country')
    FROM n WHERE relname IN ('jurisdiction', 'country', 'product_type')), '16/15/3'
  UNION ALL SELECT '조회 역할이 쓸 수 있는 표', (SELECT count(*) FROM t, w WHERE has_table_privilege('fitch_reader', oid, p))::text, '0'
  UNION ALL SELECT '조회 역할이 읽을 수 있는 서비스·목업 표', (SELECT count(*) FROM t WHERE (service OR nspname = 'mock') AND has_table_privilege('fitch_reader', oid, 'SELECT'))::text, '0'
  UNION ALL SELECT '적재 역할이 쓸 수 있는 참조 표', (SELECT count(*) FROM t, w WHERE NOT service AND has_table_privilege('fitch_loader', oid, p))::text, '30'
  UNION ALL SELECT '예측 역할이 더할 수 있는 표(예측, 실행 이력)', (SELECT string_agg(relname, ', ' ORDER BY relname) FROM t WHERE has_table_privilege('fitch_forecaster', oid, 'INSERT')), 'market_indicators, pipeline_run'
  UNION ALL SELECT '예측 역할이 고치거나 지울 수 있는 표', (SELECT count(*) FROM t WHERE has_table_privilege('fitch_forecaster', oid, 'UPDATE, DELETE, TRUNCATE'))::text, '0'
  UNION ALL SELECT '예측 역할이 읽을 수 있는 표', (SELECT count(*) FROM t WHERE has_table_privilege('fitch_forecaster', oid, 'SELECT'))::text, '6'
  UNION ALL SELECT '예측을 고치거나 지울 수 있는 역할', (SELECT count(*) FROM t, unnest(ARRAY['fitch_forecaster', 'fitch_loader', 'fitch_reader', 'fitch_service']) x WHERE relname = 'market_indicators' AND has_table_privilege(x, oid, 'UPDATE, DELETE, TRUNCATE'))::text, '0'
  UNION ALL SELECT '적재 역할이 읽을 수 있는 서비스 표', (SELECT count(*) FROM t WHERE service AND has_table_privilege('fitch_loader', oid, 'SELECT'))::text, '0'
  UNION ALL SELECT '서비스 역할이 쓸 수 있는 서비스 표', (SELECT count(*) FROM t, w WHERE service AND has_table_privilege('fitch_service', oid, p))::text, '13'
  UNION ALL SELECT '서비스 역할이 쓸 수 있는 참조 표', (SELECT count(*) FROM t, w WHERE NOT service AND has_table_privilege('fitch_service', oid, p))::text, '0'
  UNION ALL SELECT '표를 만들 수 있는 서비스·조회·적재·예측 역할', (SELECT count(*) FROM unnest(ARRAY['fitch_service', 'fitch_reader', 'fitch_loader', 'fitch_forecaster']) x WHERE has_schema_privilege(x, 'public', 'CREATE'))::text, '0'
  UNION ALL SELECT '최고 관리자 수(postgres만)', (SELECT count(*) FROM pg_roles WHERE rolsuper)::text, '1'
)
SELECT CASE WHEN actual = expected THEN '[정상]' ELSE '[다름]' END || ' ' || item || ': ' || coalesce(actual, '없음')
       || CASE WHEN actual = expected THEN '' ELSE ' (기대 ' || expected || ')' END
FROM r
UNION ALL
SELECT '[참고] 기준값을 뺀 데이터: ' || sum(rows) || '행' FROM n WHERE relname NOT IN ('jurisdiction', 'country', 'product_type');
