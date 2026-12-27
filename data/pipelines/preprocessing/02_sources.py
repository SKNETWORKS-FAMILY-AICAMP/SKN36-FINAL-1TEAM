# sources.csv 생성 · 설계(schema_spec.py) 5.1 기준
# 원천: 가공데이터_수집단계초안/00_안내/data_usage_policy.csv, source_license.csv (인계 문서 2장의 예외 원천)
#       + 원본데이터/규제원문/ 52개, 원본데이터/성분효능/ PDF (문서 목록)
# 규칙(2026-12-18 확인): 설계상 DB에 넣는 자료의 출처만 · URL은 원본·이용 범위표에서 찾은 것만, 없으면 검수 목록
#       · 같은 내용의 형식만 다른 파일과 색인 파일은 한 행으로 합침 · AI Hub 관련 행 제외(내용 미기록)
import glob, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, RAW, OUT, LOG, today, rd as read, write, update_record, check_len, table_cols, GRADE, EXPORT_HS, customs_file, require

GUIDE = os.path.join(BASE, '가공데이터_수집단계초안', '00_안내')


POLICY = read(os.path.join(GUIDE, 'data_usage_policy.csv'))
LICENSE = read(os.path.join(GUIDE, 'source_license.csv'))
AIHUB = re.compile(r'ai ?hub', re.I)

# ── 1. 설계상 쓰는 출처 (data_usage_policy 행 번호 1부터, 원천 이름 앞부분으로 재확인) ──
#    번호: (원천 이름 시작, 관할, 설계 테이블)
USED = {
    1: ('관세청', None, 'market_indicators'),
    2: ('FastMoss API', None, 'market_indicators (가공 지표만)'),
    3: ('식약처 공공데이터 OpenAPI', 'KR', 'ingredients·regulations·manufacturers'),
    4: ('대한화장품협회 성분사전', 'KR', 'ingredients.kcia_names'),
    5: ('EU CosIng', 'EU', 'ingredients (효능)'),
    96: ('EU CosIng', 'EU', 'ingredients (효능)'),
    6: ('EU SCCS', 'EU', 'rules (근거 문서)'),
    7: ('미국 CIR', 'US', 'rules (근거 문서)'),
    8: ('식약처 기능성화장품 고시', 'KR', 'ingredients.kr_functional'),
    9: ('각국 규제 원문', None, 'regulations·sources'),
    10: ('국가법령정보 API', 'KR', 'sources (문서)'),
    11: ('미국 eCFR', 'US', 'regulations'),
    12: ('식약처 표시·광고 지침', 'KR', 'rules (광고 표현)'),
    13: ('일본 효능 56항목', None, 'rules (광고 표현)'),
    14: ('Europe PMC 논문', None, 'papers'),
    77: ('NCBI PMC', None, 'papers'),
    19: ('제조사 공식 홈페이지', None, 'manufacturers'),
    45: ('각 업체 공식 웹페이지', None, 'manufacturers'),
    74: ('일본 후생노동성 「Standards', 'JP', 'regulations'),
    83: ('한국보건산업진흥원', 'KR', 'market_indicators'),
    84: ('Google Trends 내려받은 CSV', None, 'market_indicators'),
    98: ('원료사 공개 TDS', None, 'rules (pH 수치·출처만)'),
    99: ('EU 화장품 규정 부속서', 'EU', 'regulations'),
    101: ('일본 후생노동성 화장품 기준 별표', 'JP', 'regulations'),
}

# ── 2. 값 이름 통일 (원문 → 설계 허용값). 표에 없는 값이 나오면 멈춤 ──
DISPLAY = {
    '가능': '가능', '가능(출처 표시)': '가능', '가능(출처 표기)': '가능', '가능(저자·출처 표시)': '가능',
    '가능(논문 출처 함께)': '가능', '가능(업체명·MOQ·링크)': '가능', '업체명·공개 MOQ·공식 링크': '가능',
    '가공 지표만': '가공 지표만', '가공 지표만(순위·비중)': '가공 지표만', '가공 지표만(비중·순위)': '가공 지표만',
    '수치만': '수치만', '수치 표시 가능(출처 표기)': '수치만', '지수 표시 가능(출처 표기)': '수치만', '요율 가능': '수치만',
    '가능(요율 수치·링크)': '수치만', '가능(가격·용량·링크)': '수치만', '가능(가격·링크, 소량)': '수치만', '가능(수치+출처)': '수치만',
    '요약·링크만': '요약·링크만', '가능(요약·링크)': '요약·링크만', '목록 가능 · 원문 전재는 확인 후': '요약·링크만',
    '링크만': '링크만', '성분명 표기만': '성분명 표기만', '내부용': '내부용', '미확인': '미확인', '불가': '불가',
}
RAG = {
    '가능': '가능', '가능(출처 표시)': '가능', '가능(출처 표기)': '가능', '가능(저자·출처 표기)': '가능',
    '가능(문장별 PMCID·링크 유지)': '가능', '가능(근거 문장은 논문 출처와 함께)': '가능', '가능(PMCID·저자 표기)': '가능',
    '가능(지수·출처)': '조건부', '가능(수치+출처)': '조건부', '수치만(15단어 미만 인용)': '조건부', '가격만': '조건부',
    '요율만': '조건부', '요약만': '조건부', '링크': '조건부',
    '미확인': '미확인', '미확인(원문 PDF)': '미확인', '불가': '불가', '불가(근거 아님)': '불가', '해당 없음': '불가',
}
TRAIN = {
    '가능': '가능', '가능(출처 표시)': '가능', '가능(CC BY 표기 유지)': '가능',
    '가능(수치만)': '조건부', '가능(요약)': '조건부', '미확인': '미확인', '불가': '불가', '불가(미확인)': '불가',
    '리뷰만 가능(FastMoss 메일 허락 · 팀 결정 2026-12-24 · 팀 안에서만)': '조건부',
}
ORDER_GRADE = {'red': 3, 'yellow': 2, 'green': 1}
ORDER_ALLOW = {'불가': 4, '미확인': 3, '조건부': 2, '가능': 1}
ORDER_DISPLAY = {'불가': 9, '미확인': 8, '내부용': 7, '링크만': 6, '성분명 표기만': 5, '요약·링크만': 4, '수치만': 3, '가공 지표만': 2, '가능': 1}

def strictest(vals, order):
    return max(vals, key=lambda v: order[v])

def one_url(s):
    s = (s or '').strip()
    return s if re.fullmatch(r'https?://\S+', s) else ''

def license_url_for(pattern):
    """source_license.csv '출처 URL'에서 파일 이름이 policy '파일·폴더'에 들어 있는 행을 찾음 (URL 1개짜리만)"""
    for r in LICENSE:
        name = os.path.basename(r['파일'].split(' ')[0])
        if name and name in pattern and one_url(r['출처 URL']):
            return one_url(r['출처 URL'])
    return ''

# 원본 CSV 안에 파일 전체가 같은 값인 URL 열이 있으면 그 값을 씀
def raw_single_url(rel, col):
    vals = {r.get(col, '').strip() for r in read(os.path.join(RAW, rel))}
    return one_url(vals.pop()) if len(vals) == 1 else ''

RAW_URL = {74: ('규제표/japan_cosmetic_standards.csv', '출처URL'),
           99: ('규제표/팀_기존표/eu_annex_II_prohibited.csv', '출처')}

sources, review_url, excluded = [], [], []

# ── 3. 데이터셋 행 ──
groups = {}
for i, r in enumerate(POLICY, 1):
    if AIHUB.search(' '.join(r.values())):
        excluded.append({'구분': 'dataset', '이용 범위표 행': i, '원천': '(AI Hub 관련 행 · 내용 미기록)', '제외 사유': '팀 방침: AI Hub 미사용'})
        continue
    if i not in USED:
        excluded.append({'구분': 'dataset', '이용 범위표 행': i, '원천': r['원천'], '제외 사유': '설계상 DB 미적재 자료의 출처 또는 가공 파일 출처'})
        continue
    prefix, jur, table = USED[i]
    require(r['원천'].startswith(prefix), (i, r['원천']))
    groups.setdefault(r['원천'], []).append((i, r, jur, table))

pol_to_sid = {}
def add(row):
    row['source_id'] = len(sources) + 1
    sources.append(row); return row['source_id']

# Open Beauty Facts: 2026-12-18 요구사항 v1.9 반영으로 집계값 적재(product_type_ingredients·ingredient_co_use).
# 기존 source_id(1~95)가 바뀌지 않도록 데이터셋 행이지만 문서 행 뒤(맨 끝)에 붙임
LATE = [i for i, r in enumerate(POLICY, 1) if r['파일·폴더'].strip() == '시장_가격/OpenBeautyFacts/']
require(len(LATE) == 1 and POLICY[LATE[0] - 1]['원천'].startswith('Open Beauty Facts'), LATE)
excluded = [e for e in excluded if e['이용 범위표 행'] != LATE[0]]
late_groups = {POLICY[LATE[0] - 1]['원천']: [(LATE[0], POLICY[LATE[0] - 1], None, 'product_type_ingredients·ingredient_co_use (집계값만)')]}

def add_dataset(name, items):
    idx = [i for i, *_ in items]; rs = [r for _, r, *_ in items]
    def norm(col, table):
        vals = []
        for r in rs:
            v = r[col].strip()
            if v not in table: raise SystemExit(f'정의 안 된 값: {col}={v!r} (행 {idx})')
            vals.append(table[v])
        return vals
    disp = norm('화면 노출', DISPLAY); rag = norm('RAG 근거 인용', RAG); trn = norm('sLLM 학습', TRAIN)
    terms = ' / '.join(dict.fromkeys(r['이용 조건'].strip() for r in rs))
    raw_notes = []
    for r in rs:
        for col, mp in (('화면 노출', DISPLAY), ('RAG 근거 인용', RAG), ('sLLM 학습', TRAIN)):
            if r[col].strip() != mp[r[col].strip()]: raw_notes.append(f'{col} 원문: {r[col].strip()}')
        if r['DB 저장'].strip() != '가능': raw_notes.append(f"DB 저장 원문: {r['DB 저장'].strip()}")
    if raw_notes: terms += ' · ' + ' · '.join(dict.fromkeys(raw_notes))
    url = ''
    for i in idx:
        if i in RAW_URL: url = url or raw_single_url(*RAW_URL[i])
    for r in rs: url = url or license_url_for(r['파일·폴더'])
    checks = [r['확인 필요'].strip() for r in rs if r['확인 필요'].strip()]
    sid = add({
        'kind': 'dataset', 'name': name, 'jurisdiction_code': items[0][2] or '', 'url': url,
        'file_path': '', 'grade': strictest([GRADE[r['등급'].strip()] for r in rs], ORDER_GRADE),
        'license_terms': terms, 'display_scope': strictest(disp, ORDER_DISPLAY),
        'rag_allowed': strictest(rag, ORDER_ALLOW), 'train_allowed': strictest(trn, ORDER_ALLOW),
        'attribution': rs[0]['출처 표기'].strip(), 'effective_date': '',
        'license_url': next((one_url(r['근거 URL']) for r in rs if one_url(r['근거 URL'])), ''),
        'check_note': ' / '.join(dict.fromkeys(checks)), 'checked_at': max(r['확인일'].strip() for r in rs),
    })
    for i in idx: pol_to_sid[i] = sid
    if not url:
        review_url.append({'source_id': sid, 'kind': 'dataset', 'name': name, 'file_path': '',
                           '후보(이용 범위표 근거 URL)': sources[-1]['license_url'], '원문 안에서 찾은 링크': ''})

for name, items in groups.items(): add_dataset(name, items)

# ── 4. 문서 행 (원본데이터/규제원문 + 성분효능 PDF) ──
def doc_policy(rel):
    p = rel.replace('\\', '/')
    if p.startswith('규제원문/kr_law/'): return 10
    if p.startswith(('규제원문/us_21cfr/', '규제원문/us_sunscreen_otc/', '규제원문/us_FR_')): return 11
    if p.startswith('규제원문/광고표현/kr_'): return 12
    if p.startswith('규제원문/광고표현/'): return 13
    if p.startswith(('규제원문/식약처_2026_설명회/', '규제원문/식약처_FAQ_색인/')): return 12
    if p.startswith('규제원문/kcia_'): return 4
    if p.startswith('규제원문/'): return 9
    if p.startswith('성분효능/CIR_보고서/'): return 7
    if p.startswith('성분효능/SCCS_'): return 6
    if p.startswith('성분효능/기능성화장품_고시/'): return 8
    if p.endswith('cosing_list_of_functions.pdf'): return 5
    if p.endswith('_TDS.pdf'): return 98
    raise SystemExit('출처 규칙 없음: ' + p)

def doc_jur(rel):
    b = rel.replace('\\', '/')
    rules = [(r'kr_law/|/kr_|/mfds|/kcia_|식약처|위반사례/|기능성화장품_고시/', 'KR'),
             (r'CELEX|/eu_|/de_|SCCS_|cosing_list', 'EU'), (r'/asean_|/vn_', 'ASEAN'), (r'/uk_', 'UK'),
             (r'/us_|us_21cfr/|us_sunscreen_otc/|CIR_', 'US'), (r'/mhlw_|/jp_', 'JP'), (r'/dof_', 'MX')]
    for pat, j in rules:
        if re.search(pat, '/' + b): return j
    return ''

def doc_date(name):
    m = re.search(r'시행(\d{4})(\d{2})(\d{2})', name)
    if m: return '-'.join(m.groups())
    m = re.search(r'(20\d{2})-(\d{2})-(\d{2})', name)
    return m.group(0) if m else ''

URL_RE = re.compile(r'https?://[^\s"\'<>()\]\[]+')
def doc_url(path):
    """원문 파일 안에서 확실한 주소만: HTML canonical(경로 있는 것) / JSON 전체가 같은 url·source 값. 나머지는 후보로만"""
    ext = path.rsplit('.', 1)[-1].lower()
    if ext not in ('html', 'json', 'xml'): return '', ''
    with open(path, encoding='utf-8', errors='ignore') as f:
        t = f.read(500000)
    if ext == 'html':  # 페이지가 스스로 밝힌 자기 주소: canonical · og:url · RDFa body about (경로 있는 것만)
        for pat in (r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)',
                    r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']([^"\']+)',
                    r'<body[^>]+about=["\'](https?://[^"\']+)'):
            m = re.search(pat, t)
            if m and re.match(r'https?://[^/]+/.+', m.group(1)): return m.group(1), ''
    if ext == 'json':
        vals = set(re.findall(r'"(?:url|source)"\s*:\s*"(https?://[^"]+)"', t))
        if len(vals) == 1: return vals.pop(), ''
    cands = [u for u in URL_RE.findall(t) if 'w3.org' not in u][:2]
    return '', ' '.join(cands)

# 원본 CSV에 이 문서의 주소가 적혀 있는 경우 (원본 그대로)
DOC_URL_FROM_RAW = {'규제원문/mhlw_standards_for_cosmetics_en1.pdf': ('규제표/japan_cosmetic_standards.csv', '출처URL')}
# 같은 내용·색인 파일 합치기: 대표 파일 ← 함께 묶는 파일
MERGE = {
    '규제원문/위반사례/recalls_all.csv': ['규제원문/위반사례/recalls-all.json'],
    '규제원문/식약처_2026_설명회/2026_자주하는질문집_화장품_안내서-1551-01.pdf': [
        '규제원문/식약처_2026_설명회/자주하는질문집_게시페이지.html',
        '규제원문/식약처_FAQ_색인/faq_index.json', '규제원문/식약처_FAQ_색인/launch.json'],
}
merged_away = {m for v in MERGE.values() for m in v}
# 원본 규제표에 적힌 문서 공포일 (멕시코 mx_vigente_*.csv 'fuente' 열) → 값이 원본에 실제로 있는지 확인 후 사용
DOC_DATE_FROM_RAW = {'규제원문/dof_acuerdo_sustancias_2010.html': ('2010-05-21', 'DOF 2010-05-21'),
                     '규제원문/dof_acuerdo_sustancias_mod.html': ('2014-03-11', 'DOF 2014-03-11 Acuerdo que modifica el Acuerdo de 2010')}
_fuente = {r['fuente'] for r in read(os.path.join(RAW, '규제표', 'mx_vigente_prohibited.csv'))}
require(all(v in _fuente for _, v in DOC_DATE_FROM_RAW.values()))

# 2026-12-21: 문서 행 출처 표기가 묶음(이용 범위표) 행 값을 그대로 물려받아 다른 문서 이름이 붙던 것 → 문서가 실제로 나온 곳으로
#   (FR 공고·OTC 고시가 'eCFR', 질문집·설명회 자료가 '표시·광고 관리 지침', 기준및시험방법 고시가 '심사에 관한 규정'으로 나갔음)
#   (파일 경로 정규식, 표기). 한 번도 안 쓰인 항목이 있으면 멈춤
DOC_ATTRIBUTION = [
    (r'/us_FR_\d{4}-|/FR_\d{4}-', 'Source: Federal Register / FDA'),
    (r'/us_sunscreen_otc/M020_', 'Source: FDA OTC Monograph M020'),
    (r'/us_sunscreen_otc/OTC\d+_', 'Source: FDA OTC monograph final order'),
    (r'/식약처_2026_설명회/2026_자주하는질문집_', '출처: 식약처 2026 자주하는 질문집(화장품, 안내서-1551-01)'),
    (r'/식약처_2026_설명회/2026_정책설명회_', '출처: 식약처 2026 화장품 정책설명회 자료'),
    (r'/기능성화장품_고시/기준및시험방법_2025-89호_', '출처: 식약처 기능성화장품 기준 및 시험방법(고시 제2025-89호)'),
]
_doc_attr_used = set()
def doc_attribution(rel, default):
    for rx, v in DOC_ATTRIBUTION:
        if re.search(rx, '/' + rel): _doc_attr_used.add(rx); return v
    return default

docs = sorted(p for p in glob.glob(os.path.join(RAW, '규제원문', '**', '*'), recursive=True) if os.path.isfile(p))
reg_doc_count = len(docs)
docs += sorted(glob.glob(os.path.join(RAW, '성분효능', '**', '*.pdf'), recursive=True))
doc_total = len(docs)
for path in docs:
    rel = os.path.relpath(path, RAW).replace('\\', '/')
    if rel in merged_away: continue
    pol = doc_policy(rel); parent = sources[pol_to_sid[pol] - 1]
    stem = os.path.splitext(os.path.basename(rel))[0]
    url, cand = doc_url(path)
    if not url and rel in DOC_URL_FROM_RAW: url = raw_single_url(*DOC_URL_FROM_RAW[rel])
    notes = []
    for extra in MERGE.get(rel, []):
        notes.append('함께 묶은 파일: 원본데이터/' + extra)
        if not url and not cand: cand = doc_url(os.path.join(RAW, extra))[1]
    eff = doc_date(stem)
    # 2026-12-21: 실행 날짜(today)와 비교하면 같은 원본도 날짜가 지나면 결과가 달라져(2027-11-11 뒤 manifest 불일치) → 출처 확인일 기준
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}', parent['checked_at'] or ''), ('확인일 형식', rel, parent['checked_at']))
    if eff and eff > parent['checked_at']: notes.append(f'시행 예정({eff}) · 현행본 아님')
    if rel.endswith('dof_acuerdo_sustancias_2010.html'): notes.append('구버전(2010) · 현행본은 개정 반영본')
    if rel.endswith('_STAYED_2026-12-15.xml'): notes.append('효력 정지(stayed) 규정')
    if eff: notes.append('effective_date는 파일 이름의 날짜(시행일 또는 기준일)')
    elif rel in DOC_DATE_FROM_RAW:
        eff = DOC_DATE_FROM_RAW[rel][0]; notes.append('effective_date는 mx_vigente_*.csv fuente 열의 DOF 공포일')
    sid = add({
        'kind': 'document', 'name': stem.replace('_', ' '), 'jurisdiction_code': doc_jur(rel), 'url': url,
        'file_path': '원본데이터/' + rel, 'grade': parent['grade'], 'license_terms': parent['license_terms'],
        'display_scope': parent['display_scope'], 'rag_allowed': parent['rag_allowed'],
        'train_allowed': parent['train_allowed'], 'attribution': doc_attribution(rel, parent['attribution']), 'effective_date': eff,
        'license_url': parent['license_url'], 'check_note': ' / '.join([parent['check_note']] * bool(parent['check_note']) + notes),
        'checked_at': parent['checked_at'],
    })
    if not url:
        review_url.append({'source_id': sid, 'kind': 'document', 'name': sources[-1]['name'], 'file_path': sources[-1]['file_path'],
                           '후보(이용 범위표 근거 URL)': parent['license_url'], '원문 안에서 찾은 링크': cand})

require(_doc_attr_used == {rx for rx, _ in DOC_ATTRIBUTION}, ('문서 출처 표기 규칙 중 안 쓰인 것', {rx for rx, _ in DOC_ATTRIBUTION} - _doc_attr_used))

# ── 4-0. 원본에 주소가 없는 출처: 같은 내용의 원본 파일 주소를 쓰거나, 웹에서 공식 주소만 확인 (2026-12-18, 본문 미수집) ──
SAME_AS_RAW = {  # 같은 법령해석(13-0627)을 담은 원본 json의 주소
    '원본데이터/규제원문/위반사례/mfds_전자상거래_금지원료_위반사례.html': '원본데이터/규제원문/위반사례/법령해석_13-0627.json'}
WEB_URL = {  # key: file_path(문서) 또는 name(데이터셋)
    '원본데이터/규제원문/CELEX_32024R0996_EN_TXT.pdf': 'https://eur-lex.europa.eu/eli/reg/2024/996/oj',
    '원본데이터/규제원문/광고표현/eu_reg_655_2013_claims_criteria.pdf': 'https://eur-lex.europa.eu/eli/reg/2013/655/oj',
    '원본데이터/규제원문/de_kosmetikv.html': 'https://www.gesetze-im-internet.de/kosmetikv_2014/',
    '원본데이터/규제원문/asean_annex_II_2026-06-22.pdf': 'https://asean.org/wp-content/uploads/2026/07/Annex-II-Release_22nd-June-2026-clean.pdf',
    '원본데이터/규제원문/asean_annex_III_2026-06-22.pdf': 'https://asean.org/wp-content/uploads/2026/07/Annex-III_Release_22nd-June-2026-clean.pdf',
    '원본데이터/규제원문/광고표현/asean_claims_guideline_NPRA_annex1_part8.pdf': 'https://www.npra.gov.my/images/Guidelines_Central/Guidelines_on_Cosmetic/Annex_1_Part_8_.pdf',
    '원본데이터/규제원문/mhlw_化粧品基準_告示331_日本語_最新.pdf': 'https://www.mhlw.go.jp/file/06-Seisakujouhou-11120000-Iyakushokuhinkyoku/keshouhin-standard.pdf',
    '원본데이터/규제원문/mfds_cosmetic_safety_rule_2026-19_full.pdf': 'https://www.mfds.go.kr/brd/m_211/view.do?seq=14956',
    '원본데이터/규제원문/dof_acuerdo_sustancias_mod.html': 'https://dof.gob.mx/nota_detalle_popup.php?codigo=5335505',
    '원본데이터/규제원문/vn_tt34_2025_BYT_sua_doi_tt06.pdf': 'https://svhttdl.laichau.gov.vn/upload/105045/20250708/TT_34_cua_BYT_04f82.pdf',
    '원본데이터/규제원문/vn_tt06_2011_BYT_quan_ly_my_pham.doc': 'https://thuvienphapluat.vn/van-ban/thuong-mai/thong-tu-06-2011-tt-byt-quan-ly-my-pham-118432.aspx',
    'FastMoss API': 'https://www.fastmoss.com/',
    # 2차 확인 (2026-12-18): 파일 안 단서(제목·판·첫 조항)와 웹 검색 결과 제목이 일치하는 것
    '원본데이터/규제원문/dof_acuerdo_sustancias_2010.html': 'https://dof.gob.mx/nota_detalle_popup.php?codigo=5143790',
    '원본데이터/규제원문/us_usc_title21.html': 'https://www.govinfo.gov/link/uscode/21/361?link-type=html',
    '원본데이터/규제원문/위반사례/생활법령_포장표시.html': 'https://www.easylaw.go.kr/CSA/template/hwp/csm/1138/3-1-1-1/parsed/content.view.html',
    # 대표 주소 (원 출처를 하나로 특정할 수 없는 합본·기관 단위)
    '원본데이터/규제원문/asean_annexes_all.pdf': 'https://hsa.gov.sg/cosmetic-products/asean-cosmetic-directive',
    '일본 후생노동성 화장품 기준 별표 1~4 (팀 기존 수집표)': 'https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/kenkou_iryou/iyakuhin/keshouhin',
}
require(any(s['name'] == '일본 후생노동성 화장품 기준 별표 1~4 (팀 기존 수집표)' for s in sources))
WEB_NOTE = {
    '원본데이터/규제원문/vn_tt34_2025_BYT_sua_doi_tt06.pdf': '베트남 지방정부(라이쩌우성) 게시본',
    '원본데이터/규제원문/vn_tt06_2011_BYT_quan_ly_my_pham.doc': '비공식 법령 DB(thuvienphapluat) · 정부 공식 주소 미확인',
    '원본데이터/규제원문/dof_acuerdo_sustancias_mod.html': 'DOF 문서 코드의 공포일은 웹에서 미확인',
    '원본데이터/규제원문/dof_acuerdo_sustancias_2010.html': 'DOF 문서 제목 일치(2010-05-21 공포 협정)',
    '원본데이터/규제원문/us_usc_title21.html': '파일은 2024년판 21 U.S.C. 제9장 VI(화장품, §361~) · govinfo 링크는 현행판으로 연결',
    '원본데이터/규제원문/위반사례/생활법령_포장표시.html': '찾기쉬운 생활법령정보 · 본문 제목(□ 화장품 확인방법) 일치',
    '원본데이터/규제원문/asean_annexes_all.pdf': '합본 PDF(290쪽, 원 출처 미확인) · 대표 주소(싱가포르 HSA ASEAN 화장품 지침 페이지)',
    '일본 후생노동성 화장품 기준 별표 1~4 (팀 기존 수집표)': '2024-07-12 현행본 · 대표 주소(후생노동성 화장품 페이지)',
}
# 회수 목록(29건 묶음): 원본 recalls_all.csv 첫 항목 주소를 대표 주소로
RECALLS = '원본데이터/규제원문/위반사례/recalls_all.csv'
WEB_URL[RECALLS] = next(one_url(r['source']) for r in read(os.path.join(RAW, '규제원문', '위반사례', 'recalls_all.csv')) if one_url(r['source']))
WEB_NOTE[RECALLS] = '묶음(회수 공표 29건) · 대표 주소(원본 첫 항목) · 원본 주소라 웹 확인 아님'
# 묶음 출처(여러 사이트를 한 행으로 묶은 것): 대표 주소 (2026-12-18 결정) · 개별 주소는 문서 행·업체 행에 있음
def first_raw_url(rel, col):
    return next(one_url(r[col]) for r in read(os.path.join(RAW, rel)) if one_url(r[col]))
BUNDLE_URL = {
    '각국 규제 원문(EU·UK·ASEAN·멕시코·한국·일본·미국·베트남)': ('https://eur-lex.europa.eu/eli/reg/2009/1223/oj', 'EU 화장품 규정 1223/2009'),
    '일본 효능 56항목 · EU 655/2013 · ASEAN 클레임 지침': ('https://eur-lex.europa.eu/eli/reg/2013/655/oj', 'EU 655/2013'),
    '제조사 공식 홈페이지 정보': (first_raw_url('제조사/small_batch_candidates_new22.csv', 'MOQ근거URL'), '원본 파일 첫 업체 · 업체별 주소는 manufacturers 행'),
    '각 업체 공식 웹페이지': (first_raw_url('제조사/manufacturers.csv', '근거URL'), '원본 파일 첫 업체 · 업체별 주소는 manufacturers 행'),
}
for s in sources:
    if s['kind'] == 'dataset' and not s['url'] and s['name'] in BUNDLE_URL:
        s['url'], what = BUNDLE_URL[s['name']]
        s['check_note'] = ' / '.join(x for x in (s['check_note'], f'묶음 출처 · 대표 주소({what})') if x)
n_bundle = sum('묶음 출처 · 대표 주소' in s['check_note'] for s in sources)

by_path = {s['file_path']: s for s in sources if s['file_path']}
for path, src in SAME_AS_RAW.items():
    s = by_path[path]
    if not s['url'] and by_path[src]['url']:
        s['url'] = by_path[src]['url']
        s['check_note'] = ' / '.join(x for x in (s['check_note'], f'url은 같은 법령해석을 담은 {src} 의 주소') if x)
n_web = 0
for s in sources:
    key = s['file_path'] or s['name']
    if not s['url'] and key in WEB_URL:
        s['url'] = WEB_URL[key]
        tag = '' if key == RECALLS else 'url 웹에서 확인(2026-12-18)'
        n_web += bool(tag)
        s['check_note'] = ' / '.join(x for x in (s['check_note'], tag, WEB_NOTE.get(key, '')) if x)

for name, items in late_groups.items(): add_dataset(name, items)
# OBF 근거 URL 칸에는 주소가 2개라 one_url이 비움 → source_license.csv의 같은 원천(Open Beauty Facts) 행 출처 URL·이용 조건 첫 주소 사용
_obf = sources[-1]
_lic = sorted({one_url(r['출처 URL']) for r in LICENSE if r['출처 기관·자료'].strip() == 'Open Beauty Facts' and re.fullmatch(r'https://[^/]+/', one_url(r['출처 URL']) or 'x')})   # 사이트 첫 화면 주소
require(len(_lic) == 1, _lic)
_obf['url'] = _obf['url'] or _lic[0]
_obf['license_url'] = _obf['license_url'] or one_url(POLICY[LATE[0] - 1]['근거 URL'].split(' · ')[0])
# 2026-12-21: 이 출처는 집계값(product_type_ingredients·ingredient_co_use)에만 쓰므로 출처 표기도 이용 범위표의
#   'Open Beauty Facts 기반 계산' 행 표기('… (ODbL), FIT:CH 집계')로. 전에는 원본 데이터셋 행 표기라 가공 표시가 빠졌음
_calc = {r['출처 표기'].strip() for r in POLICY if r['원천'].strip() == 'Open Beauty Facts 기반 계산'}
require(len(_calc) == 1 and next(iter(_calc)).startswith(_obf['attribution']), ('OBF 집계 출처 표기', _calc, _obf['attribution']))
_obf['attribution'] = next(iter(_calc))
review_url = [r for r in review_url if r['source_id'] != _obf['source_id']]
# 2026-12-23: 국가별 진입 확인 항목(15가 읽음) 출처. 앞 번호(1~96)가 바뀌지 않도록 맨 끝에 붙임
_entry = [i for i, r in enumerate(POLICY, 1) if r['파일·폴더'].strip() == 'entry.csv']
require(len(_entry) == 1 and POLICY[_entry[0] - 1]['원천'].startswith('FDA, JETRO, GOV.UK'), _entry)
excluded = [e for e in excluded if e['이용 범위표 행'] != _entry[0]]
add_dataset(POLICY[_entry[0] - 1]['원천'], [(_entry[0], POLICY[_entry[0] - 1], None, 'market_entry_checks')])
sources[-1]['url'] = next(one_url(r['출처']) for r in read(os.path.join(BASE, '가공데이터_수집단계초안', '비용', 'entry.csv')) if one_url(r['출처']))
sources[-1]['check_note'] += ' / 묶음 출처 · 대표 주소(원본 파일 첫 기관 · 기관별 주소는 market_entry_checks 행)'

# 2026-12-23 (#58): ASEAN 합본 PDF의 부속서 VII만 판(2025-12-12)이 달라 기준일을 따로 둠. 앞 번호가 바뀌지 않도록 맨 끝에 붙임
_asean = next(s for s in sources if s['file_path'] == '원본데이터/규제원문/asean_annexes_all.pdf')
add(dict(_asean, name='ASEAN Annex VII (asean annexes all 280~290쪽)', effective_date='2025-12-12',
         check_note=' / '.join(x for x in (_asean['check_note'], "effective_date 근거: 280쪽부터 'Version No.: 2025-2, 12th December 2025'") if x)))

# 2026-12-23: 미국 허용 색소(21 CFR Part 73·74 Subpart C). eCFR 화면에서 읽어 us_color_additives.csv로 옮겼고, 같은 기준일의 원문 파일은 다음 날 받음
_ecfr = next(s for s in sources if s['name'].startswith('미국 eCFR'))
add(dict(_ecfr, name='US 21 CFR Part 73·74 Subpart C 화장품 색소', url='https://www.ecfr.gov/current/title-21/chapter-I/subchapter-A/part-73/subpart-C',
         file_path='추가수집_2026-12-24/미국규제/원문/연방/21cfr_part73_2026-12-21.xml', effective_date='2026-12-21', checked_at='2026-12-23',
         check_note='effective_date는 eCFR 화면의 현행 기준일(up to date as of 12/21/2026) / Part 74는 같은 사이트 part-74/subpart-C'
                    ' / Part 74는 같은 폴더 21cfr_part74_2026-12-21.xml(2026-12-24에 받은 원문)'))

# 2026-12-23: 인도네시아·태국 자국 광고 지침. 관청 누리집 화면에서 읽어 ad_expressions_asean_eu.csv로 옮겼고, 원문 파일은 2026-12-27에 받음. 이용 조건은 ASEAN 지침과 같게 미확인, 관할도 ASEAN으로 둠(나라는 이름에)
_ad = next(s for s in sources if s['file_path'].endswith('asean_claims_guideline_NPRA_annex1_part8.pdf'))
_TH = 'https://cosmetic.fda.moph.go.th/media.php?id='
_GUIDE = '추가수집_2026-12-27/광고지침_원문/'   # 규제원문/에 두면 위에서 새 문서로 읽혀 출처 번호가 밀림
for name, code, url, eff, org, file in (
        ('인도네시아 BPOM 규정 3/2022 화장품 표시 문구 지침', 'ASEAN', 'https://standar-otskk.pom.go.id/storage/uploads/9fafd640-6c8b-4853-ae1f-9a2f9255db46/PerBPOM-No.-3-tahun-2022.pdf', '2022-01-07', 'BPOM', 'ID_BPOM_PerBPOM_3-2022_화장품표시문구.pdf'),
        ('태국 FDA 화장품 광고 안내서 2024 개정', 'ASEAN', _TH + '932880783562121216', '', 'Thai FDA', 'TH_FDA_화장품광고안내서_2024개정.pdf'),
        ('태국 FDA 화장품 광고 문구 요약표 2025-03-11', 'ASEAN', _TH + '800988851710599168', '2025-03-11', 'Thai FDA', 'TH_FDA_광고문구요약표_2025-03-11.pdf'),
        ('태국 FDA 효능 문구 지침 1/2569', 'ASEAN', _TH + '937611084607660032', '2026-08-05', 'Thai FDA', 'TH_FDA_효능문구지침_1-2569_2026-08-05.pdf')):
    add(dict(_ad, name=name, jurisdiction_code=code, url=url, file_path=_GUIDE + file, effective_date=eff, checked_at='2026-12-23', attribution=f'Source: {org}',
             license_terms='이용 조건 미확인', check_note='관청 누리집 원문을 화면에서 읽음 · 원문 파일은 2026-12-27에 받아 컴퓨터에만 보관 · 이용 조건 미확인 → RAG·학습 미확인'))

# 2026-12-27: 미국 의약품 설명서(06의 충돌 규칙 X02·X03 근거). 105~126번은 apply_regulation_additions.py가 따로 더하므로 127을 직접 매김
#   설명서는 제약사가 쓴 글이라 저작권이 남아 있을 수 있음(NLM 웹 정책) → 원문은 옮기지 않고 요약과 링크만, RAG·학습 불가
add({'kind': 'dataset', 'name': '미국 의약품 설명서 (DailyMed · 트레티노인 젤, 아다팔렌)', 'jurisdiction_code': 'US', 'url': 'https://dailymed.nlm.nih.gov/dailymed/',
     'file_path': '', 'grade': 'yellow', 'license_terms': '설명서는 제약사가 쓴 글이라 저작권이 있을 수 있음 · 원문을 옮기지 않고 요약과 링크만',
     'display_scope': '요약·링크만', 'rag_allowed': '불가', 'train_allowed': '불가', 'attribution': 'Source: National Library of Medicine (DailyMed)',
     'effective_date': '', 'license_url': 'https://www.nlm.nih.gov/web_policies.html', 'checked_at': '2026-12-27',
     'check_note': '트레티노인 젤 2026-04-29판 setid=4b6006e3-f7a4-4823-8217-3e5b0f7e58d9 · 아다팔렌 2026-06-03판 setid=ca37576a-09aa-4ee8-9dc4-8ad76b999fcf · 의약품 경고라 화장품 규제 기준이 아님'})
sources[-1]['source_id'] = 127
# 2026-12-27: 06의 충돌 규칙 X07 근거. PMC에 없는 논문이라 묶음 번호(18)를 못 쓰고 따로 둠. 초록만 읽었고 원문은 옮기지 않음
add({'kind': 'dataset', 'name': '유청 표백 시험 논문 (PMID 28780108 · 벤조일퍼옥사이드와 비타민 감소)', 'jurisdiction_code': '', 'url': 'https://pubmed.ncbi.nlm.nih.gov/28780108/',
     'file_path': '', 'grade': 'yellow', 'license_terms': '공개 이용 허락이 없는 논문 · 원문을 옮기지 않고 요약과 링크만',
     'display_scope': '요약·링크만', 'rag_allowed': '불가', 'train_allowed': '불가', 'attribution': 'Source: Journal of Dairy Science, 2017 (doi:10.3168/jds.2017-12929)',
     'effective_date': '', 'license_url': 'https://doi.org/10.3168/jds.2017-12929', 'checked_at': '2026-12-27',
     'check_note': '초록만 확인 · 식품(유청 단백질) 시험이며 화장품을 시험한 것은 아님'})
sources[-1]['source_id'] = 128

# ── 4-1. URL 빈칸은 이용 범위표 근거 URL로 대체 (2026-12-18 결정) · 남은 빈칸만 검수 목록 ──
FALLBACK = '공식 url 미확인 → 이용 범위표 근거 URL로 대체'
n_fallback = 0
for s in sources:
    if not s['url'] and s['license_url']:
        s['url'] = s['license_url']; n_fallback += 1
        s['check_note'] = ' / '.join(x for x in (s['check_note'], FALLBACK) if x)
review_url = [r for r in review_url if not sources[r['source_id'] - 1]['url']]

# ── 4-2. 가장 엄격한 값 맞추기 (2026-12-18) ──
def tighten(src, why, **vals):
    order = {'grade': ORDER_GRADE, 'display_scope': ORDER_DISPLAY, 'rag_allowed': ORDER_ALLOW, 'train_allowed': ORDER_ALLOW}
    changed = [c for c, v in vals.items() if strictest([src[c], v], order[c]) != src[c]]
    for c in changed: src[c] = vals[c]
    if changed: src['check_note'] = ' / '.join(x for x in (src['check_note'], why) if x)
# #54 같은 파일을 데이터셋 행(일본 영문 기준, 이용 범위표 74행)이 더 엄격하게 정했으면 문서 행도 그 값
_jp_en = next(x for x in sources if x['kind'] == 'dataset' and x['name'].startswith('일본 후생노동성 「Standards'))
for x in sources:
    if x['file_path'] == '원본데이터/규제원문/mhlw_standards_for_cosmetics_en1.pdf':
        tighten(x, f"같은 영문 임시 번역본의 데이터셋 행(source {_jp_en['source_id']}) 값으로 맞춤(가장 엄격한 값)",
                **{c: _jp_en[c] for c in ('grade', 'display_scope', 'rag_allowed', 'train_allowed')})
# #55 ASEAN 문서·지침은 이용 범위표에 '이용 조건 미확인' → RAG·학습 미확인
for x in sources:
    if x['kind'] == 'document' and (x['jurisdiction_code'] == 'ASEAN' or 'asean' in x['name'].lower()):
        tighten(x, 'ASEAN 문서 이용 조건 미확인 → RAG·학습 미확인(가장 엄격한 값)', rag_allowed='미확인', train_allowed='미확인')
# #27 KCIA 성분사전은 프로젝트 지시상 학습·RAG 금지(성분명 표기만) → 학습 불가로 확정
for x in sources:
    # 2026-12-20: KCIA 원문 PDF 문서 행(규제원문/kcia_*, 32·33)도 같은 지시 → 학습 불가
    if x['name'].startswith('대한화장품협회 성분사전') or x['file_path'].startswith('원본데이터/규제원문/kcia_'):
        tighten(x, '프로젝트 지시: KCIA 표기는 학습·RAG 금지 → train_allowed 불가 (ingredients.kcia_names 열은 학습·RAG 추출 시 제외)', train_allowed='불가', rag_allowed='불가')

# 2026-12-20: 묶음 데이터셋 9의 메모 'ASEAN 문서 이용 조건'이 EU·UK·KR·JP·MX·US 문서 행에도 따라 붙음 → ASEAN 문서가 아니면 뗌
for x in sources:
    if x['kind'] == 'document' and x['jurisdiction_code'] != 'ASEAN' and 'asean' not in x['name'].lower():
        x['check_note'] = ' / '.join(p for p in x['check_note'].split(' / ') if p.strip() != 'ASEAN 문서 이용 조건')
# 2026-12-20: 15(제조사 공식 홈페이지)·16(각 업체 공식 웹페이지)은 같은 업체 웹페이지 → 두 행을 서로 더 엄격한 값으로
_m = [x for x in sources if x['kind'] == 'dataset' and x['name'] in ('제조사 공식 홈페이지 정보', '각 업체 공식 웹페이지')]
require(len(_m) == 2, [x['name'] for x in _m])
for x in _m:
    other = next(y for y in _m if y is not x)
    tighten(x, f"같은 업체 웹페이지인 데이터셋 행(source {other['source_id']})과 맞춤(가장 엄격한 값)",
            **{c: strictest([x[c], other[c]], {'grade': ORDER_GRADE, 'display_scope': ORDER_DISPLAY}.get(c, ORDER_ALLOW)) for c in ('grade', 'display_scope', 'rag_allowed', 'train_allowed')})
# 2026-12-20: 일본 고시 331호 일본어 현행본 문서도 이용 범위표 76행(같은 고시, 🟡·가공 지표만·미확인·미확인) → 영문본(39)과 같은 값
for x in sources:
    if x['file_path'].startswith('원본데이터/규제원문/mhlw_化粧品基準_告示331'):
        tighten(x, f"같은 고시(331호)의 이용 범위표 76행·데이터셋 행(source {_jp_en['source_id']}) 값으로 맞춤(가장 엄격한 값)",
                **{c: _jp_en[c] for c in ('grade', 'display_scope', 'rag_allowed', 'train_allowed')})

# ── 4-3. 규제 기준일 (2026-12-23 #58) ──
#   파일 이름에 날짜가 없어 비어 있던 규제 문서. 값은 원문에 적힌 날짜를 직접 확인한 것(날짜, 확인한 곳)
EFFECTIVE = {
    'EU 화장품 규정 부속서 (팀 기존 수집표)': ('2026-05-18', '원본 표의 출처 주소가 가리키는 통합본 02009R1223-20260518'),
    '일본 후생노동성 화장품 기준 별표 1~4 (팀 기존 수집표)': ('2024-07-12', '고시 331호 최신판(고시 제243호까지 반영)'),
    '원본데이터/규제원문/uk_annex_II.html': ('2026-08-15', '원문에 적힌 가장 최근 개정 반영일'),
    '원본데이터/규제원문/uk_annex_III.html': ('2026-08-15', '원문에 적힌 가장 최근 개정 반영일'),
    '원본데이터/규제원문/uk_annex_IV.html': ('2020-12-31', '원문에 적힌 가장 최근 개정 반영일'),
    '원본데이터/규제원문/uk_annex_V.html': ('2026-07-15', '원문에 적힌 가장 최근 개정 반영일'),
    '원본데이터/규제원문/uk_annex_VI.html': ('2026-07-15', '원문에 적힌 가장 최근 개정 반영일'),
    '원본데이터/규제원문/mfds_cosmetic_safety_rule_2026-19_full.pdf': ('2026-03-18', '고시 제2026-19호 부칙(고시한 날부터 시행)'),
    '원본데이터/규제원문/mhlw_化粧品基準_告示331_日本語_最新.pdf': ('2024-07-12', '고시 제243호까지 반영한 판'),
    '원본데이터/규제원문/asean_annexes_all.pdf': ('2026-06-22', '부속서 II·III·IV·VI 쪽의 Version 2026-1. 부속서 VII은 판이 달라 별도 출처 행'),
    '원본데이터/규제원문/us_sunscreen_otc/M020_sunscreen_monograph_current_2026-08-10.pdf': ('2026-08-09', "원문 첫머리 'Effective August 9, 2026'(파일 이름 날짜는 받은 날)"),
}
_eff_used = set()
for s in sources:
    key = s['file_path'] or s['name']
    if key in EFFECTIVE and not s['name'].startswith('ASEAN Annex VII'):
        s['effective_date'], why = EFFECTIVE[key]; _eff_used.add(key)
        notes = [x for x in s['check_note'].split(' / ') if x and not x.startswith('effective_date는 ')]
        s['check_note'] = ' / '.join(notes + [f'effective_date 근거: {why}'])
require(_eff_used == set(EFFECTIVE), ('기준일을 붙일 출처를 못 찾음', set(EFFECTIVE) - _eff_used))

# 2026-12-24: 규제표가 쓰는데 원문에 기준일이 적혀 있지 않은 데이터셋 → 받은 날만 적고 추측해 채우지 않음
#   식약처 API는 응답에 기준일 칸이 없고(업데이트 주기 '실시간'), 일본 영문 임시 번역본은 파일에 날짜가 없음
NO_EFFECTIVE = ('식약처 공공데이터 OpenAPI', '일본 후생노동성 「Standards')
for start in NO_EFFECTIVE:
    found = [x for x in sources if x['kind'] == 'dataset' and x['name'].startswith(start)]
    require(len(found) == 1 and not found[0]['effective_date'], ('기준일이 없는 출처를 하나로 못 찾음', start))
    found[0]['check_note'] = ' / '.join(x for x in (found[0]['check_note'], f"기준일 확인 필요(원문에 날짜 없음 · 확인한 날 {found[0]['checked_at']})") if x)

# ── 5. 설계 제약 검사 ──
COLS = table_cols('sources', with_id=True)   # 02가 source_id를 매김
for s in sources:
    check_len('sources', s)
    for c in ('kind', 'name', 'grade', 'license_terms', 'display_scope', 'rag_allowed', 'train_allowed', 'attribution', 'checked_at'):
        require(s[c], (s['source_id'], c))
    require(s['display_scope'] in ORDER_DISPLAY and s['rag_allowed'] in ORDER_ALLOW and s['train_allowed'] in ORDER_ALLOW)
    require(s['jurisdiction_code'] in ('', 'KR', 'EU', 'UK', 'ASEAN', 'US', 'JP', 'MX'))
    if s['file_path']: require(os.path.exists(os.path.join(BASE, s['file_path'])))


# 2026-12-21 (1d0a6ea 독립 검토): 관세청 수출은 2026년이 11월까지(11개월)라 연 합계를 다른 해와 비교하면 안 됨 → 출처 메모에 남김
_cus = read(os.path.join(RAW, '관세청', customs_file(EXPORT_HS, '14countries')))
_last = max(r['기간'] for r in _cus); _n26 = len({r['기간'] for r in _cus if r['기간'].startswith('2026')})
_customs = [x for x in sources if x['name'].startswith('관세청')]
require(len(_customs) == 1, ('관세청 출처 행이 하나가 아님', [x['name'] for x in _customs]))
_customs[0]['check_note'] = ' / '.join(x for x in (_customs[0]['check_note'], f'마지막 달 {_last} · 2026년은 {_n26}개월치라 연 합계를 다른 해와 비교 금지') if x)
write(os.path.join(OUT, 'sources.csv'), sources, COLS)
write(os.path.join(LOG, 'sources_검수_URL없음.csv'), review_url,
      ['source_id', 'kind', 'name', 'file_path', '후보(이용 범위표 근거 URL)', '원문 안에서 찾은 링크'], bom=True)
write(os.path.join(LOG, 'sources_제외목록.csv'), excluded, ['구분', '이용 범위표 행', '원천', '제외 사유'], bom=True)

# ── 6. 8장 기록 ──
n_ds = sum(s['kind'] == 'dataset' for s in sources); n_doc = len(sources) - n_ds
n_ai = sum(e['원천'].startswith('(AI Hub') for e in excluded)
update_record('sources', {
    '테이블': 'sources',
    '원본 파일': f'00_안내/data_usage_policy.csv ({len(POLICY)}행) · source_license.csv ({len(LICENSE)}행) · 원본데이터/규제원문 {reg_doc_count}개 + 성분효능 PDF {doc_total - reg_doc_count}개',
    '원본 행 수': f'이용 범위표 {len(POLICY)} + 문서 {doc_total}',
    '결과 행 수': f'{len(sources)} (dataset {n_ds} · document {n_doc})',
    '제외 행 수와 사유': f'이용 범위표 {len(excluded)}행 (설계 미적재·가공 출처 {len(excluded) - n_ai}, AI Hub {n_ai}) · 같은 원천 합침 {len(USED) - len(groups)}행 · 문서 합침 {len(merged_away)}개',
    '매칭률': f'URL 채움 {len(sources) - len(review_url)}/{len(sources)} ({(len(sources) - len(review_url)) / len(sources):.1%}) · 그중 근거 URL 대체 {n_fallback} · 웹 확인 {n_web} · 묶음 대표 주소 {n_bundle}',
    '결측(미확인) 수': f"url 없음 {len(review_url)} · effective_date 없음 {sum(not s['effective_date'] for s in sources)} · license_url 없음 {sum(not s['license_url'] for s in sources)}",
    '사람 검수 필요 수': f'{len(review_url)} (sources_검수_URL없음.csv)',
    '처리 일시': today,
})
print(f'sources.csv {len(sources)}행 (dataset {n_ds}, document {n_doc}) · 근거 URL 대체 {n_fallback} · URL 없음 {len(review_url)} · 제외 {len(excluded)}')
