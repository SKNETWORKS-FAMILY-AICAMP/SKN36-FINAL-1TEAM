-- 권한 묶음(로그인 없는 역할). 실제 접속 계정은 환경마다 만들고 이 역할을 부여한다.
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['fitch_loader', 'fitch_reader', 'fitch_mock_reader'] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN', r);
    END IF;
  END LOOP;
END $$;

-- 표를 하나씩 적는다. 같은 DB에 서비스 표(회원 등)가 있어도 권한이 번지지 않는다.
GRANT USAGE ON SCHEMA public TO fitch_loader, fitch_reader, fitch_mock_reader;
GRANT USAGE ON SCHEMA mock TO fitch_loader, fitch_mock_reader;
GRANT SELECT, INSERT, UPDATE, DELETE ON jurisdiction, country, product_type, data_source, pipeline_run, source_file, trade_monthly, market_size_yearly, search_interest, ingredient, ingredient_merge, ingredient_alias, ingredient_regulation, ad_expression_rule, reference_product, reference_product_ingredient, paper, paper_ingredient, ingredient_pair_evidence, product, product_monthly, product_review, manufacturer, manufacturer_site, manufacturer_certification, manufacturer_offer, marketing_event, mock.radar_scenario, mock.radar_week TO fitch_loader;
GRANT SELECT ON jurisdiction, country, product_type, data_source, pipeline_run, source_file, trade_monthly, market_size_yearly, search_interest, ingredient, ingredient_merge, ingredient_alias, ingredient_regulation, ad_expression_rule, reference_product, reference_product_ingredient, paper, paper_ingredient, ingredient_pair_evidence, product, product_monthly, product_review, manufacturer, manufacturer_site, manufacturer_certification, manufacturer_offer, marketing_event, v_regulation_by_country, v_export_summary, v_price_band, v_product_sales_share, v_review_rating, v_manufacturer_candidate TO fitch_reader;
GRANT SELECT ON mock.radar_scenario, mock.radar_week TO fitch_mock_reader;

-- Supabase는 public의 새 표를 anon, authenticated에게 열어 둔다. 참조 데이터는 서버만 읽는다.
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON jurisdiction, country, product_type, data_source, pipeline_run, source_file, trade_monthly, market_size_yearly, search_interest, ingredient, ingredient_merge, ingredient_alias, ingredient_regulation, ad_expression_rule, reference_product, reference_product_ingredient, paper, paper_ingredient, ingredient_pair_evidence, product, product_monthly, product_review, manufacturer, manufacturer_site, manufacturer_certification, manufacturer_offer, marketing_event, v_regulation_by_country, v_export_summary, v_price_band, v_product_sales_share, v_review_rating, v_manufacturer_candidate FROM %I', r);
    END IF;
  END LOOP;
END $$;
