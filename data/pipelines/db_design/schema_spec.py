# FIT:CH 데이터베이스 설계 명세 (원본데이터 기준 · 요구사항정의서 v1.9 · 기획서 v6 · 테이블 32개 · 2026-12-17, 12-18·12-22·12-23·12-24·12-25·12-29 수정)
# 컬럼: (이름, 타입, PK, FK 대상 'table.col' 또는 None, NOT NULL, 설명)
# 테이블: (이름, 한글명, 영역, 메모, 컬럼) · SRC: 테이블별 (데이터 유형, 원본데이터 위치, 적재 전 전처리, 요구사항 ID) · STORE: 적재 대상·방식
# 이 파일 하나로 설계 문서(docx)·ERD·DDL(schema.sql)을 만든다 → build_db_design.py

DOMAINS = [
    ('A', '기준·출처'), ('B', '성분·규제·근거'), ('C', '시장·제조'), ('D', '서비스(사용자)'),
]
LOAD = {'prep': '원본 정제', 'team': '근거 기반 구축', 'gen': '코드·모델 생성', 'svc': '서비스 사용 기록'}  # 데이터 유형
# 적재 대상·방식: PostgreSQL에 먼저 적재(원본) → Neo4j는 PostgreSQL에서 재생성. 논문 조각과 벡터는 Neo4j에만 둠 → NEO4J_ONLY (2026-12-24, 팀 ERD)
STORE = {
    'sources': 'PostgreSQL\n전체 교체 (출처 추가·변경 시)',
    'countries': 'PostgreSQL\n최초 1회',
    'ingredients': 'PostgreSQL → Neo4j (성분 노드)\n번호를 유지하며 갱신 (전처리 갱신 시)',
    'ingredient_aliases': 'PostgreSQL\n전체 교체 (전처리 갱신 시)',
    'regulations': 'PostgreSQL → Neo4j (국가별 규제 관계)\n전체 교체 (규제 개정 확인 시)',
    'rules': 'PostgreSQL → Neo4j (그룹·충돌·pH 관계)\n전체 교체 (규칙 수정 시)',
    'papers': 'PostgreSQL\n추가 (논문 추가 수집 시)',
    'evidence': 'PostgreSQL → Neo4j (시너지·주의 근거 관계. 오탐 제외·표시 붙은 문장은 빼고 검수 상태를 함께 넣음)\n전체 교체 (전처리 갱신 시)',
    'market_indicators': 'PostgreSQL\n추가 (실적은 월마다, 예측은 모델 버전마다)',
    'manufacturers': 'PostgreSQL\n번호를 유지하며 갱신 (목록 갱신 시)',
    'radar_status': 'PostgreSQL\n전체 교체 (목업 갱신 시)',
    'radar_weekly': 'PostgreSQL\n전체 교체 (목업 갱신 시)',
    'market_entry_checks': 'PostgreSQL\n전체 교체 (수수료·절차 재확인 시)',
    'price_bands': 'PostgreSQL\n전체 교체 (전처리 갱신 시)',
    'ingredient_market': 'PostgreSQL\n전체 교체 (상위 상품 재수집 시)',
    'review_topics': 'PostgreSQL\n전체 교체 (리뷰를 다시 분류했을 때)',
    'product_type_ingredients': 'PostgreSQL → Neo4j (제품 유형 관계)\n전체 교체 (전처리 갱신 시)',
    'ingredient_co_use': 'PostgreSQL → Neo4j (함께 쓰는 성분 관계)\n전체 교체 (전처리 갱신 시)',
    'ingredient_related': 'PostgreSQL → Neo4j (비슷한 성분 관계)\n전체 교체 (표 수정 시)',
}

# evidence.relation에 쓰는 값(전처리와 DB CHECK가 같이 씀): 조합 관계 · 참고 수치의 구분 · 효능 문장의 표시
EVIDENCE_RELATIONS = ('시너지', '주의', '시너지 후보', '주의 후보', '함께 언급')
EVIDENCE_NUMBER_KINDS = ('흡수·제형', '부작용', '섞은 제품', '먹는 시험', '주사·시술', '시험 농도', '비슷한 물질', '비교 대상', '피부 속 변화', '제조·수율')
EVIDENCE_LABELS = ('이름 확인 필요', '본문 아님', '논문 제목')
# evidence.evidence_rank에 쓰는 값(효능 근거만). 뜻은 전처리 _evidence_reading.rank_of
EVIDENCE_RANKS = (1, 2, 3, 4, 9)
# 출처의 이용 조건 칸에 넣을 수 있는 값. DB의 CHECK와 결과 검증(verify_outputs.py)이 함께 쓴다
_ALLOW = ('가능', '조건부', '미확인', '불가')
SOURCE_VALUES = {
    'kind': ('dataset', 'document'),
    'grade': ('green', 'yellow', 'red'),
    'display_scope': ('가능', '가공 지표만', '수치만', '요약·링크만', '링크만', '성분명 표기만', '내부용', '미확인', '불가'),
    'rag_allowed': _ALLOW,
    'train_allowed': _ALLOW,
}
# papers.year에 넣을 수 있는 첫해와 끝 해. 전처리(_common.PAPER_YEARS)와 DB의 CHECK가 함께 쓴다.
# 2027년 호의 논문이 2026년 말부터 공개되어 논문만 2027년까지 받는다. 수출·시장 기간(_common.YEARS)은 따로다
PAPER_YEARS = (2023, 2027)
# 제품 유형 4종과 시장 지표 묶음. 여러 표의 CHECK와 뷰·인덱스가 같이 쓴다
PRODUCT_TYPES = ('serum', 'toner', 'cream', 'cleanser')
EXPORT_METRICS = ('export_value', 'export_weight')
CLEANSER_METRICS = ('cleanser_export_usd', 'cleanser_export_ton')
CHANNEL_METRICS = ('channel_share', 'top_seller_share')
# 열마다 넣을 수 있는 값: {테이블: {열: 값}}. 이 목록 하나로 SQL의 CHECK와 설계 문서의 설명을 함께 만든다
#   설명에는 값을 다시 적지 않고 {values}라고 쓰면 t()가 채운다
VALUES = {
    'sources': SOURCE_VALUES,
    'ingredient_aliases': {'lang': ('ko', 'en')},
    'regulations': {'status': ('prohibited', 'restricted', 'allowed_list')},
    'rules': {'rule_type': ('group', 'conflict', 'ph', 'formula', 'ad_expression'), 'grade': ('green', 'yellow', 'red')},
    'papers': {'license': ('CC BY', 'CC0')},
    'evidence': {'evidence_type': ('efficacy', 'concentration', 'combo', 'result', 'purity', 'number')},
    'product_type_ingredients': {'product_type': PRODUCT_TYPES},
    'ingredient_co_use': {'product_type': (*PRODUCT_TYPES, 'skincare', 'other')},
    'market_indicators': {'metric': (*EXPORT_METRICS, 'search_interest', 'need_interest', 'category_share', 'market_size',
                                     *CLEANSER_METRICS, *CHANNEL_METRICS)},
    'manufacturers': {'vendor_type': ('제조사', '중개·협업', '제조업 아님', '확인 필요')},
    'price_bands': {'product_type': PRODUCT_TYPES, 'status': ('사용 가능', '참고(상품 적음)', '참고(상점 치우침)', '자료 부족')},
    'ingredient_market': {'status': ('사용 가능', '참고(3~4개)', '참고(한 상점 치우침)', '자료 부족')},
    'review_topics': {'product_type': PRODUCT_TYPES, 'status': ('사용 가능', '데이터 부족')},
    'ingredient_related': {'relation': ('염(같은 산)', '유도체', '같은 계열', '같은 식물', '들어 있는 성분', '같은 물질의 다른 이름'),
                           'review_status': ('확인 전', '확인함')},
    'radar_status': {'product_type': PRODUCT_TYPES},
    'users': {'business_stage': ('예비 창업', '제품 개발 중', '브랜드 운영 중')},
    'projects': {'product_type': PRODUCT_TYPES},
    'lab_notes': {'note_kind': ('note', 'c_applied')},
    'documents': {'doc_type': ('product', 'marketing')},
    'saved_documents': {'status': ('draft', 'final')},
    'manufacturer_matches': {'moq_status': ('충족', '미충족', '확인 필요')},
    'chat_messages': {'channel': ('lab', 'report'), 'role': ('user', 'assistant', 'summary')},
    'ai_runs': {'status': ('pending', 'running', 'success', 'failed')},
}


def in_list(values):
    """('가','나') 꼴의 SQL 목록"""
    return '(' + ','.join(f"'{v}'" for v in values) + ')'


def fill_values(table, col):
    """열 설명의 {values}를 VALUES의 허용 값 목록으로 바꾼다"""
    if '{values}' not in col[5]:
        return col
    return (*col[:5], col[5].replace('{values}', in_list(VALUES[table][col[0]])))


T = []    # (table, 한글명, domain, 메모, [columns])
SRC = {}  # table -> (load, 원본 위치, 전처리, 요구사항)
def t(name, ko, dom, note, cols, load='svc', raw='-', prep='-', req='-'):
    T.append((name, ko, dom, note, [fill_values(name, col) for col in cols])); SRC[name] = (load, raw, prep, req)

R = '원본데이터/'
# ── A. 기준·출처 ──
t('sources', '출처 목록', 'A', '데이터·문서 자체가 아니라 출처 정보(이름·링크·파일 경로·이용 조건)만 저장. 다른 테이블의 행이 source_id로 가리킴', [
    ('source_id', 'SERIAL', 1, None, 1, '출처 식별자'),
    ('kind', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 데이터셋 / 원문 문서"),
    ('name', 'VARCHAR(300)', 0, None, 1, '기관·자료명 또는 문서명·고시 번호'),
    ('jurisdiction_code', 'VARCHAR(10)', 0, None, 0, '관련 규제 관할 (KR·EU·UK·ASEAN·US·JP·MX, 없으면 NULL)'),
    ('url', 'VARCHAR(500)', 0, None, 1, '공식 URL'),
    ('file_path', 'VARCHAR(300)', 0, None, 0, '원문 파일이 있는 경로 (파일은 원본데이터/ 폴더에 두고 DB에는 경로만)'),
    ('grade', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 이용 등급"),
    ('license_terms', 'TEXT', 0, None, 1, '이용 조건 (CC BY, ODbL, 공공누리 등)'),
    ('display_scope', 'VARCHAR(20)', 0, None, 1, "화면 노출 · CHECK IN {values} · 이용 범위표의 '화면 노출' 값"),
    ('rag_allowed', 'VARCHAR(10)', 0, None, 1, "RAG 근거 인용 · CHECK IN {values} · '가능'만 RAG에 넣고 조건부(수치만·요약만 등)는 조건을 license_terms에 적음"),
    ('train_allowed', 'VARCHAR(10)', 0, None, 1, "sLLM 학습 · CHECK IN {values} · '가능'만 학습셋에 넣음 (미확인·조건부는 불가로 취급)"),
    ('attribution', 'TEXT', 0, None, 1, '화면 출처 표기 문구'),
    ('effective_date', 'DATE', 0, None, 0, '문서 시행일·기준일 (판정 화면에 표시)'),
    ('license_url', 'VARCHAR(500)', 0, None, 0, '근거 URL (이용 조건을 확인한 약관·라이선스 페이지)'),
    ('check_note', 'TEXT', 0, None, 0, '확인 필요 (재확인할 내용 · 예: 가공 지표 노출 범위 약관 재확인)'),
    ('checked_at', 'DATE', 0, None, 1, '확인일'),
], 'team', '이용 범위: 가공데이터_수집단계초안/00_안내/data_usage_policy.csv (등급·화면 노출·DB 저장·RAG·sLLM·출처 표기·근거 URL·확인 필요·확인일) + source_license.csv (이용 조건) · 문서 목록: 원본데이터/규제원문/ 52개 파일(회수·폐기 공고 위반사례/recalls_all.csv 29행 포함) + 성분효능/ CIR·SCCS·기능성 고시 PDF', '출처명 통일, 이용 범위표 값을 열에 그대로 옮김(값 이름 통일만), 여러 파일을 출처 하나로 합칠 때는 가장 엄격한 등급·허용 값 적용, 파일 목록에서 문서명·시행일 추출', 'NFR-03, NFR-05, NFR-06')
t('countries', '국가', 'A', '15개국 (시장 14 + 한국)', [
    ('country_code', 'CHAR(3)', 1, None, 1, 'ISO3 국가 코드'),
    ('name_ko', 'VARCHAR(50)', 0, None, 1, '국가명'),
    ('jurisdiction_code', 'VARCHAR(10)', 0, None, 1, '적용 규제 관할 (DEU·FRA·ITA·ESP → EU)'),
    ('reg_data_status', 'VARCHAR(200)', 0, None, 1, '규제 목록 완비 상태 (예: ASEAN 부속서 IV~VII 미변환) · NFR-05'),
    ('is_market_target', 'BOOLEAN', 0, None, 1, '시장 분석 14개국 여부 (한국은 규제 판정만)'),
], 'team', '-', '-', 'UI-07, UI-08, F-07')

# ── B. 성분·규제·근거 ──
t('ingredients', '성분', 'B', '식약처 원료성분 기준 · 효능·그룹을 열로 포함 · 별칭은 ingredient_aliases', [
    ('ingredient_id', 'VARCHAR(10)', 1, None, 1, '정규 성분 ID (ING00001)'),
    ('name_ko', 'TEXT', 0, None, 1, '한글 표준명 (식약처 INGR_KOR_NAME)'),
    ('inci_name', 'TEXT', 0, None, 0, 'INCI 기준 영문명'),
    ('cas_no', 'VARCHAR(100)', 0, None, 0, 'CAS 번호'),
    ('effect_codes', 'TEXT[]', 0, None, 0, '효능 (보습·진정·장벽·항산화·각질 + 태그 미백·주름·피지 + 자외선(고시 성분, 추천 순서는 맨 뒤))'),
    ('effect_basis', 'JSONB', 0, None, 0, '효능별 근거 종류·논문 수·검수 상태'),
    ('kr_functional', 'VARCHAR(50)', 0, None, 0, '식약처 기능성 고시 함량 (예: 미백 2~5%)'),
    ('group_ids', 'TEXT[]', 0, None, 0, '소속 성분 그룹 (AHA·RETINOID 등, 조합 규칙 계산용)'),
    ('is_core', 'BOOLEAN', 0, None, 1, '핵심 성분 표시 58개(목록 60개 중 C052·C053은 사전에 연결 못 함) · DEFAULT FALSE'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처'),
], 'prep', R + '성분효능/식약처_API/mfds_ingredient_info.csv (21,998행) · 별칭: INGR_SYNONYM (🟢) · KCIA 표기: 규제표/kcia_ingredient_names_2026-10-28.csv (🟡, ingredient_aliases에 이름 종류로 구분) · 효능: 기능성화장품_고시/kr_functional_ingredients_annex4.csv, cosing_core_functions.csv, cosing_keratolytic_candidates_2026.csv',
  '이름 정리·중복 제거·INCI 대조·ID 부여, 동의어·KCIA 표기는 결과 CSV에만 두고 ingredient_aliases를 만드는 데 씀, CosIng 기능 → 효능 코드 매핑, 그룹 패턴 매칭, 사람 검수', 'UI-17, UI-18, TL-02, F-02, NFR-04')
t('ingredient_aliases', '성분 별칭', 'B', '성분 하나의 여러 이름을 한 줄씩 (질문·규제표의 이름 → 성분 ID)', [
    ('ingredient_id', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '성분'),
    ('alias_key', 'TEXT', 1, None, 1, '비교용 이름 (띄어쓰기·기호·대소문자 차이를 없앤 값) · 한 이름이 여러 성분을 가리킬 수 있음'),
    ('alias', 'TEXT', 0, None, 1, '이름 (원래 표기)'),
    ('lang', 'CHAR(2)', 0, None, 1, "CHECK IN {values}"),
    ('kind', 'VARCHAR(20)', 0, None, 1, '표준 한글명 / 표준 INCI / 별칭 / 대한화장품협회 표기(🟡: 이름 매칭만, RAG·sLLM 학습셋에는 넘기지 않음) / 규제 원문 표기 / 일상 표기(규칙) / 흔한 이름(지정)'),
    ('method', 'VARCHAR(50)', 0, None, 0, '만든 방법 (일상 표기 규칙 등, 원천 이름이면 NULL)'),
], 'prep', '전처리 결과 ingredients.csv + regulations.csv (11_ingredient_aliases.py)', '표준명·동의어·규제 원문 이름을 펼치고 일상 표기 규칙 적용, 두 성분과 겹치는 일상 표기는 제외', 'UI-17, TL-02, F-02')
t('regulations', '국가별 규제', 'B', '판정 근거 행 단위 (15개국)', [
    ('reg_id', 'VARCHAR(30)', 1, None, 1, '규제 번호 (REG-관할-12자리, 전처리가 관할·목록·항목 번호·원문 이름으로 만듦) · 다시 적재해도 같음 · Neo4j Regulation 노드와 잇는 값'),
    ('ingredient_id', 'VARCHAR(10)', 0, 'ingredients.ingredient_id', 0, '성분 (매칭 전 NULL → "확인 필요")'),
    ('jurisdiction_code', 'VARCHAR(10)', 0, None, 1, '관할'),
    ('raw_name', 'TEXT', 0, None, 1, '규제표에 적힌 성분명 원문'),
    ('list_type', 'VARCHAR(20)', 0, None, 1, 'prohibited / restricted / preservative / uv_filter / colorant'),
    ('status', 'VARCHAR(20)', 0, None, 1, "CHECK IN {values}"),
    ('ref_no', 'VARCHAR(30)', 0, None, 0, '부속서·고시 항목 번호'),
    ('max_conc_pct', 'NUMERIC(7,4)', 0, None, 0, '최대 함량(%)'),
    ('leave_on_max_pct', 'NUMERIC(7,4)', 0, None, 0, '남기는 제품(토너·세럼·크림) 최대 함량(%, 완제품 중 w/w) · 빈칸은 한도 없음이 아니라 원문 확인(limit_note에 사유) · 2026-12-22 추가'),
    ('rinse_off_max_pct', 'NUMERIC(7,4)', 0, None, 0, '씻어내는 제품(클렌저) 최대 함량(%, 완제품 중 w/w) · 빈칸은 원문 확인'),
    ('limit_scope', 'VARCHAR(40)', 0, None, 0, '한도가 얼굴 제품 등 일부 제품이나 조건에만 적용될 때 그 범위(얼굴 제품 / 얼굴·손 제품 / 얼굴·손·입술 제품 / 얼굴 크림 / 남기는 제품은 얼굴·손만 / 염모용 / 화장품(0.1% 미만만 가능) / 씻어내는 화장품(0.1% 미만만 가능) / 연마·각질제거·세정용 미세입자 / 원료 불순물 기준). 값이 있으면 그 범위 밖 제품에는 이 숫자를 쓰지 않고 확인 필요로 표시 · 빈칸은 범위 표시가 없다는 뜻이며 다른 조건은 limit_note·conditions에 있음 · 2026-12-23 추가'),
    ('conc_basis', 'VARCHAR(40)', 0, None, 0, '두 한도가 가리키는 기준 물질 (acid=산으로서, zinc=아연으로서, free SO2 등) · 빈칸이면 성분 자체 함량 · 환산하지 않음'),
    ('basis_factor', 'NUMERIC(6,4)', 0, None, 0, '환산 계수: 성분 1 %가 기준 물질 몇 %인지(기준 물질 분자량×개수÷성분 분자량, PubChem) · 판정은 성분 함량 × basis_factor ≤ 한도 · 성분 자체가 기준이면 1 · 빈칸은 환산 불가(limit_note)'),
    ('limit_note', 'VARCHAR(300)', 0, None, 0, '두 칸을 채운 방법(원문 한도 하나·일본 열·씻어내는 제품 전용·수동 확인·향료 표시 기준)과 원문 단서'),
    ('product_scope', 'TEXT', 0, None, 0, '적용 제품 유형·부위(원문 문장 그대로, 일부는 원문 구분을 옮긴 짧은 이름 — JP 열 구분·ASEAN Column·MX 제10조 구강용 등). 제외 조건만 적은 원문은 그 제외 문장을 둠 — Not to be used / No se podrá emplear / No se permite / Excepto / No utilizar / Prohibited in, …제외·…외·…이외로 적힌 부분은 적용 대상이 아니라 제외 대상. \'All … with the exception of …\'처럼 적용·제외가 섞인 문장도 있어 목록으로 자르지 말고 문장으로 읽을 것'),
    ('conditions', 'TEXT', 0, None, 0, '사용 조건·표시 문구 원문'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '근거 원문'),
], 'prep', R + '규제표/ kr_annex1·2, uk_annex_II~VI, asean_annex_II·III·IV·VI·VII, mx_vigente_*, mx_2010_preservatives·uv_filters, japan_cosmetic_standards, us_21cfr700, us_otc_M020, 팀_기존표/eu_annex_II~VI, 가공데이터_수집단계초안/규제표/japan_standards_2024 + 식약처_API/mfds_restricted_by_country.csv (7,021행)·mfds_restricted_ingredients.csv (31,891행)',
  '관할별 열 이름 통일(예: 영국 conditions_warnings → conditions), 성분명 → ID 매칭(미연결은 NULL), 함량 숫자·단위 표준화', 'F-07, TL-04, NFR-05')
t('rules', '검사 규칙', 'B', '성분 그룹·충돌·pH·처방 점검·광고 표현을 한 테이블로', [
    ('rule_id', 'VARCHAR(20)', 1, None, 1, '규칙 코드 (G-AHA, X01, PH01, F01, KR-AD-001 등)'),
    ('rule_type', 'VARCHAR(20)', 0, None, 1, "CHECK IN {values}"),
    ('country_code', 'CHAR(3)', 0, 'countries.country_code', 0, '적용 국가 (광고 표현 등, 공통이면 NULL)'),
    ('target_a', 'VARCHAR(300)', 0, None, 0, '대상 (그룹 코드 / 성분명 패턴 / 광고 표현 — 여럿이면 ; 로 구분, 풀어 적은 표현의 원문은 message)'),
    ('target_b', 'VARCHAR(50)', 0, None, 0, '두 번째 그룹 (충돌·시너지 규칙)'),
    ('ph_min', 'NUMERIC(3,1)', 0, None, 0, 'pH 하한 · CHECK ph_min <= ph_max'),
    ('ph_max', 'NUMERIC(3,1)', 0, None, 0, 'pH 상한'),
    ('kind', 'VARCHAR(30)', 0, None, 1, '충돌 / 시너지 / 규제 기준 / TDS 권장 / 금지 표현 / 실증 필요 / 금지 기준 / 실증 기준 / 허용 효능 등 · 기준으로 끝나는 광고 행은 글자로 찾지 않음'),
    ('severity', 'VARCHAR(10)', 0, None, 0, '경고 / 주의 / 참고'),
    ('message', 'TEXT', 0, None, 1, '사용자 안내 문구·판정 로직'),
    ('grade', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 규제(green)만 판정에 사용"),
    ('source_id', 'INT', 0, 'sources.source_id', 0, '근거 문서'),
], 'team', '근거: ' + R + '규제원문(식약처 AHA 고시 등), 성분효능/CIR_보고서·SCCS_*, 논문/combo_papers_pmc.csv, 원료사 공개 TDS(수치·출처만) · 광고 표현은 규제표/ad_expressions_kr_2026-11-30.csv (113행)·ad_efficacy_jp_56.csv (56행)을 형식 통일 후 적재',
  '규칙마다 대상 성분 ID·출처·등급 연결, 광고 표현 397행은 국가 코드·표현 형식 통일 후 rule_type으로 구분해 적재 (그룹 23 · 충돌 18 · pH 42 · 처방 점검 10)', 'UI-20, TL-05, F-13')
t('papers', '논문', 'B', f'{PAPER_YEARS[0]}~{PAPER_YEARS[1]} 오픈액세스 1,248편', [
    ('paper_id', 'VARCHAR(20)', 1, None, 1, "PMCID (PMC에 없는 논문은 'PMID' + PMID 번호, PubMed에도 없으면 'DOI' + 12자리)"),
    ('title', 'TEXT', 0, None, 1, '제목'),
    ('year', 'SMALLINT', 0, None, 1, f'CHECK BETWEEN {PAPER_YEARS[0]} AND {PAPER_YEARS[1]}'),
    ('doi', 'VARCHAR(100)', 0, None, 0, 'DOI'),
    ('authors', 'TEXT', 0, None, 1, '저자 (CC BY 출처 표기)'),
    ('license', 'VARCHAR(20)', 0, None, 1, "CHECK IN {values}"),
    ('has_fulltext', 'BOOLEAN', 0, None, 1, '본문 보유 여부 (없으면 초록만)'),
    ('url', 'VARCHAR(300)', 0, None, 1, '원문 링크'),
], 'prep', R + '논문/epmc_papers.csv (443), combo_papers_pmc.csv (1,100), epmc_exfoliation_papers.csv (16), pmc_ingredient_supplement_caffeine_cholesterol.csv (20), 조합논문_추가_2026-12-23/ (31) + 팀_추가 2편 · 본문 fulltext_xml 377개 + 추가 7개',
  'PMCID 중복 합침 10, 제외 354(주제 밖 278·표적 C047 70·철회 3·정정 공고 2·프리프린트 중복 1) → 1,248편, 라이선스·연도 필터, has_fulltext는 XML 파일 유무로 채움', 'F-03, TL-03, T-06')
t('evidence', '논문 근거 문장', 'B', '효능·농도·조합 근거를 한 테이블로', [
    ('evidence_id', 'BIGSERIAL', 1, None, 1, '근거 식별자'),
    ('evidence_type', 'VARCHAR(15)', 0, None, 1, "CHECK IN {values} · 효능 / 배합 농도 / 조합 / 개선율 / 순도 / 참고 수치"),
    ('ingredient_id', 'VARCHAR(10)', 0, 'ingredients.ingredient_id', 1, '성분'),
    ('ingredient_b', 'VARCHAR(10)', 0, 'ingredients.ingredient_id', 0, '함께 언급된 성분 (조합 근거만)'),
    ('effect_code', 'VARCHAR(20)', 0, None, 0, '효능 (효능 근거만)'),
    ('conc_pct', 'NUMERIC(9,6)', 0, None, 0, '농도(%) (농도 근거만) · 0.000825%처럼 작은 값이 있어 소수 6자리'),
    ('relation', 'VARCHAR(10)', 0, None, 0, '시너지 / 주의(읽고 고름) · 시너지 후보 / 주의 후보 / 함께 언급(자동 추출, 효과 근거 아님) · 참고 수치는 흡수·제형 / 부작용 / 비교 대상 등 구분 · 효능은 보통 비어 있고 이름 확인 필요 / 본문 아님 / 논문 제목이면 근거로 쓰지 않음'),
    ('paper_id', 'VARCHAR(20)', 0, 'papers.paper_id', 1, '출처 논문'),
    ('sentence', 'TEXT', 0, None, 1, '근거 문장 원문'),
    ('review_status', 'VARCHAR(20)', 0, None, 1, '자동 추출 / 검수 완료 / 오탐 제외'),
    ('evidence_rank', 'SMALLINT', 0, None, 0, '답변에 쓰는 순서 (효능 근거만, 필수) · 1 사람 직접 결과 / 2 동물·세포 직접 결과 / 3 섞은 제품·시술 병행 등 / 4 인용·종설 / 9 쓰지 않음 · 성분 API(TL-03)는 1·2만 씀'),
], 'prep', R + '논문/fulltext_xml 377개 + 논문 csv의 abstract 열', '문장 분리, 성분·효능·농도·동시 언급 추출, 농도 단위 표준화, 오탐 검수', 'UI-20, F-04~F-06, NFR-01')
t('product_type_ingredients', '제품 유형별 성분', 'B', '제품 유형마다 자주 쓰는 성분과 비율 (Open Beauty Facts 집계값만 · 판정 근거로 단독 사용 금지 · 출처 표기 필수(ODbL))', [
    ('product_type', 'VARCHAR(20)', 1, None, 1, "제품 유형 CHECK IN {values}"),
    ('ingredient_id', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '성분'),
    ('product_count', 'INT', 0, None, 1, '그 성분이 든 제품 수 (3개 미만은 적재 안 함)'),
    ('type_product_total', 'INT', 0, None, 1, '그 유형 전체 제품 수'),
    ('share_pct', 'NUMERIC(5,1)', 0, None, 1, '비율(%) = product_count ÷ type_product_total × 100, CHECK 0~100'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처 (Open Beauty Facts, ODbL)'),
], 'prep', R + '시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz (전성분 있는 제품 중 얼굴용 4개 유형)', '제품 유형(토너·세럼·크림·클렌저) 분류, 성분명 → 성분 ID 통일, 유형별 성분 비율 계산', 'UI-44, TL-16, F-12')
t('ingredient_co_use', '함께 쓰는 성분', 'B', '같은 제품에 같이 들어간 성분 쌍 (Open Beauty Facts 집계값만 · 시너지·안전성 근거 아님 · 출처 표기 필수(ODbL))', [
    ('ingredient_a', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '성분 A (CHECK ingredient_a < ingredient_b)'),
    ('ingredient_b', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '성분 B'),
    ('product_type', 'VARCHAR(20)', 1, None, 1, "제품 유형 CHECK IN {values} · other = 헤어·샤워·메이크업 등 · skincare = 스킨케어 전체(바디·마스크·선크림 포함, 네 유형과 겹치므로 더하지 않음)"),
    ('product_count', 'INT', 0, None, 1, '두 성분이 같이 든 제품 수 (3개 미만이면 적재 안 함. skincare·other는 둘을 합쳐 5개 이상인 짝만)'),
    ('share_pct', 'NUMERIC(5,2)', 0, None, 1, '그 유형 제품 중 비율(%), CHECK 0~100'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처 (Open Beauty Facts, ODbL)'),
], 'prep', R + '시장_가격/OpenBeautyFacts/en.openbeautyfacts.org.products.csv.gz', '제품마다 성분 ID 쌍을 만들어 유형별로 집계', 'TL-16, UI-46')

# ── C. 시장·제조 ──
t('market_indicators', '시장 지표', 'C', '수출 실적·예측, 관심도·니즈·카테고리 비중·시장규모를 세로형 한 테이블로', [
    ('indicator_id', 'BIGSERIAL', 1, None, 1, '식별자'),
    ('country_code', 'CHAR(3)', 0, 'countries.country_code', 1, '국가'),
    ('metric', 'VARCHAR(20)', 0, None, 1, "CHECK IN {values}"),
    ('dimension', 'VARCHAR(100)', 0, None, 1, '제품 유형 / 니즈 / 카테고리 / 시장 구분 / HS 코드(수출) / 판매 채널'),
    ('keyword', 'VARCHAR(100)', 0, None, 0, '검색어 원문 (관심도만)'),
    ('period', 'VARCHAR(10)', 0, None, 1, '기간 (주 시작일 YYYY-MM-DD / 월 YYYY-MM / 연)'),
    ('value', 'NUMERIC(14,2)', 0, None, 1, '값 (수출액 천 달러, 중량 톤, 지수 0~100, 비중 % 등)'),
    ('unit', 'VARCHAR(20)', 0, None, 1, '단위 (usd_k / t / index / % / bn_usd)'),
    ('model_version', 'VARCHAR(30)', 0, None, 0, "예측값이면 ML 모델 버전, 실적·관측값이면 NULL (수출만) · 조회는 v_export_actual(실적)·v_export_forecast(예측)로 나눠서"),
    ('base_period', 'VARCHAR(7)', 0, None, 0, '기준월 YYYY-MM: 예측에 쓴 마지막 실적 월 (예측만, 실적·관측값은 NULL) · 매달 새로 예측해도 같은 국가·월·모델 행을 기준월로 구분 (TL-07)'),
    ('horizon', 'SMALLINT', 0, None, 0, 'TL-07 응답 7열에는 없음 · load_forecast.py가 채움 · 예측 기간: 기준월로부터 몇 개월 뒤 예측인지 1~3 (예측만, 실적·관측값은 NULL) · period − base_period와 같아야 함 (TL-07)'),
    ('lower_value', 'NUMERIC(14,2)', 0, None, 0, 'load_forecast.py가 채움 · TL-07 응답의 pred_low · 예측 구간 하한 (예측만)'),
    ('upper_value', 'NUMERIC(14,2)', 0, None, 0, 'load_forecast.py가 채움 · TL-07 응답의 pred_high · 예측 구간 상한 (예측만)'),
    ('created_at', 'TIMESTAMP', 0, None, 0, 'ML이 예측을 만든 시각 (예측만, 실적·관측값은 NULL · 적재 시각 아님) · TL-07 계약 열'),
    ('compare_group', 'VARCHAR(50)', 0, None, 0, '같은 기준끼리만 비교 (Trends 원본 파일명 등)'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처 (FastMoss는 가공 지표만, 예측은 학습에 쓴 관세청 출처)'),
], 'prep', R + '관세청/customs_3304991000_2023-2026_14countries.csv (658행)·customs_3401300000_2023-2026_14countries.csv (658행) + T-07 모델 예측, trends/multiTimeline*.csv 26개·geoMap*.csv 10개, fastmoss_tiktok/fastmoss_2026-11_beauty_l2_ranking.csv (140), 한국시장/KHISS_보건산업진흥원/*.csv',
  '관세청 열 이름 변환·세로형(수출액·중량) 변환(예측 행은 학습 후 추가), Trends 머리글 제거·세로형 변환·현지어 검색어 → 4개 유형 매핑·선크림 제외, FastMoss 비중·순위 계산, KHISS EUC-KR 변환·대상국 필터', 'UI-07~UI-09, TL-06, TL-07, TL-11, T-07')
t('manufacturers', '제조사', 'C', '제조사 87곳 (제조사가 아닌 15곳도 vendor_type으로 구분해 함께 둠 · 중개·협업 8곳은 파트너로 따로 안내)', [
    ('manufacturer_id', 'SERIAL', 1, None, 1, '식별자'),
    ('name', 'VARCHAR(100)', 0, None, 1, '업체명'),
    ('vendor_type', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values}"),
    ('biz_no', 'VARCHAR(12)', 0, None, 0, '사업자번호 (UNIQUE)'),
    ('mfds_registered', 'BOOLEAN', 0, None, 1, '식약처 제조업 등록'),
    ('cgmp', 'BOOLEAN', 0, None, 1, 'CGMP 적합'),
    ('public_moq', 'INT', 0, None, 0, '공개 시작 수량 (없으면 "확인 필요")'),
    ('moq_condition', 'TEXT', 0, None, 0, 'MOQ 조건'),
    ('formulations', 'TEXT', 0, None, 0, '가능 제형'),
    ('official_inquiry_url', 'VARCHAR(300)', 0, None, 1, '공식 문의 페이지 (연락처는 저장 안 함)'),
    ('checked_at', 'DATE', 0, None, 1, '확인일'),
], 'prep', R + '제조사/manufacturers.csv (17), small_batch_candidates_new22.csv (22), manufacturers_확인결과.csv (39), manufacturers_추가확인.csv (63), mfds_cgmp_certified_sites.csv (193), mfds_cosmetic_business_list.csv (33,189)', '사업자번호로 식약처 등록·CGMP 대조, 확인 결과로 유지·제외와 값 적용, 이메일·전화 열 제외', 'UI-32, UI-33, TL-09, NFR-06')
t('market_entry_checks', '국가별 진입 확인 항목', 'C', '진출 전에 확인할 기관·절차·공개 수수료 (15개국 · 기획 단계 안내용, 신청 전 공식 안내 재확인)', [
    ('entry_check_id', 'SERIAL', 1, None, 1, '식별자'),
    ('country_code', 'CHAR(3)', 0, 'countries.country_code', 1, '국가'),
    ('agency', 'VARCHAR(100)', 0, None, 1, '확인할 기관·안내처'),
    ('check_item', 'TEXT', 0, None, 1, '검토할 항목 (다음에 할 일)'),
    ('currency', 'CHAR(3)', 0, None, 0, '통화 (공개 금액이 있을 때만)'),
    ('fee_amount', 'NUMERIC(14,2)', 0, None, 0, '공개 수수료 (빈칸 = 금액 정보 없음 → fee_note를 보여 줌, 0 = fee_note 범위의 공개 금액이 0)'),
    ('fee_note', 'TEXT', 0, None, 0, '금액의 적용 범위·주의 (금액과 함께 표시)'),
    ('official_url', 'VARCHAR(500)', 0, None, 1, '공식 안내 주소'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처'),
    ('checked_at', 'DATE', 0, None, 1, '확인일 (수수료가 바뀔 수 있어 화면에 함께 표시)'),
], 'team', '가공데이터_수집단계초안/비용/entry.csv (23행)', '대상 15개국만 남김(캐나다·브라질·폴란드 3행 제외), 출처 주소 추출, 출처·확인일 연결', 'UI-09, F-14')
t('price_bands', '국가별 제품 가격대', 'C', 'TikTok Shop 스킨케어 판매 상위 50개와 유형별 판매 순위 상품 중 해당 유형의 실제 판매 가격대 (14개국 × 4유형 · 그 나라 전체 시장 가격이 아님, 용량을 맞추지 않아 국가끼리 비교하지 않음)', [
    ('price_band_id', 'SERIAL', 1, None, 1, '식별자'),
    ('country_code', 'CHAR(3)', 0, 'countries.country_code', 1, '국가 (시장 분석 14개국)'),
    ('product_type', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values}"),
    ('currency', 'CHAR(3)', 0, None, 1, '현지 통화'),
    ('price_low', 'NUMERIC(14,2)', 0, None, 0, '가격대 아래쪽 (하위 25% 지점, 빈칸 = 자료 부족)'),
    ('price_mid', 'NUMERIC(14,2)', 0, None, 0, '가운데 가격 (중앙값, 빈칸 = 자료 부족)'),
    ('price_high', 'NUMERIC(14,2)', 0, None, 0, '가격대 위쪽 (상위 25% 지점, 빈칸 = 자료 부족)'),
    ('product_count', 'SMALLINT', 0, None, 1, '계산에 쓴 상품 수 (화면에 함께 표시)'),
    ('shop_count', 'SMALLINT', 0, None, 1, '상점 수'),
    ('top_shop_products', 'SMALLINT', 0, None, 1, '상품이 가장 많은 상점의 상품 수 (절반을 넘으면 시장 가격대로 쓰지 않음)'),
    ('status', 'VARCHAR(20)', 0, None, 1, "CHECK IN {values}"),
    ('period', 'VARCHAR(7)', 0, None, 1, '판매 기간 YYYY-MM'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처 (FastMoss · 가공 지표만)'),
], 'prep', R + 'fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv (700행) + 유형별 판매 순위 상품찾기·상품찾기_리뷰용 (769개)', '상품 제목을 읽고 세트·견본·경품·다른 제품 제외, 가격 = 판매액 ÷ 판매량, 상품명·상점명은 넣지 않음', 'F-13, TL-06')

t('ingredient_market', '성분별 시장 반응', 'C', '나라별 TikTok Shop 스킨케어 상위 상품의 제목에 적힌 성분 집계 (전성분이 아님 · 성분 때문에 팔렸다는 뜻이 아님)', [
    ('country_code', 'CHAR(3)', 1, 'countries.country_code', 1, '국가'),
    ('ingredient_name', 'VARCHAR(40)', 1, None, 1, '화면에 보이는 성분 이름 (제목 표기 기준)'),
    ('ingredient_id', 'VARCHAR(10)', 0, 'ingredients.ingredient_id', 0, '성분 번호 (콜라겐·PDRN처럼 제목만으로 물질 하나를 정할 수 없으면 NULL)'),
    ('product_count', 'INT', 0, None, 1, '이 성분이 제목에 적힌 상품 수'),
    ('product_total', 'INT', 0, None, 1, '그 나라에서 센 상품 수 (세럼·토너·크림·클렌저 카테고리)'),
    ('shop_count', 'INT', 0, None, 1, '상점 수'),
    ('units_share_pct', 'NUMERIC(5,2)', 0, None, 0, '센 상품 전체 판매량 중 비중 % (상품 3개 미만이면 NULL · 한 상품에 성분이 여럿이라 더하면 100을 넘음)'),
    ('status', 'VARCHAR(20)', 0, None, 1, '사용 가능 / 참고(3~4개) / 참고(한 상점 치우침) / 자료 부족'),
    ('period', 'VARCHAR(7)', 0, None, 1, '기간 YYYY-MM'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처 (FastMoss, 가공 지표만)'),
], 'prep', R + 'fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv (700행)', '상위 상품 제목에서 성분 표현 찾기(여러 언어), 다른 제품·바디·경품 제외, 같은 상품 합치기, 비중 계산', 'UI-17, UI-27')

t('review_topics', '국가별 소비자 리뷰 주제', 'C', 'TikTok Shop 리뷰를 나라·제품 유형별로 만족·불만 주제로 나눠 센 집계 (14개국 × 4유형 × 주제 15개 · 리뷰 원문·작성자·상품명·상점명은 넣지 않음)', [
    ('country_code', 'CHAR(3)', 1, 'countries.country_code', 1, '국가 (시장 분석 14개국)'),
    ('product_type', 'VARCHAR(10)', 1, None, 1, "CHECK IN {values}"),
    ('topic', 'VARCHAR(20)', 1, None, 1, '주제 (보습, 흡수, 자극·트러블 등 제품 주제 14개와 배송·포장·판매자)'),
    ('praise_count', 'INT', 0, None, 1, '이 주제에 만족한 글 수'),
    ('complaint_count', 'INT', 0, None, 1, '이 주제에 불만을 적은 글 수'),
    ('text_count', 'INT', 0, None, 1, '그 나라·유형에서 센 글 수 (비율의 분모)'),
    ('product_count', 'INT', 0, None, 1, '리뷰가 달린 상품 수'),
    ('top_product_pct', 'NUMERIC(4,1)', 0, None, 1, '글이 가장 많은 상품 하나가 차지하는 비중 % (높으면 그 상품의 평가에 가까움)'),
    ('status', 'VARCHAR(20)', 0, None, 1, "CHECK IN {values}"),
    ('first_date', 'DATE', 0, None, 1, '가장 이른 리뷰 날짜'),
    ('last_date', 'DATE', 0, None, 1, '가장 늦은 리뷰 날짜'),
    ('source_id', 'INT', 0, 'sources.source_id', 1, '출처 (FastMoss, 가공 지표만)'),
], 'prep', '<결과 폴더>/리뷰/주제집계_상세.csv (20_review_topics.py 결과)', '나라별 전체 합계 행을 빼고 제품 유형을 코드로 바꿈', 'TL-06, TL-11')

t('ingredient_related', '비슷한 성분', 'B', '효능 근거가 없는 성분에서 근거가 있는 가까운 성분으로 잇는 표 (참고용 · 효능을 그대로 옮기지 않음)', [
    ('ingredient_id', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '효능 근거가 없는 성분'),
    ('related_id', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '근거가 있는 가까운 성분'),
    ('relation', 'VARCHAR(30)', 0, None, 1, '염(같은 산) / 유도체 / 같은 계열 / 같은 식물 / 들어 있는 성분 / 같은 물질의 다른 이름'),
    ('note', 'TEXT', 0, None, 0, '차이점·주의'),
    ('review_status', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 사람이 관계를 확인했는지"),
], 'team', 'data/pipelines/preprocessing/related_ingredients.csv', 'INCI 이름을 성분 번호로 연결, 가리키는 성분에 효능이 있는지 확인', 'UI-17, TL-02')

t('radar_status', '피치 레이더 현황·시장 신호', 'C', '국가·제품 유형·상황마다 한 행 (시연용 목업 · 실제 판매·재고가 아님)', [
    ('radar_id', 'SERIAL', 1, None, 1, '식별자'),
    ('country_code', 'CHAR(3)', 0, 'countries.country_code', 1, '판매 국가'),
    ('product_type', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values}"),
    ('scenario_id', 'VARCHAR(40)', 0, None, 1, '시연 상황 번호 (정상·경쟁 제품 출시·행사 시즌)'),
    ('scenario_name', 'VARCHAR(50)', 0, None, 1, '상황 이름'),
    ('scenario_order', 'SMALLINT', 0, None, 1, '화면 버튼 순서 (1부터)'),
    ('description', 'TEXT', 0, None, 1, '상황 설명'),
    ('current_week', 'SMALLINT', 0, None, 1, '이번 주가 몇 주차인지'),
    ('rating_change', 'NUMERIC(3,2)', 0, None, 0, '평점 변화'),
    ('signals', 'JSONB', 0, None, 1, '시장 신호 점수 0~100 · 판매 달성, 판매 추세, 재고 건전성, 고객 평점, 예측 신뢰도 5개'),
    ('manufacturer_name', 'VARCHAR(100)', 0, None, 1, '시연용 제조사 이름 (실제 업체 아님)'),
    ('lead_time_days', 'INT', 0, None, 1, '재발주 납기(일) · 국가마다 다름'),
    ('event_name', 'VARCHAR(100)', 0, None, 0, '행사·경쟁 제품 출시 이름 (없으면 NULL)'),
    ('event_start_week', 'SMALLINT', 0, None, 0, '행사 시작 주차'),
    ('event_end_week', 'SMALLINT', 0, None, 0, '행사 끝 주차'),
    ('is_mock', 'BOOLEAN', 0, None, 1, '시연용 표시 (화면에 함께 표시)'),
], 'gen', 'data/fixtures/radar/pitch_radar_mock.json (56개 시장 × 상황 3개)', 'load_radar.py가 시장·상황별 요약과 행사를 한 행으로 옮김', 'UI-38~UI-40, UI-43, TL-10')
t('radar_weekly', '피치 레이더 주간 판매·재고', 'C', '현황마다 주별 한 행 (시연용 목업)', [
    ('radar_id', 'INT', 1, 'radar_status.radar_id', 1, '현황'),
    ('week', 'SMALLINT', 1, None, 1, '몇 주차'),
    ('week_start', 'DATE', 0, None, 1, '주 시작일'),
    ('sales', 'INT', 0, None, 0, '실제 판매 (앞으로의 주는 NULL)'),
    ('forecast_sales', 'INT', 0, None, 1, '예측 판매'),
    ('vs_forecast_pct', 'NUMERIC(6,1)', 0, None, 0, '예측 대비(%)'),
    ('stock', 'INT', 0, None, 0, '남은 재고'),
    ('stock_days', 'NUMERIC(6,1)', 0, None, 0, '재고 일수'),
    ('rating', 'NUMERIC(3,2)', 0, None, 0, '평균 평점'),
    ('review_count', 'INT', 0, None, 0, '누적 리뷰 수'),
], 'gen', 'data/fixtures/radar/pitch_radar_mock.json (168개 현황 × 8주)', 'load_radar.py가 주별 값을 옮김', 'UI-38~UI-40, UI-43, TL-10')

# ── D. 서비스 ──
t('users', '회원', 'D', 'Django 회원 기능에 브랜드명·관심 국가·사업 단계를 더함 (게스트는 저장 안 함 · 로그인 세션은 Django 기본 세션 표)', [
    ('user_id', 'UUID', 1, None, 1, '사용자 식별자'),
    ('email', 'VARCHAR(255)', 0, None, 1, 'UNIQUE · 로그인 이메일'),
    ('password', 'VARCHAR(255)', 0, None, 1, '비밀번호 (암호화한 값만 저장)'),
    ('name', 'VARCHAR(50)', 0, None, 1, '이름(닉네임)'),
    ('brand_name', 'VARCHAR(100)', 0, None, 0, '브랜드명'),
    ('interest_countries', 'VARCHAR(100)', 0, None, 0, '관심 수출 국가 (ISO3 코드 하나 · 화면에서 하나만 고름)'),
    ('business_stage', 'VARCHAR(20)', 0, None, 0, "CHECK IN {values}"),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-02~UI-06, NFR-08')
t('projects', '프로젝트', 'D', '현재 상태 (실험대 성분은 bench_items)', [
    ('project_id', 'UUID', 1, None, 1, '식별자'),
    ('user_id', 'UUID', 0, 'users.user_id', 1, '소유자'),
    ('title', 'VARCHAR(100)', 0, None, 1, '제품 이름'),
    ('target_country', 'CHAR(3)', 0, 'countries.country_code', 1, '현재 판매 국가 (최신 조건 버전의 판매 국가와 같음)'),
    ('product_type', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values}"),
    ('skin_concerns', 'TEXT[]', 0, None, 0, '피부 고민 (자동 추천 입력)'),
    ('target_effects', 'TEXT[]', 0, None, 0, '목표 효능 (자동 추천 입력)'),
    ('final_note_id', 'UUID', 0, 'lab_notes.note_id', 0, '확정 실험 (상품·마케팅 기획서의 입력)'),
    ('bench_ph', 'NUMERIC(4,2)', 0, None, 0, '실험대 pH (조합 전체 값)'),
    ('current_version', 'SMALLINT', 0, None, 1, '최신 조건 버전 · DEFAULT 1'),
    ('last_step', 'VARCHAR(20)', 0, None, 1, '마지막 작업 단계'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-11, UI-12, UI-15, UI-19, TL-01')
t('bench_items', '실험대', 'D', '실험대에 담은 성분과 농도 (저장·조회·추가·삭제는 백엔드 API 하나로만)', [
    ('project_id', 'UUID', 1, 'projects.project_id', 1, '프로젝트'),
    ('ingredient_id', 'VARCHAR(10)', 1, 'ingredients.ingredient_id', 1, '성분 (같은 성분은 한 번만)'),
    ('conc_pct', 'NUMERIC(7,4)', 0, None, 0, '농도(%) · 비어 있으면 최대 함량을 판정하지 못함'),
    ('added_at', 'TIMESTAMP', 0, None, 1, '담은 시각 · DEFAULT CURRENT_TIMESTAMP'),
], req='UI-15, UI-19, UI-20, TL-04')
t('project_versions', '조건 버전', 'D', '조건 + 최신 검토·판정 결과', [
    ('project_id', 'UUID', 1, 'projects.project_id', 1, '프로젝트'),
    ('version', 'SMALLINT', 1, None, 1, '조건 버전'),
    ('target_country', 'CHAR(3)', 0, 'countries.country_code', 1, '이 버전의 판매 국가 (판매 국가 변경 = 새 조건 버전)'),
    ('target_qty', 'INT', 0, None, 0, '희망 생산 수량 · CHECK >= 1'),
    ('budget_10k_krw', 'INT', 0, None, 0, '예산(만원) · CHECK > 0'),
    ('volume_ml', 'INT', 0, None, 0, '용량(mL)'),
    ('launch_date', 'DATE', 0, None, 0, '출시일'),
    ('extra_requirements', 'TEXT', 0, None, 0, '추가 요구사항'),
    ('analysis', 'JSONB', 0, None, 0, '최신 검토·판정 결과만 덮어씀 (기능 겹침·충돌·pH·국가별 규제 판정, 판정한 날짜, 판정에 쓴 성분·농도·pH). 과거 판정은 lab_notes.snapshot'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-16, UI-20, TL-01, TL-04')
t('note_folders', '실험 폴더', 'D', '빈 폴더·이름 변경 지원', [
    ('folder_id', 'SERIAL', 1, None, 1, '식별자'),
    ('project_id', 'UUID', 0, 'projects.project_id', 1, '프로젝트'),
    ('name', 'VARCHAR(50)', 0, None, 1, '폴더 이름 · UNIQUE(project_id, name)'),
    ('color', 'VARCHAR(10)', 0, None, 0, '폴더 색상'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-23')
t('lab_notes', '실험 노트', 'D', '저장 시점 스냅샷', [
    ('note_id', 'UUID', 1, None, 1, '식별자'),
    ('project_id', 'UUID', 0, 'projects.project_id', 1, '프로젝트'),
    ('folder_id', 'INT', 0, 'note_folders.folder_id', 0, '폴더 (NULL = 미분류, 폴더 삭제 시 NULL로)'),
    ('title', 'VARCHAR(100)', 0, None, 1, '노트 이름'),
    ('note_kind', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 일반 노트 / 사용자가 적용한 C (A·B 원본과 별도 레코드). C 초안은 ai_runs.output에만 둠"),
    ('experiment_id', 'UUID', 0, None, 1, '실험 ID · 실험을 고치면 그대로 두고 experiment_version만 올림'),
    ('experiment_no', 'SMALLINT', 0, None, 1, '실험 번호 (NO.1, NO.2)'),
    ('experiment_version', 'SMALLINT', 0, None, 1, '실험 버전 · UNIQUE(experiment_id, experiment_version)'),
    ('condition_version', 'SMALLINT', 0, None, 1, '저장 당시 조건 버전'),
    ('snapshot', 'JSONB', 0, None, 1, '당시 성분·농도·조건·판정·판정한 날짜 (이후 변경 안 됨)'),
    ('content', 'JSONB', 0, None, 1, '목적·장점·한계·추가 확인 (AI가 쓴 초안 포함)'),
    ('run_id', 'UUID', 0, 'ai_runs.run_id', 0, '초안을 만든 실행'),
    ('source_ids', 'TEXT[]', 0, None, 0, '출처 번호 목록 (논문 번호 PMC…와 sources 번호가 섞여 글자로 저장 · 답변 근거의 source_ids와 같은 값)'),
    ('used_fact_ids', 'TEXT[]', 0, None, 0, '사용한 근거 번호'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-22~UI-24')
t('lab_ab_tests', 'A/B 실험 비교', 'D', '팀 사용감 평가로 실험 A·B 비교 → 실험 C 초안 (응답률·차이는 코드로 계산해 결과에 저장)', [
    ('ab_id', 'SERIAL', 1, None, 1, '식별자'),
    ('project_id', 'UUID', 0, 'projects.project_id', 1, '프로젝트'),
    ('note_a_id', 'UUID', 0, 'lab_notes.note_id', 1, '실험 A 노트'),
    ('note_b_id', 'UUID', 0, 'lab_notes.note_id', 1, '실험 B 노트 · CHECK note_a_id <> note_b_id'),
    ('snapshot', 'JSONB', 0, None, 1, '비교 당시 A·B의 성분·농도·조건 (두 노트의 snapshot에서 복사)'),
    ('eval_total_a', 'INT', 0, None, 1, 'A 평가 인원 · CHECK >= 1 (비교를 저장할 때 A·B 평가 수치 모두 필수)'),
    ('positive_a', 'INT', 0, None, 1, 'A 긍정 응답 수 · CHECK 0 ~ 평가 인원'),
    ('eval_total_b', 'INT', 0, None, 1, 'B 평가 인원'),
    ('positive_b', 'INT', 0, None, 1, 'B 긍정 응답 수'),
    ('is_demo', 'BOOLEAN', 0, None, 1, '시연값 여부 (화면에 시연 표시, D-17)'),
    ('result', 'JSONB', 0, None, 1, '응답률·차이(%p)·조합/조건 차이 (계산 시점 값)'),
    ('c_note_id', 'UUID', 0, 'lab_notes.note_id', 0, '사용자가 적용한 실험 C 노트 (적용 전은 NULL)'),
    ('run_id', 'UUID', 0, 'ai_runs.run_id', 0, '실행 ID (같은 실행으로 재현)'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-22~UI-24, UI-34, UI-35, D-17')
t('documents', '상품·마케팅 기획서', 'D', '상품·마케팅 작업본 · 한 행 = 한 버전 (임시·확정 상태는 saved_documents)', [
    ('document_id', 'SERIAL', 1, None, 1, '버전 행 식별자'),
    ('project_id', 'UUID', 0, 'projects.project_id', 1, '프로젝트'),
    ('doc_type', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values}"),
    ('doc_key', 'UUID', 0, None, 1, '문서 묶음 ID (같은 문서의 모든 버전이 공유, 이름을 바꿔도 유지)'),
    ('title', 'VARCHAR(100)', 0, None, 1, '문서 이름 (버전마다 바뀔 수 있음)'),
    ('version', 'SMALLINT', 0, None, 1, '문서 버전 · UNIQUE(doc_key, version)'),
    ('condition_version', 'SMALLINT', 0, None, 1, '작성 기준 조건 버전'),
    ('run_id', 'UUID', 0, 'ai_runs.run_id', 0, '생성한 실행 ID · UNIQUE(run_id, doc_type)로 같은 실행 재시도 시 중복 저장 방지'),
    ('content', 'JSONB', 0, None, 1, '본문 (항목별)'),
    ('changed_items', 'JSONB', 0, None, 0, '이전 버전 대비 바뀐 항목'),
    ('needs_review', 'BOOLEAN', 0, None, 1, '조건 변경으로 재검토 필요 · DEFAULT FALSE'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-26~UI-31, TL-12, NFR-13')
t('saved_documents', '저장한 문서', 'D', '조건 버전과 상품·마케팅 기획서 버전을 하나로 묶음 (문서 폴더는 프로젝트로 대신)', [
    ('saved_id', 'UUID', 1, None, 1, '저장 문서 번호 (버전마다 새 번호)'),
    ('saved_key', 'UUID', 0, None, 1, '저장 문서 묶음 ID (같은 문서의 모든 버전이 공유, 이름을 바꿔도 유지 · 복제하면 새 값)'),
    ('project_id', 'UUID', 0, 'projects.project_id', 1, '프로젝트 (폴더 역할)'),
    ('title', 'VARCHAR(100)', 0, None, 1, '문서 이름'),
    ('version', 'SMALLINT', 0, None, 1, '저장 문서 버전 · UNIQUE(saved_key, version)'),
    ('status', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 임시 / 확정"),
    ('condition_version', 'SMALLINT', 0, None, 1, '조건 버전'),
    ('product_doc_id', 'INT', 0, 'documents.document_id', 0, '상품 기획서 작업본'),
    ('marketing_doc_id', 'INT', 0, 'documents.document_id', 0, '마케팅 기획서 작업본'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-29~UI-31, TL-12, NFR-13')
t('manufacturer_matches', '제조사 추천·문의 초안', 'D', '문서 버전 기준', [
    ('match_id', 'SERIAL', 1, None, 1, '식별자'),
    ('document_id', 'INT', 0, 'documents.document_id', 1, '기준 문서 버전'),
    ('manufacturer_id', 'INT', 0, 'manufacturers.manufacturer_id', 1, '제조사'),
    ('moq_status', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values}"),
    ('reasons', 'TEXT', 0, None, 1, '선정 이유·확인 필요 항목'),
    ('inquiry_subject', 'VARCHAR(200)', 0, None, 0, '문의 초안 제목'),
    ('inquiry_body', 'TEXT', 0, None, 0, '문의 초안 본문 (발송 여부는 기록 안 함)'),
    ('needs_review', 'BOOLEAN', 0, None, 1, '조건 변경으로 재검토 필요 · DEFAULT FALSE'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-32, UI-33, TL-09')
t('chat_messages', '대화 이력', 'D', '프로젝트별 멀티턴 (세션 = 프로젝트 + 채널)', [
    ('message_id', 'BIGSERIAL', 1, None, 1, '식별자'),
    ('project_id', 'UUID', 0, 'projects.project_id', 1, '프로젝트'),
    ('condition_version', 'SMALLINT', 0, None, 1, '조건 버전 (바뀌면 재검토 표시)'),
    ('run_id', 'UUID', 0, 'ai_runs.run_id', 0, '답변을 만든 실행 (회원 질문에도 넣음 · 대화를 지울 때 로그를 찾는 번호)'),
    ('request_id', 'VARCHAR(64)', 0, None, 0, '요청 번호 (중복 요청 방지)'),
    ('channel', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 랩실 상담 / 공통 리포트 챗봇"),
    ('role', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · summary = 오래된 대화 요약"),
    ('content', 'TEXT', 0, None, 1, '본문 (검증을 통과하지 못한 답변 원문은 저장하지 않음)'),
    ('sources', 'JSONB', 0, None, 0, '답변 근거 (chunk_id·paper_id·reg_id)'),
    ('answer_status', 'VARCHAR(30)', 0, None, 0, "answered(답변) / needs_clarification(되묻기) / insufficient_evidence(보류) / out_of_scope(범위 밖 질문)"),
    ('used_fact_ids', 'TEXT[]', 0, None, 0, '사용한 근거 번호'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-21, UI-28, F-15, NFR-01')
t('ai_runs', 'Agent 실행 로그', 'D', 'Agent 실행·단계별 로그·브리핑 결과를 한 테이블로', [
    ('run_id', 'UUID', 1, None, 1, '식별자'),
    ('user_id', 'UUID', 0, 'users.user_id', 0, '회원 (게스트는 NULL)'),
    ('project_id', 'UUID', 0, 'projects.project_id', 0, '프로젝트'),
    ('parent_run_id', 'UUID', 0, 'ai_runs.run_id', 0, '상위 실행 · 하위 실행에만 넣음. 요청의 첫 실행은 NULL이고 직전 대화의 실행 번호는 넣지 않음'),
    ('request_id', 'UUID', 0, None, 0, '화면이 만든 요청 번호 · 요청의 첫 실행에만 넣고 하위 실행은 NULL · UNIQUE(project_id, request_id)로 같은 요청을 두 번 실행하지 않음'),
    ('condition_version', 'SMALLINT', 0, None, 0, '조건 버전 (다르면 결과를 합치지 않음)'),
    ('actor', 'VARCHAR(20)', 0, None, 1, 'orchestrator / market / ingredient / regulation / experiment / request / strategy / content / rule_engine / sllm / validator / api (Agent는 시장 진입·성분 설계·규제 대응·실험 개선·제품 개발 의뢰·마케팅 전략·홍보 콘텐츠 7개)'),
    ('workflow', 'VARCHAR(30)', 0, None, 0, '작업 종류 (자동·빼기·더하기 추천, 실험 비교, 진출 추천, 브리핑 등)'),
    ('status', 'VARCHAR(10)', 0, None, 1, "CHECK IN {values} · 대기 / 실행 중 / 완료 / 실패"),
    ('input', 'JSONB', 0, None, 0, '실행 입력 (대화·프로젝트를 지우면 비움)'),
    ('output', 'JSONB', 0, None, 0, '결과 (브리핑·진출 추천·실험 C 초안·비교 결과 등 · 대화·프로젝트를 지우면 비움)'),
    ('validation_result', 'JSONB', 0, None, 0, '검증 결과 (대화·프로젝트를 지우면 비움)'),
    ('tools_called', 'JSONB', 0, None, 0, '호출 도구 (TL-01~12)'),
    ('model', 'VARCHAR(50)', 0, None, 0, '모델'),
    ('adapter_version', 'VARCHAR(50)', 0, None, 0, '어댑터 버전 (sLLM)'),
    ('prompt_version', 'VARCHAR(50)', 0, None, 0, '프롬프트 버전'),
    ('tokens_in', 'INT', 0, None, 0, '입력 토큰'),
    ('tokens_out', 'INT', 0, None, 0, '출력 토큰'),
    ('cost_usd', 'NUMERIC(10,5)', 0, None, 0, '비용'),
    ('latency_ms', 'INT', 0, None, 0, '처리 시간'),
    ('error', 'TEXT', 0, None, 0, '실패 사유'),
    ('created_at', 'TIMESTAMP', 0, None, 1, 'DEFAULT CURRENT_TIMESTAMP'),
], req='UI-09, UI-14, F-09~F-16, NFR-11, NFR-12, NFR-20')
t('ai_usage', '하루 AI 사용 횟수', 'D', '회원·날짜마다 한 행 (게스트는 Django 세션에 횟수만 저장)', [
    ('id', 'BIGSERIAL', 1, None, 1, '식별자'),
    ('user_id', 'UUID', 0, 'users.user_id', 1, '회원'),
    ('day', 'DATE', 0, None, 1, '날짜 · UNIQUE(user_id, day)'),
    ('count', 'INTEGER', 0, None, 1, '그날 쓴 횟수 · DEFAULT 0 · 요청 한 번에 1회이고 같은 요청 번호로 다시 온 것은 세지 않음 (프로젝트를 지워도 줄지 않게 ai_runs와 따로 셈)'),
], req='NFR-20')

# DB에 넣지 않고 파일로만 두는 원본 (서비스 화면에서 직접 조회하지 않음)
NOT_LOADED = [
    ('Open Beauty Facts 원본 제품·전성분', R + '시장_가격/OpenBeautyFacts/', '원본은 파일로 보관. 집계값만 product_type_ingredients·ingredient_co_use에 적재'),
    ('FastMoss 상위 제품 원본', R + 'fastmoss_tiktok/fastmoss_2026-11_skincare_products.csv', '화면 노출 금지 → 비중은 market_indicators·ingredient_market, 가격대는 price_bands에 계산해 넣음(표시 가격 칸은 단위가 맞지 않아 판매액 ÷ 판매량으로 계산)'),
    ('배송비·판매 수수료', R + '비용/', '상품 리포트 예산 참고용 파일'),
    ('정부 지원사업 공고', R + '지원사업/', '2027 공고 게시 후 필요하면 추가'),
    ('세계 무역·거시 지표', R + '시장_무역/ trade_annual·monthly·Korea_monthly_exports (UN Comtrade), economy (세계은행), fx (ECB 환율)', '수출 예측은 관세청 월별 실적으로 함. 국가 비교 참고용 (Comtrade 원값 재게시 금지)'),
    ('가격·제품 목록', R + 'Amazon/ amz_prices·amazon, 시장_가격/ domestic_product_prices·overseas_kbeauty_prices·product_candidates·kr_online_cosmetics_sales', '국가별 가격대는 FastMoss로 만든 price_bands를 씀. 이 파일들의 판매가는 참고용 (수치·링크만)'),
    ('TikTok·FastMoss 보조 수치', R + 'fastmoss_tiktok/ tiktok_gmv·tiktok_items·tiktok_us_bestsellers·fastmoss_us·fastmoss_sites_h1_2026·skincare_crossborder_shops, fastmoss_raw/ API 응답 JSON', '보고서·블로그 인용 수치와 API 원응답. 이용 조건 미확인·재배포 금지라 참고용'),
    ('KOTRA·언론 수출 수치', R + '시장_무역/ kotra_gmr_25042_2024·kotra_market_articles·kr_export_2026_ytd·kr_export_by_country_2025·kr_export_context', 'KOTRA는 수치만 이용 가능, 언론 인용 수치는 관세청 원자료로 대체'),
    ('기타 참고 파일', R + '논문/paper_candidates.csv, 성분효능/pubchem.csv, 제조사/vendors.csv', '논문 후보 목록(선정 전), PubChem 조회값(성분 CAS 확인용), 제조사 견적 메모(내부)'),
    ('중복·구버전 파일', R + '관세청/ 연도별 파일(2023~2026 통합본 사용), 규제표/mx_2010_colorants·prohibited·restricted·mx_mod_changes_raw (현행본 mx_vigente_* 사용, mx_2010_preservatives·uv_filters는 현행본에 없는 표라 적재)', '같은 내용의 통합본·현행본만 적재'),
    ('마케팅 캘린더 (14개국 공휴일·쇼핑 행사·시즌)', '코드/시장_제조사_캘린더/calendar_build.py 생성 파일', '개발 계획안에서 후속 범위. 후속 개발 때 테이블로 추가 (UI-36, UI-37, TL-08)'),
]

# PostgreSQL에 만들지 않고 Neo4j에만 두는 표(팀 ERD). 적재 코드는 이슈 #86: (이름, 원본 위치, 담을 칸·방법)
NEO4J_ONLY = [
    ('rag_chunks (논문 조각)', R + '논문/fulltext_xml (CC BY·CC0) + abstract 열',
     'chunk_id, paper_id, content(본문), embedding(벡터), embed_model, embedded_at · 규제 문서는 넣지 않음 · 언급한 성분은 MENTIONS 관계로 저장 · 참고문헌·표를 빼고 나눈 뒤 성분을 붙이고 벡터를 만듦. 벡터 크기는 임베딩 모델을 정한 뒤 확정 (F-03, TL-03, T-06)'),
]

UNIQUES = [
    ('users', 'email', '이메일 중복 가입 방지'),
    ('regulations', '(jurisdiction_code, list_type, ref_no, raw_name)', '같은 규제 항목 중복 적재 방지'),
    ('manufacturers', 'biz_no', '같은 사업자 중복 등록 방지'),
    ('manufacturers', 'name', '다시 적재할 때 업체명으로 같은 제조사를 찾아 번호를 유지'),
    ('radar_status', '(country_code, product_type, scenario_id)', '같은 시장·상황 중복 적재 방지'),
    ('market_entry_checks', '(country_code, check_item)', '같은 국가의 같은 확인 항목 중복 적재 방지'),
    ('price_bands', '(country_code, product_type, period)', '같은 국가·유형·기간의 가격대 중복 적재 방지'),
    ('documents', '(doc_key, version)', '같은 문서 버전 중복 방지'),
    ('documents', '(run_id, doc_type)', '같은 실행을 재시도해도 문서 중복 저장 방지'),
    ('saved_documents', '(saved_key, version)', '같은 저장 문서 버전 중복 방지'),
    ('note_folders', '(project_id, name)', '한 프로젝트 안 같은 폴더 이름 방지'),
    ('lab_notes', '(experiment_id, experiment_version)', '같은 실험의 같은 버전 중복 저장 방지'),
    ('ai_runs', '(project_id, request_id)', '같은 요청을 다시 보내도 두 번 실행하지 않음'),
    ('ai_usage', '(user_id, day)', '회원의 하루 횟수를 한 행에 모음'),
]

RELATIONS = [
    ('출처 - 성분·규제·규칙·시장 지표', 'sources', 'ingredients / regulations / rules / market_indicators / market_entry_checks / price_bands / ingredient_market / review_topics', '1:N'),
    ('성분 - 성분 별칭', 'ingredients', 'ingredient_aliases', '1:N'),
    ('성분 - 국가별 규제', 'ingredients', 'regulations', '1:N (0..N)'),
    ('성분 - 근거 문장', 'ingredients', 'evidence', '1:N (조합은 A·B 두 번 참조)'),
    ('성분 - 제품 유형별 성분', 'ingredients', 'product_type_ingredients', '1:N'),
    ('성분 - 함께 쓰는 성분', 'ingredients', 'ingredient_co_use', '1:N (A·B 두 번 참조)'),
    ('성분 - 비슷한 성분', 'ingredients', 'ingredient_related', '1:N (두 번 참조)'),
    ('논문 - 근거 문장', 'papers', 'evidence', '1:N'),
    ('국가 - 규칙(광고 표현)', 'countries', 'rules', '1:N (0..N)'),
    ('국가 - 시장 지표', 'countries', 'market_indicators', '1:N'),
    ('국가 - 진입 확인 항목', 'countries', 'market_entry_checks', '1:N'),
    ('국가 - 제품 가격대', 'countries', 'price_bands', '1:N'),
    ('국가 - 성분별 시장 반응', 'countries', 'ingredient_market', '1:N'),
    ('성분 - 성분별 시장 반응', 'ingredients', 'ingredient_market', '1:N (0..N)'),
    ('국가 - 소비자 리뷰 주제', 'countries', 'review_topics', '1:N'),
    ('국가 - 피치 레이더 현황', 'countries', 'radar_status', '1:N'),
    ('피치 레이더 현황 - 주간 판매·재고', 'radar_status', 'radar_weekly', '1:N'),
    ('국가 - 프로젝트·조건 버전(판매 국가)', 'countries', 'projects / project_versions', '1:N'),
    ('회원 - 프로젝트', 'users', 'projects', '1:N'),
    ('프로젝트 - 조건 버전', 'projects', 'project_versions', '1:N'),
    ('프로젝트·성분 - 실험대', 'projects / ingredients', 'bench_items', 'N:M (농도와 함께 저장)'),
    ('프로젝트 - 확정 실험', 'lab_notes', 'projects', '1:N (0..1, 확정 전은 NULL)'),
    ('프로젝트 - 실험 폴더', 'projects', 'note_folders', '1:N'),
    ('폴더 - 실험 노트', 'note_folders', 'lab_notes', '1:N (0..N, 미분류는 NULL)'),
    ('프로젝트 - 실험 노트', 'projects', 'lab_notes', '1:N'),
    ('실험 노트 - A/B 실험 비교', 'lab_notes', 'lab_ab_tests', '1:N (A·B·C 세 번 참조)'),
    ('프로젝트 - 상품·마케팅 기획서', 'projects', 'documents', '1:N'),
    ('프로젝트 - 저장한 문서', 'projects', 'saved_documents', '1:N'),
    ('상품·마케팅 기획서 - 저장한 문서', 'documents', 'saved_documents', '1:N (상품·마케팅 두 번 참조)'),
    ('기획서 버전 - 제조사 추천', 'documents', 'manufacturer_matches', '1:N'),
    ('제조사 - 제조사 추천', 'manufacturers', 'manufacturer_matches', '1:N'),
    ('프로젝트 - 대화 이력', 'projects', 'chat_messages', '1:N'),
    ('회원·프로젝트 - Agent 실행 로그', 'users / projects', 'ai_runs', '1:N (0..N, 게스트는 NULL)'),
    ('회원 - 하루 AI 사용 횟수', 'users', 'ai_usage', '1:N'),
    ('실행 - 하위 실행', 'ai_runs', 'ai_runs', '1:N (첫 실행은 NULL)'),
    ('실행 - 노트·비교·기획서·대화', 'ai_runs', 'lab_notes / lab_ab_tests / documents / chat_messages', '1:N (0..N)'),
]

# 결과 CSV에는 있지만 DB에는 넣지 않는 열: {테이블: (이 열 뒤에, [열])}
# 05·10·11이 읽어 쓰고, DB에서는 같은 이름이 ingredient_aliases에 있음
CSV_ONLY = {
    'ingredients': ('cas_no', [
        ('aliases', 'TEXT[]', 0, None, 0, '별칭 (영문명·동의어·구명칭·규제표 표기) · 🟢 원천만'),
        ('kcia_names', 'TEXT[]', 0, None, 0, '대한화장품협회 성분사전 표기 (🟡: 화면 성분명 표기·이름 매칭만, RAG·sLLM 학습셋에는 넘기지 않음)'),
        ('search_text', 'TEXT', 0, None, 0, '검색용 문자열 (한글명·INCI·별칭을 이어 붙임, 03이 만듦)'),
    ]),
}
SERVICE = {name for name, _, dom, _, _ in T if dom == 'D'}
DJANGO = {'users'}   # Django 회원 모델이 만드는 표. SQL로 만들지 않음. 나머지 서비스 표는 users가 생긴 뒤에 만듦
