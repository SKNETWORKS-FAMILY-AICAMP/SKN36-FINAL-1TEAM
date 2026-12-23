# market_indicators.csv 생성 = 시장 지표 중 수출 실적을 뺀 나머지 (인계 문서 5.9·9장 8번, 설계 문서 2.4·3.1)
# 2026-12-18 규칙:
#   ① Trends '<1' → 0.5 (검수 목록) ② KHISS 단위는 값 대조로 추정(주요국 표 10억 달러, 유형별 표 백만 달러 → bn_usd), '확인 필요'
#   ③ FastMoss 가격대는 여기 넣지 않음(17_price_bands.py가 따로 만듦) ④ 세계·지역 합계·기업·고용·원화 표 제외 ⑤ 한국(KOR) 포함
# 원천(모두 원본데이터/): trends/multiTimeline*.csv · geoMap*.csv, fastmoss_tiktok/fastmoss_2026-11_beauty_l2_ranking.csv ·
#   fastmoss_2026-11_skincare_products.csv(판매량 비중만 계산, 제품 원본 값은 넣지 않음), 한국시장/KHISS_보건산업진흥원/*.csv
# indicator_id는 BIGSERIAL(DB 자동)이라 CSV에 넣지 않음
import csv, collections, datetime, glob, hashlib, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import RAW, OUT, LOG, today, rd, write, update_record, source_id, MI_COLS, check_len, in_years, require


def rows_of(path, enc='utf-8-sig'):
    with open(path, encoding=enc, newline='') as f:
        return list(csv.reader(f))

C = rd(os.path.join(OUT, 'countries.csv'), 'utf-8')
KO2ISO = {c['name_ko']: c['country_code'] for c in C}; KO2ISO['대한민국'] = 'KOR'
SRC = {'TRENDS': source_id('Google Trends'), 'FASTMOSS': source_id('FastMoss'), 'KHISS': source_id('한국보건산업진흥원')}   # 2026-12-21: 숫자 대신 이름으로

rows, review, skipped_files, missing = [], [], [], []
def add(**r):
    base = dict(country_code='', metric='', dimension='', keyword='', period='', value='', unit='', model_version='',
                lower_value='', upper_value='', compare_group='', source_id='')
    base.update(r); rows.append(base)
def fmt(v): return f'{v:.2f}'

def file_hash(p):
    with open(p, 'rb') as f:
        return hashlib.md5(f.read()).hexdigest()
seen_hash = {}
def is_dup(p):
    h = file_hash(p)
    if h in seen_hash: skipped_files.append({'파일': os.path.relpath(p, RAW), '사유': f'내용이 {seen_hash[h]}와 같음(중복)'}); return True
    seen_hash[h] = os.path.relpath(p, RAW); return False

# ── 1. Trends 검색 관심도: 현지어·영어 검색어 → 제품 유형 4개, 선크림 제외 ──
TYPE = {}
for t, words in {
    'toner': ['toner', 'tónico facial', '化粧水', 'gesichtswasser', 'lotion tonique', 'tonico viso', '토너', 'โทนเนอร์'],
    'serum': ['serum', 'sérum facial', '美容液', 'sérum visage', 'siero viso', '세럼', 'เซรั่ม'],
    'cream': ['moisturizer', 'pelembab', 'kem dưỡng ẩm', 'crema hidratante', '保湿クリーム', 'feuchtigkeitscreme', 'crème hydratante', 'crema idratante', '수분크림', 'มอยส์เจอไรเซอร์'],
    'cleanser': ['face wash', 'sabun cuci muka', 'sữa rửa mặt', 'limpiador facial', '洗顔', 'gesichtsreinigung', 'nettoyant visage', 'detergente viso', '폼클렌징', 'โฟมล้างหน้า'],
    '(선크림 제외)': ['sunscreen', 'kem chống nắng', 'protector solar', '日焼け止め', 'sonnencreme', 'crème solaire', 'crema solare', '선크림', 'กันแดด'],
}.items():
    for w in words: TYPE[w.lower()] = t
lt1 = 0; n_tl = 0
# 2026-12-18: Trends 파일은 2026-12-17에 내려받음(파일 수정 시각 12-17 10:45~13:54)
#   → 그 날짜에 아직 끝나지 않은 주(시작일+6일 ≥ 내려받은 날)는 주 중간까지만 반영된 미완성 값이라 넣지 않음(제외 기록)
TRENDS_DOWNLOADED = datetime.date(2026, 12, 17)
def partial_week(d): return datetime.date.fromisoformat(d) + datetime.timedelta(days=6) >= TRENDS_DOWNLOADED
EN_TERMS = {'toner', 'serum', 'moisturizer', 'face wash'}
TL = sorted(glob.glob(os.path.join(RAW, 'trends', 'multiTimeline*.csv')), key=lambda p: (len(p), p))
for p in TL:
    fn = os.path.basename(p)
    if is_dup(p): continue
    n_tl += 1
    R = rows_of(p)
    hi = next(i for i, r in enumerate(R) if r and r[0] == '주')
    cols = []
    for h in R[hi][1:]:
        m = re.fullmatch(r'(.+?): \((.+)\)', h.strip())
        require(m, (fn, h))
        term, cname = m.group(1).strip(), m.group(2).strip()
        require(term.lower() in TYPE, ('검색어 유형 미정', fn, term))
        require(cname in KO2ISO, ('국가 미정', fn, cname))
        cols.append((term, TYPE[term.lower()], KO2ISO[cname]))
    # 2026-12-18: 나라마다 영어 검색어 묶음·현지어 검색어 묶음이 따로 있고 묶음마다 0~100 기준이 다름
    #   → compare_group에 묶음 종류를 표시('trends/영어/…', 'trends/현지어/…'). 같은 검색어가 두 묶음에 다 있는 것(IDN·DEU serum 등)은 지우지 않음(묶음이 불완전해짐)
    lang = '영어' if all(t.lower() in EN_TERMS for t, typ, _ in cols if not typ.startswith('(')) else '현지어'
    for r in R[hi + 1:]:
        if not r or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', r[0]): continue
        if not in_years(r[0]): continue
        for (term, typ, iso), v in zip(cols, r[1:]):
            if typ.startswith('('): continue
            if partial_week(r[0]):
                missing.append({'파일': fn, '주': r[0], '검색어': term, '사유': f'미완성 주({TRENDS_DOWNLOADED} 내려받음, 주 끝 {datetime.date.fromisoformat(r[0]) + datetime.timedelta(days=6)}) → 행 만들지 않음'}); continue
            v = v.strip()
            if v == '': missing.append({'파일': fn, '주': r[0], '검색어': term, '사유': '값 없음 → 행 만들지 않음'}); continue
            if v == '<1':
                lt1 += 1; review.append({'파일': fn, '국가': iso, '주': r[0], '검색어': term, '원본 값': '<1', '넣은 값': '0.5'}); val = 0.5
            else: val = float(v)
            add(country_code=iso, metric='search_interest', dimension=typ, keyword=term, period=r[0], value=fmt(val), unit='index',
                compare_group=f'trends/{lang}/{fn}', source_id=SRC['TRENDS'])

# ── 2. Trends 니즈 관심도(geoMap): 니즈 7개 × 대상국, 자외선 차단 제외 ──
NEED = {'여드름': '여드름', '피부 미백': '미백', '주름': '주름', '보습제': '보습', '지성 피부': '지성', 'sensitive skin': '민감', '색소침착': '색소침착', '자외선 차단제': '(선크림 제외)'}
GM = sorted(glob.glob(os.path.join(RAW, 'trends', 'geoMap*.csv')), key=lambda p: (len(p), p))
n_gm = 0
for p in GM:
    fn = os.path.basename(p)
    if is_dup(p): continue
    R = rows_of(p)
    hi = next(i for i, r in enumerate(R) if r and r[0] == '국가')
    m = re.fullmatch(r'(.+?): \((\d+)\. (\d+)\. (\d+)\.~(\d+)\. (\d+)\. (\d+)\.\)', R[hi][1].strip())
    require(m, (fn, R[hi][1]))
    term = m.group(1).strip(); need = NEED[term.lower()] if term.lower() in NEED else NEED[term]
    if need.startswith('('): skipped_files.append({'파일': os.path.relpath(p, RAW), '사유': '자외선 차단(선크림) 니즈 → 범위 밖'}); continue
    n_gm += 1
    period = f'20{m.group(2)}~20{m.group(5)}'   # 원본 기간 23.1.1~26.12.17 → '2023~2026'
    for r in R[hi + 1:]:
        if not r or r[0] not in KO2ISO: continue
        v = (r[1] if len(r) > 1 else '').strip()
        if v == '': missing.append({'파일': fn, '주': period, '검색어': term, '사유': f'{r[0]} 값 없음 → 행 만들지 않음'}); continue
        val = 0.5 if v == '<1' else float(v)
        if v == '<1': lt1 += 1; review.append({'파일': fn, '국가': KO2ISO[r[0]], '주': period, '검색어': term, '원본 값': '<1', '넣은 값': '0.5'})
        add(country_code=KO2ISO[r[0]], metric='need_interest', dimension=need, keyword=term, period=period, value=fmt(val), unit='index',
            compare_group=f'trends/{fn}', source_id=SRC['TRENDS'])

# ── 3. FastMoss: 상위 10 카테고리 판매량 비중 · 스킨케어 상위 50 제품의 제품 유형 4개 판매량 비중 (가공 지표만) ──
FM_RANK = 'fastmoss_2026-11_beauty_l2_ranking.csv'; FM_PROD = 'fastmoss_2026-11_skincare_products.csv'   # 읽기·8장 기록 같이 씀
FR = rd(os.path.join(RAW, 'fastmoss_tiktok', FM_RANK))
by_c = collections.defaultdict(list)
for r in FR: by_c[r['country']].append(r)
for c, rs in sorted(by_c.items()):
    require(c in KO2ISO.values() and len(rs) == 10)
    tot = sum(float(r['category_units_sold']) for r in rs)
    for r in sorted(rs, key=lambda r: int(r['rank'])):
        add(country_code=c, metric='category_share', dimension=f"{r['category_name']}", period=r['month'],
            value=fmt(float(r['category_units_sold']) / tot * 100), unit='%', compare_group='FastMoss 뷰티 상위10 카테고리 판매량 비중', source_id=SRC['FASTMOSS'])
FP = rd(os.path.join(RAW, 'fastmoss_tiktok', FM_PROD))
L3 = {'Toners': 'toner', 'Serums & Essences': 'serum', 'Moisturizers & Mists': 'cream', 'Facial Cleansers': 'cleanser'}
by_c = collections.defaultdict(list)
for r in FP: by_c[r['country']].append(r)
for c, rs in sorted(by_c.items()):
    tot = sum(float(r['period_units_sold']) for r in rs)
    month = {r['month'] for r in rs}; require(len(month) == 1)
    for l3, typ in L3.items():
        u = sum(float(r['period_units_sold']) for r in rs if r['l3'] == l3)
        add(country_code=c, metric='category_share', dimension=typ, period=rs[0]['month'],
            value=fmt(u / tot * 100), unit='%', compare_group='FastMoss 스킨케어 상위50 제품 판매량 비중', source_id=SRC['FASTMOSS'])

# ── 4. KHISS 시장 규모 (cp949 → UTF-8, 대상국만, 2023~2026만, 단위 추정 → bn_usd) ──
KD = os.path.join(RAW, '한국시장', 'KHISS_보건산업진흥원')
k_used = []
MAJOR = rows_of(os.path.join(KD, '주요국의_화장품_시장규모.csv'), 'cp949')   # 아래 단위 대조에도 씀(한 번만 읽음)
years = MAJOR[1][1:]
for r in MAJOR[2:]:
    if r[0] not in KO2ISO: continue
    for y, v in zip(years, r[1:]):
        if in_years(y) and v.strip():
            add(country_code=KO2ISO[r[0]], metric='market_size', dimension='화장품 전체', period=y, value=fmt(float(v)), unit='bn_usd',
                compare_group='KHISS 주요국 시장규모(단위 추정)', source_id=SRC['KHISS'])
k_used.append('주요국의_화장품_시장규모.csv')
BY_TYPE = {}   # 유형별 표(파일 이름 → 행) — 단위 대조에서 다시 읽지 않게
for fn, iso in (('미국의_유형별_화장품_시장규모.csv', 'USA'), ('일본의_유형별_화장품_시장규모.csv', 'JPN'),
                ('프랑스의_유형별_화장품_시장규모.csv', 'FRA'), ('국내_유형별_화장품_시장규모.csv', 'KOR')):
    R = BY_TYPE[fn] = rows_of(os.path.join(KD, fn), 'cp949'); years = R[0][1:]
    for r in R[1:]:
        if r[0] != '스킨케어제품류': continue
        for y, v in zip(years, r[1:]):
            if in_years(y) and v.strip():
                add(country_code=iso, metric='market_size', dimension='스킨케어', period=y, value=fmt(float(v) / 1000), unit='bn_usd',
                    compare_group='KHISS 유형별 시장규모(단위 추정)', source_id=SRC['KHISS'])
    k_used.append(fn)
for p in sorted(glob.glob(os.path.join(KD, '*.csv'))):
    if os.path.basename(p) not in k_used:
        b = os.path.basename(p)
        why = ('대상 15개국 아님(중국)' if b.startswith('중국') else
               '국가 코드 없음(세계·지역 합계)' if b in ('유형별_화장품_시장규모.csv', '지역별_화장품_시장규모.csv') else
               '원화·생산·수출입 표(시장 규모 bn_usd 아님)' if b in ('국내_화장품_시장규모.csv', '국내_총생산액_GDP__대비_화장품산업_총생산_비중.csv', '연도별_화장품_수출입_실적.csv', '화장품_유형별_생산실적.csv', '화장품_업체별_생산실적_추이.csv', '화장품_주요_수입국_현황.csv', '화장품_주요_수출국_현황.csv') else
               '기업·사업장·고용 통계(시장 지표 아님)')
        skipped_files.append({'파일': os.path.relpath(p, RAW), '사유': why + ' → 설계상 적재 안 함'})
# 단위 대조: 주요국 표(10억 달러)와 미국 유형별 합계(백만 달러)
us_total = BY_TYPE['미국의_유형별_화장품_시장규모.csv']
us_sum = {y: float(v) for y, v in zip(us_total[0][1:], next(r for r in us_total if r[0] == '합계')[1:])}
us_major = {y: float(v) for y, v in zip(MAJOR[1][1:], next(r for r in MAJOR if r[0] == '미국')[1:])}
for y in us_major: require(abs(us_sum[y] / 1000 - us_major[y]) < 1, ('단위 추정 불일치', y))

# ── 5. 설계 제약 검사 ──
ISO = {c['country_code'] for c in C}
for r in rows:
    v = float(r['value'])
    require(r['country_code'] in ISO and r['metric'] in ('search_interest', 'need_interest', 'category_share', 'market_size'))
    check_len('market_indicators', r)
    require(abs(v) < 10**12)
    if r['metric'] == 'search_interest': require(r['unit'] == 'index' and 0 <= v <= 100)
    if r['metric'] == 'category_share': require(r['unit'] == '%' and 0 <= v <= 100)
k = collections.Counter((r['country_code'], r['metric'], r['dimension'], r['keyword'], r['period'], r['compare_group']) for r in rows)
require(max(k.values()) == 1, [x for x, n in k.items() if n > 1][:3])

rows.sort(key=lambda r: (r['metric'], r['country_code'], r['compare_group'], r['dimension'], r['keyword'], r['period']))
write(os.path.join(OUT, 'market_indicators.csv'), rows, MI_COLS)
write(os.path.join(LOG, 'market_indicators_검수_1미만.csv'), review, ['파일', '국가', '주', '검색어', '원본 값', '넣은 값'], bom=True)
write(os.path.join(LOG, 'market_indicators_제외파일.csv'), skipped_files, ['파일', '사유'], bom=True)
write(os.path.join(LOG, 'market_indicators_결측.csv'), missing, ['파일', '주', '검색어', '사유'], bom=True)

# ── 5-1. 사용 규칙 문서 (2026-12-18: 데이터로 못 고치는 사용 조건) ──
last_week = max(r['period'] for r in rows if r['metric'] == 'search_interest')
# 2026-12-21 (1d0a6ea 독립 검토): 2026년 수출은 11개월치라 사용 규칙에 적음 (수출 행은 04가 market_export.csv에 씀)
_exp = sorted({r['period'] for r in rd(os.path.join(OUT, 'market_export.csv')) if r['metric'] == 'export_value'})
require(_exp, '수출(export_value) 행이 없음 — 04_market_export를 먼저 실행')
last_export = _exp[-1]; n_export_2026 = sum(p.startswith('2026') for p in _exp)
partial_weeks = ', '.join(sorted({m['주'] for m in missing if m['사유'].startswith('미완성 주')})) or '없음'
README = f"""market_indicators 사용 규칙 (ML·화면·집계 공통) — {today} · 08_market_indicators.py가 만듦

1. search_interest는 compare_group 단위로만 비교·집계
   - Google Trends 값은 조회 묶음마다 0~100으로 다시 매긴 지수라 묶음이 다르면 같은 숫자도 뜻이 다름
   - 나라마다 'trends/영어/…'(face wash·moisturizer·serum·toner, 15개국 모두)와 'trends/현지어/…'(10개국) 두 묶음이 있음
   - 나라 사이 비교 금지: 원본 multiTimeline 파일마다 한 나라만 들어 있어 영어 묶음도 그 나라 최고점 기준 0~100
     (USA toner 50과 JPN toner 50은 다른 양). 나라 사이 비교는 need_interest(geoMap: 한 파일이 여러 나라를 같은 기준으로 비교)나 관세청 수출로
   - 한 나라 안 유형·시기 비교와 ML 특징: 'trends/영어/%' (나라×유형×주에 1행, 나라별 추세로만). 한 나라 안 현지어 분석: 그 나라 현지어 묶음만
   - country×dimension×period로 묶어 평균·합산 금지(두 기준이 섞이고 현지어 묶음 있는 10개국만 2배 가중)
   - 같은 검색어가 두 묶음에 모두 있는 경우(IDN toner·serum, DEU serum/Serum, VNM toner·serum) 두 번 세지 말 것
2. 기간
   - search_interest 마지막 주는 {last_week} ({partial_weeks} 주는 내려받은 날 미완성이라 넣지 않음)
   - 수출 예측 특징은 예측 대상 월보다 앞선 주 값만 쓸 것(기준일 필터). 예: 2026-12 예측에 2026-12 주 값 사용 금지
   - export_value·export_weight(관세청) 마지막 달은 {last_export} → 2026년은 {n_export_2026}개월치. 연 합계로 다른 해와 비교 금지(같은 달끼리·월 평균으로)
   - need_interest는 2023-01-01~2026-12-17 전체 기간 한 값(period '2023~2026') → 시계열 특징으로 쓰지 말 것(미래 정보 포함)
   - period 형식은 metric마다 다름: search_interest 주 시작일 YYYY-MM-DD · export_value/export_weight·category_share 월 YYYY-MM ·
     market_size 연 YYYY · need_interest 'YYYY~YYYY'(기간 전체). 날짜로 바꿀 때는 metric별로 따로 해석할 것
3. category_share(FastMoss, source_id {SRC['FASTMOSS']})는 두 기준이 섞여 있음 → compare_group으로 나눠 쓸 것
   - 'FastMoss 뷰티 상위10 카테고리 판매량 비중'(합 100) / 'FastMoss 스킨케어 상위50 제품 판매량 비중'(유형 4개, 합 100 아님)
   - DB 뷰 v_category_share도 compare_group 열로 두 기준을 나눠 조회
   - sources {SRC['FASTMOSS']}(FastMoss)는 학습 불가·RAG 불가 → ML 학습 데이터 만들 때 source_id = {SRC['FASTMOSS']} 행 제외. 화면은 가공 지표만
4. market_size(KHISS, source_id {SRC['KHISS']}) 단위 bn_usd는 추정
   - 원본에 단위 표기 없음. 표끼리 1,000배 관계만 확인(미국 104,248 ↔ 104). 통화가 USD인지는 미확인 → 화면에 '단위 추정' 표시
   - sources {SRC['KHISS']} 학습 허용은 미확인 → 학습에 넣기 전 확인
"""
with open(os.path.join(OUT, 'README_market_indicators_사용규칙.txt'), 'w', encoding='utf-8') as f: f.write(README)

# ── 6. 8장 기록 ──
cnt = collections.Counter(r['metric'] for r in rows)
update_record('market_indicators(수출 외)', {
    '테이블': 'market_indicators(수출 외)',
    '원본 파일': f'원본데이터/trends/multiTimeline*.csv({len(TL)})·geoMap*.csv({len(GM)}) · fastmoss_tiktok/' + FM_RANK + '·' + FM_PROD + '(비중 계산만) · 한국시장/KHISS_보건산업진흥원/ 주요국·미국·일본·프랑스·국내 유형별 시장규모',
    '원본 행 수': f'Trends 파일 {len(TL)}+{len(GM)} · FastMoss {len(FR)}+{len(FP)} · KHISS 파일 {len(k_used)}개 사용',
    '결과 행 수': f"{len(rows)} (" + ' · '.join(f'{m} {n}' for m, n in sorted(cnt.items())) + ')',
    '제외 행 수와 사유': f"파일 {len(skipped_files)}개 제외(중복·선크림·설계상 미적재) · 선크림 검색어 열 제외 · 2023 이전 주 제외 · FastMoss 가격대는 price_bands로 따로 만듦",
    '매칭률': f"Trends 검색어 → 제품 유형 4개 전부 매핑 · 국가 코드 {len({r['country_code'] for r in rows})}/15",
    '결측(미확인) 수': f"값 없음·미완성 주 {len(missing)}(행 만들지 않음) · KHISS 단위 추정(값 대조로 확인, 원본 표기 없음 → 확인 필요)",
    '사람 검수 필요 수': f"Trends '<1' → 0.5 {lt1}칸 · KHISS 단위 확인 필요",
    '처리 일시': today,
})
print(f"market_indicators.csv {len(rows)}행", dict(cnt), f"· '<1'→0.5 {lt1} · 값 없음 {len(missing)} · 제외 파일 {len(skipped_files)} · Trends 사용 {n_tl}+{n_gm}")
print('국가별 search_interest', dict(sorted(collections.Counter(r['country_code'] for r in rows if r['metric'] == 'search_interest').items())))
