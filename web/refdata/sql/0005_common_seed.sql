-- 공통 표 초기값. 나라를 늘리거나 이름을 바꿀 때는 새 마이그레이션을 만든다.
INSERT INTO jurisdiction (jurisdiction_code, name_ko, kind) VALUES
  ('EU', '유럽연합', 'bloc'),
  ('ASEAN', '아세안', 'bloc'),
  ('US', '미국', 'country'),
  ('GB', '영국', 'country'),
  ('FR', '프랑스', 'country'),
  ('DE', '독일', 'country'),
  ('IT', '이탈리아', 'country'),
  ('ES', '스페인', 'country'),
  ('JP', '일본', 'country'),
  ('TH', '태국', 'country'),
  ('VN', '베트남', 'country'),
  ('ID', '인도네시아', 'country'),
  ('MY', '말레이시아', 'country'),
  ('SG', '싱가포르', 'country'),
  ('PH', '필리핀', 'country'),
  ('MX', '멕시코', 'country')
ON CONFLICT (jurisdiction_code) DO NOTHING;

-- 판매 대상은 14개국이다. 한국은 표에만 있다.
INSERT INTO country (country_code, iso3, name_ko, name_en, is_sales_market, bloc_code) VALUES
  ('US', 'USA', '미국', 'United States', true, NULL),
  ('GB', 'GBR', '영국', 'United Kingdom', true, NULL),
  ('FR', 'FRA', '프랑스', 'France', true, 'EU'),
  ('DE', 'DEU', '독일', 'Germany', true, 'EU'),
  ('IT', 'ITA', '이탈리아', 'Italy', true, 'EU'),
  ('ES', 'ESP', '스페인', 'Spain', true, 'EU'),
  ('JP', 'JPN', '일본', 'Japan', true, NULL),
  ('TH', 'THA', '태국', 'Thailand', true, 'ASEAN'),
  ('VN', 'VNM', '베트남', 'Vietnam', true, 'ASEAN'),
  ('ID', 'IDN', '인도네시아', 'Indonesia', true, 'ASEAN'),
  ('MY', 'MYS', '말레이시아', 'Malaysia', true, 'ASEAN'),
  ('SG', 'SGP', '싱가포르', 'Singapore', true, 'ASEAN'),
  ('PH', 'PHL', '필리핀', 'Philippines', true, 'ASEAN'),
  ('MX', 'MEX', '멕시코', 'Mexico', true, NULL),
  ('KR', 'KOR', '한국', 'South Korea', false, NULL)
ON CONFLICT (country_code) DO NOTHING;

INSERT INTO product_type (product_type_code, name_ko) VALUES
  ('serum', '세럼'),
  ('toner', '토너'),
  ('cream', '크림')
ON CONFLICT (product_type_code) DO NOTHING;
