# regulations.csv 생성 · 기준: 설계 문서 2.4·3.1 regulations, 인계 문서 5.4, 수집 데이터 보고서 5장
# 2026-12-18: "원문 기준" — 관할별 원문 표가 판정 근거(1줄), 식약처 API는 ① 원문 성분명 → 성분 ID 연결 사전 ② 원문 표에 없는 성분만 보충
# 원천: 원본데이터/규제표/ (kr_annex1·2, uk_annex_II~VI, asean_annex_II·III·IV·VI·VII, mx_vigente_*, mx_2010_preservatives·uv_filters, japan_cosmetic_standards,
#       us_21cfr700, us_otc_M020, 팀_기존표/eu_annex_II~VI, 가공데이터_수집단계초안/규제표/japan_standards_2024)
#       + 원본데이터/성분효능/식약처_API/mfds_restricted_ingredients.csv · mfds_restricted_by_country.csv
# reg_id(규제 번호)는 _common.reg_id가 관할·목록·항목 번호·원문 이름으로 만듦(다시 돌려도 같음)
import collections, os, re, unicodedata
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import BASE, RAW, OUT, LOG, today, rd, write as _write, update_record, source_id, long_cols, reg_id, table_cols, require, check_len
from _matching import cas_ok, asean_members, asean_alt_names, loose_cas_list, semicolon_pieces   # tests/에서 테스트
from _clue_fill import CAS_ADDED, without_added_cas
import _limits   # 원문 번호별 최대 농도 표

REG = os.path.join(RAW, '규제표')
# 2026-12-21 (1d0a6ea 독립 검토): 원본 CSV 한 줄에 따옴표 없는 쉼표가 있으면 열이 밀려 남는 값이 None 키로 감
#   (us_21cfr700 7행 Chloroform: summary_ko 안 쉼표 → '원문'이 "수치 기준 없음)"뿐이었음) → 이 단계가 읽는 모든 원본에서 남는 열이 있으면 멈춤.
#   알고 고치는 줄만 EXTRA_COL_FIX(파일, 첫 칸 값) → 넘친 값을 어느 칸에 다시 합칠지
_rd_raw = rd
EXTRA_COL_FIX = {('us_21cfr700_prohibited_restricted.csv', '21 CFR 700.18'): 'summary_ko'}
EXTRA_COL_USED = set()
def rd(path, enc='utf-8-sig'):
    R = _rd_raw(path, enc)
    out = []
    for r in R:
        if None in r:
            fn, cols = os.path.basename(path), [k for k in r if k is not None]
            col = EXTRA_COL_FIX.get((fn, r[cols[0]]))
            require(col, f'{fn}: 열 수가 머리글보다 많은 줄({r[cols[0]][:40]}) — 따옴표 없는 쉼표로 열이 밀렸는지 원본 확인')
            vals, extra = [r[k] for k in cols] + list(r[None]), len(r[None])
            i = cols.index(col)
            vals = vals[:i] + [','.join(vals[i:i + extra + 1])] + vals[i + extra + 1:]   # 넘친 만큼 그 칸에 쉼표로 다시 합침
            r = dict(zip(cols, vals)); EXTRA_COL_USED.add((fn, r[cols[0]]))
        out.append(r)
    return out


FW = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}; FW[0x3000] = 0x20
# 2026-12-18: PDF 글꼴의 사설영역(PUA) 글자 → 원문 글자
#   식약처 고시 PDF(쪽 95 그림으로 확인): U+E002 = C, U+E034~E03C = 1~9, U+E03D = 0 (아래첨자 탄소 수, 예 'C16')
#   아세안 PDF(Symbol 글꼴): U+F061 = α, U+F06D = μ, U+F0A3 = ≤
PUA = {0xE002: 'C', 0xE03D: '0', 0xF061: 'α', 0xF06D: 'μ', 0xF0A3: '≤'}
PUA.update({0xE034 + i: str(i + 1) for i in range(9)})
def clean(s):
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', (s or '').translate(FW).translate(PUA))   # 원본에 섞인 제어 문자 제거
    s = s.replace('Âµ', 'µ').replace('Â´', '´')                              # 2026-12-18: 멕시코 원본 인코딩 깨짐(UTF-8을 Latin-1로 읽은 흔적)
    s = re.sub(r'\(C ?\)(\d+)', r'(C\1)', s)                                  # '(C )16' → '(C16)'
    s = re.sub(r'\(C ?- ?C ?\)(\d+) (\d+)', r'(C\1-C\2)', s)                  # '(C -C )16 18' → '(C16-C18)'
    return fix_subscripts(re.sub(r'[\s\u00a0\u202f\u2007\u200b]+', ' ', s).strip())
# 2026-12-21: PDF 아래첨자 숫자가 엉뚱한 자리로 밀린 표기(위 두 규칙 밖의 모양) → 원문 표기로. 근거: 같은 항목 영국 원문 HTML·KR 고시 PDF 99쪽
#   (이미 고친 KR '유리SO2로'와 같은 유형). 각 규칙이 한 번도 안 쓰이면 05 끝에서 멈춤(원본이 바뀌어 조용히 건너뛰지 않게)
SUBSCRIPT_FIX = [
    ('알킬(C -C )트리12 22메칠암모늄', '알킬(C12-C22)트리메칠암모늄'),                  # KR 별표2 보존제(PDF 99쪽)
    ('Alkyl (C ) 12-22 trimethyl', 'Alkyl (C12-22) trimethyl'),                       # EU V 44(영국 'Alkyl (C 12-22 )')
    ('(Na O + 2 K O + CaO + MgO + BaO)', '(Na2O + K2O + CaO + MgO + BaO)'),           # ASEAN II 1127(영국 같은 번호)
    ('by weight] . 2', 'by weight].'),
    ('(Na O 2 + K O + CaO + MgO + BaO) content greater 2 than', '(Na2O + K2O + CaO + MgO + BaO) content greater than'),   # EU II 1127
    ('calculated as NH 3', 'calculated as NH3'), ('expressed as free SO 2', 'expressed as free SO2'),   # ASEAN III 4·99
    ('(as free SO ) 2', '(as free SO2)'),                                             # EU V 9·III 99
    ('alkyl chain of C , or 14 less', 'alkyl chain of C14 or less'), ('alkyl chain of C , or less 14', 'alkyl chain of C14 or less'),   # ASEAN·EU III 65
    ('H 2 O 2', 'H2O2'), ('m 2 /cm 3', 'm2/cm3')]                                    # 영국 III 12·VI 27a(띄어 쓴 아래첨자)
SUBSCRIPT_USED = collections.Counter()
H2O2_RE = re.compile(r'(?<![A-Za-z0-9])H O(?![A-Za-z0-9])')
def fix_subscripts(s):
    for bad, good in SUBSCRIPT_FIX:
        if bad in s: s = s.replace(bad, good); SUBSCRIPT_USED[bad] += 1
    # ASEAN·EU III 12 과산화수소: 'H O'의 아래첨자 '2 2'가 뒤쪽(30자 안)으로 밀림 → 'H2O2', 밀린 '2 2' 삭제. '2 2'를 못 찾으면 그대로
    while H2O2_RE.search(s):
        m = H2O2_RE.search(s); t = re.search(r' 2 2(?=[ ,]|$)', s[m.end():m.end() + 30])
        if not t: break
        s = s[:m.start()] + 'H2O2' + s[m.end():m.end() + t.start()] + s[m.end() + t.end():]; SUBSCRIPT_USED['H O … 2 2'] += 1
    return s
def nkey(s):
    """이름 비교 키: 대문자, 괄호 일반명·각주 번호 제거, 기호 공백화"""
    s = clean(s).upper()
    s = re.sub(r'\[\d+\]|\(\d+\)|\*\d*', ' ', s)
    # 2026-12-18: 띄어 쓴 괄호(일반명 'AQUA (WATER)')만 지움. 화학명 안 괄호('2-(2-Methoxyethoxy)ethanol',
    #   '(Methyl-ONN-azoxy)methyl acetate')까지 지우면 다른 물질이 같은 키('2- ETHANOL', 'METHYL ACETATE')가 되어 잘못 연결됨
    s = re.sub(r'(?:(?<=\s)|^)\([^()]*\)(?=\s|$|[;:,])', ' ', s)
    return re.sub(r'\s+', ' ', re.sub(r'[;:,]', ' ', s)).strip()
def skey(s):
    """엄격 비교 키: 각주 번호·괄호 기호·공백·하이픈 등을 모두 빼고 영문 소문자·숫자·한글만"""
    s = re.sub(r'\[\s*\d+\s*\]|\(\s*\d+\s*\)', '', clean(s).lower())
    return re.sub(r'[^0-9a-z가-힣]', '', s)
CAS_RE = re.compile(r'\b\d{2,7}-\d{2}-\d\b')
# 2026-12-21 (근거: _기록/CAS점검_결과_2026-12-20.csv): 원본 셀의 끊긴·붙은 CAS를 정규식 전에 보정
#   (원본 파일은 그대로, 여기서만) ① 하이픈 변형(‐ ‑ ‒ – — ― − ﹣ －)을 '-'로 ② PDF 줄바꿈으로 하이픈 앞뒤에 들어간 공백을 붙임
#   ('72623- 86-0' → 72623-86-0, '2682-20- 4' → 2682-20-4) ③ 두 번호가 붙은 것('133-53-930581-95-4')을 나눔.
#   ②·③은 결과가 CAS 검사숫자에 맞을 때만(③은 두 번호 모두) 바꾸고, 안 맞으면 원래대로 둠
CAS_HYPH = str.maketrans({c: '-' for c in '\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d'})
CAS_GAP_RE = re.compile(r'(?<![\d-])(\d{2,7})\s*-\s*(\d{2})\s*-\s*(\d)(?![\d-])')
CAS_GLUE_RE = re.compile(r'(?<![\d-])(\d{2,7}-\d{2}-\d)(\d{2,7}-\d{2}-\d)(?![\d-])')
def cas_fix(s):
    s = (s or '').translate(CAS_HYPH)
    def gap(m):
        c = '-'.join(m.groups())
        return c if c != m.group(0) and cas_ok(c) else m.group(0)
    s = CAS_GAP_RE.sub(gap, s)
    return CAS_GLUE_RE.sub(lambda m: f'{m.group(1)} {m.group(2)}' if cas_ok(m.group(1)) and cas_ok(m.group(2)) else m.group(0), s)
def cas_list(s): return list(dict.fromkeys(CAS_RE.findall(cas_fix(s))))
def pg_arr(s):
    s = (s or '').strip()
    if not s: return []
    return [x.replace('\\"', '"') for x in re.findall(r'"((?:[^"\\]|\\.)*)"', s)]

# ── 0. 기준 데이터 ──
C = rd(os.path.join(OUT, 'countries.csv'), 'utf-8')
JURS = {c['jurisdiction_code'] for c in C}
# 2026-12-21: 숫자 대신 sources.csv 이름 앞부분으로
SRC = {'원문': source_id('각국 규제 원문'), 'US': source_id('미국 eCFR'), 'EU팀': source_id('EU 화장품 규정'),
       'JP별표': source_id('일본 후생노동성 화장품 기준 별표'), 'JP영문': source_id('일본 후생노동성 「Standards for Cosmetics」'),
       'MFDS': source_id('식약처 공공데이터')}
# 2026-12-20: ASEAN 원문 행은 묶음 데이터셋 9(RAG·학습 가능)가 아니라 ASEAN 부속서 문서 행(이용 조건 미확인 → RAG·학습 미확인)으로
#   금지 = Annex II 문서, 제한 = Annex III 문서. 번호는 02가 만든 sources.csv에서 파일 경로로 찾음
SRC['ASEAN금지'] = source_id(file='원본데이터/규제원문/asean_annex_II_2026-06-22.pdf')
SRC['ASEAN제한'] = source_id(file='원본데이터/규제원문/asean_annex_III_2026-06-22.pdf')
# 2026-12-22: ASEAN 색소(IV)·보존제(VI)·자외선(VII)은 부속서 묶음 PDF 행(extract_asean_annexes.py로 CSV를 만듦)
SRC['ASEAN부속서'] = source_id('asean annexes all')   # 같은 파일의 부속서 VII은 판이 달라 출처 행이 따로 있음

I = rd(os.path.join(OUT, 'ingredients.csv'), 'utf-8')
I = without_added_cas(I, rd(CAS_ADDED))   # 2026-12-27: 나중에 채운 CAS로 규제가 새로 이어지지 않게 빼고 봄
by_ko = {r['name_ko']: r['ingredient_id'] for r in I}
# 2026-12-21: 코드·문구에 적은 성분 ID는 번호표(_기록/ingredient_id_map.csv)가 있을 때만 그 성분 — 번호표 없이 처음부터 돌리면
#   ID가 새로 매겨져 CAS 점검 #1·#2 같은 고친 연결이 다시 틀어졌음 → 아래 표의 이름과 다르면 멈춤(check_ids)
ko_of = {r['ingredient_id']: r['name_ko'] for r in I}
ID_NAMES = {'ING06133': '발삼페루수지추출물', 'ING03179': '덱스판테놀', 'ING00302': 'C12-20아이소알케인', 'ING00336': 'C15-19알케인',
            'ING08318': '소듐나이트라이트', 'ING08185': '셀레늄아스팔테이트', 'ING16230': '톨루엔설폰아마이드/포름알데하이드레진',
            'ING12508': '염기성갈색17호', 'ING09901': '실버', 'ING13578': '은콜로이드'}
def check_ids(text, where):
    for iid in re.findall(r'ING\d{5}', text):
        require(iid in ID_NAMES, f'{where}: {iid}가 ID_NAMES에 없음 — 이름을 적어 둘 것')
        require(ko_of.get(iid) == ID_NAMES[iid], f"{where}: {iid}가 '{ID_NAMES[iid]}'가 아니라 '{ko_of.get(iid)}' — _기록/ingredient_id_map.csv(유지 파일)가 빠졌는지 확인")
# 2026-12-20: 03에서 합쳐져 name_ko가 아닌 별칭이 된 한글명도 표준명으로 찾음(번호표 ingredient_id_map.csv)
#   없으면 '적색104호의(1)'이 괄호 번호를 뺀 느슨한 비교로 다른 염 '적색104호의(2)'에 연결됨
_ids = {r['ingredient_id'] for r in I}
for _m in rd(os.path.join(LOG, 'ingredient_id_map.csv')):
    if _m['name_ko'] not in by_ko and _m['ingredient_id'] in _ids: by_ko[_m['name_ko']] = _m['ingredient_id']
def pua_key(s):
    """사설영역 깨진 글자와 그 때문에 빈 괄호만 지우고 공백 제거 (다른 글자는 그대로)"""
    s = re.sub(r'[\ue000-\uf8ff]', '', clean(s))
    s = re.sub(r'\s*\(C\d+(?:-C\d+)?\)', '', s)   # 깨진 글자를 되살린 탄소 수 '(C16)'도 같은 취급(중간 #41 전과 같은 연결)
    s = re.sub(r'\(\s*-?\s*\)', '', s)
    return re.sub(r'\s+', '', s)
ko_skey = collections.defaultdict(set)
for r in I: ko_skey[pua_key(r['name_ko'])].add(r['ingredient_id'])
by_name = collections.defaultdict(set)    # 영문·별칭·KCIA 표기(이름 매칭 허용) → ID
by_inci_h = collections.defaultdict(set)  # 2026-12-18: INCI를 하이픈=공백으로 본 키('beta Carotene' = BETA-CAROTENE)
def hkey(s): return re.sub(r'\s+', ' ', nkey(s).replace('-', ' ')).strip()
by_cas = collections.defaultdict(set)
for r in I:
    for n in [r['inci_name']] + pg_arr(r['aliases']) + pg_arr(r['kcia_names']):
        if n: by_name[nkey(n)].add(r['ingredient_id'])
    for n in [r['name_ko']] + [a for a in pg_arr(r['aliases']) if not a.isascii()]:
        by_name[nkey(n)].add(r['ingredient_id'])
    for c in cas_list(r['cas_no']): by_cas[c].add(r['ingredient_id'])
    if r['inci_name']: by_inci_h[hkey(r['inci_name'])].add(r['ingredient_id'])
# 2026-12-23: 식약처 원료 목록에 없어 추가한 성분(03의 ingredients_added.csv)은 규제 원문 이름('… y sus sales', 'A; B'처럼 별칭으로 쓰기 어려운 문구)으로도 찾음
for r in rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ingredients_added.csv')):
    for n in filter(None, r['regulation_names'].split('|')):
        require(r['name_ko'] in by_ko, ('ingredients_added.csv 성분이 ingredients.csv에 없음 — 03을 다시 돌릴 것', r['name_ko']))
        if nkey(n): by_name[nkey(n)].add(by_ko[r['name_ko']])
# 2026-12-21: 마지막 이름 연결용 키 — 대문자 영숫자만, 영국식 철자는 미국식으로(match 끝에서만 씀)
UK_SPELL = [('SULPHATE', 'SULFATE'), ('SULPHITE', 'SULFITE'), ('SULPHIDE', 'SULFIDE'), ('ALUMINIUM', 'ALUMINUM')]
def tkey(s):
    s = re.sub(r'\[\d+\]|\(\d+\)', ' ', clean(s).upper())   # 각주 번호는 이름이 아님
    for a, b in UK_SPELL: s = s.replace(a, b)
    return re.sub(r'[^0-9A-Z]', '', s)
by_inci_exact = collections.defaultdict(set)   # 2026-12-21: INCI만(별칭 제외) — match에서 식약처 고시명보다 먼저
for r in I:
    if r['inci_name']: by_inci_exact[nkey(r['inci_name'])].add(r['ingredient_id'])
by_tight = collections.defaultdict(set)
for r in I:
    for n in [r['inci_name']] + [a for a in pg_arr(r['aliases']) if a.isascii()]:
        if tkey(n): by_tight[tkey(n)].add(r['ingredient_id'])

# ── 1. 식약처 API: 관할 통일·범위 밖 제외 → 연결 사전 + 보충 후보 ──
MFDS_JUR = {'EU': 'EU', '유럽': 'EU', '아세안': 'ASEAN', '한국': 'KR', '일본': 'JP', '미국': 'US'}
MB = rd(os.path.join(RAW, '성분효능/식약처_API/mfds_restricted_ingredients.csv'))
MA = rd(os.path.join(RAW, '성분효능/식약처_API/mfds_restricted_by_country.csv'))
mfds_out = collections.Counter()
mfds = []
for r in MB:
    j = MFDS_JUR.get(clean(r['COUNTRY_NAME']))
    if not j: mfds_out[clean(r['COUNTRY_NAME'])] += 1; continue
    mfds.append({'jur': j, 'type': clean(r['REGULATE_TYPE']), 'std': clean(r['INGR_STD_NAME']), 'eng': clean(r['INGR_ENG_NAME']),
                 'cas': r['CAS_NO'], 'notice': clean(r['NOTICE_INGR_NAME']), 'provis': clean(r['PROVIS_ATRCL']), 'limit': (r['LIMIT_COND'] or '').strip()})
# 2026-12-18 사용자 지적: 식약처 API 원본 오류 — '베릴륨 화합물(알루미늄베릴륨실리케이트 제외)'의 고시원문명이 5개국 모두 바륨 염 문구로 들어 있음
#   (같은 식약처 자료의 다른 베릴륨 행은 'Beryllium and its compounds'). 원본 파일은 그대로 두고 여기서 고시원문명만 바로잡음
#   → 원문 표의 베릴륨 항목(ASEAN·EU 54번)과 같은 성분이 되어 보충하지 않음
n_mfds_fix = 0
for m in mfds:
    if m['eng'].lower().startswith('beryllium compounds') and m['notice'].lower().startswith('barium salts'):
        m['notice'] = 'Beryllium and its compounds'; n_mfds_fix += 1
seen_b = {(m['jur'], nkey(m['notice'])) for m in mfds}
a_only = 0
for r in MA:   # by_country에만 있는 행 보충 (성분 표준명 없음)
    j = MFDS_JUR.get(clean(r['COUNTRY_NAME']))
    if j and (j, nkey(r['NOTICE_INGR_NAME'])) not in seen_b:
        a_only += 1
        mfds.append({'jur': j, 'type': clean(r['REGULATE_TYPE']), 'std': '', 'eng': '', 'cas': '', 'notice': clean(r['NOTICE_INGR_NAME']),
                     'provis': clean(r['PROVIS_ATRCL']), 'limit': (r['LIMIT_COND'] or '').strip()})
# 연결 사전: (관할, 고시 원문명 키) → 표준명으로 찾은 성분 ID들. 관할 무관 사전도 (영국은 EU 고시명과 같은 영문)
notice2ids = collections.defaultdict(set); notice2ids_any = collections.defaultdict(set)
# 2026-12-20: 고시원문명을 ';'로 쪼갠 조각은 묶음 안 다른 물질 이름일 수 있음
#   (예: 하이드록실아민에이치씨엘 행의 고시명에 'hydroxylamine sulfate (2:1)'이 같이 있어 설페이트가 HCl ID로 연결됨)
#   → 조각 사전은 따로 두고, 이름(INCI·별칭) 정확 일치를 먼저 본 뒤에만 씀
notice2part = collections.defaultdict(set); notice2part_any = collections.defaultdict(set)
# 2026-12-23: 식약처 제한성분 자료가 고시원문명과 다른 물질을 짝지은 것 — 성분을 사전에 추가하면서 드러남 → 이 짝은 연결에 쓰지 않음
#   CI 18965(Acid Yellow 17) ↔ 'Disodium [5-[[4'-…]cuprate(2-)'(구리 착물 염료, 금지 991) · 티람 ↔ 한국 '디설피람'(다른 물질, 한국 고시의 티람은 '치람')
MFDS_WRONG_PAIR = {'CI 18965': r"^(disodium ?[\[(]5-|디소듐\[5-)", '티람': r'^디설피람$'}
wrong_hit = collections.Counter()
for m in mfds:
    iid = by_ko.get(m['std'])
    if m['std'] in MFDS_WRONG_PAIR and re.search(MFDS_WRONG_PAIR[m['std']], m['notice'], re.I): iid = None; wrong_hit[m['std']] += 1
    m['iid'] = iid
    if iid:
        k = skey(m['notice'])
        if k: notice2ids[(m['jur'], k)].add(iid); notice2ids_any[k].add(iid)
        for k in {skey(x) for x in re.split(r'\s*;\s*', m['notice'])} - {k}:
            if k: notice2part[(m['jur'], k)].add(iid); notice2part_any[k].add(iid)

require(set(wrong_hit) == set(MFDS_WRONG_PAIR), ('MFDS_WRONG_PAIR 중 안 쓰인 것', wrong_hit))

# 2026-12-20: CAS만으로 연결할 때, 행 자기 이름(첫 이름)이 말하는 식물 부위와 성분 INCI의 부위가
#   둘 다 있는데 하나도 안 겹치면 연결하지 않음 (예: 'Oil from the seeds of Laurus nobilis' CAS 84603-73-6 → 월계수잎/줄기수 LEAF/STEM WATER)
#   NEEDLE(침엽)은 잎으로 봄(눈잣나무잎추출물 = PINUS PUMILA NEEDLE EXTRACT). 동의어 목록 전체가 아니라 행 이름만 봄 — 'Abies alba oil and extract'처럼 부위를 말하지 않는 행은 그대로
PARTS = {'SEED': r'\bseeds?\b|씨', 'LEAF': r'\bleaf\b|\bleaves\b|\bneedles?\b|잎', 'ROOT': r'\broots?\b|뿌리', 'FLOWER': r'\bflowers?\b|꽃',
         'FRUIT': r'\bfruits?\b|열매', 'BARK': r'\bbark\b', 'STEM': r'\bstems?\b|줄기', 'TWIG': r'\btwigs?\b|잔가지',
         'CONE': r'\bcones?\b', 'PEEL': r'\bpeel\b', 'WOOD': r'\bwood\b'}
ING_INCI = {r['ingredient_id']: (r['inci_name'] or '') for r in I}
def parts_of(s): return {p for p, rx in PARTS.items() if re.search(rx, clean(s), re.I)}
def part_mismatch(iid, names):
    said, has = parts_of(names[0]) if names else set(), parts_of(ING_INCI.get(iid, ''))
    return bool(said) and bool(has) and not (said & has)

# 2026-12-20 (근거: _기록/CAS점검_결과_2026-12-20.csv): CAS로만 연결될 때 같은 번호가 다른 물질을 가리키는 3건은 막음
#   (행 첫 이름 앞부분, CAS로 찾은 성분 ID, 대신 연결할 한글 표준명 또는 None=미연결, 사유)
#   #1 EU·UK 금지 1136 페루발삼 원액(crude): 8007-00-9가 발삼페루수지추출물(ING06133, 별표III 154 제한 대상)에 붙어 추출물이 금지로 판정됨
#      → ASEAN 1136·KR 금지와 같은 발삼페루수지(ING06132, cas_no 빈칸)로
#   #2 JP DL-판토테닐알코올(식약처 보충): 원본 CAS 칸 '81-13-0(D-Form), 16485-10-2'의 D형 번호로 덱스판테놀(ING03179)에 붙어 JP 한도가 2개가 됨
#      → 판테놀(ING16872)로(DL-판토테닐알코올 = 판테놀. 2026-12-20 결정 · JP 판테놀 행과 행이 2개가 됨)
#   #3 EU·UK 금지 875 수소처리 중간 증류물: 64742-46-7을 식약처 원료성분은 C12-20아이소알케인(ING00302), 제한성분은 C15-19알케인에 적음
#      → 어느 쪽이 맞는지 외부 확인 전까지 미연결(이름 연결은 그대로 허용)
CAS_LINK_BLOCK = [('Exudation of Myroxylon pereirae', 'ING06133', '발삼페루수지', 'CAS 점검 #1: 페루발삼 원액은 ASEAN 1136·KR 금지와 같은 발삼페루수지'),
                  ('DL-판토테닐알코올', 'ING03179', '판테놀', 'CAS 점검 #2: 원본 CAS 칸의 D형 번호(81-13-0)라 덱스판테놀과 다른 물질 · DL형 = 판테놀'),
                  ('Distillates (petroleum), hydrotreated middle', 'ING00302', None, 'CAS 점검 #3: 64742-46-7을 식약처 원료성분·제한성분이 다른 물질에 적음(외부 확인 필요)')]
for _, bad, to_ko, _w in CAS_LINK_BLOCK:
    check_ids(bad, 'CAS_LINK_BLOCK'); require(to_ko is None or to_ko in by_ko, ('CAS_LINK_BLOCK 바꿀 성분 없음', to_ko))
CAS_LINK_BLOCK += [('Boric acid, borates and tetraborates', g['ingredient_id'], None, '묶음 이름이라 붕산 하나로 잇지 않음') for g in I if g['inci_name'] == 'BORIC ACID']

# 2026-12-21: 멕시코 원문은 스페인어 일반명이라 INCI·한글 표준명과 거의 안 맞음(726행 중 93행 연결)
#   → 원문 일반명(raw_name) 하나만 정해진 규칙으로 INCI 철자 후보들로 바꿔, 성분 INCI·영문 별칭과 '정확히'(영숫자만 비교) 같고
#     후보 전체가 성분 1개만 가리킬 때만 연결. 규칙: 악센트 제거 · 'X de Y' 어순(Carbonato de sodio → SODIUM CARBONATE,
#     Cloruro de bencetonio → BENZETHONIUM CHLORIDE) · 'Acido X-ico' → X-IC ACID · 'Alcohol X-ico' → X(YL) ALCOHOL ·
#     색소 일반명(Pigmento verde 7 → PIGMENT GREEN 7, Rojo ácido 92 → ACID RED 92) · 철자 규칙(f→ph, cl→chl, metil→methyl, ti→thi, -ato→-ate,
#     -ona→-one, -ina→-ine/-in 등)을 '쓴다/안 쓴다' 조합으로 모두 만들어 봄
#   하지 않는 것: 'y sus sales'·'compuestos'·복수형 묶음(하나에 이으면 틀림), 동의어 칸(sinonimos) — 시험해 보니
#     '2,5-Diamino tolueno' → TOLUENE, 'Alantoína' → UREA처럼 동의어 속 낱말이 다른 성분과 맞아 틀린 연결이 나옴
#   벤젠·페놀·니트로벤젠 등 금지 물질 상당수는 성분 사전(화장품 원료 목록)에 아예 없어 번역해도 연결할 곳이 없음
ES_ANION = {'cloruro': 'chloride', 'bromuro': 'bromide', 'yoduro': 'iodide', 'fluoruro': 'fluoride', 'sulfato': 'sulfate', 'sulfito': 'sulfite',
            'nitrato': 'nitrate', 'nitrito': 'nitrite', 'acetato': 'acetate', 'carbonato': 'carbonate', 'bicarbonato': 'bicarbonate', 'yodato': 'iodate',
            'maleato': 'maleate', 'lactato': 'lactate', 'citraconato': 'citraconate', 'crotonato': 'crotonate', 'metacrilato': 'methacrylate',
            'acrilato': 'acrylate', 'fosfato': 'phosphate', 'hidroxido': 'hydroxide', 'oxido': 'oxide', 'peroxido': 'peroxide', 'silicato': 'silicate',
            'benzoato': 'benzoate', 'salicilato': 'salicylate', 'sulfuro': 'sulfide', 'cianuro': 'cyanide', 'isotiocianato': 'isothiocyanate',
            'borato': 'borate', 'perborato': 'perborate', 'clorato': 'chlorate', 'tioglicolato': 'thioglycolate', 'glicinato': 'glycinate',
            'hidroximetilglicinato': 'hydroxymethylglycinate', 'piritiona': 'pyrithione', 'clorhidrato': 'hydrochloride', 'diclorhidrato': 'dihydrochloride',
            'sacarinato': 'saccharinate', 'formiato': 'formate', 'estearato': 'stearate', 'citrato': 'citrate', 'gluconato': 'gluconate',
            'digluconato': 'digluconate', 'monofluorofosfato': 'monofluorophosphate', 'fluorosilicato': 'fluorosilicate', 'hexafluorosilicato': 'hexafluorosilicate'}
ES_CATION = {'sodio': 'sodium', 'potasio': 'potassium', 'calcio': 'calcium', 'magnesio': 'magnesium', 'amonio': 'ammonium', 'zinc': 'zinc',
             'cinc': 'zinc', 'aluminio': 'aluminum', 'litio': 'lithium', 'plata': 'silver', 'bario': 'barium', 'estroncio': 'strontium', 'estano': 'stannous',
             'metilo': 'methyl', 'etilo': 'ethyl', 'dietilo': 'diethyl', 'dimetilo': 'dimethyl', 'alilo': 'allyl', 'bencilo': 'benzyl', 'vinilo': 'vinyl',
             'bencetonio': 'benzethonium', 'benzalconio': 'benzalkonium', 'carbono': 'carbon', 'zirconio': 'zirconium'}
ES_WORD = {'acido': 'acid', 'alcohol': 'alcohol', 'aceite': 'oil', 'eter': 'ether', 'urea': 'urea', 'cuaternio': 'quaternium', 'esencial': 'essential',
           'vitamina': 'vitamin', 'hidroquinona': 'hydroquinone', 'monobencil': 'monobenzyl', 'monoetil': 'monoethyl', 'monometil': 'monomethyl',
           'etilenglicol': 'ethylene glycol', 'de': 'of', 'y': 'and', 'o': 'or'}
ES_COLOR = {'anaranjado o naranja': 'orange', 'rojo': 'red', 'amarillo': 'yellow', 'azul': 'blue', 'verde': 'green', 'negro': 'black', 'anaranjado': 'orange',
            'naranja': 'orange', 'violeta': 'violet', 'cafe': 'brown', 'marron': 'brown', 'blanco': 'white', 'pigmento': 'pigment', 'acido': 'acid',
            'basico': 'basic', 'disperso': 'disperse', 'solvente': 'solvent', 'alimentos': 'food', 'directo': 'direct', 'tina': 'vat', 'mordiente': 'mordant'}
ES_KIND = {'acid', 'basic', 'disperse', 'solvent', 'food', 'direct', 'vat', 'mordant'}
# 철자 규칙: 앞에서부터 하나씩, 지금까지 만든 후보마다 '바꾼 것'을 더함(안 바꾼 것도 남음)
ES_SPELL = [(r'(?<![a-z])metil', 'methyl'), (r'(?<=[a-z])metil', 'methyl'), (r'etil', 'ethyl'), (r'fenil', 'phenyl'), (r'propil', 'propyl'),
            (r'butil', 'butyl'), (r'hexil', 'hexyl'), (r'f', 'ph'), (r'cl', 'chl'), (r'(?<=[a-z])c(?=[ei])', 'z'), (r'y(?=[aeiou])', 'i'),
            (r'ti(?=[aeiou])', 'thi'), (r'^t(?=[iy]m)', 'th'), (r'cr', 'chr'), (r'et', 'eth'), (r'pir', 'pyr'), (r'gal', 'gall'), (r'col\b', 'chol'),
            (r'met', 'meth'), (r'zol\b', 'zole'), (r'amida\b', 'amide'), (r'(?<=[^aeiou ])i(?=[^aeiou ])', 'y'), (r'ilo\b', 'yl'), (r'il\b', 'yl'),
            (r'il(?=[^aeiou])', 'yl'), (r'ina\b', 'ine'), (r'ina\b', 'in'), (r'ona\b', 'one'), (r'eno\b', 'ene'), (r'ano\b', 'ane'), (r'ato\b', 'ate'),
            (r'ido\b', 'ide'), (r'ida\b', 'ide'), (r'uro\b', 'ide'), (r'osa\b', 'ose'), (r'idro', 'ydro'), (r'hidr', 'hydr'), (r'oxi', 'oxy'),
            (r'ico\b', 'ic'), (r'icil', 'icyl'), (r'cumarin', 'coumarin'), (r'tetralina', 'tetralin'), (r'aldehido', 'aldehyde'), (r'eter', 'ether'), (r'cian', 'cyan'), (r'yod', 'iod')]
ES_GROUP = re.compile(r'\by sus?\b|\bsales\b|\bcompuestos\b|\besteres\b|\bderivados\b|\bsus\b|^\S+(?:atos|itos|uros|aminas|inas)\b')
def es_strip(s): return ''.join(c for c in unicodedata.normalize('NFD', clean(s)) if unicodedata.category(c) != 'Mn').lower()
def es_forms(t):
    """스페인어 이름 하나 → 어순·낱말을 바꾼 형태들(철자 규칙 전)"""
    out = set()
    for t in {t, *re.findall(r'\(([^()]*)\)', t), re.sub(r'\([^()]*\)', ' ', t)}:
        t = re.sub(r'\s+', ' ', t).strip()
        if not t: continue
        out.add(t)
        m = re.fullmatch(r'acido (.+?)ico', t)
        if m: out.add(m.group(1) + 'ic acid')
        m = re.fullmatch(r'alcohol (.+?)ico', t)
        if m: out |= {m.group(1) + 'yl alcohol', m.group(1) + ' alcohol'}
        m = re.fullmatch(r'(\S+) de (\S+)', t)
        if m:
            a, b = m.groups(); A, B = ES_ANION.get(a, a), ES_CATION.get(b, b)
            out |= {f'{B} {A}', f'{A} {B}', f'{b} {A}', f'{B} {a}'}
        m = re.fullmatch(r'(\S+) (\S+) de (\S+)', t)
        if m: out.add(f'{ES_CATION.get(m.group(3), m.group(3))} {m.group(1)} {ES_ANION.get(m.group(2), m.group(2))}')
        w = t
        for a, b in ES_COLOR.items(): w = re.sub(r'\b' + a + r'\b', b, w)
        ws = re.sub(r'\bno\.?\s*', '', w).split()
        if len(ws) >= 3 and ws[1] in ES_KIND: ws = [ws[1], ws[0]] + ws[2:]
        if w != t: out.add(' '.join(ws))
        out.add(' '.join(ES_WORD.get(x, ES_ANION.get(x, ES_CATION.get(x, x))) for x in t.split()))
    return out
def es_keys(name):
    """원문 일반명 → INCI 비교 키(영숫자 소문자) 후보들. 묶음 이름이면 빈 집합"""
    s = re.sub(r',?\s*cuando se emplee.*$', '', re.sub(r'\s+y sus lacas\s*$', '', es_strip(name))).strip(' .,;')   # 색소 '…와 그 레이크'·염모제 용도 문구는 이름이 아님
    if not s or ES_GROUP.search(s): return set()
    keys = set()
    for f in es_forms(s):
        vs = {f}
        for rx, rp in ES_SPELL:
            vs |= {re.sub(rx, rp, v) for v in vs}
            if len(vs) > 30000: break
        keys |= {re.sub(r'[^a-z0-9]', '', v) for v in vs}
    return keys
ES_IDX = collections.defaultdict(set)   # INCI·영문 별칭(영숫자 소문자) → 성분 ID
for r in I:
    for n in [r['inci_name']] + pg_arr(r['aliases']):
        if n and n.isascii(): ES_IDX[re.sub(r'[^a-z0-9]', '', n.lower())].add(r['ingredient_id'])
def match_es(name):
    ids = set().union(*[ES_IDX.get(k, set()) for k in es_keys(name)]) if name else set()
    return next(iter(ids)) if len(ids) == 1 else None
N_ES = collections.Counter()
# 2026-12-21 (1d0a6ea 독립 검토): 규칙 변환이 못 잇는 단일 물질 일반명 48행 — 성분 사전에 같은 INCI가 하나뿐임을 검토에서 원문과 대조함
#   (철자 규칙을 더 넓히면 다른 성분과 틀리게 맞을 위험이 커서 이름표로). 원문 일반명(raw_name) → INCI
#   'Pigmento Blanco No. 19 Caolín'(색소 176, CI 77004)은 CI 번호로 벤토나이트에 붙었던 것 → 공통명대로 카올린
MX_INCI_FIX = {
    # 2026-12-22 (4360e76 6차 재검토): 단일 물질인데 철자 변환이 못 잇던 MX 행 — 다른 관할 같은 물질 행과 같은 성분, 원문과 대조
    'Cloruro de plata en dióxido de titanio': 'SILVER CHLORIDE',   # EU·UK·ASEAN V 52 'Silver chloride deposited on titanium dioxide'
    '2,5-Diamino tolueno': 'TOLUENE-2,5-DIAMINE', 'Acido picrámico 2-Amino-4,6-dinitrofenol': 'PICRAMIC ACID',
    'Anaranjado o naranja alimentos 5': 'BETA-CAROTENE',   # CI 40800, 동의어 'Beta caroteno'
    'Timol 5-Metil-2-(1-metiletil) fenol': 'THYMOL', 'Café o marrón natural 10 Caramelo': 'CARAMEL',
    'Estearato de alumino': 'ALUMINUM STEARATE',   # 원문 오타 'alumino'
    '6-Hidroxiindol': '6-HYDROXYINDOLE', 'Pigmento verde 24 Ultramarinos': 'ULTRAMARINES', 'Antocianos': 'ANTHOCYANINS',
    'Negro carbón': 'CARBON BLACK', 'Oxido ferroso': 'FERROUS OXIDE', 'HC Azul 15': 'HC BLUE NO. 15', 'Azul HC 16': 'HC BLUE NO.16',   # CI 77266·77489, HC 번호 표기 차이
    '2-Nitro-5-gliceril metil anilina': '2-NITRO-5-GLYCERYL METHYLANILINE',
    # 2026-12-21 (047cb02 재검토): 'y sus sales' 본체가 철자 변환으로 안 찾아지던 7행(다른 관할의 같은 물질 행은 모두 이 성분에 연결)
    'p-Fenilendiamina y sus sales': 'P-PHENYLENEDIAMINE', '2-Nitro-p-fenilendiamina y sus sales': '2-NITRO-P-PHENYLENEDIAMINE',
    'HC Azul No. 12 y su clorhidrato': 'HC BLUE NO. 12', 'HC Rojo No. 10 y sus sales': 'HC RED NO.10', 'HC Rojo No. 11 y sus sales': 'HC RED NO.11',
    'm-Fenilendiamina y sus sales': 'M-PHENYLENEDIAMINE', '2-Amino fenol y sus sales (o-Aminofenol)': 'O-AMINOPHENOL',
    # (047cb02 재검토 전수) 'y su(s) …' 미연결 MX 행 중 사전에 성분이 하나만 있는 것 — EU·UK·ASEAN 같은 물질 행과 같은 성분
    #   (본체 INCI가 사전에 없고 이름에 적힌 염만 있으면 그 염: EU·UK III 245·246·239와 같게)
    'Acido p-hidroxibenzoico y sus sales y sus ésteres': '4-HYDROXYBENZOIC ACID',
    '2-Aminometil-p-aminofenol y sus sales': '2-AMINOMETHYL-P-AMINOPHENOL HCL',   # EU·UK·ASEAN II 1230과 같게(사전에는 HCl 염만)
    '2-Amino-4-hidroxietil-aminoanisol y su sulfato': '2-AMINO-4-HYDROXYETHYLAMINOANISOLE SULFATE',
    'Hidroxietil-3,4-metilendioxianilina y su clorhidrato': 'HYDROXYETHYL-3,4-METHYLENEDIOXYANILINE HCL',
    'Hidroxipropil bis- [N-hidroxietil-p-fenilendiamina] y su tetraclorhidrato': 'HYDROXYPROPYL BIS(N-HYDROXYETHYL-P-PHENYLENEDIAMINE) HCL',
    'Clorhidrato de p-fenilendiamina': 'P-PHENYLENEDIAMINE HCL', '2-Cloro-p-fenilendiamina': '2-CHLORO-P-PHENYLENEDIAMINE',
    'Sulfato de 2-cloro-p-fenilendiamina': '2-CHLORO-P-PHENYLENEDIAMINE SULFATE', 'N-Fenil-p-fenilendiamina': 'N-PHENYL-P-PHENYLENEDIAMINE',
    'Clorhidrato de N-fenil-p-fenilendiamina': 'N-PHENYL-P-PHENYLENEDIAMINE HCL', '1-Naftol': '1-NAPHTHOL', '1,5-Naftalenodiol': '1,5-NAPHTHALENEDIOL',
    'Capsanteína': 'CAPSANTHIN/CAPSORUBIN', '2-Cloro-5-nitro-N-hidroxietil-p-fenilendiamina': '2-CHLORO-5-NITRO-N-HYDROXYETHYL P-PHENYLENEDIAMINE',
    'Sulfato de p-aminofenol': 'P-AMINOPHENOL SULFATE', 'Sulfato de hidroxietil p-fenilendiamina': 'HYDROXYETHYL-P-PHENYLENEDIAMINE SULFATE',
    "Sulfato de N,N'-Bis(2-hidroxietil)-p-fenilendiamina": 'N,N-BIS(2-HYDROXYETHYL)-P-PHENYLENEDIAMINE SULFATE',
    'Sulfato de p-fenilendiamina': 'P-PHENYLENEDIAMINE SULFATE', 'Sulfato de p-metilaminofenol': 'P-METHYLAMINOPHENOL SULFATE',
    'Dióxido de titanio': 'TITANIUM DIOXIDE', 'Etilhexil metoxicina mato': 'ETHYLHEXYL METHOXYCINNAMATE',   # 원문 줄바꿈으로 'metoxicinamato'가 끊김
    '4-Metilbenciliden alcanfor': '4-METHYLBENZYLIDENE CAMPHOR', '3-benciliden alcanfor': '3-BENZYLIDENE CAMPHOR',
    'Antranilato de mentilo': 'MENTHYL ANTHRANILATE', 'Isoamil p-metoxicinamato': 'ISOAMYL P-METHOXYCINNAMATE',
    'Metilen-Bis-benzotriazolil tetrametilbutilfenol (MBBT)': 'METHYLENE BIS-BENZOTRIAZOLYL TETRAMETHYLBUTYLPHENOL',
    'Metosulfato de alcanfor benzalconio': 'CAMPHOR BENZALKONIUM METHOSULFATE', 'Poliacrilamidometil benciliden alcanfor': 'POLYACRYLAMIDOMETHYL BENZYLIDENE CAMPHOR',
    'Salicilato de isopropil bencilo': 'ISOPROPYLBENZYL SALICYLATE', 'Trisiloxano de drometrizola': 'DROMETRIZOLE TRISILOXANE',
    'Dimeticodietilbenzal-malonato': 'POLYSILICONE-15', 'Bornelona o Bormelona': 'BORNELONE',
    'Bisimidasilato': 'DISODIUM PHENYL DIBENZIMIDAZOLE TETRASULFONATE',   # INN bisimidazylate
    '7-Etilbiciclo oxazolidina': '7-ETHYLBICYCLOOXAZOLIDINE', 'Poliaminopropil biguanida': 'POLYAMINOPROPYL BIGUANIDE',
    'Alantoína': 'ALLANTOIN', 'Alcanfor (natural y sintético)': 'CAMPHOR', 'Fenolsulfonato de zinc': 'ZINC PHENOLSULFONATE',
    'Ftalato de dimetilo': 'DIMETHYL PHTHALATE', 'Metanol': 'METHYL ALCOHOL', 'Musk cetona': 'MUSK KETONE', 'Pantenol': 'PANTHENOL',
    'Peróxido de hidrógeno': 'HYDROGEN PEROXIDE', 'Difluoruro de estaño': 'STANNOUS FLUORIDE',
    'Hexafluorosilicato de amonio': 'AMMONIUM FLUOROSILICATE', 'Hexafluorosilicato de dipotasio': 'POTASSIUM FLUOROSILICATE',
    'Hexafluorosilicato de disodio, Fluorosilicato de sodio': 'SODIUM FLUOROSILICATE', 'Hexafluorosilicato de magnesio': 'MAGNESIUM FLUOROSILICATE',
    'Pigmento Blanco No. 19 Caolín': 'KAOLIN',
    # 2026-12-21 (재검토 v13): 규칙 변환으로 못 찾는 단일 물질 일반명
    'Acido undecilénico y sus sales': 'UNDECYLENIC ACID', 'Acido tioglicólico sus sales y ésteres': 'THIOGLYCOLIC ACID',
    'Isopropil m-cresol': 'O-CYMEN-5-OL', 'Acido benciliden alcanfor sulfónico y sus sales': 'BENZYLIDENE CAMPHOR SULFONIC ACID',
    'Acido Fenilbencimidazol sulfónico y sus sales de sodio, potasio y de trietanolamina': 'PHENYLBENZIMIDAZOLE SULFONIC ACID',
    'Acido tereftaliliden dicanfor sulfónico) y sus sales': 'TEREPHTHALYLIDENE DICAMPHOR SULFONIC ACID',
    # MCI/MI 3:1 혼합물(원문 'etilcloro'는 metilcloro 오기, 한도 0.0015%) → 다른 관할처럼 MCI 행 + 혼합물 메모(아래 MIX_RX)
    'Metilisotiazolinona + etilcloroisotiazolinona': 'METHYLCHLOROISOTHIAZOLINONE'}
MX_FIX_USED = set()
_inci_n = collections.Counter(r['inci_name'] for r in I if r['inci_name'])
ING_BY_INCI0 = {r['inci_name']: r['ingredient_id'] for r in I if r['inci_name'] and _inci_n[r['inci_name']] == 1}   # INCI가 성분 하나뿐인 것만

# 2026-12-23: 고시명이 같은 묶음이라 다른 원료로 이어지던 보충 행 (이름: 사유)
#   한국 메칠페닐렌디아민류 행은 '…은 제외'라고 적힌 성분에 이어지던 것을 막음(그 성분은 자기 행이 따로 있음)
NO_LINK = {'콜레칼시페롤/효모폴리펩타이드': '콜레칼시페롤과 다른 원료(사전에 없음)',
           '1-[(2-하이드록시에칠)아미노]-4-(메칠아미노-9,10-안트라센디온 및 그 염류': '이름(디스퍼스블루 3)과 CAS(1220-94-6, 디스퍼스바이올렛 4)가 서로 다름 — 원문 확인 필요',
           '메칠페닐렌디아민류, 그 N-치환 유도체류 및 그 염류(2,6-디하이드록시에칠아미노톨루엔은 제외)': '물질군 · 괄호 안은 제외되는 성분'}
def match(jur, names, cas_text=''):
    """(ID, 방법) — 한글 표준명 → 식약처 고시명 사전 → INCI·별칭·KCIA 표기 → CAS. 후보가 1개일 때만 연결"""
    names = [n for n in names if clean(n)]
    if names and clean(names[0]) in NO_LINK: return None, NO_LINK[clean(names[0])]
    # 'X and its salts', 'X and their esters' 같은 묶음 표현은 앞부분 X로도 찾아봄
    names = names + [b for b in (re.sub(r'\s+(and|or)\s+(its|their)\b.*$', '', clean(n), flags=re.I) for n in names) if b and b not in names]
    for n in names:
        if clean(n) in by_ko: return by_ko[clean(n)], '표준명'
    for n in names:   # 2026-12-18: 원문 한글명에 깨진 글자(사설영역 '( )' 등)가 붙은 경우 — 그 글자·공백만 빼고 표준명과 정확히 같을 때만
        ids = ko_skey.get(pua_key(n))
        if ids and len(ids) == 1: return next(iter(ids)), '표준명(기호 무시)'
    why = []   # 후보가 여럿이면 다음 방법으로 계속 찾고, 끝까지 못 찾으면 사유를 남김
    # 2026-12-21 (처음부터 독립 검토): 영문 이름이 성분 1개의 INCI와 정확히 같으면 식약처 고시명 사전보다 먼저 —
    #   식약처가 EU 고시명 'Pelargonium graveolens oil'을 꽃오일(FLOWER OIL)에 대응시켜, INCI가 같은 PELARGONIUM GRAVEOLENS OIL이
    #   있는데도 EU 364 구성원 'Pelargonium Graveolens Oil'이 꽃오일에 연결됐음
    for n in names:
        ids = by_inci_exact.get(nkey(n)) if n.isascii() and nkey(n) else None
        if ids and len(ids) == 1: return next(iter(ids)), 'INCI 정확히 같음'
    for n in names:
        ids = notice2ids.get((jur, skey(n))) or (notice2ids_any.get(skey(n)) if jur in ('UK',) else None)
        if ids and len(ids) == 1: return next(iter(ids)), '식약처 고시명'
        if ids: why.append(f'식약처 고시명 후보 {len(ids)}개(묶음 성분)')
    for n in names:   # 2026-12-22: 통째 괄호 이름 '(Solvent Red 72)'은 키가 빈칸 → 빈 키끼리 엉뚱하게 일치하지 않게 건너뜀
        ids = by_name.get(nkey(n)) if nkey(n) else None
        if ids and len(ids) == 1: return next(iter(ids)), '이름'
        if ids: why.append(f'이름 후보 {len(ids)}개')
    for n in names:   # 고시명을 ';'로 쪼갠 조각 (이름 일치보다 뒤)
        ids = notice2part.get((jur, skey(n))) or (notice2part_any.get(skey(n)) if jur in ('UK',) else None)
        if ids and len(ids) == 1: return next(iter(ids)), '식약처 고시명(조각)'
        if ids: why.append(f'식약처 고시명 조각 후보 {len(ids)}개(묶음 성분)')
    for n in names:
        ids = by_inci_h.get(hkey(n)) if n.isascii() and hkey(n) else None
        if ids and len(ids) == 1: return next(iter(ids)), 'INCI(하이픈·공백 무시)'
    ids = set().union(*[by_cas.get(c, set()) for c in cas_list(cas_text)])
    if len(ids) == 1 and part_mismatch(next(iter(ids)), names): return None, 'CAS 일치지만 식물 부위 다름'
    if len(ids) == 1:
        for head, bad, to_ko, why_block in CAS_LINK_BLOCK:
            if next(iter(ids)) == bad and names and clean(names[0]).startswith(head):
                return (by_ko[to_ko], f'수동({why_block})') if to_ko else (None, why[0] if why else f'CAS 연결 안 함: {why_block}')
        return next(iter(ids)), 'CAS'
    if ids: why.append(f'CAS 후보 {len(ids)}개')
    # 2026-12-21 (처음부터 독립 검토): 위 방법을 다 써도 못 찾은 영문 이름만 — 기호·공백을 모두 빼고 영국식 철자를 바꾼 키가
    #   성분 1개의 INCI·영문 별칭과 정확히 같을 때 연결. PDF 줄바꿈 하이픈('cetrimonium chlor-ide'), 영국식 철자('Zinc Sulphate'),
    #   '/' 빠짐('Twig Leaf' = TWIG/LEAF)·'/ ' 공백, KR 화학물질명 띄어쓰기 빠짐('Hydrogenated peanutoil')으로 빈칸이던 19행
    hit = set().union(*[by_tight.get(tkey(n), set()) for n in names if n.isascii() and tkey(n)]) if names else set()
    if len(hit) == 1: return next(iter(hit)), '이름(기호·철자 무시)'
    return None, (why[0] if why else '일치 없음')

# ── 2. 원문 표 읽기: 파일마다 열 이름을 설계 열로 통일 ──
rows, excluded = [], []
# 2026-12-18: 아세안 'Entry deleted'·'Entry intentionally left blank'도 삭제 번호
DEL = re.compile(r'moved or deleted|intentionally blank|intentionally left blank|left intentionally blank|^(entry )?deleted$|^\(?삭제\)?$|<삭제>', re.I)
# 2026-12-18: PDF 줄바꿈으로 하이픈 뒤에 들어간 공백 제거('6-Methyl- coumarin' → '6-Methyl-coumarin')
#   'Methyl- and Ethyl-esters'처럼 뒤가 and/or인 것은 원문 표현이라 그대로
def dehyph(s):
    return re.sub(r'(?<=[A-Za-z0-9\)\]])- +(?!(?:and|or|und|y|e|o)\b)(?=[A-Za-z0-9(\[])', '-', clean(s))
def num_pct(text, per100g=False):
    """숫자 1개만 있을 때만 % 값 (예: '0.6%', '2,5 %', '3,00'). 여러 값·조건이 섞이면 None"""
    t = clean(text).strip('\u2019\u2018\'" ')   # 2026-12-21: 끝에 붙은 따옴표('0.001 %’', ASEAN III 337) 때문에 한도가 빈칸이던 것
    if not t: return None
    m = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*(%|g)?', t)
    if not m: return None
    if m.group(2) == 'g' and not per100g: return None
    v = float(m.group(1).replace(',', '.'))
    return v if 0 <= v <= 100 else None
def cond(**kw):
    return ' | '.join(f'{k}: {clean(v)}' for k, v in kw.items() if clean(v))
def add(jur, list_type, raw_name, ref_no, src, names=(), cas='', max_pct=None, scope='', conditions='', file='', match_names=None,
        dedup_names=None, dedup_cas=None):
    status = {'prohibited': 'prohibited', 'restricted': 'restricted'}.get(list_type, 'allowed_list')
    rows.append({'jurisdiction_code': jur, 'raw_name': clean(raw_name), 'list_type': list_type, 'status': status,
                 'ref_no': clean(ref_no), 'max_conc_pct': '' if max_pct is None else f'{max_pct:.4f}'.rstrip('0').rstrip('.'),
                 'product_scope': clean(scope), 'conditions': conditions, 'source_id': src,
                 '_names': [raw_name] + list(names), '_cas': cas, '_file': file,
                 '_match': [raw_name] + list(match_names) if match_names is not None else None})
    # 원본을 바로잡은 행은 식약처 보충 중복 판정에 고치기 전 원문 이름·CAS를 씀(보충 행이 중복으로 빠지지 않게)
    if dedup_names: rows[-1]['_dedup_names'] = list(dedup_names)
    if dedup_cas: rows[-1]['_dedup_cas'] = dedup_cas
def fix_text(text, old, new, ref):
    """원본 글자 고침: 원래 글자가 끝에 있으면 끝을, 아니면 한 번만 나오는 자리를 바꿈(못 찾으면 멈춤)"""
    if text.endswith(old): return text[:len(text) - len(old)] + new
    require(text.count(old) == 1, (ref, old, text[-60:]))
    return text.replace(old, new)
def join_memo(*parts):
    """conditions 조각을 ' | '로 잇기(빈 조각은 뺌)"""
    return ' | '.join(x for x in parts if x)
def add_memo(r, memo, front=True):
    """행 conditions 앞(기본)이나 뒤에 메모 붙이기"""
    r['conditions'] = join_memo(memo, r['conditions']) if front else join_memo(r['conditions'], memo)
def cond_ban(r, why):
    """그 조건·용도일 때만 금지 → restricted, conditions 앞 '조건부 금지: …'"""
    r['status'] = 'restricted'; add_memo(r, f'조건부 금지: {why}')
def rename(r, new, memo, dedup_old=True):
    """행 이름을 바로잡음: 원래 표기는 conditions 메모로, 연결용 이름 목록 앞에 새 이름.
    dedup_old=True면 식약처 보충 중복 판정은 고치기 전 이름으로(EU 아래첨자 단계는 2026-12-18부터 새 이름으로 판정해 와서 False)"""
    if dedup_old: r.setdefault('_dedup_names', list(r['_names']))
    add_memo(r, memo, front=False)
    r['_names'] = [new] + r['_names']
    if r.get('_match'): r['_match'] = [new] + r['_match']
    r['raw_name'] = new
def skip(file, ref, name, why): excluded.append({'파일': file, 'ref_no': ref, '원문 성분명': clean(name)[:200], '사유': why})

# 2-1 한국 별표1(금지)·별표2(제한) — 이어지는 줄은 화학물질명이 다르면 따로, 같으면 합침
# 2026-12-18: 원본 CSV에서 PDF 쪽 넘김 때문에 한 항목이 두 행(entry)으로 쪼개진 6곳을 합침
#   이름·화학물질명은 규제원문/mfds_cosmetic_safety_rule_2026-19_full.pdf 원문대로, 사용한도·비고는 두 행을 이어 붙임
KR_SPLIT_FIX = {
    ('kr_annex1_prohibited.csv', '837', '838'): ('Ipecacuanha(Cephaelis ipecacuaha Brot. 및 관련된 종) (뿌리, 가루 및생약제제)', 'IPECAC(Cephaelis ipecacuaha)'),
    ('kr_annex1_prohibited.csv', '1243', '1244'): ('N-[3-하이드록시-2-(2-메칠아크릴로일아미노메톡시)프로폭시메칠]-2-메칠아크릴아마이드, N-[2,3-비스-(2-메칠아크릴로일아미노메톡시)프로폭시메칠-2-메칠아크릴아미드, 메타크릴아마이드 및 2-메칠-N-(2-메칠아크릴로일아미노메톡시메칠)-아크릴아마이드',
                                                   'N-[3-하이드록시-2-(2-메칠아크릴로일아미노메톡시)프로폭시메칠]-2-메칠아크릴아마이드'),
    ('kr_annex2_restricted.csv', '73', '74'): ('아이오도프로피닐부틸카바메이트(아이피비씨)', ''),
    ('kr_annex2_restricted.csv', '248', '249'): ('2-[3-(메칠아미노)-4-니트로페녹시]에탄올 및 그염류', '3-메칠아미노-4-니트로페녹시에탄올'),
    ('kr_annex2_restricted.csv', '263', '264'): ('2-[(4-아미노-2-메칠-5-니트로페닐)아미노]에탄올및 그 염류', '에이치시 자색No. 1'),
    ('kr_annex2_restricted.csv', '453', '454'): ('쿠민(Cuminum cyminum) 열매 오일및 추출물', 'Cumin extract'),
    # 2026-12-18: 같은 쪽 넘김 분할 9곳 추가 — 원문 PDF 같은 쪽에서 확인
    ('kr_annex1_prohibited.csv', '151', '152'): ("N,N'-디메칠-N-하이드록시에칠-3-니트로-p-페닐렌디아민 및 그 염류", "N,N'-디메칠-N-하이드록시에칠-3-니트로-p-페닐렌디아민"),   # p36-37
    ('kr_annex1_prohibited.csv', '606', '607'): ('2-아미노메칠-p-아미노페놀 및 그 염산염', '2-아미노메칠-p-아미노페놀'),   # p59-60
    ('kr_annex1_prohibited.csv', '664', '665'): ('5-(아세틸아미노)-4-하이드록시-3-((2-메칠페닐)아조)-2,7-나프탈렌디설포닉애씨드 및 그 염류',
                                                 '5-(아세틸아미노)-4-하이드록시-3-((2-메칠페닐)아조)-2,7-나프탈렌디설포닉애씨드'),   # p62-63
    ('kr_annex1_prohibited.csv', '691', '692'): ('2-(4-알릴-2-메톡시페녹시)-N,N-디에칠아세트아미드 및 그 염류', '2-(4-알릴-2-메톡시페녹시)-N,N-디에칠아세트아미드'),   # p63-64
    ('kr_annex1_prohibited.csv', '976', '977'): ('과산화물가가 10mmol/L을 초과하는 테르펜 알코올류의 아세테이트', '테르펜 알코올 아세테이트'),   # p75-76
    ('kr_annex1_prohibited.csv', '1048', '1049'): ('3,4,5-트리메톡시펜에칠아민 및 그 염류', '3,4,5-트리메톡시펜에칠아민'),   # p78-79
    ('kr_annex2_restricted.csv', '102', '103'): ('쿼터늄-15(메텐아민 3-클로로알릴클로라이드)', '쿼터늄-15'),   # p101-102
    ('kr_annex2_restricted.csv', '221', '222'): ('히드록시벤조모르포린', '', {'사용한도': '산화염모제에 1.0 %', '비고': '기타 제품에는 사용금지'}),   # p111-112
    ('kr_annex2_restricted.csv', '331', '332'): ('무기설파이트 및 하이드로젠설파이트류', '소듐설파이트',
                                                {'사용한도': '산화염모제에서 유리SO2로 0.67%', '비고': '기타 제품에는 사용금지'}),   # p123-124
}
def kr_fix_split(fn, R):
    skip_ids = set()
    by_id = {r['row_id']: r for r in R}
    for (f, a, b), (name, chem, *fix) in KR_SPLIT_FIX.items():
        if f != fn: continue
        require(by_id[a]['row_type'] == 'entry' and by_id[b]['row_type'] == 'entry', (fn, a, b))
        ra, rb = by_id[a], by_id[b]
        ra.update({'원료명': name, '화학물질명': chem, 'cas_no': ' '.join(x for x in (ra['cas_no'], rb['cas_no']) if clean(x) not in ('', '-')) or ra['cas_no'],
                   'pdf_page': f"{ra['pdf_page']}-{rb['pdf_page']}"})
        for k in ('사용한도', '비고'):
            if k in ra: ra[k] = ' '.join(x for x in (clean(ra[k]), clean(rb[k])) if x)
        if fix: ra.update(fix[0])   # 두 쪽에 걸쳐 잘린 문장은 원문 PDF 그대로
        for r in R:                 # 뒤 행에 딸린 이어지는 줄도 같은 값(잘린 조각)이면 고친 값으로
            if fix and r['row_type'] == 'continuation' and r['원료명'] == rb['원료명']:
                r.update({'원료명': name, **fix[0]})
            elif r['row_type'] == 'continuation' and r['원료명'] == rb['원료명']: r['원료명'] = name
        skip_ids.add(b)
    # 2026-12-21: 이어지는 줄(continuation)의 화학물질명이 쪽 넘김으로 두 줄로 쪼개진 곳 → 한 줄로(CAS도 이어 붙임)
    #   전에는 잘린 이름 'N-페닐-p-페'·'닐렌디아민 하이드로클로라이드' 2행이 같은 성분에 중복 연결됐음
    for (f, a, b), chem in KR_CONT_FIX.items():
        if f != fn: continue
        require(by_id[a]['row_type'] == by_id[b]['row_type'] == 'continuation' and by_id[a]['원료명'] == by_id[b]['원료명'], (fn, a, b))
        ra, rb = by_id[a], by_id[b]
        ra.update({'화학물질명': chem, 'cas_no': f"{clean(ra['cas_no']).rstrip(' /')} / {clean(rb['cas_no'])}",
                   'pdf_page': f"{ra['pdf_page']}-{rb['pdf_page']}"})
        skip_ids.add(b)
    # 2026-12-21: PDF 아래첨자가 깨진 사용한도 — 'SO₂로 0.2%'의 '2'가 '0.2' 앞에 붙어 '20.2%'로 읽혔음(p94 무기설파이트 9행)
    #   → 원문 PDF 표기 '유리SO2로 0.2%'로. 고친 행 수가 다르면 멈춤(원본이 바뀌면 다시 확인)
    for bad, good, n in KR_LIMIT_FIX.get(fn, ()):
        hit = [r for r in R if clean(r.get('사용한도', '')) == bad]
        require(len(hit) == n, (fn, '사용한도 고침 행 수', bad, len(hit), n))
        for r in hit: r['사용한도'] = good
    return [r for r in R if r['row_id'] not in skip_ids]
KR_LIMIT_FIX = {'kr_annex2_restricted.csv': [('유리 SO 로20.2%', '유리SO2로 0.2%', 9)]}
KR_CONT_FIX = {('kr_annex2_restricted.csv', '204', '205'): 'N-페닐-p-페닐렌디아민 하이드로클로라이드'}   # p110-111

# 2026-12-18: PDF 추출로 한 글자씩 띄어진 구간('1 , 3 , 5 - 트 리 스 ( 3 - …')을 붙임
#   한 글자 토큰이 5개 이상 이어진 구간만 대상('로다민 B 및 그 염류'처럼 짧은 한 글자 낱말 연속은 그대로)
def kr_despace(v):
    t = v.split(' ')
    if len(t) < 4: return v
    single = [len(x) == 1 for x in t]
    run = [False] * len(t)
    i = 0
    while i < len(t):
        j = i
        while j < len(t) and single[j]: j += 1
        if j - i >= 5:
            for k in range(i, j): run[k] = True
        i = max(j, i + 1)
    out = t[0]
    for k in range(1, len(t)):
        out += ('' if (run[k] or run[k - 1]) else ' ') + t[k]
    return out
KR_BOX = {   # 원문 이름 앞부분 → (되살린 이름, 하위 물질(하위 칸이 빈 경우만), 식약처 보충 표기)
    '건강틴크 ┐': ('건강틴크, 칸타리스틴크, 고추틴크의 합계량', ['건강틴크', '칸타리스틴크', '고추틴크'], ['건강틴크, 칸타리스틴크, 고추틴크의 합계량']),
    '감광소감광소101호': ('감광소 101호(플라토닌), 감광소 201호(쿼터늄-73), 감광소 301호(쿼터늄-51), 감광소 401호(쿼터늄-45), 기타의 감광소의 합계량', [],
                    ['감광소 감광소 101호(플라토닌), 감광소 201호(쿼터늄-73), 감광소 301호(쿼터늄-51), 401호(쿼터늄-45), 기타의 감광소의 합계량'])}
KR_NOTICE_WHOLE = {'과산화물가가 10mmol/L을 초과하는Cupressus sempervirens 잎의 오일및 추출물'}   # 위 설명(2026-12-21)
KR_NOTICE_WHOLE_USED = set()
for fn, lt_default in (('kr_annex1_prohibited.csv', 'prohibited'), ('kr_annex2_restricted.csv', None)):
    R = kr_fix_split(fn, rd(os.path.join(REG, fn))); groups = []
    for r in R:
        if r['row_type'] == 'entry' or not groups: groups.append([r])
        else: groups[-1].append(r)
    for gi, g in enumerate(groups, 1):
        head = g[0]; name = kr_despace(clean(head['원료명']))
        # 2026-12-18: 별표1 이름 끝 각주 '1)' 떼기 — 괄호가 하나 남는 경우만(예: '(비타민 K1)'은 그대로)
        #   뜻은 별표1 유의사항 2 "1)표시는 [별표 2] 염모제 성분에서 정한 기준에 적합한 경우는 제외한다" → 단서 칸에 남김
        note1 = ''
        if fn == 'kr_annex1_prohibited.csv' and name.endswith('1)') and name.count('(') < name.count(')'):
            name = name[:-2].rstrip(); note1 = '[별표 2] 염모제 성분에서 정한 기준에 적합한 경우는 제외(원문 각주 1), 별표1 유의사항 2)'
        if not name or DEL.search(name): skip(fn, '', name, '원료명 없음·삭제 항목'); continue
        sec = clean(head.get('section', ''))
        lt = lt_default or {'보존제': 'preservative', '자외선 차단성분': 'uv_filter'}.get(sec, 'restricted')
        subs = list(dict.fromkeys(clean(x['화학물질명']) for x in g if clean(x['화학물질명'])))
        # 2026-12-20: PDF 119쪽 '합계량' 묶음 괄호(┐┃┘)가 이름에 섞임 → 원문 뜻대로 이름을 되살리고,
        #   하위 물질 칸이 빈 틴크 묶음은 물질별 행으로 나눔(사용한도는 세 성분 합계). 식약처 보충 표기도 이름에 넣어 중복 보충 안 함
        mfds_alias = []
        if '┐' in name:
            fixed = next((v for k, v in KR_BOX.items() if name.startswith(k)), None)
            require(fixed, f'KR 묶음 괄호 이름 정의 없음: {name}')
            name, extra_subs, mfds_alias = fixed
            if extra_subs and not subs: subs = extra_subs; g = [dict(head, 화학물질명=s) for s in subs]
        parts = [(s, [x for x in g if clean(x['화학물질명']) == s]) for s in subs] if len(subs) > 1 else [(None, g)]
        # 2026-12-21 (처음부터 독립 검토): 원문 물질명 칸이 종 이름만 적은 'oil'·'extract'라 부위(잎)를 잃는 항목
        #   → 하위 물질로 나누지 않고 항목 이름 하나로 두어, 식약처가 이 고시명에 대응시킨 잎 성분들로 나눔(아래 notice_members)
        #   전에는 'Cupressussempervirens oil'이 CAS 8013-86-3으로 가지/잎오일(ING09119)에 붙고, 'extract'는 미연결이었음
        whole = fn == 'kr_annex1_prohibited.csv' and name in KR_NOTICE_WHOLE
        if whole: KR_NOTICE_WHOLE_USED.add(name); parts = [(None, g)]
        # 2026-12-18: 묶음 첫 행의 사용한도·비고가 쪽 넘김으로 잘린 경우가 있음 → 묶음 안 값을 이어 완성
        #   뒤 값이 앞 값으로 시작하면 더 긴 값, 아니면 뒤에 이어 붙임(예: '…으로서' + '2.0 %')
        def fold(col):
            acc = ''
            for v in dict.fromkeys(clean(x.get(col, '')) for x in g):
                if not v or acc.startswith(v) or acc.endswith(v): continue
                acc = v if v.startswith(acc) else acc + v
            return acc
        limit, note = fold('사용한도'), fold('비고')
        for k, (sub, xs) in enumerate(parts, 1):
            # 2026-12-18: 하위 물질 행은 자기 이름으로만 연결(묶음 전체 이름을 넘기면 다른 하위 물질 ID에 붙음)
            add('KR', lt, sub or name, '', SRC['원문'],
                names=[name] + subs + mfds_alias, match_names=[sub] if sub else ([name] if whole else None),
                cas='' if whole else ' '.join(x['cas_no'] for x in xs), max_pct=num_pct(limit),
                # 2026-12-18: 각주 1) 금지 행은 염모제 기준에 맞으면 허용 → 범위 칸에 구조화(별표2 제한 행과 모순처럼 보이지 않게)
                scope='염모제 외(별표2 염모제 기준에 맞는 염모제는 제외)' if note1 else '',
                conditions=cond(원료명=name if sub else '', 구분=sec, 사용한도=limit + (' (묶음 성분 합계)' if mfds_alias and limit else ''), 비고=note, 단서=note1, PDF쪽=head['pdf_page']), file=fn)

require(KR_NOTICE_WHOLE_USED == KR_NOTICE_WHOLE, ('KR 항목 이름이 원본에서 안 찾아짐', KR_NOTICE_WHOLE - KR_NOTICE_WHOLE_USED))

# 2-2 EU 부속서 II~VI (팀 기존표) · 영국 부속서 II~VI — 같은 구조
SEE_ONLY = re.compile(r'See \d+[a-z]?')
EU_FILES = [('eu_annex_II_prohibited.csv', 'prohibited'), ('eu_annex_III_restricted.csv', 'restricted'), ('eu_annex_IV_colorants.csv', 'colorant'),
            ('eu_annex_V_preservatives.csv', 'preservative'), ('eu_annex_VI_uv_filters.csv', 'uv_filter')]
# 2026-12-18: EU 통합본 각주 번호 '(17 )'·'Benzyl alcohol (7)'는 이름이 아님 → 떼고 conditions '원문각주'
#   (띄어 쓴 괄호 안 숫자 1~2자리만. 'pyrano(3,2-c)'·'Article 1(4)' 같은 화학명·조문 표기는 그대로), 줄바꿈 하이픈 공백 제거
#   III 286은 PDF 아래첨자·자간이 깨진 이름 → 원문대로
EU_FIX = {('eu_annex_III_restricted.csv', '286'): 'C16-alkyltrimethylammonium chloride; C18-alkyltrimethylammonium chloride',
          # 2026-12-21: PDF 추출로 깨진 EU II 이름 — 값이 (이름, 원문각주)면 각주도 남김
          #   1383: 'Tagetes erecta flower extract ( 7 ) 8 Tagetes erecta flower oil ( )' = 두 물질 + 각주 7·8(영국 1383은 두 행으로 나뉨)
          #   307: '… -NH groups) and their salts 2' = '-NH2'의 아래첨자 2가 끝으로 밀림(식약처 고시원문명 '-NH2 groups'와 같음)
          # 2026-12-21: III 287 'C -alkyltrimethyl22 ammonium chloride' = 286과 같은 아래첨자 밀림 → C22
          ('eu_annex_III_restricted.csv', '287'): 'C22-alkyltrimethylammonium chloride',
          # 2026-12-21: 각주 번호가 이름 앞·빈 괄호로 흩어진 II 행(영국 같은 번호·ASEAN 표기로 대조)
          ('eu_annex_II_prohibited.csv', '1144'): ('Diaminotoluene, technical product -mixture of [4-methyl-m-phenylenediamine] and [2-methyl-m-phenylenediamine] Methyl-phenylenediamine', '4,5'),
          ('eu_annex_II_prohibited.csv', '1725'): ('Styrene/Acrylates copolymer (nano) [INCI]; Sodium Styrene/Acrylates copolymer (nano) [INCI]', '11'),
          ('eu_annex_II_prohibited.csv', '1726'): ('Copper (nano) [INCI], Colloidal Copper (nano) [INCI]', '11'),
          ('eu_annex_II_prohibited.csv', '1730'): ("3-(4'-methylbenzylidene)-camphor; [INCI: 4-Methylbenzylidene Camphor]", '12'),
          ('eu_annex_II_prohibited.csv', '1383'): ('Tagetes erecta flower extract; Tagetes erecta flower oil', '7,8'),
          ('eu_annex_II_prohibited.csv', '307'): ('Sulphonamides (sulphanilamide and its derivatives obtained by substitution of one or more H-atoms of the -NH2 groups) and their salts', '')}
# 2026-12-20: 같은 행 INCI 칸도 PDF 추출로 글자가 흩어짐('S te ar t r i m o n i um ch lo r i d e') → 같은 행 최대농도 칸의 표기대로
EU_INCI_FIX = {('eu_annex_III_restricted.csv', '286'): 'Cetrimonium chloride; Steartrimonium chloride',
               ('eu_annex_III_restricted.csv', '287'): 'Behentrimonium chloride'}   # 2026-12-21: INCI 칸 'Behentrimonium chloride (19 )' 각주도 원문각주로   # 끝 각주 '(19)'는 원문각주로(아래 more)
# 2026-12-21: III 271 'Mixture of (1), (2) & (3) …: (1) … (2) …'의 (1)~(3)은 혼합물 구성 라벨이지 각주가 아님 → 그대로
EU_KEEP_NUM = {('eu_annex_III_restricted.csv', '271')}
def eu_name(v, fn, ref):
    if (fn, ref) in EU_KEEP_NUM: return dehyph(v), ''
    if (fn, ref) in EU_FIX:
        v = EU_FIX[(fn, ref)]
        return (v, '') if isinstance(v, str) else v
    # 2026-12-21: 'resolution AP (69) 2'(II 21)·'Article 1 (4) of Directive'(II 323)처럼 띄어 쓴 조문 표기는 각주가 아님 → 그대로
    notes = []
    def cut(m):
        if re.search(r'(?:\bArticle \d+|\bAP)$', v[:m.start()]): return m.group(0)
        notes.append(m.group(1)); return ''
    # 2026-12-21: 괄호 안 양쪽을 띄운 각주 '( 6 )'·'( 10 )'도 각주(369·1380~1382·1384·1642~1644·1767)
    v = re.sub(r'\s+\(\s?(\d{1,2}) ?\)(?=\s|[;,.]|$)', cut, v)
    # 2026-12-22 (3a84531 처음부터 독립 검토): PDF 추출로 각주 번호가 이름 낱말과 한 괄호에 섞인 III 226·247·309·330·336·361
    #   ('tetrahydrochloride (17 salt )'·'Mentha piperita (40 oil )') → 번호는 원문각주, 낱말은 이름에 되돌림(영국 같은 번호 이름과 같게)
    def cut2(m):
        notes.append(m.group(1)); return m.group(2)
    v = re.sub(r'\((\d{1,2}) ([A-Za-z][^()]*?) \)', cut2, v)
    return dehyph(v), ','.join(dict.fromkeys(notes))   # 같은 각주가 여러 번('( 11 )' ×3)이면 한 번만
# 2026-12-18: EU 팀 기존표에서 여러 항목이 한 행에 뭉친 곳을 항목별로 나눔 — 이름·CAS는 그 EU 행 원문 그대로
#   III 157·124·88: 통합본의 다른 번호(158·160~163·165 / 125·126 / 167·168)가 한 행에 들어감. 번호는 같은 규정 계열인 영국 부속서와 이름·순서·CAS로 대조해 붙임
#   (126은 EU 칸 CAS 8052-14-0, 영국 126 CAS 8006-64-2로 달라 이름·순서로 대조 — CAS는 EU 원문 그대로 둠)
EU3_SPLIT = {
    '157': [('157', 'Alpha-Damascone; cis-Rose ketone-1', '43052-87-5 23726-94-5'), ('163', 'trans-Rose ketone-1', '24720-09-0'),
            ('160', 'Rose ketone-4 (Damascenone)', '23696-85-7'), ('161', 'Rose ketone-3 (delta-Damascone)', '57378-68-4'),
            ('165', 'trans-Rose ketone-3', '71048-82-3'), ('162', 'cis-Rose ketone-2 (cis-beta-Damascone)', '23726-92-3'),
            ('158', 'trans-Rose ketone-2 (trans-beta-Damascone)', '23726-91-2')],
    '124': [('124', 'Turpentine gum (Pinus spp.)', '9005-90-7'), ('125', 'Turpentine oil and rectified oil', '8006-64-2'),
            ('126', 'Turpentine, steam distilled (Pinus spp.)', '8052-14-0')],
    '88': [('88', '(R)-p-mentha-1,8-diene; d-limonene', '5989-27-5'), ('167', '(S)-p-mentha-1,8-diene; l-limonene', '5989-54-8'),
           ('168', '1-methyl-4-prop-1-en-2-yl-cyclohexene; dl-limonene (racemic); Dipentene', '138-86-3 7705-14-8')],
}
#   II: 한 번호에 물질 여러 개를 '[1] [2] …'로 나열한 행 → 같은 번호로 물질별 행. 이름 칸 '[n]' 앞 글자 = n번 물질, CAS 칸 '[n]' 앞 값 = n번 CAS,
#   마지막 표시 뒤 남은 글자는 다음 번호(1397 'Trimethyl borate' = [10]). 이름·CAS 번호가 모두 맞을 때만 나눔
# 2026-12-20: 이름 칸 순서가 PDF 2단 배치로 뒤섞여 자동 나누기가 안 되는 두 번호 → 물질명을 직접 지정
#   1460(니켈 카복실레이트 31종): 같은 번호 영국 원문(uk_annex_II_prohibited.csv)의 '이름 [n]' 줄, 아래첨자 자리 공백만 정리
#   1636(PFNA): 원문 'Perfluorononan-1-oic acid [1] and its sodium [2] and ammonium [3] salts'를 산·나트륨염·암모늄염으로. CAS는 EU 칸 [n]대로
EU2_NAMES = {'1636': {1: 'Perfluorononan-1-oic acid', 2: 'Perfluorononan-1-oic acid, sodium salt', 3: 'Perfluorononan-1-oic acid, ammonium salt'}}
EU2_NAMES['1460'] = {}
UK2_RAW = rd(os.path.join(REG, 'uk_annex_II_prohibited.csv'))   # 2026-12-21: 아래 UK2_PIECES도 이걸 씀(두 번 읽던 것)
for _r in UK2_RAW:
    _m = re.fullmatch(r'(.+?)\s*\[(\d+)\]', clean(_r['substance'])) if _r['ref_no'] == '1460' else None
    if _m: EU2_NAMES['1460'][int(_m.group(2))] = re.sub(r'\s+([),])', r'\1', re.sub(r'O (\d) , O (\d)', r'O\1,O\2', _m.group(1)))
require(sorted(EU2_NAMES['1460']) == list(range(1, 32)), sorted(EU2_NAMES['1460']))
def eu2_split(r):
    def segs(t):
        out, last = {}, 0
        for m in re.finditer(r'\[(\d+)\]', t):
            out[int(m.group(1))] = t[last:m.start()]; last = m.end()
        return out, t[last:]
    names, tail = segs(r['물질명']); cas, _ = segs(r['CAS'])
    if r['번호'] in EU2_NAMES: names, tail = dict(EU2_NAMES[r['번호']]), ''
    if len(cas) < 2: return None
    if clean(tail) and max(names, default=0) + 1 in cas and max(names, default=0) + 1 not in names: names[max(names) + 1] = tail
    if set(names) != set(cas) or set(cas) != set(range(1, len(cas) + 1)): return None
    out = []
    for k in sorted(names):
        n = re.sub(r'\[INCI\]|\(\s*\d{1,2}\s*\)', ' ', names[k])
        n = re.sub(r'^.*\bincluding:\s*', '', clean(n))   # 묶음 제목('Borates, … including:')은 원문묶음에 남김
        n = re.sub(r'\s+,', ',', dehyph(n)).strip(' ,;')
        if not n or re.match(r'(and|or)\b', n): return None   # 'and its sodium [2] and ammonium [3] salts'처럼 이름이 문장 조각이면 나누지 않음
        out.append((r['번호'], n, clean(cas[k]).strip('—-').strip()))
    return out
for fn, lt in EU_FILES:
    for r in rd(os.path.join(REG, '팀_기존표', fn)):
        name = clean(r.get('물질명') or r.get('화학명·INN') or r.get('화학명') or '')
        inci = clean(r.get('INCI(공통 성분명)', '')); ci = clean(r.get('Colour Index 번호·이름', ''))
        inci = EU_INCI_FIX.get((fn, r['번호']), inci)
        raw = name or inci or (f'CI {ci}' if ci else '')
        if not raw or DEL.search(raw): skip(fn, r['번호'], raw, '이름 없음·Moved or deleted'); continue
        if SEE_ONLY.fullmatch(raw): skip(fn, r['번호'], raw, '다른 번호 참조만 있는 행(See n)'); continue   # 2026-12-21: III 202 'See 226'·205 'See 219'
        raw_orig = raw
        raw, fn_notes = eu_name(raw, fn, r['번호'])
        dd = dict(dedup_names=[raw_orig]) if (fn, r['번호']) in EU_FIX else {}
        # 2026-12-21: 최대 농도 칸의 원문 각주 번호('25 % (4 )'·'(5) 10 %')를 떼고 읽음 — 전에는 TiO2·ZnO·KOH 등 한도가 빈칸(영국 같은 번호는 값 있음)
        common = dict(max_pct=num_pct(re.sub(r'\(\s*\d{1,2}\s*\)', ' ', r.get('최대 농도', ''))), scope=r.get('제품 유형·부위', ''), file=fn)
        more = dict(CI=ci, 색=r.get('색', ''), 최대농도=r.get('최대 농도', ''), 기타조건=r.get('기타 조건', ''), 표시문구=r.get('표시 문구·주의', ''),
                    원문각주=','.join(x for x in (fn_notes, '19' if (fn, r['번호']) in EU_INCI_FIX else '') if x), PDF쪽=r['PDF 쪽'])
        parts = EU3_SPLIT.get(r['번호']) if fn == 'eu_annex_III_restricted.csv' else eu2_split(r) if fn == 'eu_annex_II_prohibited.csv' else None
        if parts:
            for ref, sub, cas in parts:
                alts = [x for x in re.split(r'\s*;\s*', sub)] + re.findall(r'\(([^()]*[A-Za-z]{3}[^()]*)\)', sub)   # 'Alpha-Damascone; cis-Rose ketone-1' 각각으로도 찾음
                add('EU', lt, sub, ref, SRC['EU팀'], names=[sub] + alts, cas=cas, **common, **dd,
                    conditions=cond(원문묶음=f"EU 표 {r['번호']}번 한 행: {clean(name)}", 원문INCI=inci, 원문CAS=r['CAS'], **more))
            continue
        # 2026-12-20: 이름 안 '(INCI: Isopropylparaben)'도 연결에 씀(ASEAN과 같은 방식, EU·UK II 1374~1378 파라벤)
        inci_in = re.findall(r'\(INCI:\s*([^)]+)\)', raw)
        add('EU', lt, raw, r['번호'], SRC['EU팀'], names=[inci, name] + inci_in + ([f'CI {ci}'] if ci else []), cas=r['CAS'], **common, **dd,
            conditions=cond(INCI=inci if inci != raw else '', **more))
UK_FILES = [('uk_annex_II_prohibited.csv', 'prohibited'), ('uk_annex_III_restricted.csv', 'restricted'), ('uk_annex_IV_colourants.csv', 'colorant'),
            ('uk_annex_V_preservatives.csv', 'preservative'), ('uk_annex_VI_uv_filters.csv', 'uv_filter')]
# 2026-12-18: 영국 원문 HTML의 윗첨자 각주 글자(<sup>b</sup> 등)가 이름 끝에 붙어 들어옴 → 떼고 conditions에 '각주'로 남김
# 2026-12-21: 영국 이름 글자 고침 사전 둘(UK_GLUED·UK_SUBSCRIPT)을 하나로. 원래 글자 → 바꿀 글자
#   바꿀 글자가 원래 글자의 앞부분이면 남는 글자는 붙어 들어온 윗첨자 각주 글자 → conditions '각주'로(2026-12-18 'saccharinatei'·'uream')
#   아니면 띄어 들어온 아래첨자 화학식(2026-12-21: II 1415·1485, ASEAN 같은 항목 표기대로. EU 같은 번호는 아래 EU 아래첨자 단계가 받아 씀)
# 2026-12-21: 현재 원본에서 같은 각주 글자가 번호마다 다름(III 65 'saccharinatei'·V 54 'saccharinatej', III 100 'uream'·V 23 ') ureaf')
#   → 각각 넣고, 한 번도 안 쓰인 항목이 있으면 05 끝에서 멈춤(원본이 바뀌면 고침이 조용히 건너뛰어지던 것 막음)
#   'Titanium dioxidea'(IV 143)는 이 각주 글자 때문에 영국 색소 TiO2가 성분에 연결되지 않았음
UK_TEXT_FIX = {'saccharinatei': 'saccharinate', 'dichlorophenyl)uream': 'dichlorophenyl)urea',
               'saccharinatej': 'saccharinate', 'dichlorophenyl) ureaf': 'dichlorophenyl) urea', 'Titanium dioxidea': 'Titanium dioxide',
               'Phenoxypropan-2-olh': 'Phenoxypropan-2-ol', 'hydrogen- sulphitese': 'hydrogen- sulphites', 'sulfites and bisulfitesk': 'sulfites and bisulfites',
               '(K 2 Ti 6 O 13 )': '(K2Ti6O13)', 'di-C 6 - 8 -branched alkylesters, C 7 -rich': 'di-C6-8-branched alkylesters, C7-rich'}
UK_TEXT_USED = set()
def uk_name(v, notes):
    v = clean(v)
    for bad, good in UK_TEXT_FIX.items():
        if bad not in v: continue
        UK_TEXT_USED.add(bad)
        if bad.startswith(good): notes.append(bad[len(good):])
        v = fix_text(v, bad, good, 'UK')
    if 'flower extract y Tagetes minuta flower oil z' in v:
        v = v.replace('flower extract y Tagetes', 'flower extract Tagetes'); notes.append('y')
    m = re.search(r'\s([a-z])$', v)
    if m: v = v[:m.start()]; notes.append(m.group(1))
    # 2026-12-18: 이름 중간 각주 글자('cis-Rose ketone-1 q ; …', '… lake r ; (CI …)')도 뗌
    for m in reversed(list(re.finditer(r'\s([a-z])(?=\s;)', v))):
        v = v[:m.start()] + v[m.end():]; notes.append(m.group(1))
    # 2026-12-20: 'Salicylic acid a and its salts'·'… salts i when used …'·'… salts a , with …'·
    #   'Pyrithione sodium (INNM)b'·'96/29/Euratoma laying'도 HTML 윗첨자 각주 글자 → 뗌
    for m in reversed(list(re.finditer(r'\s([a-z])(?=\s(?:and|when)\b)|\s([a-z])\s(?=,)', v))):
        v = v[:m.start()] + v[m.end():]; notes.append(m.group(1) or m.group(2))
    m = re.search(r'(\(INNM?\))([a-z])$', v)
    if m: v = v[:m.start(2)]; notes.append(m.group(2))
    if '/Euratoma ' in v: v = v.replace('/Euratoma ', '/Euratom '); notes.append('a')
    # 2026-12-21: '[4-methyl-m-phenylenediamine]d and […]e Methyl-…'의 대괄호 뒤 윗첨자 각주 글자 d·e
    notes.extend(re.findall(r'(?<=\])([a-z])(?=\s)', v)); v = re.sub(r'(?<=\])[a-z](?=\s)', '', v)
    return v
# 2026-12-18: 원본에서 한 칸의 둘째 줄(ref_raw 빈칸)이 따로 들어와 한도·범위가 빠짐 → 같은 번호 첫 줄 값을 물려받음
#   이름 없는 이어진 줄(추가 CAS·조건 문장)은 첫 줄에 붙임
UK_CARRY = ('product_type_body_parts', 'max_concentration', 'other', 'conditions_warnings')
def uk_fix_cont(R):
    out = []; head = None
    for r in R:
        r = dict(r)
        if r['entry_status'] == 'entry' and clean(r.get('ref_raw', '')): head = r
        elif r['entry_status'] == 'entry' and head is not None and head['ref_no'] == r['ref_no']:
            has_name = any(clean(r.get(c, '')) for c in ('substance', 'chemical_name', 'glossary_name', 'colour_index_or_name'))
            if not has_name:
                for c, v in r.items():
                    if c not in ('ref_no', 'entry_status', 'ref_raw') and clean(v) and clean(v) not in clean(head.get(c, '')):
                        head[c] = (head.get(c, '') + ' ' + v).strip()
                continue
            for c in UK_CARRY:
                if c in r and not clean(r[c]): r[c] = head.get(c, '')
            r['_parent'] = head.get('substance') or head.get('chemical_name') or ''
        out.append(r)
    return out
# 2026-12-23: 영국 부속서 III 286번은 (a)·(b)·(c)가 두 성분에 함께 걸리는데 CSV에는 (b)·(c)가 스테아트리모늄 줄로만 들어옴(uk_annex_III.html로 확인)
#   → 세트리모늄 첫 줄 뒤에 같은 (b)·(c) 줄을 넣음
def uk_fix_286(R):
    head = [r for r in R if r['ref_no'] == '286' and 'Cetrimonium' in r.get('glossary_name', '')]
    if not head: return R
    require(len(head) == 1, '영국 286 세트리모늄 줄 수가 달라짐')
    more = [r for r in R if r['ref_no'] == '286' and r['product_type_body_parts'].startswith(('(b)', '(c)'))]
    require(len(more) == 2, '영국 286 (b)·(c) 줄 수가 달라짐')
    names = ('substance', 'glossary_name', 'cas_no', 'ec_no')
    at = R.index(head[0]) + 1
    return R[:at] + [{**m, **{c: head[0][c] for c in names if c in m}} for m in more] + R[at:]
for fn, lt in UK_FILES:
    for r in uk_fix_cont(uk_fix_286(rd(os.path.join(REG, fn)))):
        notes = []
        name = uk_name(r.get('substance') or r.get('chemical_name') or '', notes)
        gl = uk_name(r.get('glossary_name', ''), notes); ci = clean(r.get('colour_index_or_name', ''))
        mc = clean(r.get('max_concentration', ''))
        for m in re.finditer(r'%\s*([a-z])(?=\s|$)', mc): notes.append(m.group(1))
        mc = re.sub(r'%\s*[a-z](?=\s|$)', '%', mc)   # 최대농도 칸의 각주 글자(예: '25 % c')
        if r.get('_parent'): r['_parent'] = uk_name(r['_parent'], [])
        raw = name or gl or ci
        if r['entry_status'] != 'entry' or not raw or DEL.search(raw):
            skip(fn, r['ref_no'], raw, f"원본 표시 {r['entry_status']}·이름 없음·삭제 항목"); continue
        # 2026-12-21: 영국 법령 본문의 생략 표시 '. . .' 행(모든 칸이 '. . .')과 다른 번호를 가리키기만 하는 'See 226' 행은 규제 행이 아님
        if not re.search(r'[A-Za-z0-9]', raw) or SEE_ONLY.fullmatch(raw):
            skip(fn, r['ref_no'], raw, '생략 표시·다른 번호 참조만 있는 행'); continue
        raw = dehyph(raw)
        #영국 1636은 원문 한 칸이 줄별 조각('and its sodium [2]' 등)으로 들어옴 → 조각 번호 [n]의 EU2_NAMES 이름으로
        #   (2026-12-21: 따로 적던 UK_1636 사전 대신 EU2_NAMES에서 계산)
        m1636 = re.search(r'\[(\d)\]', raw) if fn == 'uk_annex_II_prohibited.csv' and r['ref_no'] == '1636' else None
        new1636 = f"{EU2_NAMES['1636'][int(m1636.group(1))]} [{m1636.group(1)}]" if m1636 else raw
        if new1636 != raw:
            r['_parent'] = 'Perfluorononan-1-oic acid [1] and its sodium [2] and ammonium [3] salts (원문 한 칸을 줄별로 나눈 조각: ' + raw + ')'; raw = new1636
        # 2026-12-21: 색소 번호 칸('15510')은 EU처럼 'CI 15510'으로도 넘김 — 전에는 번호만 넘겨 색소 21·37·67이 EU와 달리 미연결
        add('UK', lt, raw, r['ref_no'], SRC['원문'], names=[gl, name, ci] + ([f'CI {ci}'] if ci.isdigit() else []) + re.findall(r'\(INCI:\s*([^)]+)\)', raw), cas=r['cas_no'],
            max_pct=num_pct(mc), scope=r.get('product_type_body_parts', ''),
            conditions=cond(glossary_name=gl if gl != raw else '', colour_index=ci if ci != raw else '', colour=r.get('colour', ''),
                            max_concentration=mc, other=r.get('other', ''), conditions=r.get('conditions_warnings', ''),
                            같은칸_원문명=r.get('_parent', '') if clean(r.get('_parent', '')) != raw else '',
                            원문각주=','.join(dict.fromkeys(notes))), file=fn)

# 2-3 아세안 부속서 II·III
# 2026-12-18: 이름 칸에 섞인 CAS 번호('… 128-37-0', 'CAS No 7775-09-9')는 이름에서 떼어 CAS로,
#   원문 이름은 conditions '원문명'에 남김. 번호 칸의 '202 (226)'·'1a See also 1b'는 앞 번호만 ref_no로(원문 번호는 conditions)
def asean_name(v):
    v = clean(v); cas = ' '.join(CAS_RE.findall(v))
    if cas:
        # 2026-12-21: CAS 뒤 구분자는 기호와 낱말 'and'만 — 전에는 '[\s,/;and]'(re.I)라 다음 낱말 첫 글자 A·N·D까지 지움
        #   ('… 3844-45-9 Acid Blue 9 Ammonium salt' → 'cid Blue 9', ASEAN III 189·190·192·204)
        v = re.sub(r'\(?\s*CAS\s*(No\.?|Number)?\s*:?\s*' + r'(\d{2,7}-\d{2}-\d(?:[\s,/;]|\band\b)*)+\)?', ' ', v, flags=re.I)
        v = CAS_RE.sub(' ', v)
        v = re.sub(r'\(\s*[,;/]?\s*\)', ' ', v)
        v = re.sub(r'\s+([,;.)])', r'\1', re.sub(r'\s+', ' ', v)).strip(' ,;/')
    # 국가별 단서('Except Malaysia', 'Singapore: Not permitted …', 'Indonesia: include under Annex VI')도 이름이 아님 → 이름에서 떼고 원문명에 남김
    m = re.search(r'\s(Except(?:ion)?(?:\s+for)?\s+)?(Singapore|Thailand|Malaysia|Indonesia|Philippines|Viet ?Nam|Brunei|Cambodia|Lao|Myanmar)\b.*$', v)
    if m: v = v[:m.start()].strip(); cas = cas or ' '
    return dehyph(v), cas
def asean_ref(v):
    v = clean(v)
    if not re.match(r'^\S+\s+(\(|See also|EU |Note)', v): return v, ''     # '67 to 92' 같은 범위 표기는 그대로
    first = v.split()[0]; m = re.fullmatch(r'\S+ \([^)]*\) ([A-Z])', v)   # '338 (321) A' → '338 A'
    return (first + (' ' + m.group(1) if m else '')), v
# 2026-12-21: ASEAN II 원본 칸 정정을 한 사전·한 함수로
#   {번호: (conditions '목록 정정' 메모, [(칸, 원래 글자, 바꿀 글자), …])} — 칸: substance·cas_no는 원본 칸(묶음 나누기·CAS 보정 전), raw는 정리한 이름.
#   원래 글자가 끝에 있으면 끝을, 아니면 한 번만 나오는 자리를 바꿈(못 찾으면 멈춤)
#   · 2026-12-20: 원본 CSV가 PDF 셀의 한 줄을 빠뜨린 이름 8개 → asean_annex_II_2026-06-22.pdf 원문대로(PDF 32·47·48·53·71·72·87·88쪽)
#   · 2026-12-21: 원문 끝 'Nickel arsenide [2]'·CAS '7016-75-7 [2]'는 1457번이 섞인 것(EU·UK 1449는 [1]~[3]뿐) → 떼고 영국 1449 조각과 맞춰 나눔
#   · 2026-12-21: 이름 끝 숫자 조각 '9 9 8 8 8'(EU·UK 1539에는 없음)
ASEAN2_FIX = {
               '759': ('', [('raw', 'N-2,3-bis-(2-methylacrylamide and', 'N-2,3-bis-(2-methylacryloylaminomethoxy)propoxymethyl]-2-methylacrylamide and')]),
               '1154': ('', [('raw', 'pyrazol-4-yl)', 'pyrazol-4-yl)penta-2,4-dienylidene)-4,5-dihydro-5-oxopyrazol-1-yl)benzenesulfonate')]),
               '1164': ('', [('raw', 'triazine-', 'triazine-2,4,6-trione')]),
               '1210': ('', [('raw', 'wash oil extract', 'wash oil extract residue')]),
               '1473': ('', [('raw', '; glycidyl', '; glycidyl trimethylammonium chloride')]),
               '1484': ('', [('raw', 'C18-', 'C18-30 alkylated)')]),
               '1621': ('', [('raw', 'but-2-', 'but-2-ylamine')]),
               '1630': ('', [('raw', 'tetrahydro-', 'tetrahydro-3-(4-(4-trifluoromethylbenzyloxy)phenyl)-1-naphthyl)coumarin')]),
               '1449': ("원문 끝 'Nickel arsenide [2]'·'7016-75-7 [2]'는 1457번 내용이 섞인 것이라 뺌",
                        [('substance', '; Nickel arsenide [2]', ''), ('cas_no', ' 7016-75-7 [2]', '')]),
               '1539': ("원문 이름 끝 숫자 조각 '9 9 8 8 8' 뗌", [('raw', ' 9 9 8 8 8', '')])}
# 2026-12-20: 원문 한 행에 '[1] … [2] …'로 여러 물질이 묶인 ASEAN II 행을 물질별 행으로(EU·UK와 같은 방식)
#   안전장치: 같은 번호 영국 원문(uk_annex_II_prohibited.csv)의 '이름 [n]'과 번호·글자(영숫자만 비교)가 전부 같을 때만 나눔.
#   다르거나 영국에 없는 번호(1449·1655·1724)는 묶음 그대로 두고 기록. CAS는 원문 CAS 칸의 같은 [n] 조각
UK2_PIECES = collections.defaultdict(dict)
for _r in UK2_RAW:
    for _m in re.finditer(r'(.*?)\[(\d+)\]', _r['substance']): UK2_PIECES[_r['ref_no']][int(_m.group(2))] = _m.group(1)
def nseg(t, join=False):
    out, last = {}, 0
    for m in re.finditer(r'\[(\d+)\]', t):
        k = int(m.group(1))
        # 2026-12-21: CAS 칸에 같은 번호가 여러 번('632-04-4 [2] 0332-33-9 [2] 0486-00-7[2]', ASEAN II 1397)이면
        #   마지막 것만 남던 것을 모두 이어 붙임(join=True, CAS 칸에만)
        out[k] = (out[k] + ' ' + t[last:m.start()]) if join and k in out else t[last:m.start()]; last = m.end()
    return out
def akey(s): return re.sub(r'[^0-9a-z]', '', (s or '').lower())
def asean2_split(r):
    names = nseg(r['substance'])
    if not ({1, 2} <= set(names)): return None
    uk = UK2_PIECES.get(r['ref_no'], {})
    if set(names) != set(uk) or any(akey(names[i]) != akey(uk[i]) for i in names):
        asean_unsplit.append((r['ref_no'], '영국 같은 번호와 조각이 다름' if uk else '영국 같은 번호에 [n] 조각 없음')); return None
    cas = nseg(r['cas_no'], join=True); out = []
    for k in sorted(names):
        n = EU2_NAMES[r['ref_no']][k] if r['ref_no'] in EU2_NAMES else names[k]
        n = re.sub(r'^.*\bincluding:\s*', '', clean(n)); n, _ = asean_name(n)
        n = re.sub(r'\s+,', ',', n).strip(' ,;"')   # 1438 첫 조각 앞 원본 CSV 따옴표
        if not n or re.match(r'(and|or)\b', n):
            asean_unsplit.append((r['ref_no'], f'조각 {k} 이름이 문장 조각')); return None
        out.append((n, clean(cas.get(k, '')).strip('—-').strip(' ;')))
    return out
ASEAN2_LABEL = {'1144'}
# 2026-12-21 (근거: _기록/CAS검사숫자_점검_2026-12-21.csv): ASEAN II 원본 CAS 칸에서 앞자리 1~2개가 잘려
#   검사숫자가 안 맞는 번호 → 같은 번호 EU·UK 원문(87) 또는 다른 출처(21)에 앞자리만 더 붙은 검사숫자 맞는 번호가 하나뿐인 것만 보정. 1144는 앞서 승인
# (보정표 107개는 2026-12-21 cas_restore 규칙 결과와 같음을 한 번 실행해 확인한 뒤 지움. 목록은 _기록/CAS검사숫자_점검_2026-12-21.csv)
# 보정은 표 대신 규칙으로 계산: 검사숫자가 안 맞는 번호마다 ① 같은 번호 EU·UK 금지 행의 CAS 중 이 번호로 끝나는(앞자리만 더 붙은) 것이 하나면 그것,
#   ② 없으면 원료·식약처 자료·앞서 읽은 원문 표의 CAS 가운데 앞자리 1~2개만 더 붙은 것이 하나면 그것. 둘 다 아니면 그대로 둠
_valid = lambda t: {c for c in cas_list(t) if cas_ok(c)}
_SAME_REF = collections.defaultdict(set)
for q in rows:
    if q['jurisdiction_code'] in ('EU', 'UK') and q['list_type'] == 'prohibited': _SAME_REF[q['ref_no']] |= _valid(q['_cas'])
_CAS_POOL = set(by_cas) | {c for m in MB for v in m.values() if v for c in _valid(v)} | {c for q in rows for c in _valid(q['_cas'])}
def cas_restore(ref, text):
    """앞자리가 잘린 CAS를 되살림 → (고친 글, {원래: 고친})"""
    fix = {}
    for t in cas_list(text):
        if cas_ok(t): continue
        c = {x for x in _SAME_REF[ref] if x.endswith(t) and x != t} or {x for x in _CAS_POOL if x.endswith(t) and len(x) <= len(t) + 2}
        if len(c) == 1: fix[t] = c.pop()
    for old, new in fix.items(): text = re.sub(r'(?<![\d-])' + re.escape(old) + r'(?![\d-])', new, text)
    return text, fix
_cas_seen = {}
asean_unsplit, n_asean_split = [], 0
n_asean_fix = 0
for r in rd(os.path.join(REG, 'asean_annex_II_prohibited.csv')):
    if not clean(r['substance']) or DEL.search(r['substance']): skip('asean_annex_II_prohibited.csv', r['ref_no'], r['substance'], '이름 없음·삭제 항목'); continue
    full_sub, full_cas = r['substance'], r['cas_no']
    fix_memo, fixes = ASEAN2_FIX.get(r['ref_no'], ('', ()))
    for col, old, new in fixes:
        if col != 'raw': r = dict(r, **{col: fix_text(r[col], old, new, r['ref_no'])})
    if fixes: r = dict(r, _fix_memo=fix_memo); n_asean_fix += 1
    raw, cas_in = asean_name(r['substance'])
    # 2026-12-21: 원본 CAS 칸 '5376-45-8 (1)'은 앞자리 '2'가 빠짐 — 검사숫자 불일치,
    #   EU·UK 1144 원문과 식약처 국가별 규제(아세안 같은 항목)가 모두 25376-45-8(검사숫자 맞음) → 여기서만 보정(원본 파일 그대로, 원문CAS에는 원본 표기)
    #   → 2026-12-21 108개로 넓히고, 코드를 재사용하려고 표 대신 cas_restore 규칙으로
    fixed, fx = cas_restore(r['ref_no'], r['cas_no'])
    if fx:
        _cas_seen[r['ref_no']] = fx
        r = dict(r, cas_no=fixed, _cas_raw=full_cas,
                 _cas_note=' · '.join(f"원본 '{o}' → '{n}'" for o, n in sorted(fx.items())) + '(앞자리 잘림·검사숫자 대조)')
    for col, old, new in fixes:
        if col == 'raw': raw = fix_text(raw, old, new, r['ref_no'])
    parts = asean2_split(r)
    if parts:
        n_asean_split += 1
        for sub, cas in parts:
            add('ASEAN', 'prohibited', sub, r['ref_no'], SRC['ASEAN금지'], names=[sub] + re.split(r'\s*;\s*', sub), match_names=re.split(r'\s*;\s*', sub), cas=cas,
                conditions=cond(원문묶음=f"ASEAN 표 {r['ref_no']}번 한 행: {clean(full_sub)}", 원문CAS=clean(r.get('_cas_raw') or r['cas_no']),
                                CAS보정=r.get('_cas_note', ''), **{'목록 정정': r.get('_fix_memo', '')}, PDF쪽=r['pdf_page']), dedup_cas=r.get('_cas_raw'),
                file='asean_annex_II_prohibited.csv')
        continue
    inci_in = re.findall(r'\(INCI:\s*([^)]+)\)', clean(r['substance']))   # 원문 이름 안 '(INCI: Isopropylparaben)'도 연결에 씀
    # 2026-12-21: 이름에 붙은 '(1)·(2)·(3)'은 CAS 칸 '… (1) / 95-80-7 (2) / 823-40-5 (3)'과 짝을 맞춘 구성 번호
    #   → 이름에서 떼고, 짝 정보는 conditions '원문명'·'원문CAS'에 남김
    lab = r['ref_no'] in ASEAN2_LABEL
    if lab: raw = re.sub(r'\s+(?=[\],])', '', re.sub(r'(?<=[\w\]])\(\d\)', '', raw)).strip()
    add('ASEAN', 'prohibited', raw, r['ref_no'], SRC['ASEAN금지'], names=[r['substance']] + inci_in, match_names=inci_in or None, cas=r['cas_no'] + ' ' + cas_in,
        conditions=cond(원문명=clean(r['substance']) if (cas_in or lab) else '', 원문CAS=clean(r.get('_cas_raw') or r['cas_no']) if (lab or r.get('_cas_raw')) else '',
                        CAS보정=r.get('_cas_note', ''), **{'목록 정정': r.get('_fix_memo', '')},
                        PDF쪽=r['pdf_page']), file='asean_annex_II_prohibited.csv', dedup_cas=r.get('_cas_raw'))
print(f'ASEAN II CAS 앞자리 잘림 보정 {sum(map(len, _cas_seen.values()))}개 · {len(_cas_seen)}항목')
# 2026-12-18: 원본 CSV에서 부속서 III 342·A1~A10(PDF p.151~155)이 한 행으로 뭉쳐 'intentionally blank' 때문에 통째로 빠졌음
#   → 규제원문/asean_annex_III_2026-06-22.pdf 표 그대로 항목별로 나눔 (A1-A3·A5는 원문도 빈 번호)
A3_SPLIT = [
    ('342', '2,6-Di-Tert-Butyl-4-Methylphenol Butylated Hydroxytoluene 128-37-0', 'a) Mouthwash b) Toothpaste c) Other leave-on and rinse-off products',
     'a) 0.001 % b) 0.1 % c) 1 %', '', '', '151'),
    ('A1-A3', 'Entries left intentionally blank', '', '', '', '', '151'),
    ('A4', 'Persulphates of ammonium, potassium or sodium', 'Hair bleaching products',
     '45% Persulphate before mixing with hydrogen peroxide. Not to exceed 20% after mixing.', '',
     'Avoid contact with eyes. Test for allergic reaction before use. Stop using and rinse with water if irritation, burning or rash occurs at contact area. Do not use if there is scratch on scalp or dermatitis. Do not scratch heavily during hair wash. Keep out of reach of children and in a cool place.', '152'),
    ('A5', 'Entry left intentionally blank', '', '', '', '', '152'),
    ('A6', 'Glycolic and lactic acid, their common salts and simple esters',
     '(a) Skin products (i) For general use (ii) For professional use (iii) For use by a qualified medical practitioner For Thailand only: (iii) For use by a qualified medical practitioner (b) Other products',
     '(a) Skin products (i) ≤ 10% total when calculated as the acids (ii) > 10% - 20% total when calculated as the acids (iii) > 20%, total when calculated as the acids For Thailand only: (iii) > 20%-30% total when calculated as the acids (b) Other products None',
     '(a) Skin products (i) Final formulation ≥ pH 3.5 (ii) Final formulation ≥ pH 3.0 (iii) Final formulation ≥ pH 3.0 for products up to 30% total when calculated as the acids. For Thailand only: (iii) Final formulation ≥ pH 3.0. (b) Other products None',
     "(a) Skin products All Sunburn alert: This product contains an alpha hydroxy acid (AHA) that may increase your skin's sensitivity to the sun and particularly the possibility of sunburn. Use a sunscreen, wear sun protective clothing, and limit sun exposure while using this product and for a week afterwards. (13) (ii) For professional use only (iii) For use by a qualified medical practitioner only. (b) Other products None", '153'),
    ('A7', 'Thioacids and their derivatives', 'All products', '', 'Not for use around the eye area.', 'Not for use around the eye area', '153'),
    ('A8', '1,3-Dihydroxy- 2-propanone Dihydroxyacetone 96-26-4',
     'a) Hair dye substance in non- oxidative hair dye products (b) Self-tanning products Use for dyeing eyelashes and eyebrows is not permitted.',
     '(a) 6.25 % (b) 10 %', 'For (a) and (b):', '', '154'),
    ('A9', 'Thiolactic acid and its salts',
     '(a) Hair waving or straightening products (b) Depilatories (c) Other hair care products which are removed after application',
     '(a) 8.5% ready for use at pH<9.5 (b) 5% ready for use pH 7- 12.7 (c) 2% ready for use pH 7- 9.5 For general use of hair waving or straightening products the maximum concentration for combination of Thioglycolic acid and thiolactic acid must not exceed 8% calculated as Thioglycolic Acid.',
     'For (a), (b) and (c): The direction for use drawn up in the national or official language(s) must incorporate the following sentences: - Avoid contact with eyes - In the event of contact with eyes, rinse immediately with plenty of water and seek medical assistance. - Wear suitable gloves (a) and (c) only',
     '(a), (b) and (c) • Contains thiolactic acid • Follow the instructions • Keep out of reach of children.', '155'),
    ('A10', 'Tranexamic acid', 'Skin products', '3.0%', 'Not to be used in products intended to be placed in contact with mucous membranes', '', '155'),
]
ASEAN3_FN = {'8': '1', '9': '1', '345': '23'}
ASEAN3_SPLIT = {'A6': ['Glycolic acid', 'Lactic acid'], '15a': ['Potassium hydroxide', 'Sodium hydroxide'],
                '65': ['Benzalkonium chloride', 'Benzalkonium bromide', 'Benzalkonium saccharinate'],   # 65: 부속서 VI 54와 같은 묶음
                # 2026-12-21: 구성원 하나에만 연결되던 묶음 — 원문 칸의 구성원 이름 그대로(모두 식약처 원료성분에 있음, 한도·조건은 구성원 공통)
                #   286 세트리모늄(C16)·스테아트라이모늄(C18) 클로라이드 합계 한도 · 322 땅콩 오일 추출물·유도체 15종(땅콩 단백질 0.5ppm)
                #   324·325 만수국아재비·만수국 꽃 추출물·오일(합계 한도)
                '286': ['Cetrimonium chloride', 'Steartrimonium chloride'],
                '322': ['Arachis Hypogaea Oil', 'Arachis Hypogaea Seedcoat Extract', 'Arachis Hypogaea Flour', 'Arachis Hypogaea Fruit Extract',
                        'Arachis Hypogaea Sprout Extract', 'Hydrogenated Peanut Oil', 'Peanut Acid', 'Peanut Glycerides', 'Peanut Oil PEG-6 Esters',
                        'Peanutamide MEA', 'Peanutamide MIPA', 'Potassium Peanutate', 'Sodium Peanutamphoacetate', 'Sodium Peanutate', 'Sulfated Peanut Oil'],
                '324': ['Tagetes minuta flower extract', 'Tagetes minuta flower oil'],
                '325': ['Tagetes patula flower extract', 'Tagetes patula flower oil']}
def asean3_rows(R):
    out = []
    for r in R:
        if r['ref_no'].startswith('342 A1-A3'):
            out += [{'ref_no': a, 'entry_status': 'entry', 'substance_cas': b, 'field_of_application': c, 'max_concentration': d,
                     'other_limitations': e, 'conditions_warnings': f, 'pdf_page': p} for a, b, c, d, e, f, p in A3_SPLIT]
        else: out.append(r)
    return out
_a3_used = set()
for r in asean3_rows(rd(os.path.join(REG, 'asean_annex_III_restricted.csv'))):
    if r['entry_status'] != 'entry' or DEL.search(r['substance_cas']):
        skip('asean_annex_III_restricted.csv', r['ref_no'], r['substance_cas'], f"원본 표시 {r['entry_status']}(비워 둔 번호)"); continue
    raw, _ = asean_name(r['substance_cas']); raw = raw or clean(r['substance_cas'])
    ref, ref_raw = asean_ref(r['ref_no'])
    # 2026-12-21: 이름 칸에 남은 원문 각주 번호('… o-Phenylenediamine (1), with …'·'… salts (1) with …'·'… solvents] (23)')
    #   → 이름에서 떼고 conditions '원문각주'(원문 이름은 '원문명'에 남음)
    fnote = ASEAN3_FN.get(r['ref_no'], '')
    if fnote: raw = re.sub(r'\s*\(' + fnote + r'\)(?=[\s,;]|$)', '', raw, count=1).strip()
    # A6·15a·65는 원문 이름에 물질 여럿이 함께 있음 → 한국 별표처럼 물질별 행으로 나눔(원문 이름은 조건 칸에 남김)
    # 2026-12-21: 나누지 않는 행도 VI·VII처럼 다른 이름으로 연결('… phenol Triclosan', 'Hydroquinone Hydroquinone' 등 화학명+일반명·같은 이름 두 번)
    #   전에는 칸 전체 글자로만 찾아 트리클로산(싱가포르 예외 포함)·징크피리치온 등 ASEAN 제한 행이 성분에 연결되지 않았음
    #   원래 이름으로 이미 연결되는 행은 그대로(8a p-Phenylenediamine이 HCl 염으로 바뀌던 것 막음), 다른 이름들이 서로 다른 성분을
    #   가리키면 묶음이라 연결 안 함(65 벤잘코늄 클로라이드·브로마이드·사카리네이트). 다른 이름은 연결에만 쓰고 식약처 보충 중복 판정은 전처럼 원래 이름
    # 2026-12-21: 나누기 표는 정리한 번호(ref)로 찾음 — 원본 번호 칸은 '322 (306)'처럼 옛 번호가 붙어 있음
    alt3 = None
    if ref in ASEAN3_SPLIT: _a3_used.add(ref)
    if ref not in ASEAN3_SPLIT and not match('ASEAN', [raw, r['substance_cas']], r['substance_cas'])[0]:
        alts = asean_alt_names(raw)
        if len({match('ASEAN', [a], r['substance_cas'])[0] for a in alts} - {None}) == 1: alt3 = [r['substance_cas']] + alts
    for sub in ASEAN3_SPLIT.get(ref, [None]):
        add('ASEAN', 'restricted', sub or raw, ref, SRC['ASEAN제한'], names=[sub, raw] if sub else [r['substance_cas']], match_names=alt3, cas=r['substance_cas'], max_pct=num_pct(re.sub(r'\s*\(\d\)\s*$', '', r['max_concentration'])),   # 끝 각주 '(4)'는 뗌(2026-12-21 최종 검토, 수산화칼륨 '1.5% (4)')
            scope=r['field_of_application'], conditions=cond(원문번호=ref_raw, 원문명=clean(r['substance_cas']) if (sub or clean(r['substance_cas']) != raw) else '', max_concentration=r['max_concentration'], other_limitations=r['other_limitations'],
                                                              conditions_warnings=r['conditions_warnings'], 원문각주=fnote, PDF쪽=r['pdf_page']), file='asean_annex_III_restricted.csv')
require(_a3_used == set(ASEAN3_SPLIT), ('ASEAN III 나누기 표에 원문에 없는 번호', set(ASEAN3_SPLIT) - _a3_used))

# 2026-12-22: ASEAN 부속서 VI(보존제)·VII(자외선 차단제)·IV Part 1(색소) — 전에는 안 읽어 식약처 보충 자료로만 '제한'으로 들어왔음
#   (예: 페녹시에탄올 restricted·농도 빈칸 → 원문 VI 29번 preservative 1.0%). 원본 CSV는 extract_asean_annexes.py가 asean_annexes_all.pdf에서 만듦
#   한 칸에 구성원이 'Ammonium propionate (CAS No. …) / Calcium propionate (CAS No. …)'처럼 CAS와 함께 나열된 묶음은
#   구성원별 행으로 나눔(raw_name = 구성원 이름, conditions 앞 '원문묶음') — 묶음 한 행만 두면 원문에 같은 이름·CAS가 있다고
#   식약처 보충 행(메틸파라벤 등)이 빠지면서 구성원이 어느 ASEAN 행에도 연결되지 않음. 서로 다른 성분 2개 이상에 연결될 때만 나눔(EU·UK 묶음과 같은 규칙)
ASEAN_IV_FIELD = {'field_1': '모든 화장품(Column 1)', 'field_2': '눈 주위에 쓰는 제품 제외(Column 2)',
                  'field_3': '점막에 닿지 않는 제품만(Column 3)', 'field_4': '피부에 잠깐 닿는 제품만(Column 4)'}
# 식약처 보충 중복 판정은 이 행들이 실제로 연결한 성분 ID로만(이름·CAS 겹침으로는 빼지 않음)
#   이름으로 빼면 '소듐벤조에이트'처럼 원문 묶음 이름('Benzoic acid … and its sodium salt')에만 들어 있고 성분 ID로는 안 이어진 성분 21개가
#   ASEAN 규제 행을 하나도 갖지 못하게 됨(2026-12-22 확인). 묶음 구성원 연결 방식은 따로 정함(이슈 #22 후속 ④)
NO_NAME_DEDUP = dict(dedup_names=[''], dedup_cas=' ')
# 2026-12-21: PDF 277쪽은 52번 limitations 칸 글자가 칸 밖으로 넘쳐 가려져 있어, 추출한 CSV에서 52번 뒷문장이 53·54번 칸에 섞임
#   (53 앞 'age, in oral hygiene products … on the ', 54 'around the eyes and on the lips than for oral care use.' — 54번 칸은 원문에 비어 있음)
#   → 원본 CSV는 그대로 두고 여기서 원문 순서대로 되돌림. {파일: {번호: [(칸, 원래 글자, 바꿀 글자)]}} — 원래 글자를 못 찾으면 멈춤(fix_text)
ASEAN_VI_FIX_MEMO = 'PDF 277쪽 52번 제한 문구가 칸 밖으로 넘쳐 53·54번 칸에 섞인 것을 원문 순서대로 되돌림'
# 2026-12-21 (1d0a6ea 독립 검토, PDF 단어 좌표로 확인): 같은 칸 번짐 2건 더
#   50 chlorphenesin limitations 'with mucous membranes'는 49번 줄 끝(p277) · 56 IPBC 최대 농도 끝 '0.0015%'는 57번(MI) 값(p278)
#   9 아황산염 묶음의 'Sodium sulfite (CAS No. 7631-90-5)'는 CAS가 아황산수소나트륨(sodium bisulfite) — 앞 'Sodium Sulfite'(7757-83-7)와 같은 이름이라
#   아황산나트륨에 두 번 연결됐음 → CAS 기준 이름으로
ASEAN_VI_MEMO_277 = 'PDF 277쪽 49번 제한 문구 끝(with mucous membranes)이 50번 칸에 섞인 것을 뺌'
ASEAN_VI_MEMO_278 = 'PDF 278쪽 57번 최대 농도(0.0015%)가 56번 칸 끝에 섞인 것을 뺌'
ASEAN_VI_MEMO_9 = "원문 'Sodium sulfite (CAS No. 7631-90-5)'의 CAS는 아황산수소나트륨(sodium bisulfite) → CAS 기준 이름으로 바로잡음(앞 'Sodium Sulfite' 7757-83-7과 구별)"
ASEAN_VI_FIX = {'asean_annex_VI_preservatives.csv': {
    '52': [('limitations', 'in oral hygiene', 'in oral hygiene products and in products intended for application around the eyes and on the lips', ASEAN_VI_FIX_MEMO)],
    '53': [('limitations', 'age, in oral hygiene products and in products intended for application around the eyes and on the ', '', ASEAN_VI_FIX_MEMO)],
    '54': [('limitations', 'around the eyes and on the lips than for oral care use.', '', ASEAN_VI_FIX_MEMO)],
    '50': [('limitations', 'with mucous membranes', '', ASEAN_VI_MEMO_277)],
    '56': [('max_concentration', ' 0.0015%', '', ASEAN_VI_MEMO_278)],
    '9': [('substance', 'Sodium sulfite (CAS No. 7631-90-5)', 'Sodium bisulfite (CAS No. 7631-90-5)', ASEAN_VI_MEMO_9)]}}
n_asean_vi_fix = 0
for fn, lt in (('asean_annex_VI_preservatives.csv', 'preservative'), ('asean_annex_VII_uv_filters.csv', 'uv_filter')):
    path = os.path.join(REG, fn)
    require(os.path.exists(path), f'{fn} 없음 — extract_asean_annexes.py로 asean_annexes_all.pdf에서 만들어 원본데이터/규제표/에 두세요')
    for r in rd(path):
        if r['entry_status'] != 'entry': skip(fn, r['ref_no'], r['substance'], '원본 표시 Entry deleted(비워 둔 번호)'); continue
        fixes = ASEAN_VI_FIX.get(fn, {}).get(r['ref_no'], ())
        for col, old, new, _m in fixes: r[col] = clean(fix_text(clean(r[col]), old, new, (fn, r['ref_no'])))
        n_asean_vi_fix += bool(fixes)
        # 2026-12-21: 이름 끝 원문 각주 번호('Benzyl alcohol (8)'·'Zinc pyrithione(3)', VI·VII 8행)를 이름에서 떼고 conditions '원문각주'로,
        #   PDF 줄바꿈 하이픈 공백('MEA- undecylenate')도 붙임 — 최대 농도 칸 각주 '(n)'을 떼던 것과 같은 방식
        #   각주 뒤에 CAS가 붙은 칸('Zinc pyrithione(3) (CAS No 13463-41-7)')도 있어 CAS 앞 이름 끝에서 찾음
        subst = clean(r['substance'])
        fnm = re.search(r'\s*\((\d{1,2})\)(?=\s*(?:\(?\s*CAS\b|\d{2,7}-\d{2}-\d|$))', subst, re.I); fnote = fnm.group(1) if fnm else ''
        if fnm: subst = (subst[:fnm.start()] + ' ' + subst[fnm.end():]).strip()
        raw, cas_in = asean_name(subst); raw = dehyph(raw or subst)
        cas_all = ' '.join(loose_cas_list(r['substance']))
        common = dict(max_pct=num_pct(re.sub(r'\s*\(\d+\)\s*$', '', clean(r['max_concentration']))), file=fn,
                      conditions=cond(원문명=clean(r['substance']) if clean(r['substance']) != raw else '', max_concentration=r['max_concentration'],
                                      limitations=r['limitations'], conditions_warnings=r['conditions_warnings'], 원문각주=fnote, PDF쪽=r['pdf_page'],
                                      정정=' · '.join(dict.fromkeys(f[3] for f in fixes))))
        mem = [(dehyph(p), c) for p, c in asean_members(subst)]
        links = [match('ASEAN', [p], c)[0] for p, c in mem]   # 2026-12-21: 이름을 키로 한 dict는 같은 이름이 겹치면 하나로 줄어 목록으로
        if len(mem) >= 2 and len(set(links) - {None}) >= 2:
            for p, c in mem:
                add('ASEAN', lt, p, r['ref_no'], SRC['ASEAN부속서'], names=[p], cas=c, file=fn, max_pct=common['max_pct'], **NO_NAME_DEDUP,
                    conditions=join_memo(f"원문묶음: ASEAN 표 {r['ref_no']}번 '{raw}'의 구성원", common['conditions']))
            continue
        add('ASEAN', lt, raw, r['ref_no'], SRC['ASEAN부속서'], names=asean_alt_names(raw, mem), cas=cas_all, **common, **NO_NAME_DEDUP)
require(n_asean_vi_fix == sum(len(v) for v in ASEAN_VI_FIX.values()), ('ASEAN VI 정정 적용 수', n_asean_vi_fix))
path = os.path.join(REG, 'asean_annex_IV_colorants.csv')
require(os.path.exists(path), 'asean_annex_IV_colorants.csv 없음 — extract_asean_annexes.py로 만드세요')
# 2026-12-21: 추출기가 칸 안 이어지는 줄을 버려 262쪽 45430 기타 제한이 '…in Lip'에서 잘렸음(치약 한도 0.0025% 빠짐)
#   추출기는 고쳤고(extract_asean_annexes.py), 원본 CSV를 다시 만들기 전에도 맞게 여기서 잘린 경우만 PDF 원문대로 채움
#   (PDF 오타 'concertation'은 원문 그대로). 다시 만든 CSV면 이미 같아 그대로 통과 — 둘 다 아니면 멈춤
ASEAN_IV_45430 = ('10% max. concentration in Lip', ' products. 0.0025% max. concertation in the Toothpaste and products to be used in contact '
                  'with mucous membranes of the oral cavity')
n_iv_fix = 0
for r in rd(path):
    if clean(r['ci_no']) == '45430 (2)':
        lim = clean(r['other_limitations'])
        if lim == ASEAN_IV_45430[0]: r['other_limitations'] = lim + ASEAN_IV_45430[1]; n_iv_fix += 1
        require(clean(r['other_limitations']) == ''.join(ASEAN_IV_45430), ('ASEAN IV 45430 기타 제한이 예상과 다름', lim))
    ci = re.sub(r'\s*\(\d+\)\s*$', '', clean(r['ci_no']))   # '10316 (2)' → 각주 번호 뗌
    raw = f'CI {ci}' if ci.isdigit() else ci
    # ref_no는 CI 번호(없으면 이름). 30자를 넘는 이름 하나만 줄임(원문명은 raw_name에 그대로)
    ref = ci if len(ci) <= 30 else {'Aluminium, zinc, magnesium and calcium stearates': 'Al·Zn·Mg·Ca stearates'}[ci]
    scope = ' · '.join(v for k, v in ASEAN_IV_FIELD.items() if clean(r[k]).upper() == 'X')
    add('ASEAN', 'colorant', raw, ref, SRC['ASEAN부속서'], names=[raw], scope=scope, file='asean_annex_IV_colorants.csv', **NO_NAME_DEDUP,
        conditions=cond(원문번호=clean(r['ci_no']) if clean(r['ci_no']) != ci else '', 색=r['colour'], other_limitations=r['other_limitations'], PDF쪽=r['pdf_page']))

# 2-4 멕시코 현행본 (금지·제한·색소·구강용 제10조)
# 2026-12-18: 88번 뒤 문장 "Además de las sustancias anteriores, se prohíbe el uso en fragancias de las siguientes:"는
#   88번 이름이 아니라 89~126(bis 포함) 목록의 제목 → 이름에서 떼고, 그 뒤 항목은 향료 용도에서만 금지(product_scope)
MX_FRAG = 'Además de las sustancias anteriores, se prohíbe el uso en fragancias de las siguientes:'
frag = False
for r in rd(os.path.join(REG, 'mx_vigente_prohibited.csv')):
    name = clean(r['sustancia']); head_note = ''
    if MX_FRAG in name: name = clean(name.replace(MX_FRAG, '')); head_note = '다음 번호부터 향료 용도 금지 목록 시작(원문 제목 문장)'
    # 2026-12-20: '88 bis 1~11'은 2014 개정으로 88 뒤에 들어간 염모제 금지 항목('cuando se emplee en tintes
    #   para el cabello')이라 향료 목록이 아님 → 향료 표시는 89~126(bis 포함)만
    in_frag = frag and not r['ref_no'].startswith('88')
    add('MX', 'prohibited', dehyph(name), r['ref_no'], SRC['원문'], names=[name], scope='향료(fragancias) 용도' if in_frag else '',
        conditions=cond(목록=('Además de las sustancias anteriores, se prohíbe el uso en fragancias' if in_frag else ''), 비고=head_note,
                        estado=r['estado'], fuente=r['fuente']), file='mx_vigente_prohibited.csv')
    if head_note: frag = True
R = rd(os.path.join(REG, 'mx_vigente_restricted.csv')); sub = collections.Counter(); mx_head = {}
# 2026-12-22 (eb76f2b 7차 재검토): 번호 앞자리가 같은 줄은 한 항목 — 이어지는 줄 행이 따로 읽혀도 한도 줄·항목 공통 조건을 알 수 있게 메모
#   첫 줄이 한도 없이 금지 조건만 적고 한도는 이어지는 줄에 있는 항목: 4 붕산(3세 미만·손상 피부 금지)·9 살리실산(3세 미만 금지, 샴푸 제외) — 원문 대조로
#   항목 전체에 걸리는 조건(EU III 1a·98과 같은 조건)이라 이어지는 줄에도 적음. 20·27·50·51·52·74·84 첫 줄은 다른 용도(pH 조절제 등) 문장이라 해당 없음
MX_COMMON_FIRST = {'4', '9'}
_refs = collections.defaultdict(list); _sub0 = collections.Counter()
for r in R:
    _no = r['ref_no'] or r['ref_entry']; _sub0[_no] += 1
    _refs[_no].append((_no if r['row_type'] == 'entry' else f"{_no}-{_sub0[_no]}", bool(clean(r['concentracion_maxima_pct']))))
mx_first_cond = {}
n_mx_syn_cont = 0
for r in R:
    # 2026-12-18: 원본 ref_no가 빈 이어지는 줄은 ref_entry가 번호(9·76) → '9-2'처럼.
    # 2026-12-21 (1d0a6ea 독립 검토): 공통명이 빈 이어지는 줄(9 살리실산·76 아황산염)의 동의어 칸은 첫 줄 동의어 목록이 이어진 것
    #   (개정문 표: 이름 칸 1개에 동의어가 여러 줄) — 전에는 이 조각('Hidroxibenzoato 2-Hidroxibenzoato de monoetanolamina')을
    #   이름으로 써서 3%·2% 한도가 엉뚱한 이름에 붙고 살리실산으로는 MX 제한이 안 나왔음 → 이름은 첫 줄 공통명, 조각은 conditions 동의어로
    no = r['ref_no'] or r['ref_entry']
    sub[no] += 1
    ref = no if r['row_type'] == 'entry' else f"{no}-{sub[no]}"
    syn = clean(r['nombre_quimico_sinonimos'])
    if r['row_type'] == 'entry': mx_head[no] = clean(r['nombre_comun'])
    if r['row_type'] == 'entry' and no in MX_COMMON_FIRST: mx_first_cond[no] = clean(r['condiciones_de_uso'])
    lim_refs = '·'.join(x for x, has in _refs[no] if has)
    syn_cont = r['row_type'] != 'entry' and not clean(r['nombre_comun']) and mx_head.get(no)
    raw = dehyph(mx_head[no] if syn_cont else clean(r['nombre_comun']) or syn)
    n_mx_syn_cont += bool(syn_cont)
    add('MX', 'restricted', raw, ref, SRC['원문'], names=[mx_head[no] if syn_cont else r['nombre_comun'], syn], max_pct=num_pct(r['concentracion_maxima_pct']),
        conditions=cond(nombre_comun=r['nombre_comun'] if clean(r['nombre_comun']) != clean(raw) else '', sinonimos=syn if syn != clean(raw) else '',
                        concentracion_maxima=r['concentracion_maxima_pct'], condiciones=r['condiciones_de_uso'],
                        원문줄=('같은 항목의 이어지는 줄(공통명 칸 빈칸 — 첫 줄 공통명, 이 줄 sinonimos는 첫 줄 동의어 목록이 이어진 것)' if syn_cont
                              else '같은 항목의 이어지는 줄' if r['row_type'] != 'entry' else '')
                             + (f" — 한도·범위는 같은 번호 {lim_refs} 줄" if r['row_type'] != 'entry' and not clean(r['concentracion_maxima_pct']) and lim_refs else ''),
                        항목공통조건_첫줄=mx_first_cond.get(no, '') if r['row_type'] != 'entry' else '',
                        estado=r['estado'], fuente=r['fuente']), file='mx_vigente_restricted.csv',
        match_names=[] if syn_cont else None)
require(n_mx_syn_cont == 4, ('멕시코 공통명 빈 이어지는 줄 수(9·76 각 2줄)', n_mx_syn_cont))
for r in rd(os.path.join(REG, 'mx_vigente_colorants.csv')):
    raw = clean(r['nombre_comun']) or f"CI {r['ci_no']}"
    # 2026-12-18: 2014 개정으로 폐지(derogado)된 색소는 현행 허용 목록이 아님 → 제외목록에 사유
    if 'derogado' in r['estado'].lower():
        skip('mx_vigente_colorants.csv', r['ref_no'], raw, f"원본 표시 {clean(r['estado'])}(2014 개정으로 색소 목록에서 삭제)"); continue
    add('MX', 'colorant', raw, r['ref_no'], SRC['원문'], names=[f"CI {r['ci_no']}"] + re.split(r'\s{2,}', r['nombre_quimico_sinonimos']),
        conditions=cond(CI=r['ci_no'], sinonimos=r['nombre_quimico_sinonimos'], observaciones=r['observaciones'], estado=r['estado'], fuente=r['fuente']),
        file='mx_vigente_colorants.csv')
for r in rd(os.path.join(REG, 'mx_vigente_oral_care_decimo.csv')):
    # 2026-12-22 (6fb5a39 6차 재검토): 표 전체에 '구강용'을 붙였는데 10-10 페녹시이소프로판올은 조건이 'No utilizar en productos de cuidado oral'(구강용 금지)
    #   → (eb76f2b 7차 재검토) 빈칸이면 '모든 제품'으로 읽혀 범위 칸에 원문 금지 문장 그대로(ASEAN III 54 'Prohibited in oral hygiene products'와 같은 표시)
    oral_no = re.search(r'no utilizar en productos de cuidado oral', r['condiciones_de_uso'], re.I)
    add('MX', 'restricted', dehyph(r['sustancia']), f"10-{r['ref_no']}", SRC['원문'], max_pct=num_pct(r['concentracion_maxima']), scope='No utilizar en productos de cuidado oral' if oral_no else '구강용 제품(제10조)',
        conditions=cond(concentracion_maxima=r['concentracion_maxima'], condiciones=r['condiciones_de_uso'], estado=r['estado'], fuente=r['fuente']),
        file='mx_vigente_oral_care_decimo.csv')
    #   상태는 다른 '그 용도에만 금지' 행과 같게 restricted + conditions 앞 '조건부 금지: …'
    if oral_no: cond_ban(rows[-1], '구강용 제품(cuidado oral)에 쓸 때 금지')
# 2026-12-22: 멕시코 2010 고시 보존제(63)·자외선 차단제(36) 표 — 전에는 안 읽어 MX에 보존제·자외선 목록이 없었음
#   2014 개정 원문(규제원문/dof_acuerdo_sustancias_mod.html)은 2010 고시의 numeral PRIMERO(정의)·SEGUNDO(금지)·TERCERO(제한)·SEXTO(색소)를
#   고치고 DÉCIMO(구강용)를 더함 — numeral CUARTO(보존제)·QUINTO(자외선)는 건드리지 않음 → 이 두 표는 2010 고시 그대로 씀
#   2014 이후 개정은 수집 자료에 없어 미확인 → conditions에 적음. 이어지는 줄(continuation)은 같은 번호 첫 줄에 동의어·농도를 붙임
MX_2010_NOTE = '2010 고시 numeral CUARTO(보존제)·QUINTO(자외선) 표 · 2014 개정은 이 두 표를 안 바꿈 · 2014 이후 개정 미확인'
for fn, lt in (('mx_2010_preservatives.csv', 'preservative'), ('mx_2010_uv_filters.csv', 'uv_filter')):
    grp = collections.OrderedDict()
    for r in rd(os.path.join(REG, fn)): grp.setdefault(r['ref_no'], []).append(r)
    for ref, rs in grp.items():
        first = rs[0]; syn = ' '.join(clean(x['nombre_quimico_sinonimos']) for x in rs if clean(x['nombre_quimico_sinonimos']))
        concs = [clean(x['concentracion_maxima_pct']) for x in rs if clean(x['concentracion_maxima_pct'])]
        # 2026-12-21: 농도 칸의 숫자를 모두 셈(괄호 설명 '(como ácido)'·'(en mezcla 3:1 …)' 안 숫자는 뺌). 숫자가 하나일 때만 max_conc_pct
        #   전에는 칸 앞 숫자만 봐서 52번 '1,0 0,5'(씻어 내는 제품 / 그 밖)가 1로, 48번 '0,025 0,10'이 0.025로 들어갔고,
        #   점 표기 '0.40'은 '0'으로 읽혔음 → 값이 둘 이상이면 비우고 원문은 conditions에
        nums = [n for c in concs for n in re.findall(r'\d+(?:[.,]\d+)?', re.sub(r'\([^)]*\)', ' ', c))]
        conds = list(dict.fromkeys(clean(x.get('condiciones_de_uso', '')) for x in rs if clean(x.get('condiciones_de_uso', ''))))
        # 2026-12-21 (80d7209 최종 검토): '0,50 (como ácido)'·'Expresado como ácido'처럼 환산 기준이 붙은 한도는 숫자 하나로 두지 않음(다른 관할·MX 다른 표와 같게 빈칸)
        basis = any(re.search(r'\b(?:como|expresad[oa]|calculad[oa])\b', c, re.I) for c in concs)
        add('MX', lt, dehyph(first['nombre_comun']), ref, SRC['원문'], names=[first['nombre_comun'], syn],
            max_pct=num_pct(nums[0]) if len(nums) == 1 and not basis else None,
            conditions=cond(sinonimos=syn, concentracion_maxima=' || '.join(concs), condiciones=' || '.join(conds), 비고=MX_2010_NOTE), file=fn)

# 2-5 일본: 별표1~4(팀 기존표) 기준 + 영문 기준(52)은 별표에 없는 성분만
# 2026-12-21: 원문·식약처 용어 → 목록 종류 사전 셋(J_LT·JS_LT·MT)을 하나로(겹치는 단어 없음)
LT_WORDS = {'부속서1': 'prohibited', '부속서2': 'restricted', '부속서3': 'preservative', '부속서4': 'uv_filter',            # 일본 별표1~4
            '배합 금지': 'prohibited', '방부제(모든 화장품)': 'preservative', '자외선흡수제(모든 화장품)': 'uv_filter', '타르색소': 'colorant',   # 일본 영문 기준
            '금지': 'prohibited', '한도': 'restricted', '한도/금지': 'restricted'}                                        # 식약처 규제유형
jp_keys = set(); jp_ban = []
# 2026-12-23 (#58): 2016-06 수집본(133행) → 2024-07-12 현행본(136행). 늘어난 3행은 일본어 원문(고시 331호 최신판)에 있음, 나머지 값은 같음
for r in rd(os.path.join(BASE, '가공데이터_수집단계초안', '규제표', 'japan_standards_2024.csv')):
    name = clean(r['성분명(영문 원문)'])
    m = re.search(r'\((\d+)번\)', r['구분']); code = r['구분'].split(' ')[0]
    ref = f"{r['부속서']}-{m.group(1)}" if m else f"{r['부속서']} {code}"
    cols = {'씻어내는': r['씻어내는 제품(점막 제외)'], '씻어내지않는': r['씻어내지 않는 제품(점막 제외)'], '점막': r['점막에 쓸 수 있는 제품']}
    vals = {clean(v) for v in cols.values() if clean(v)}
    mx = num_pct(r['100g당 상한·규정'], per100g=True)
    if mx is None and len(vals) == 1: mx = num_pct(next(iter(vals)), per100g=True)
    jp_keys.add(nkey(name))
    add('JP', LT_WORDS[r['부속서']], name, ref, SRC['JP별표'], max_pct=mx, scope=r['적용 조건'],
        conditions=cond(구분=r['구분'], 상한_100g당=r['100g당 상한·규정'], 씻어내는제품=cols['씻어내는'], 씻어내지않는제품=cols['씻어내지않는'],
                        점막제품=cols['점막'], 각주=r['각주'], 기준시점=r['문서 기준 시점']), file='japan_standards_2024.csv')
    # 별표 2의 '금지' 행은 일부 제품·용도만 막아 '제한'으로 두지만, 이 행은 헤어 세팅제 말고 모든 화장품(우리 4개 유형 모두)이 금지라 금지 행으로
    if (name, clean(r['적용 조건'])) == ('Cysteamine Hydrochloride', '머리카락에만 쓰고 씻어내는 헤어 세팅제 이외') and clean(r['100g당 상한·규정']) == '금지':
        rows[-1].update(list_type='prohibited', status='prohibited'); jp_ban.append(rows[-1]['raw_name'])
        add_memo(rows[-1], '예외 있는 금지: 머리카락에만 쓰고 씻어내는 헤어 세팅제는 금지 아님(100 g당 8.63 g까지)')
require(jp_ban == ['Cysteamine Hydrochloride'], ('일본 시스테아민 염산염 금지 행이 하나가 아님', jp_ban))
# 2026-12-18: 영문 기준의 표현이 별표와 달라 이름 키로 안 걸린 같은 성분 7개 (영문 기준 → 별표 원문명)
JP_SAME = {'Antihistamines, except aminoether type (e.g., diphenhydramine)': 'Antihistamines except those of aminoether type (such as diphenhydramine)',
           'Hormones and derivatives, except estradiol, estrone, and ethinylestradiol': 'Hormones and those derivatives except estradiol, estrone and ethinylestradiol',
           'Bismuth compounds, except bismuth oxychloride': 'Bismuth compounds other than bismuth oxychloride',
           'Triclosan': 'Trichlorohydroxydiphenylether (Triclosan)',
           'p-Oxybenzoic acid esters and sodium salts': 'p-Oxybenzoic acid esters and their sodium salts',
           "4-tert-Butyl-4'-methoxydibenzoylmethane": "4-tert-Butyl-4'-methoxy dibenzoylmethane",
           'Octocrylene': '2-Cyano-3,3-diphenyl prop-2-enoic acid 2-ethylhexyl ester (octocrylene)'}
JP_COLOR_SPLIT = {'Red No. 219, Yellow No. 204': [('Red No. 219', '적색219호'), ('Yellow No. 204', '황색204호')]}
for r in rd(os.path.join(REG, 'japan_cosmetic_standards.csv')):
    if clean(r['성분']) in JP_SAME: skip('japan_cosmetic_standards.csv', r['번호'], r['성분'], f"별표1~4(팀 기존표) '{JP_SAME[clean(r['성분'])]}'와 같은 성분 → 중복"); continue
    if nkey(r['성분']) in jp_keys: skip('japan_cosmetic_standards.csv', r['번호'], r['성분'], '별표1~4(팀 기존표)에 같은 성분 있음 → 중복'); continue
    # 2026-12-22 (3a84531 처음부터 독립 검토): 'Red No. 219, Yellow No. 204'(헤어·손톱용에만)는 두 색소를 한 칸에 적어 어느 성분에도 안 걸림
    #   → 색소마다 한 행, 일본 색소 고시명(적색219호·황색204호)으로 연결. 원문명은 conditions '원문명'에
    for nm, alt in JP_COLOR_SPLIT.get(clean(r['성분']), [(r['성분'], None)]):
        add('JP', LT_WORDS[r['구분']], nm, f"{r['단위·비고'].split('(')[0].strip()}-{r['번호']}".strip('-') if r['번호'] else '', SRC['JP영문'],
            names=[alt] if alt else (), max_pct=num_pct(r['기준'], per100g=True), scope=r['기준'] if alt else '',
            conditions=cond(구분=r['구분'], 기준=r['기준'], 단위비고=r['단위·비고'], 원문명=r['성분'] if alt else '', PDF쪽=r['PDF_page']),
            file='japan_cosmetic_standards.csv')

# 2-6 미국: 21 CFR 700 (성분 규제만) · OTC M020 자외선 차단 성분
for r in rd(os.path.join(REG, 'us_21cfr700_prohibited_restricted.csv')):
    if r['status'] not in ('금지', '제한'): skip('us_21cfr700_prohibited_restricted.csv', r['cfr_section'], r['substance'], f"성분 규제 아님(포장·표시 조항, status={r['status']})"); continue
    add('US', 'prohibited' if r['status'] == '금지' else 'restricted', r['substance'], r['cfr_section'], SRC['US'], cas=r['cas'],
        conditions=cond(요약=r['summary_ko'], 원문=r['original_text']), file='us_21cfr700_prohibited_restricted.csv')
require(EXTRA_COL_USED == set(EXTRA_COL_FIX), ('원본 열 밀림 고침 중 안 쓰인 항목', set(EXTRA_COL_FIX) - EXTRA_COL_USED))
for r in rd(os.path.join(REG, 'us_otc_sunscreen_M020_actives.csv')):
    add('US', 'uv_filter', r['us_name'], r['m020_ref'], SRC['US'], names=[r['inci']], cas=r['cas'], max_pct=num_pct(r['max_percent']),
        scope='OTC 자외선 차단제(의약품)', conditions=cond(INCI=r['inci'], 상태=r['status_2026_12'], 비고=r['note'], 매핑=r['mapping_note']),
        file='us_otc_sunscreen_M020_actives.csv')

# 2026-12-23: 미국 허용 색소(21 CFR Part 73·74 Subpart C, 65개 조항). eCFR 2026-12-21 현행본을 조항마다 읽어 us_color_additives.csv에 옮김
#   미국은 목록에 있는 색소만 쓸 수 있음. 용도가 정해진 색소는 product_scope에, 숫자 하나로 못 적는 한도는 conditions에
#   특정 제품에만 허용된 색소(scope가 적힌 행: 염색용 헨나, 매니큐어용 실버 등)는 status만 읽는 화면에서 허용으로 보이지 않게 restricted로 둠
US_COLOR = rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'us_color_additives.csv'))
US_COLOR_LINK = {}
for r in US_COLOR:
    US_COLOR_LINK[r['cfr'], r['us_name']] = r['inci']
    use = ' · '.join(w for w, k in (('눈 주위', 'eye'), ('일반(입술 포함)', 'general'), ('외용', 'external')) if r[k] == '가능')
    add('US', 'colorant', r['us_name'], r['cfr'], SRC['US'], names=[r['inci']] if r['inci'] else (), match_names=[r['inci']] if r['inci'] else None,
        max_pct=num_pct(r['max_pct']) if r['max_pct'] else None, scope=r['scope'] or use,
        conditions=cond(눈주위=r['eye'], 일반_입술포함=r['general'], 외용=r['external'], 비고=r['note'],
                        인증='제조 묶음마다 FDA 인증 필요' if r['cfr'].startswith('74') else '묶음별 인증 면제'), file='us_color_additives.csv')
    if r['scope']: rows[-1]['status'] = 'restricted'

n_src_rows = len(rows)
# ── 3. 성분 ID 연결 ──
review = []
# 2026-12-18: 원문 CAS와 성분 CAS가 둘 다 있는데 하나도 안 겹치고, 이름도 정확히 같지 않으면 연결하지 않음
#   (예: Trimethyl borate 121-43-7 → 과붕산나트륨, N,N'-mixed Ph and tolyl derivs. 68953-84-4 → p-페닐렌디아민)
ING_CAS = {r['ingredient_id']: set(cas_list(r['cas_no'])) for r in I}
ING_SKEYS = collections.defaultdict(set)
for r in I:
    for n in [r['name_ko'], r['inci_name']] + pg_arr(r['aliases']) + pg_arr(r['kcia_names']):
        if skey(n): ING_SKEYS[r['ingredient_id']].add(skey(n))
def cas_conflict(iid, names, cas_text):
    rc, ic = set(cas_list(cas_text)), ING_CAS.get(iid, set())
    if not rc or not ic or rc & ic: return False
    return not any(skey(n) in ING_SKEYS[iid] or skey(pua_key(n)) in ING_SKEYS[iid] for n in names if clean(n))   # 'X (C10)'도 이름 X로 봄
# 2026-12-20: EU 팀 기존표 이름의 아래첨자가 PDF 추출로 깨짐('Alkanes, C , monochloro 10-13', 'Perboric acid (H BO (O ))')
#   → 같은 목록·같은 번호의 영국 원문 이름이 글자(영문자)만 같으면 영국 이름으로 바꿈(끝 '[n]' 조각 번호는 뗌). 원래 표기는 conditions에 남김
#   영국 쪽도 깨졌거나 후보가 1개가 아니면 그대로 두고, 1397 조각 3개는 영국 1397 원문 이름으로 직접 바로잡음
GARB = re.compile(r'\bC (?:[,)\-]|and C\b|\d)|\(C \)|\bC ,|\(\s*\)|\bD and D\b|\(H ?BO|BO \(O \)|\) \d \d\b')
_letters = lambda s: re.sub(r'[^a-z]', '', re.sub(r'\[\d+\]', '', s.lower()))
_uk_names = collections.defaultdict(list)
for r in rows:
    if r['jurisdiction_code'] == 'UK': _uk_names[(r['list_type'], r['ref_no'])].append(r['raw_name'])
n_eu_renamed = 0
for r in rows:
    if r['jurisdiction_code'] != 'EU' or not GARB.search(r['raw_name']): continue
    c = [u for u in _uk_names.get((r['list_type'], r['ref_no']), []) if _letters(u) == _letters(r['raw_name']) and not GARB.search(u)]
    new = re.sub(r'\s*\[\d+\]\s*$', '', c[0]) if len(c) == 1 else None
    if new and new != r['raw_name']:
        rename(r, new, f"팀표 원래 표기(아래첨자 깨짐): {r['raw_name']}", dedup_old=False); n_eu_renamed += 1
print(f'EU 깨진 아래첨자 이름 → 영국 원문 이름 {n_eu_renamed}')
# 2026-12-21 (근거: _기록/이름깨짐_재점검_2026-12-21.csv): 첨자가 띄어 들어오거나(영국 HTML·EU 팀표 PDF)
#   잘리거나 다른 칸 글자(CAS)가 섞인 이름 → 같은 번호 다른 관할 표기·화학식대로 바로잡음. 원래 표기는 conditions '목록 정정'에 남김
NAME_FIX = {
    # 2026-12-21: 옛 EU_NAME_MANUAL(EU 1397 조각 3개, 2026-12-18 영국 1397 원문 이름으로 직접 바로잡음)을 여기로.
    #   값이 (새 이름, 메모 틀, 고치기 전 이름으로 중복 판정할지)면 그대로, 글자만이면 ('목록 정정' 메모, 고치기 전 이름으로 판정)
    ('EU', 'prohibited', '1397', 'Perboric acid (H BO (O )), monosodium salt 3 2 2 trihydrate'):
        ('Perboric acid (H3BO2(O2)), monosodium salt trihydrate', '팀표 원래 표기(아래첨자 깨짐): {old}', False),
    ('EU', 'prohibited', '1397', 'Perboric acid (HBO(O )), sodium salt, 2 monohydrate'):
        ('Perboric acid (HBO(O2)), sodium salt, monohydrate', '팀표 원래 표기(아래첨자 깨짐): {old}', False),
    ('EU', 'prohibited', '1397', 'Perboric acid (HBO(O )), sodium salt, 2 tetrahydrate'):
        ('Perboric acid (HBO(O2)), sodium salt, tetrahydrate', '팀표 원래 표기(아래첨자 깨짐): {old}', False),
    ('ASEAN', 'prohibited', '1460', 'Fatty acids, C 6-19 -branched, nickel salts'):
        'Fatty acids, C6-19-branched, nickel salts',
    ('ASEAN', 'prohibited', '1460', 'Fatty acids, C 8 - 18 and C 18 -unsaturated, nickel salts'):
        'Fatty acids, C8-18 and C18-unsaturated, nickel salts',
    ('ASEAN', 'prohibited', '1635', 'Difethialone (ISO); 3-[3-(4′-bromobiphenyl-4-yl)-1,2,3,4-tetrahydronaphthalen-1-yl]-4-hydroxy-2H-1-benzothiopyran-2-'):
        'Difethialone (ISO); 3-[3-(4′-bromobiphenyl-4-yl)-1,2,3,4-tetrahydronaphthalen-1-yl]-4-hydroxy-2H-1-benzothiopyran-2-one',
    ('ASEAN', 'restricted', '191', 'Disodium 6-hydroxy-5-[(2-methoxy-4-sulphonato-m-tolyl)azo]naphthalene-2-sulphonate, CI 16035) Curry Red'):
        'Disodium 6-hydroxy-5-[(2-methoxy-4-sulphonato-m-tolyl)azo]naphthalene-2-sulphonate (CI 16035) Curry Red',
    ('ASEAN', 'restricted', '225', "1-(beta-Hydroxyethyl)amino-2-nitro-4-N-ethyl-N-(.beta.- hydroxyethyl)aminobenzene and its hydrochloride' HC Blue No 12 (HCl)"):
        '1-(beta-Hydroxyethyl)amino-2-nitro-4-N-ethyl-N-(.beta.-hydroxyethyl)aminobenzene and its hydrochloride HC Blue No 12 (HCl)',
    ('ASEAN', 'restricted', '305', 'Disodium 2,2′- (9,10-dioxoanthracene-1,4-diyldiimino)bis(5-methylsulphonate Acid Green 25 CAS No 4403-90-'):
        'Disodium 2,2′-(9,10-dioxoanthracene-1,4-diyldiimino)bis(5-methylsulphonate Acid Green 25',
    ('ASEAN', 'restricted', '332', 'Di-[2-[(E)-2-[4-[bis(2-hydroxyethyl)aminophenyl]vinyl] pyridin-1-ium]-ethyl]disulphide dimethanesulfonate HC Orange No 6 1449653-83-1'):
        'Di-[2-[(E)-2-[4-[bis(2-hydroxyethyl)aminophenyl]vinyl]pyridin-1-ium]-ethyl]disulphide dimethanesulfonate HC Orange No 6',
    ('ASEAN', 'restricted', '45', 'Benzyl alcohol( Benzyl Alcohol'):
        'Benzyl alcohol Benzyl Alcohol',
    ('EU', 'colorant', '119', 'Natural hydrated aluminium silicate, Al O .2SiO .2H O, 2 3 2 2 containing calcium, magnesium or iron carbonates, ferric hydroxide, quartz-sand, mica, etc. as impurities'):
        'Natural hydrated aluminium silicate, Al2O3.2SiO2.2H2O, containing calcium, magnesium or iron carbonates, ferric hydroxide, quartz-sand, mica, etc. as impurities',
    ('EU', 'prohibited', '1342', 'Trisodium tris[5,6-dihydro-5-(hydroxyimino)-6-oxonaphthalene-2-sulphonato(2-)-N ,O ]ferrate 5 6 (3-); (Acid Green 1; CI 10020) when used as a substance in hair dye products'):
        'Trisodium tris[5,6-dihydro-5-(hydroxyimino)-6-oxonaphthalene-2-sulphonato(2-)-N5,O6]ferrate(3-); (Acid Green 1; CI 10020) when used as a substance in hair dye products',
    ('EU', 'prohibited', '1367', '(29H,31H-Phthalocyaninato(2-)-N ,N ,N , 29 30 31 N )copper (Pigment Blue 15; CI 74160) when 32 used as a substance in hair dye products'):
        '(29H,31H-Phthalocyaninato(2-)-N29,N30,N31,N32)copper (Pigment Blue 15; CI 74160) when used as a substance in hair dye products',
    ('EU', 'prohibited', '1368', 'Disodium [29H,31H-phthalocyaninedisulphonato (4-)-N ,N ,N ,N ]cuprate(2-) (Direct Blue 29 30 31 32 86; CI 74180) when used as a substance in hair dye products'):
        'Disodium [29H,31H-phthalocyaninedisulphonato(4-)-N29,N30,N31,N32]cuprate(2-) (Direct Blue 86; CI 74180) when used as a substance in hair dye products',
    ('EU', 'prohibited', '1460', 'Fatty acids, C 6-19 -branched, nickel salts'):
        'Fatty acids, C6-19-branched, nickel salts',
    ('EU', 'prohibited', '1460', 'Fatty acids, C 8 - 18 and C 18 -unsaturated, nickel salts'):
        'Fatty acids, C8-18 and C18-unsaturated, nickel salts',
    ('EU', 'prohibited', '1484', 'Reaction mass of: Ca salicylates (branched C 10- and C alkylated); Ca phenates (branched 14 18-30 C and C alkylated); Ca sulfurised 10-14 18-30 phenates (branched C and C alkylated) 10-14 18-30'):
        'Reaction mass of: Ca salicylates (branched C10-14 and C18-30 alkylated); Ca phenates (branched C10-14 and C18-30 alkylated); Ca sulfurised phenates (branched C10-14 and C18-30 alkylated)',
    ('KR', 'restricted', '', '황산철수화물(FeSO 7H O)4ㆍ 2'):
        '황산철수화물(FeSO4ㆍ7H2O)',
    ('MX', 'colorant', '153', 'Complejo de magnesio faeo- fitina A (clorofila A) Complejo de magnesio faeo- fitina B (clorofila B) Faeofitina de magnesio'):
        'Complejo de magnesio faeofitina A (clorofila A) Complejo de magnesio faeofitina B (clorofila B) Faeofitina de magnesio',
    ('MX', 'colorant', '157', 'Clorhidrato de p- fenilendiamina'):
        'Clorhidrato de p-fenilendiamina',
    ('MX', 'colorant', '159', 'Sulfato de 2-cloro-p- fenilendiamina'):
        'Sulfato de 2-cloro-p-fenilendiamina',
    ('MX', 'colorant', '162', 'Sulfato de N,N-dimetil-p- fenilendiamina'):
        'Sulfato de N,N-dimetil-p-fenilendiamina',
    ('MX', 'colorant', '164', 'Clorhidrato de N-fenil-p- fenilendiamina'):
        'Clorhidrato de N-fenil-p-fenilendiamina',
    ('MX', 'colorant', '311', '3-Nitro-p- hidroxietilaminofenol'):
        '3-Nitro-p-hidroxietilaminofenol',
    ('MX', 'prohibited', '87', 'Vitamina D3 (Colecalciferol) y'):
        'Vitamina D3 (Colecalciferol)',
    ('UK', 'prohibited', '1342', 'Trisodium tris[5,6-dihydro-5-(hydroxyimino)-6-oxonaphthalene-2-sulphonato(2-)-N 5 ,O 6 ]ferrate(3-); (Acid Green 1; CI 10020) when used as a substance in hair dye products'):
        'Trisodium tris[5,6-dihydro-5-(hydroxyimino)-6-oxonaphthalene-2-sulphonato(2-)-N5,O6]ferrate(3-); (Acid Green 1; CI 10020) when used as a substance in hair dye products',
    ('UK', 'prohibited', '1367', '(29H,31H-Phthalocyaninato(2-)-N 29 ,N 30 ,N 31 ,N 32 )copper (Pigment Blue 15; CI 74160) when used as a substance in hair dye products'):
        '(29H,31H-Phthalocyaninato(2-)-N29,N30,N31,N32)copper (Pigment Blue 15; CI 74160) when used as a substance in hair dye products',
    ('UK', 'prohibited', '1368', 'Disodium [29H,31H-phthalocyaninedisulphonato(4-)-N 29 ,N 30 ,N 31 ,N 32 ]cuprate(2-) (Direct Blue 86; CI 74180) when used as a substance in hair dye products'):
        'Disodium [29H,31H-phthalocyaninedisulphonato(4-)-N29,N30,N31,N32]cuprate(2-) (Direct Blue 86; CI 74180) when used as a substance in hair dye products',
    ('UK', 'prohibited', '1460', '(2-Ethylhexanoato-O )(isodecanoato-O )nickel [24]'):
        '(2-Ethylhexanoato-O)(isodecanoato-O)nickel [24]',
    ('UK', 'prohibited', '1460', '(2-Ethylhexanoato-O )(isononanoato-O )nickel [21]'):
        '(2-Ethylhexanoato-O)(isononanoato-O)nickel [21]',
    ('UK', 'prohibited', '1460', '(2-Ethylhexanoato-O )(neodecanoato-O )nickel [25]'):
        '(2-Ethylhexanoato-O)(neodecanoato-O)nickel [25]',
    ('UK', 'prohibited', '1460', '(Isodecanoato-O )(isononanoato-O )nickel [27]'):
        '(Isodecanoato-O)(isononanoato-O)nickel [27]',
    ('UK', 'prohibited', '1460', '(Isodecanoato-O )(isooctanoato-O )nickel [26]'):
        '(Isodecanoato-O)(isooctanoato-O)nickel [26]',
    ('UK', 'prohibited', '1460', '(Isononanoato-O )(isooctanoato-O )nickel [22]'):
        '(Isononanoato-O)(isooctanoato-O)nickel [22]',
    ('UK', 'prohibited', '1460', '(Isononanoato-O )(neodecanoato-O )nickel [28]'):
        '(Isononanoato-O)(neodecanoato-O)nickel [28]',
    ('UK', 'prohibited', '1460', '(Isooctanoato-O )(neodecanoato-O )nickel [23]'):
        '(Isooctanoato-O)(neodecanoato-O)nickel [23]',
    ('UK', 'prohibited', '1460', 'Bis(d.-gluconato-O 1 , O 2 )nickel [18]'):
        'Bis(d.-gluconato-O1,O2)nickel [18]',
    ('UK', 'prohibited', '1460', 'Fatty acids, C 6-19 -branched, nickel salts [29]'):
        'Fatty acids, C6-19-branched, nickel salts [29]',
    ('UK', 'prohibited', '1460', 'Fatty acids, C 8 - 18 and C 18 -unsaturated, nickel salts [30]'):
        'Fatty acids, C8-18 and C18-unsaturated, nickel salts [30]',
    ('UK', 'prohibited', '1484', 'Reaction mass of: Ca salicylates (branched C 10-14 and C 18-30 alkylated); Ca phenates (branched C 10-14 and C 18-30 alkylated); Ca sulfurised phenates (branched C 10-14 and C 18-30 alkylated)'):
        'Reaction mass of: Ca salicylates (branched C10-14 and C18-30 alkylated); Ca phenates (branched C10-14 and C18-30 alkylated); Ca sulfurised phenates (branched C10-14 and C18-30 alkylated)',
    ('UK', 'prohibited', '1607', 'Reaction products of paraformaldehyde with 2-hydroxypropylamine (1:1)); [formaldehyde released from α,α,α-trimethyl-1,3,5-triazine-1,3,5(2 H ,4 H ,6 H )-triethanol]; [HPT] if the maximum theoretical concentration of releasable formaldehyde, irrespective of the source, in the mixture as placed on the market is ≥ 0,1 % w/w'):
        'Reaction products of paraformaldehyde with 2-hydroxypropylamine (1:1)); [formaldehyde released from α,α,α-trimethyl-1,3,5-triazine-1,3,5(2H,4H,6H)-triethanol]; [HPT] if the maximum theoretical concentration of releasable formaldehyde, irrespective of the source, in the mixture as placed on the market is ≥ 0,1 % w/w',
    ('UK', 'prohibited', '1635', 'Difethialone (ISO); 3-[3-(4′-bromobiphenyl-4-yl)-1,2,3,4-tetrahydronaphthalen-1-yl]-4-hydroxy-2 H -1-benzothiopyran-2-one'):
        'Difethialone (ISO); 3-[3-(4′-bromobiphenyl-4-yl)-1,2,3,4-tetrahydronaphthalen-1-yl]-4-hydroxy-2H-1-benzothiopyran-2-one',
    ('UK', 'prohibited', '1705', "Acetamiprid (ISO); (1E)-N-[(6-chloropyridin-3-yl)methyl]-N'-cyano-N-methylethanimidamide; (E)-N 1 -[(6-chloro-3-pyridyl)methyl]-N 2 -cyano-N 1 – methylacetamidine"):
        "Acetamiprid (ISO); (1E)-N-[(6-chloropyridin-3-yl)methyl]-N'-cyano-N-methylethanimidamide; (E)-N1-[(6-chloro-3-pyridyl)methyl]-N2-cyano-N1-methylacetamidine",
    ('UK', 'restricted', '286', 'C 16 -alkyltrimethylammonium chloride'):
        'C16-alkyltrimethylammonium chloride',
    ('UK', 'restricted', '286', 'C 18 -alkyltrimethylammonium chloride'):
        'C18-alkyltrimethylammonium chloride',
    ('UK', 'restricted', '287', 'C 22 -alkyltrimethylammonium chloride'):
        'C22-alkyltrimethylammonium chloride',
    ('UK', 'uv_filter', '34', '11,1’-(1,4-piperazinediyl)bis[1-[2-[4-(diethylamino)-2-hydroxybenzoyl]phenyl]-methanone'):
        '1,1’-(1,4-piperazinediyl)bis[1-[2-[4-(diethylamino)-2-hydroxybenzoyl]phenyl]-methanone',
    # 2026-12-21 (처음부터 독립 검토): ASEAN PDF 글자 인식에서 대문자 I가 소문자 l로 읽힘 → 같은 번호 EU·영국 표기대로
    ('ASEAN', 'prohibited', '34', 'lmperatorin (9-(3-methylbut-2-enyloxy) furo(3,2-g) chromen-7-one)'):
        'Imperatorin (9-(3-methylbut-2-enyloxy) furo(3,2-g) chromen-7-one)',
    # 2026-12-21 (최종 값 검토): PDF 줄바꿈 하이픈 공백(멕시코 색소 4)·영국 HTML 기울임 글자 앞뒤 공백(금지 6) → 같은 번호 ASEAN·EU 표기대로
    ('MX', 'colorant', '240', '2-Cloro-6-etilamino-4- nitrofenol'): '2-Cloro-6-etilamino-4-nitrofenol',
    ('MX', 'colorant', '255', '2,6- Dimetoxi-3,5- piridindiamina y su clorhidrato'): '2,6-Dimetoxi-3,5-piridindiamina y su clorhidrato',
    ('MX', 'colorant', '288', '2-hidroxietilamino-5- nitroanisol'): '2-hidroxietilamino-5-nitroanisol',
    ('MX', 'colorant', '291', 'Hidroxietil-2-nitro -p-toluidina'): 'Hidroxietil-2-nitro-p-toluidina',
    ('UK', 'prohibited', '1478', '2-Methyl-5-tert -butylthiophenol'): '2-Methyl-5-tert-butylthiophenol',
    ('UK', 'prohibited', '1536', 'Dimoxystrobin (ISO); ( E )-2-(methoxyimino)-N -methyl-2-[α-(2,5-xylyloxy)- o -tolyl]acetamide'):
        'Dimoxystrobin (ISO); (E)-2-(methoxyimino)-N-methyl-2-[α-(2,5-xylyloxy)-o-tolyl]acetamide',
    ('UK', 'prohibited', '1553', 'Di-tert -butyl peroxide'): 'Di-tert-butyl peroxide',
    ('UK', 'prohibited', '1594', 'Spiroxamine (ISO); 8-tert -butyl-1,4-dioxaspirol[4.5]decan-2-ylmethyl(ethyl)(propyl)amine'):
        'Spiroxamine (ISO); 8-tert-butyl-1,4-dioxaspirol[4.5]decan-2-ylmethyl(ethyl)(propyl)amine',
    ('UK', 'prohibited', '1609', 'Triadimenol (ISO); (1 RS ,2 RS ;1 RS ,2 SR )-1-(4-chlorophenoxy)-3,3-dimethyl-1-(1 H -1,2,4-triazol-1-yl)butan-2-ol; α - tert -butyl- β -(4-chlorophenoxy)-1 H -1,2,4-triazole-1-ethanol'):
        'Triadimenol (ISO); (1RS,2RS;1RS,2SR)-1-(4-chlorophenoxy)-3,3-dimethyl-1-(1H-1,2,4-triazol-1-yl)butan-2-ol; α-tert-butyl-β-(4-chlorophenoxy)-1H-1,2,4-triazole-1-ethanol',
    ('UK', 'prohibited', '1615', 'Quizalofop-p -tefuryl (ISO); (+/–) tetrahydrofurfuryl ( R )-2-[4-(6-chloroquinoxalin-2-yloxy)phenyloxy]propionate'):
        'Quizalofop-p-tefuryl (ISO); (+/–) tetrahydrofurfuryl (R)-2-[4-(6-chloroquinoxalin-2-yloxy)phenyloxy]propionate',
}
n_name_fix = 0; _name_fix_used = set()
for r in rows:
    key = (r['jurisdiction_code'], r['list_type'], r['ref_no'], r['raw_name'])
    new = NAME_FIX.get(key)
    if not new: continue
    _name_fix_used.add(key)
    new, memo, dedup_old = (new, "목록 정정: 원래 표기 '{old}'", True) if isinstance(new, str) else new
    rename(r, new, memo.format(old=r['raw_name']), dedup_old); n_name_fix += 1
require(_name_fix_used == set(NAME_FIX), set(NAME_FIX) - _name_fix_used)   # 같은 이름이 출처별로 두 번 있는 행(MX 2010·현행 등)도 함께 고침
print(f'깨진 이름 정정 {n_name_fix}')
require(UK_TEXT_USED == set(UK_TEXT_FIX), ('영국 글자 고침 사전에 원본에서 안 찾아진 항목', set(UK_TEXT_FIX) - UK_TEXT_USED))
require(set(SUBSCRIPT_USED) == {b for b, _ in SUBSCRIPT_FIX} | {'H O … 2 2'},
        ('아래첨자 고침 규칙 중 안 쓰인 것', {b for b, _ in SUBSCRIPT_FIX} - set(SUBSCRIPT_USED)))
print(f'ASEAN II 원본 칸 정정 {n_asean_fix}항목')
print(f'ASEAN 묶음 행 나눔 {n_asean_split} · 안 나눔 {asean_unsplit}')
n_cas_unlinked = 0
SODIUM_BORATE_PIECES = ('Sodium borate, disodium tetraborate anhydrous', 'Disodium tetraborate decahydrate; borax decahydrate')   # [8] 1330-43-4 · [11] 1303-96-4
for r in rows:
    mn = r.get('_match') or r['_names']   # 연결은 하위 물질 자기 이름만, 원문 표 포함 여부(_names)는 묶음 전체 이름으로
    iid, how = match(r['jurisdiction_code'], mn, r['_cas'])
    if iid and how != '표준명' and cas_conflict(iid, mn, r['_cas']):
        iid, how = None, f'CAS 불일치로 연결 안 함(이름 일치 후보 {iid})'; n_cas_unlinked += 1
    # 2026-12-22: 원문 이름이 '4-Methylbenzylidene Camphor; 3-(4'-methylbenzylidene)-camphor'처럼 같은 물질의 다른 이름을 ';'로 이은 행은
    #   통째 이름으로는 못 찾아 미연결이었음(ASEAN 금지 1723 4-MBC가 식약처 보충 '제한' 행에만 연결되던 원인)
    #   → 못 찾았을 때만 ';' 조각마다 찾아 보고, 찾은 조각이 모두 같은 성분 하나를 가리킬 때만 연결(다른 물질이 섞인 묶음은 그대로 미연결)
    if not iid and not how.startswith('CAS 불일치'):
        # 괄호로 감싼 조각 '(p-Cresidine)'은 괄호를 벗김 — 그대로 두면 비교 키(nkey)가 빈칸이 되어 INCI가 통째 괄호인
        #   ING01958과 엉뚱하게 이어짐(2026-12-22 확인). 키가 빈 조각은 버림
        pieces = [p for p in semicolon_pieces(mn) if nkey(p) and skey(p)]
        hits = {match(r['jurisdiction_code'], [p])[0] for p in pieces} - {None}
        if len(hits) == 1 and not cas_conflict(next(iter(hits)), pieces, r['_cas']):
            iid, how = next(iter(hits)), "이름 조각(';') 일치"
    # 2026-12-20: EU·UK 금지 1396 붕사 조각 [8](CAS 1330-43-4)·[11](1303-96-4)은 소듐보레이트.
    #   근거: 식약처 제한성분 자료(mfds_restricted_ingredients.csv) 표준명 '소듐보레이트' CAS '1303-96-4 (hydrous), 1330-43-4'
    #   (ingredients 쪽 cas_no가 빈칸이라 CAS로 못 찾음)
    #   조각별 CAS가 묶음 전체 목록일 수 있어 조각 이름으로 고름
    if not iid and r['jurisdiction_code'] in ('EU', 'UK') and r['ref_no'] == '1396' and r['raw_name'].startswith(SODIUM_BORATE_PIECES):
        iid, how = by_ko.get('소듐보레이트'), '수동(식약처 제한성분 CAS)'
    # 2026-12-20: 영국 1506은 식약처 고시명 조각 후보가 2개라 미연결로 남아 있었음 → EU 1506과 같이 조각 이름으로
    #   (ASEAN 1506도 물질별로 나눈 뒤 같은 이유로 염산염이 미연결 → 같이 적용)
    if not iid and r['jurisdiction_code'] in ('UK', 'ASEAN') and r['ref_no'] == '1506':
        ko = '하이드록실아민설페이트' if 'sulfate' in r['raw_name'] else '하이드록실아민에이치씨엘' if 'hydrochloride' in r['raw_name'] else None
        if ko: iid, how = by_ko.get(ko), '수동(EU 1506 조각과 같은 물질)'
    # 2026-12-21: EU 제한 167 l-리모넨은 성분 CAS 목록에 l-형 번호(5989-54-8)가 없어 'CAS 불일치'로 미연결이었음.
    #   같은 번호 영국 원문(uk_annex_III 232행)의 공식 용어(glossary_name)가 'Limonene'이고, EU 88(d-)·168(dl-)·UK 167은 리모넨에 연결 → 같게
    if not iid and r['jurisdiction_code'] == 'EU' and r['list_type'] == 'restricted' and r['ref_no'] == '167' and 'l-limonene' in r['raw_name']:
        n_cas_unlinked -= how.startswith('CAS 불일치')
        iid, how = by_ko.get('리모넨'), '수동(영국 같은 번호 공식 용어 Limonene)'
    # 2026-12-20: 고시 원문 p.124가 포타슘하이드로젠설파이트에 붙인 CAS 23873-77-0은
    #   같은 고시 p.94에서 포타슘설파이트 번호(10117-38-1, 23873-77-0). 같은 물질 포타슘바이설파이트는 p.94에서 4429-42-9(EU·UK 7773-03-7)
    #   → 원본 고시 CAS 표기 오류로 보고 CAS로 연결하지 않음. 2026-12-23 포타슘바이설파이트를 사전에 추가해 LATE_LINK에서 이름으로 연결
    if r['jurisdiction_code'] == 'KR' and r['raw_name'] == '포타슘하이드로젠설파이트':
        iid, how = None, 'CAS로 연결 안 함: 원본 고시 CAS 표기 오류 의심(LATE_LINK에서 이름으로 연결)'
    # 2026-12-21: EU 색소 28(CI 15865 '… and its insoluble barium, strontium and zirconium lakes, salts and pigments')은
    #   EU 관할 고시명 사전에 없어 미연결, 같은 번호 영국 28은 관할 무관 고시명 사전 'CI 15865'로 적색405호(CI 15865:2)에 연결 → EU도 같게
    if not iid and r['jurisdiction_code'] == 'EU' and r['list_type'] == 'colorant' and r['ref_no'] == '28':
        ids = notice2ids_any.get(skey('CI 15865'), set())
        require(len(ids) == 1, ('EU 색소 28 고시명 사전', ids))
        iid, how = next(iter(ids)), '수동(영국 같은 번호와 같은 식약처 고시명 CI 15865)'
    if r['jurisdiction_code'] == 'MX' and r['raw_name'] in MX_INCI_FIX:
        inci = MX_INCI_FIX[r['raw_name']]; require(inci in ING_BY_INCI0, ('MX_INCI_FIX 성분 없음', inci))
        iid, how = ING_BY_INCI0[inci], '수동(스페인어 일반명 ↔ INCI 대조)'; MX_FIX_USED.add(r['raw_name'])
    if not iid and r['jurisdiction_code'] == 'MX':
        iid = match_es(r['raw_name'])
        if iid: how = 'INCI(스페인어 일반명 규칙 변환)'; N_ES[r['list_type']] += 1
    # 2026-12-21 (1d0a6ea 독립 검토): 'X y sus sales'(그 염류)는 EU·ASEAN 'X and its salts'처럼 본체 X에 연결(관할 사이 같은 방식)
    #   — 전에는 묶음이라 통째 미연결이어서 살리실산(보존제 6·제한 9)·벤조익애씨드 등으로 MX 규제가 안 나왔음
    if not iid and r['jurisdiction_code'] == 'MX':
        mb = re.match(r'^(.+?)\s+y sus?\b', es_strip(r['raw_name']))   # 'y su sal de sodio'(단수)도
        iid = match_es(mb.group(1)) if mb else None
        if iid: how = "INCI(스페인어 일반명 규칙 변환, 'y sus …' 앞 본체)"; N_ES[r['list_type'] + '(본체)'] += 1
    r['ingredient_id'] = iid or ''; r['_how'] = how
require(MX_FIX_USED == set(MX_INCI_FIX), ('MX_INCI_FIX 중 원문에서 안 찾아진 이름', set(MX_INCI_FIX) - MX_FIX_USED))
print('멕시코 스페인어 일반명 → INCI 변환으로 연결:', dict(N_ES), '· 수동 대조', len(MX_FIX_USED))

# 2026-12-20: 여러 물질을 묶은 EU·UK 항목이 구성원 하나에만 연결되던 것
#   → 구성원 목록 칸(EU INCI 칸·영국 glossary 칸·색소 CI 칸)을 조각으로 나눠 조각마다 연결해 보고, 서로 다른 성분 2개 이상에 연결되면
#     묶음으로 보고 조각별 행으로 바꿈(raw_name = 조각 이름, conditions 앞 '원문묶음: …'). 2개 미만이면 동의어로 보고 그대로
#   조각 나누기: ';'·줄바꿈, 그리고 같은 첫 단어(속명)가 다시 나오는 곳('… Needle Extract Abies Pectinata Needle Oil')
#   영국 원문은 구성원마다 이어지는 줄이 따로 있어(땅콩 306 등) 아래 5번 합치기에서 같은 방식으로 나눔
MEMBER_CELL_FIX = {'Aluminum stearate Zinc stearate Magnesium stearate Calcium stearate':
                   ['Aluminum stearate', 'Zinc stearate', 'Magnesium stearate', 'Calcium stearate']}   # EU·UK 색소 150: 칸 안 구분자 없음
# 2026-12-21: 쉼표·'/'·'(and)'로 나열한 칸('Sorbic acid, calcium sorbate, sodium sorbate, potassium sorbate',
#   'Potassium hydroxide/ sodium hydroxide', 'Methylchloroisothiazolinone (and) Methylisothiazolinone')과
#   구분자 없이 공백으로 나열한 칸('Retinol Retinyl Acetate Retinyl Palmitate', '4-Hydroxybenzoic acid methylparaben …')도 나눔.
#   전에는 ';'·줄바꿈만 나눠 파라벤·소르베이트·벤조에이트·NaOH·MCI/MI·레티놀 등 흔한 성분이 EU·UK 규제 행에 하나도 연결되지 않았음
#   공백 나열은 낱말을 앞에서부터 성분 이름 사전(by_name, 후보 1개인 이름)으로 남김없이 덮을 수 있을 때만(가장 적은 조각) 나눔
def dict_split(p, jur):
    w = p.split(' ')
    if len(w) < 2 or match(jur, [p])[0]: return [p]
    best = {0: []}
    for i in range(len(w)):
        if i not in best: continue
        for j in range(i + 1, len(w) + 1):
            k = nkey(' '.join(w[i:j]))
            if k and len(by_name.get(k, ())) == 1 and (j not in best or len(best[j]) > len(best[i]) + 1): best[j] = best[i] + [' '.join(w[i:j])]
    return best[len(w)] if len(best.get(len(w), ())) >= 2 else [p]
def member_pieces(cell, known=(), jur='EU'):
    cell = clean(cell)
    if cell in MEMBER_CELL_FIX: return MEMBER_CELL_FIX[cell]
    cell = re.sub(r'\s*\(\s*\d{1,2}\s*\)$|\s+[a-z]$', '', cell)   # 칸 끝 각주 '(17 )'·영국 각주 글자 ' q'
    out = []
    for p in re.split(r'\s*[;\n]\s*|,\s+|\s+\(and\)\s+', cell):
        w = p.split(' ')[0] if p else ''
        out += re.split(r'\s+(?=' + re.escape(w) + r'\b)', p) if len(w) >= 3 and w[0].isupper() else [p]
    out2 = []
    for x in out:   # 'A b/ C d': 양쪽이 각각 다른 성분 하나에 연결될 때만('Leaf/Stem Extract'·'Styrene/Acrylates copolymer' 같은 한 이름은 그대로)
        sl = re.split(r'\s*/\s*', x)
        ids = [match(jur, [y])[0] for y in sl] if len(sl) == 2 else []
        out2 += sl if ids and all(ids) and ids[0] != ids[1] else [x]
    out = [dehyph(re.sub(r'\s*\(\s*\d{1,2}\s*\)$|\s+[a-z]$', '', clean(x).strip(' ,')).strip(' ,')) for x in out2]
    # 구분자 없이 붙은 조각('… Sprout Extract Hydrogenated Peanut Oil Peanut Acid')은 같은 번호 영국 구성원 이름으로 나눔(글자가 남김없이 맞을 때만)
    if known:
        rx = re.compile('|'.join(re.escape(k) for k in sorted(known, key=len, reverse=True)), re.I)
        out2 = []
        for x in out:
            hits = rx.findall(x)
            out2 += hits if len(hits) > 1 and _letters(''.join(hits)) == _letters(x) else [x]
        out = out2   # 끝 각주 '(19)'·영국 각주 글자 ' o'
    out = [y for x in out for y in dict_split(x, jur)]
    return list(dict.fromkeys(x for x in out if x))
# 2026-12-21: 보존제 59 'Citric acid (and) Silver citrate'는 은 시트레이트 복합체 한 물질 → 나누지 않음(시트르산 자체를 보존제 한도에 잇지 않게)
MEMBER_NO_SPLIT = {('preservative', '59')}
# 2026-12-21: 일본 별표 보존제의 묶음 항목은 원문에 구성원 이름이 없고 종류 이름만 있음(영문 기준 PDF 5쪽 'Benzoate' 등,
#   일본어 고시 PDF 7·9쪽 '安息香酸塩類'·'サリチル酸塩類'·'ソルビン酸及びその塩類'·'デヒドロ酢酸及びその塩類'·
#   'パラオキシ安息香酸エステル及びそのナトリウム塩'(모두 '合計量として')·'メチルクロロイソチアゾリノン・メチルイソチアゾリノン液')
#   → 그 종류에 드는 성분 사전(INCI) 이름을 구성원으로 적음. 전에는 파라벤·소르베이트·벤조에이트 등이 JP 규제에 하나도 연결되지 않았음
#   파라벤은 원문대로 에스터와 '나트륨염'만(포타슘염 제외). 한 번도 안 쓰인 항목이 있으면 멈춤
_PARABENS = ['Methylparaben', 'Ethylparaben', 'Propylparaben', 'Butylparaben', 'Isopropylparaben', 'Isobutylparaben']
JP_MEMBERS = {
    'Benzoate': ['Sodium Benzoate', 'Potassium Benzoate', 'Calcium Benzoate', 'Magnesium Benzoate', 'Ammonium Benzoate'],
    'Salicylate': ['Sodium Salicylate', 'Potassium Salicylate', 'Calcium Salicylate', 'Magnesium Salicylate', 'MEA-Salicylate', 'TEA-Salicylate'],
    'Sorbic acid and sorbate': ['Sorbic Acid', 'Sodium Sorbate', 'Potassium Sorbate', 'Calcium Sorbate'],
    'Dehydroacetic acid and dehydroacetate': ['Dehydroacetic Acid', 'Sodium Dehydroacetate'],
    'p-Oxybenzoic acid esters and their sodium salts': _PARABENS + ['Sodium ' + x for x in _PARABENS],
    'Methylchloro isothiazolinone and methyl isothiazolinone solution': ['Methylchloroisothiazolinone', 'Methylisothiazolinone'],
}
JP_MEMBERS_USED = set()
def member_cell(r):
    if r['jurisdiction_code'] == 'JP' and r['list_type'] == 'preservative' and r['source_id'] != SRC['MFDS'] and r['raw_name'] in JP_MEMBERS:
        JP_MEMBERS_USED.add(r['raw_name']); return '; '.join(JP_MEMBERS[r['raw_name']])
    if r['jurisdiction_code'] not in ('EU', 'UK') or r['source_id'] == SRC['MFDS'] or len(r['_names']) < 2: return ''
    if (r['list_type'], r['ref_no']) in MEMBER_NO_SPLIT: return ''
    if r['conditions'].startswith('원문묶음'): return ''   # 이미 원문 '[1] [2]' 번호로 나눈 조각(같은 물질의 다른 이름이 ';'로 붙어 있음)
    if r['list_type'] == 'colorant':
        ci = next((re.sub(r'^CI\s+', '', clean(n)) for n in r['_names'] if re.sub(r'^CI\s+', '', clean(n)) in MEMBER_CELL_FIX), '')
        if ci: return ci
    return r['_names'][1]
_uk_members = collections.defaultdict(set)   # (list_type, ref_no) → 영국 glossary 이름들
_uk_by_name = collections.defaultdict(set)   # (list_type, ref_no, 원문명 글자) → 영국 이어지는 줄 glossary 이름들
for r in rows:   # 2026-12-21: 같은 조건으로 두 번 돌던 루프를 하나로
    if r['jurisdiction_code'] == 'UK' and len(r['_names']) > 1 and clean(r['_names'][1]):
        g = re.sub(r'\s+[a-z]$', '', clean(r['_names'][1]).strip(' ,'))
        _uk_members[(r['list_type'], r['ref_no'])].add(g)
        _uk_by_name[(r['list_type'], r['ref_no'], _letters(r['raw_name']))].add(g)
split_rows, n_bundle = [], 0
for r in rows:
    pieces = member_pieces(member_cell(r), _uk_members.get((r['list_type'], r['ref_no']), ()) if r['jurisdiction_code'] == 'EU' else (),
                           r['jurisdiction_code']) if member_cell(r) else []
    from_uk = False
    if len(pieces) < 2 and r['jurisdiction_code'] == 'EU' and not r['conditions'].startswith('원문묶음'):
        # EU 표에 구성원 칸이 비었는데 같은 번호·같은 원문명의 영국 원문에 구성원 줄이 따로 있으면(보존제 44 등) 그 이름들로
        uk = sorted(_uk_by_name.get((r['list_type'], r['ref_no'], _letters(r['raw_name'])), ()))
        if len(uk) >= 2: pieces, from_uk = uk, True
    linked = {}
    if len(pieces) >= 2:
        for p in pieces:
            pid, phow = match(r['jurisdiction_code'], [p])
            linked[p] = (pid, phow)
    if len({v[0] for v in linked.values() if v[0]}) < 2:
        split_rows.append(r); continue
    n_bundle += 1
    for p in pieces:
        pid, phow = linked[p]
        jp = r['jurisdiction_code'] == 'JP'
        # 2026-12-21 (독립 검토): 일본 'MCI/MI 액' 기준(원문 각주 *3)은 MCI 1.0~1.3% + MI 0.30~0.42% 혼합 수용액에 대한 것
        #   → MI 구성원 행을 두면 같은 표 3-2의 MI 단독 행(씻어내지 않는 제품 0.01)과 모순 → MCI 행만 남기고 메모
        if jp and r['raw_name'].startswith('Methylchloro isothiazolinone and methyl') and p == 'Methylisothiazolinone': continue
        q = dict(r, raw_name=p, ingredient_id=pid or '', _how=phow, _names=[p] + r['_names'], _match=None, _bundle=r['raw_name'],
                 conditions=join_memo(f"원문묶음: {r['jurisdiction_code']} 표 {r['ref_no'] or '번호없음'}번 '{r['raw_name']}'의 구성원"
                                      + (' (구성원 이름은 같은 번호 영국 원문 줄)' if from_uk else '')
                                      + (' (원문에 구성원 이름이 없어 종류에 드는 성분 사전 이름으로 나눔)' if jp else ''), r['conditions']))
        # 일본 '합계 1.0 g'(100g당)은 구성원 합계 한도 → 각 구성원 행 한도로(KR 묶음 '(묶음 성분 합계)'와 같은 방식)
        mj = re.search(r'상한_100g당: 합계 (\d+(?:\.\d+)?) g', r['conditions']) if jp and not r['max_conc_pct'] else None
        if mj: q['max_conc_pct'] = f'{float(mj.group(1)):.4f}'.rstrip('0').rstrip('.'); add_memo(q, '한도는 묶음 성분 합계', front=False)
        if jp and r['raw_name'].startswith('Methylchloro isothiazolinone and methyl'):
            add_memo(q, 'MCI/MI 혼합 수용액 기준(MI 단독은 같은 표 3-2의 별도 행)', front=False)
        split_rows.append(q)
print(f'묶음 항목 → 구성원별 행: {n_bundle}항목 → {sum(1 for q in split_rows if q.get("conditions", "").startswith("원문묶음: ") and "의 구성원" in q["conditions"][:400])}행')
require(JP_MEMBERS_USED == set(JP_MEMBERS), ('일본 묶음 구성원 사전 중 원문에서 안 찾아진 항목', set(JP_MEMBERS) - JP_MEMBERS_USED))
rows = split_rows
# 2026-12-21: 원문 행 이름이 식약처 고시명과 같은데 그 고시명이 여러 성분(묶음)을 가리켜 '식약처 고시명 후보 N개'로 통째 미연결이던 행
#   (예: EU·UK III 62 'Trialkylamines, trialkanolamines and their salts', JP 별표 'p-Oxybenzoic acid esters and their sodium salts',
#    KR 별표1 '…Cedrus atlantica의 오일 및 추출물') → 식약처가 그 고시명에 대응시킨 성분마다 구성원 행(원문 행의 한도·범위·조건 그대로)
#   전에는 원문 행은 미연결, 같은 고시명의 식약처 보충 행은 '원문 표에 있음'으로 빠져 구성원 성분이 그 관할 규제 행을 하나도 못 가졌음
ING_NAME = {r['ingredient_id']: r for r in I}
def notice_members(jur, names):
    for n in names:
        ids = notice2ids.get((jur, skey(n))) or (notice2ids_any.get(skey(n)) if jur in ('UK',) else None)
        if ids and len(ids) > 1: return sorted(ids)
    return []
#   단, 구성원이 그 물질 자체가 아니라 그 물질을 '함유할 수 있는' 원료이거나 원문 예외에 대부분 해당하는 묶음은 나누지 않음(미연결 유지)
#   — 푸로쿠마린(라임·자몽 추출물 40개, 원문 '천연 에센스의 정상 함량은 제외'), 사프롤(사사프라스 원료, 100ppm 이하 제외),
#     인체 유래 세포·조직(재조합 rh-올리고펩타이드·헤어케라틴까지 포함, KR은 안전기준 맞는 배양액 제외), 동물 유래 1·2범주 물질(동물 종·부위 조건)
# 2026-12-24 (#87): 멕시코 아민류 묶음은 원문에 구성원 이름이 없고 식약처 자료에 멕시코가 없어 통째 미연결이던 것
#   → 뜻이 같은 EU 항목의 구성원을 따름(제한 33·56·84번 = EU III 60·61·62번)
MX_AS_EU = {'33': 'Fatty acid dialkylamides and dialkanolamides', '56': 'Monoalkylamines, monoalkanolamines and their salts',
            '84': 'Trialkylamines, trialkanolamines and their salts', '84-2': 'Trialkylamines, trialkanolamines and their salts'}
MX_AS_EU_USED = set()
NOTICE_BUNDLE_SKIP = re.compile(r'^(Furocoumarines|Safrole|Cells, tissues or products of human origin|Category 1 material|사프롤|인체 세포)')
# 2026-12-21 (7a2e74a·345e7e6 독립 검토): 식약처 대응표 구성원 중 원문 항목 범위 밖인 것을 뺌
#   ① 'X oil and extract'(EU·UK III 113 Pinus pinaster·116 Pinus cembra)는 원문 INCI 칸이 'Twig Leaf Oil; Twig Leaf Extract'로 부위를 정함
#      → 구성원 INCI 낱말이 원문 INCI 칸 낱말 안에 다 들어갈 때만 남김(껍질·씨·목부 추출물, 수소첨가 씨 오일은 뺌)
#   ② 아래 사전: 원문이 단일 물질이나 특정 염만 적은 경우
NOTICE_MEMBER_DROP = [
    (('JP',), r'^Isopropylmethylphenol$', 'ISOPROPYL CRESOLS', '원문은 단일 물질 이소프로필메틸페놀(= o-사이멘-5-올), 아이소프로필크레솔은 이성질체 혼합물'),
    (('EU', 'UK'), r'^Benzene-methanaminium.*disodium salt', 'ALPHAZURINE FG', '원문은 이나트륨염(E 133 순도 기준), 청색205호는 암모늄염이라 범위 밖'),
    (('KR',), r'^쿠민\(Cuminum cyminum\) 열매 오일및 추출물$', 'CUMINUM CYMINUM (CUMIN) SEED POWDER', '원문은 열매 오일·추출물, 씨 가루는 범위 밖')]
#   ③ 원문이 적었는데 식약처 대응표에 빠진 구성원(ASEAN VII 6 'its potassium, sodium and triethanolamine salts'의 TEA 염)
#   2026-12-23: ASEAN III 1a의 CAS는 붕산 것이지만 이름은 '붕산·붕산염·사붕산염' 전체 → 붕산 하나로 잇지 않고 식약처 구성원 6개에 붕산을 더함
NOTICE_MEMBER_ADD = {('ASEAN', 'uv_filter', '6'): ['TEA-PHENYLBENZIMIDAZOLE SULFONATE'], ('ASEAN', 'restricted', '1a'): ['BORIC ACID']}
NM_DROP_USED, NM_ADD_USED, n_nm_part = set(), set(), 0
ING_BY_INCI = {g['inci_name']: g['ingredient_id'] for g in I if g['inci_name']}
def _words(s): return set(re.findall(r'[A-Z0-9]+', clean(s).upper()))
out_rows, n_notice_bundle = [], 0
for r in rows:
    mem = notice_members(r['jurisdiction_code'], r.get('_match') or r['_names']) \
        if not r['ingredient_id'] and r['source_id'] != SRC['MFDS'] and r['_how'].startswith('식약처 고시명 후보') \
        and not NOTICE_BUNDLE_SKIP.match(r['raw_name']) else []
    mx_as_eu = MX_AS_EU.get(r['ref_no']) if r['jurisdiction_code'] == 'MX' and r['list_type'] == 'restricted' and not r['ingredient_id'] else None
    if mx_as_eu:
        mem = notice_members('EU', [mx_as_eu]); MX_AS_EU_USED.add(r['ref_no'])
        require(mem and re.search(r'amina|amida', r['raw_name'], re.I), ('멕시코 아민류 묶음이 EU 구성원과 이어지지 않음', r['ref_no'], r['raw_name']))
    dropped = []
    if mem and re.search(r'\boil and extract\b', r['raw_name'], re.I) and r['jurisdiction_code'] in ('EU', 'UK') and clean(r['_names'][1] if len(r['_names']) > 1 else ''):
        cell = _words(r['_names'][1])
        keep = [i for i in mem if _words(ING_NAME[i]['inci_name']) <= cell]
        dropped += [(i, f"원문 INCI 칸 '{clean(r['_names'][1])}' 범위 밖 부위") for i in mem if i not in keep]
        mem = keep; n_nm_part += 1
    for k, (jurs, rx, inci, why) in enumerate(NOTICE_MEMBER_DROP):
        if mem and r['jurisdiction_code'] in jurs and re.search(rx, r['raw_name']):
            hit = [i for i in mem if ING_NAME[i]['inci_name'] == inci]
            if hit: NM_DROP_USED.add(k); dropped += [(i, why) for i in hit]; mem = [i for i in mem if i not in hit]
    add = NOTICE_MEMBER_ADD.get((r['jurisdiction_code'], r['list_type'], r['ref_no']), []) if mem else []
    for inci in add:
        require(inci in ING_BY_INCI, ('NOTICE_MEMBER_ADD 성분 없음', inci)); NM_ADD_USED.add((r['jurisdiction_code'], r['list_type'], r['ref_no']))
        if ING_BY_INCI[inci] not in mem: mem = sorted(mem + [ING_BY_INCI[inci]])
    if not mem: out_rows.append(r); continue
    n_notice_bundle += 1
    drop_memo = ' · '.join(f"구성원에서 뺌: {ING_NAME[i]['inci_name'] or ING_NAME[i]['name_ko']}({w})" for i, w in dropped)
    # 일본 '합계 0.0020 g'(100g당)은 구성원 합계 한도 → 구성원 행 한도로(일본 보존제 묶음 JP_MEMBERS와 같은 방식)
    mj = re.search(r'상한_100g당: 합계 (\d+(?:\.\d+)?) g', r['conditions']) if r['jurisdiction_code'] == 'JP' and not r['max_conc_pct'] else None
    for iid in mem:
        g = ING_NAME[iid]; nm = g['name_ko'] if r['jurisdiction_code'] == 'KR' or not g['inci_name'] else g['inci_name']
        out_rows.append(dict(r, raw_name=nm, ingredient_id=iid, _how='식약처 고시명 묶음 구성원', _names=[nm] + r['_names'], _match=None, _bundle=r['raw_name'],
                             conditions=join_memo(f"원문묶음: {r['jurisdiction_code']} 표 {r['ref_no'] or '(번호 없음)'}번 '{r['raw_name']}'의 구성원"
                                                  f"(구성원은 식약처가 같은 고시명에 대응시킨 성분 {len(mem)}개)"
                                                  + (' · 멕시코 원문에 구성원 이름이 없어 같은 뜻의 EU 항목 구성원을 따름' if mx_as_eu else '')
                                                  + (f" · {drop_memo}" if drop_memo else '')
                                                  + (f" · 원문 구성원 {'붕산은' if ING_NAME[iid]['inci_name'] == 'BORIC ACID' else 'TEA 염은'} " + '식약처 대응표에 없어 더함' if ING_NAME[iid]['inci_name'] in add else ''), r['conditions'])))
        if mj: out_rows[-1]['max_conc_pct'] = f'{float(mj.group(1)):.4f}'.rstrip('0').rstrip('.'); add_memo(out_rows[-1], '한도는 묶음 성분 합계', front=False)
require(MX_AS_EU_USED == set(MX_AS_EU), ('멕시코 아민류 묶음 중 원문에서 못 찾은 번호', set(MX_AS_EU) - MX_AS_EU_USED))
require(NM_DROP_USED == set(range(len(NOTICE_MEMBER_DROP))) and NM_ADD_USED == set(NOTICE_MEMBER_ADD), ('묶음 구성원 빼기·더하기 사전 중 안 쓰인 항목', NM_DROP_USED, NM_ADD_USED))
print(f'묶음 구성원 부위 거르기(oil and extract) {n_nm_part}항목')
print(f'식약처 고시명 묶음 원문 행 → 구성원별 행: {n_notice_bundle}항목 → {sum(1 for q in out_rows if q.get("_how") == "식약처 고시명 묶음 구성원")}행')
rows = out_rows

# 2026-12-21 (1d0a6ea 독립 검토): 원문 행 연결·구조 보강 — 아래 식약처 보충 중복 판정(covered) 전에 해야 보충 중복도 함께 줄어듦
#   ① CI 번호: 원문 이름에 'CI nnnnn'이 하나뿐이고 그 번호를 별칭으로 가진 성분이 하나뿐이면 연결(':n' 레이크 표기는 다른 물질이라 정확히 같을 때만)
#      — 성분 CAS가 빈칸이라 CAS로 못 찾던 염모제 조건부 금지 색소(EU·UK·ASEAN II 1335~1367)·III 214·326 등
#   ② ASEAN: 원문 이름 = 화학명 뒤에 INCI를 이어 쓴 형태('Tin difluoride Stannous fluoride') → 이름 끝부분이 성분 하나의 INCI와 정확히 같으면 연결
#      ('INCI Name : X'는 X, 끝 '(nano)'·붙은 'CAS No…'는 뺌)
#   ③ 이름 규칙으로 못 찾는 몇 행은 사람이 원문 CAS로 대조한 표(LATE_LINK)
#   ④ 혼합물 'HC Red No 10 + HC Red No 11'·쉼표로 남은 구성원 조각('Chlorhexidine digluconate, Chlorhexidine dihydrochloride')은 구성원별 행으로
#   ⑤ MCI/MI 3:1 혼합물 기준은 MCI 행에만(MI 단독은 EU·UK V 57·ASEAN VI 57 별도 행) — 일본(2026-12-21)과 같은 방식
#   ⑥ EU II 1397: 팀표 한 행에 1397·1398·1399와 'Trimethyl borate [10]'(= 1764)이 합쳐져 있음 → 영국 원문 번호로 나누고 1764 중복은 뺌
#   ⑦ 영국 원문의 이름 조각·표제 줄('Metaflumizone (ISO);', '… including:')은 같은 번호 구성원 행이 따로 있어 성분 행이 아님 → 제외목록
CI_RX = re.compile(r'\bC\.?\s?I\.?\s?(\d{5}(?::\d+)?)(?![\d:])')
CI_IDX = collections.defaultdict(set)
for g in I:
    for n in [g['inci_name']] + pg_arr(g['aliases']):
        mci = re.fullmatch(r'CI\s?(\d{5}(?::\d+)?)', clean(n), re.I)
        if mci: CI_IDX[mci.group(1)].add(g['ingredient_id'])
late = collections.Counter(); late_log = []
def _uniq(d, k):
    v = d.get(k, set()) if k else set()
    return next(iter(v)) if len(v) == 1 else None
def inci_tail(nm):
    """이름 끝부분(가장 긴 것부터)이 성분 하나의 INCI와 정확히 같으면 (ID, 시작 낱말 위치, 낱말들).
    끝부분은 INCI처럼 시작해야 함(대문자·숫자·'p-/o-/m-/N,' — 'picramic acid'·'xylene'·'zinc glutamate'처럼 화학명 중간 낱말은 아님),
    낱말 하나면 숫자·하이픈이 든 화학명만('4-Amino-2-hydroxytoluene', 'p-Aminophenol')"""
    mi = re.search(r'\bINCI Name\s*:\s*(.+)$', nm)
    if mi:
        c = re.sub(r'\s*\(nano\)\s*$', '', re.sub(r'^(.+?) \1 \(nano\)$', r'\1', mi.group(1).strip()))
        ids = by_inci_exact.get(nkey(c))
        if ids and len(ids) == 1: return next(iter(ids)), len(nm.split()), nm.split()
    toks = nm.split()
    for i in range(1, len(toks)):
        c = ' '.join(toks[i:]).strip(' ,;')
        if not re.match(r'(?:[A-Z0-9]|[pom]-|N,)', c): continue
        if len(toks) - i == 1 and not re.search(r'\d|-', c): continue
        if re.search(r'\b(?:of|in|with|except|exception|as|and|or)$', ' '.join(toks[:i]), re.I): continue
        ids = by_inci_exact.get(nkey(c)) if len(nkey(c)) >= 6 else None
        if ids and len(ids) == 1: return next(iter(ids)), i, toks
    return None
def late_link(r, iid, how):
    r['ingredient_id'] = iid; r['_how'] = how; late[how.split('(')[0]] += 1
    late_log.append({'_row': r, '연결 성분': f"{iid} {ING_NAME[iid]['inci_name'] or ING_NAME[iid]['name_ko']}", '방법': how})
LATE_LINK = [   # (관할, 목록, 번호, 원문 이름, INCI, 근거)
    # 2026-12-23 (#58): 띄어쓰기·표기 차이로 남아 있던 같은 물질
    ('KR', 'prohibited', '', '하이드로아비에틸 알코올', 'Hydroabietyl alcohol', '띄어쓰기 차이 · EU·UK·ASEAN 440과 같은 물질'),
    ('KR', 'prohibited', '', 'N,N-디메칠-2,6-피리딘디아민', 'N,N-Dimethyl-2,6-Pyridinediamine', 'EU·UK·ASEAN 1224와 같은 물질'),
    ('KR', 'prohibited', '', 'N,N-디메칠-2,6-피리딘디아민하이드로클로라이드', 'N,N-Dimethyl-2,6-Pyridinediamine', "EU·UK·ASEAN 1224 '… and its HCl salt'와 같은 물질"),
    *[(j, 'prohibited', '1241', 'Disperse Red 15, except as impurity in Disperse Violet 1', 'CI 60710', 'CI 60710 = Disperse Red 15(MX 색소 119 원문 이름)') for j in ('EU', 'UK', 'ASEAN')],
    ('KR', 'prohibited', '', '디스퍼스레드 15', 'CI 60710', 'CI 60710 = Disperse Red 15(MX 색소 119 원문 이름)'),
    ('KR', 'restricted', '', '포타슘하이드로젠설파이트', 'POTASSIUM BISULFITE', '하이드로젠설파이트 = 바이설파이트 · 원문 CAS 23873-77-0은 표기 오류'),
    ('KR', 'prohibited', '', '6-메톡시-N2-메칠-2,3-피리딘디아민하이드로클로라이드', '6-METHOXY-2-METHYLAMINO-3-AMINOPYRIDINE HCL', 'EU·UK·ASEAN 같은 물질 연결과 같게'),
    ('KR', 'restricted', '', '6-메톡시-N2-메칠-2,3-피리딘디아민하이드로클로라이드', '6-METHOXY-2-METHYLAMINO-3-AMINOPYRIDINE HCL', 'EU·UK·ASEAN 같은 물질 연결과 같게'),
    ('ASEAN', 'preservative', '7', 'Biphenyl-2-ol', 'O-PHENYLPHENOL', '원문 CAS 90-43-7 = o-페닐페놀(EU·UK V 7과 같은 물질)'),
    ('ASEAN', 'uv_filter', '26', 'Dimethicodiethylbenzalmalonate', 'POLYSILICONE-15', '원문 CAS 207574-74-1 = 폴리실리콘-15(EU·UK VI 26과 같은 물질)'),
    # 2026-12-21 (재검토 v13): 같은 번호가 다른 관할(EU·UK·ASEAN)에서는 연결됐는데 여기만 미연결인 행 — 이름 규칙(하이픈·띄어쓰기·IUPAC명)으로 못 찾음
    ('ASEAN', 'restricted', '297', '4,5-Diamino-1-(2-hydroxyethyl)-1H-pyrazole sulfate (1:1) 1-Hydroxyethyl-4,5-Diamino Pyrazole Sulfate', '1-HYDROXYETHYL 4,5-DIAMINO PYRAZOLE SULFATE', 'EU·UK III 273과 같게'),
    ('ASEAN', 'restricted', '185', 'Benzene, methyl-Toluene', 'TOLUENE', '이름 끝 INCI Toluene'),
    ('ASEAN', 'restricted', '190', None, 'BRILLIANT BLUE FCF', 'EU III 190과 같게(Acid Blue 9)'),
    ('ASEAN', 'restricted', '283', '3-amino-2-chlor-6-methylphenol 3-amino-4-chloro-6-methylphenol HCl 5-Amino-6-Chloro-O-Cresol 5-Amino-6-Chloro-O-Cresol HCl', '5-AMINO-6-CHLORO-O-CRESOL', 'EU III 283과 같게'),
    ('ASEAN', 'restricted', '305', None, 'ALIZARINE CYANINE GREEN F', 'EU III 290과 같게(Acid Green 25)'),
    ('ASEAN', 'restricted', '306', None, 'ALIZUROL PURPLE', 'EU III 291과 같게(Acid Violet 43)'),
    ('ASEAN', 'restricted', '341', 'Acid Yellow 3', 'QUINOLINE YELLOW WS', 'EU III 326과 같게(CI 47005)'),
    ('ASEAN', 'prohibited', '1385', 'Cis-1-(3-chloroallyl)-3,5,7-triaza-1-azoniaadamantane chloride (cis-CTAC)', 'QUATERNIUM-15', 'UK II 1386과 같게'),
    ('EU', 'prohibited', '1386', 'Cis-1-(3-chlorallyl)-3,5,7-triaza-1-azoniaadamantane chloride (cis-CTAC), quaternium-15', 'QUATERNIUM-15', 'UK II 1386과 같게'),
    ('ASEAN', 'prohibited', '1659', None, 'VINYLTRIS(2-METHOXYETHOXY)SILANE', 'EU II 1659와 같게'),
    ('EU', 'prohibited', '1372', '2-Aminophenol (o-Aminophenol; CI 76520) and its salts', 'O-AMINOPHENOL', 'UK II 1372와 같게'),
    ('EU', 'prohibited', '1643', '4-Amino-3-hydroxytoluene when used as a substance in hair and eyelash dye products', '6-AMINO-M-CRESOL', 'UK II 1643과 같게'),
    ('EU', 'prohibited', '1644', '2-[(4-Amino-2-nitrophenyl)-amino]-benzoic acid when used as a substance in hair and eyelash dye products', "4-AMINO-2-NITRODIPHENYLAMINE-2'-CARBOXYLIC ACID", 'UK II 1644와 같게'),
    ('EU', 'colorant', '147', 'Paprika extract, Capsanthin, capsorubin', 'CAPSANTHIN/CAPSORUBIN', 'UK·ASEAN·MX 같은 색소 연결과 같게'),
    # 2026-12-21 (047cb02 재검토): CI 45370 = 4′,5′-디브로모플루오레세인(원문 화학명이 이 물질의 산 형태). 성분 별칭은 'CI 45370:1'(산 형태 표기)이라
    #   CI 번호 규칙(':n'은 정확히 같을 때만)으로 못 찾음 → JP·MX(CI 45370:1 등색201호) 연결과 같게 사람이 지정
    *[(j, lt, ref, None, 'DIBROMOFLUORESCEIN', 'JP·MX 디브로모플루오레세인(등색201호) 연결과 같게 — 원문 화학명 4′,5′-Dibromo-3′,6′-dihydroxyspiro…xanthen-3-one')
      for j, lt, ref in (('EU', 'prohibited', '1333'), ('UK', 'prohibited', '1333'), ('ASEAN', 'prohibited', '1333'),
                         ('EU', 'colorant', '75'), ('UK', 'colorant', '75'), ('ASEAN', 'colorant', '45370'))],
    # 2026-12-21 (047cb02 재검토 전수): CI 15865 = Pigment Red 48(적색405호, 성분 별칭 'CI 15865:2' 레이크) — EU 색소 28과 같은 방식으로
    #   MX 색소 45(동의어 'Rojo 405 · Rojo permanente F5R')도 같은 성분에
    #   2026-12-21 (2ff02b7 재검토): EU·UK·ASEAN II 1348은 빼고 미연결로 둠 — 원문은 이나트륨염(CAS 3564-21-4)만이고 'lakes, salts' 문구가 없어
    #   칼슘 레이크인 적색405호(CI 15865:2)와 다른 물질(색소 28은 'lakes, salts and pigments'를 포함해서 연결)
    ('MX', 'colorant', '45', None, 'PERMANENT RED F5R', '동의어 Rojo 405 · Rojo permanente F5R — 적색405호'),
    ('EU', 'prohibited', '408', 'Pyrocatechol (Catechol)', 'CATECHOL', 'ASEAN II 408과 같게(괄호 속 이름 = 성분 INCI)'),
    ('UK', 'prohibited', '408', 'Pyrocatechol (Catechol)', 'CATECHOL', 'ASEAN II 408과 같게(괄호 속 이름 = 성분 INCI)'),
    # 2026-12-21 (047cb02 재검토 2차): 산 형태 이름이 원문에 적힌 색소(1332 FLUORESCEIN·1333 DIBROMOFLUORESCEIN과 같은 방식)
    *[(j, 'prohibited', '1334', None, 'TETRABROMOFLUORESCEIN', "원문 '…tetrabromoxanthen…benzoic acid (Solvent Red 43; CI 45380)' 산 형태 = 적색223호(CI 45380:2) · MX 101 Rojo solvente 43과 같게")
      for j in ('EU', 'UK', 'ASEAN')],
    *[(j, 'colorant', '79', None, 'TETRACHLOROTETRABROMOFLUORESCEIN', "원문 화학명 산 형태(CI 45410 … lakes, salts) = 적색218호(CI 45410:1) · MX 105 Rojo solvente 48과 같게")
      for j in ('EU', 'UK')],
    # CI 15880 Pigment Red 63:1(칼슘염) = 적색220호 Deep Maroon(CI 15880:1, 03에서 원본 CI 오기 바로잡음 → MX 46은 CI로 바로 연결됨)
    *[(j, lt, ref, None, 'DEEP MAROON', '원문 Calcium …naphthoate (Pigment Red 63:1; CI 15880) = 적색220호(CI 15880:1)')
      for j, lt, ref in (('EU', 'colorant', '29'), ('UK', 'colorant', '29'), ('ASEAN', 'colorant', '15880'),
                         ('EU', 'prohibited', '1349'), ('UK', 'prohibited', '1349'), ('ASEAN', 'prohibited', '1349'))],
    # ASEAN 같은 번호 행은 원문 이름 끝에 INCI가 붙어 연결됨 — EU·UK는 화학명만 있어 못 따라감(conditions에 같은 INCI명)
    *[(j, 'preservative', '35', '1-Hydroxy-4-methyl-6-(2,4,4-trimethylpentyl) 2-pyridon and its monoethanolamine salt', 'PIROCTONE OLAMINE', "원문 '…2-pyridon and its monoethanolamine salt' · conditions 'Piroctone Olamine' · ASEAN 35와 같게") for j in ('EU', 'UK')],
    *[(j, 'preservative', '59', '1,2,3-Propanetricarboxylic acid, 2-hydroxy-, monohydrate and 1,2,3-Propanetricarboxylic acid, 2-hydroxy-, silver(1+) salt, monohydrate', 'SILVER CITRATE', "원문 'Citric acid (and) Silver citrate' 혼합물 — 규제 대상 은 성분 · ASEAN 59와 같게") for j in ('EU', 'UK')],
    # 본체 INCI가 사전에 없고 원문에 적힌 염(HCl)만 있는 것 — MX 'y su clorhidrato' 연결(III 245·246·239)과 같은 방식
    *[(j, 'prohibited', '1230', None, '2-AMINOMETHYL-P-AMINOPHENOL HCL', "원문 '2-Aminomethyl-p-aminophenol and its HCl salt' — 사전에는 HCl 염만")
      for j in ('EU', 'UK', 'ASEAN')],
    # 2026-12-21 (v35 재검토): 원문 이름·동의어 칸에 이름이 적힌 것
    ('MX', 'colorant', '323', 'Sulfato de 1-hidroexietil-4,5-diaminopirazol', '1-HYDROXYETHYL 4,5-DIAMINO PYRAZOLE SULFATE', '원문 이름 그대로(EU III 273과 같은 물질)'),
    ('MX', 'colorant', '273', 'HC Azul No. 7', '6-METHOXY-2-METHYLAMINO-3-AMINOPYRIDINE HCL', "동의어 'Clorhidrato de 6 metoxi-N2-metil-2-3-piridindiamina'"),
    ('MX', 'colorant', '100', 'Rojo ácido 87 y sus lacas', 'EOSINE YS', "동의어 'Eosina Y'(CI 45380 이나트륨염, EU 색소 76과 같음)"),
    ('MX', 'restricted', '32', 'Clorhidrato de polihexametilen biguanida', 'POLYAMINOPROPYL BIGUANIDE', 'MX 보존제 53과 같은 물질'),
    ('MX', 'preservative', '55', 'Sal de plata soluble del ácido cítrico', 'SILVER CITRATE', '원문 이름(시트르산의 수용성 은염) — EU·UK·ASEAN과 같은 물질'),
    *[(j, 'prohibited', '1396', nm, 'POTASSIUM BORATE', "원문 'Potassium borate, boric acid potassium salt'") for j, nm in
      (('EU', 'Potassium borate, boric acid potassium salt'), ('UK', 'Potassium borate, boric acid potassium salt [5]'))],
    *[(j, 'prohibited', '1396', nm, 'MEA-BORATE', "원문 '2-Aminoethanol, monoester with boric acid'(CAS 10377-81-8) = 모노에탄올아민 붕산 에스터(MEA-Borate)") for j, nm in
      (('EU', '2-Aminoethanol, monoester with boric acid'), ('UK', '2-Aminoethanol, monoester with boric acid [3]'))],
    ('MX', 'colorant', '156', 'Sulfato de 2,5-diamino tolueno', 'TOLUENE-2,5-DIAMINE SULFATE', '원문 이름 그대로(CI 76043)'),
    ('MX', 'colorant', '324', 'Sulfato de 2-metoxi-p-fenilendiamina', '2-METHOXY-P-PHENYLENEDIAMINE SULFATE', '원문 이름 그대로'),
    ('UK', 'prohibited', '1375', 'Sodium salt or Salts of Isobutylparaben', 'SODIUM ISOBUTYLPARABEN', "UK 원문은 염 문구가 따로 행 — EU·ASEAN 1375와 같게"),
    ('KR', 'prohibited', '', '카테콜(피로카테콜)', 'CATECHOL', 'EU·UK·ASEAN II 408과 같게'),
    ('KR', 'prohibited', '', '과산화물가가 20mmol/L을 초과하는ℓ-리모넨', 'LIMONENE', "원문 'ℓ-리모넨'(U+2113) — 같은 표 d-·dl-리모넨, EU·UK l-limonene과 같게"),
    # 2026-12-23 (#48): 성분을 추가한 뒤에도 이름이 달라 빠져 있던 금지 — KR은 α가 지워진 이름이 감마-터피넨과 맞아 CAS 불일치로 막혔음
    ('KR', 'prohibited', '', '과산화물가가 10mmol/L을 초과하는 α-테르피넨', 'ALPHA-TERPINENE', '원문 CAS 99-86-5(과산화물가 초과 시에만 금지 조건 유지)'),
    ('KR', 'prohibited', '', '2-클로로-5-니트로-N-하이드록시에칠-p-페닐렌디아민 및 그 염류', '2-CHLORO-5-NITRO-N-HYDROXYETHYL P-PHENYLENEDIAMINE', 'EU·UK·ASEAN II 1318·MX 241과 같게'),
    ('KR', 'prohibited', '', '2-아미노메칠-p-아미노페놀 및 그 염산염', '2-AMINOMETHYL-P-AMINOPHENOL HCL', 'EU·UK·ASEAN II 1230과 같게(사전에는 HCl 염만)'),
    # 2026-12-21 (047cb02 재검토): KR 원문 '원료명: 하이드롤라이즈드밀단백질' 행 4개 — 이름 칸이 CAS 영문 명칭이라 못 찾음
    *[('KR', 'restricted', '', nm, 'HYDROLYZED WHEAT PROTEIN', 'KR 원문 원료명 하이드롤라이즈드밀단백질')
      for nm in ('Glutens,enzyme-modified', 'Proteinhydrolyzates, wheat', 'Proteinhydrolyzates, wheatgerm', 'Wheat,ext.,hydrolyzed')],
    # 2026-12-23 (누락·매핑 점검): KR 별표2 '비타민E(토코페롤)' 20 % — 이름 칸이 이성질체 이름이라 못 찾아 토코페롤에 KR 한도가 없었음
    #   성분 사전에는 이성질체 구분 없이 TOCOPHEROL 하나뿐이고, 원문도 원료명 하나에 같은 한도로 묶음(토코페릴 에스터는 원문에 없어 넣지 않음)
    *[('KR', 'restricted', '', nm, 'TOCOPHEROL', 'KR 원문 원료명 비타민E(토코페롤)')
      for nm in ('gamma-Tocopherol', 'beta-Tocopherol', 'DL-alpha-Tocopherol', 'deltaTocopherol', 'D-alpha-Tocopherol', 'DL-Tocopherol', 'Tocopherols')],
    # 2026-12-23 (#42, 미연결 7,928행 전수 분류): 같은 물질인데 표기(IUPAC명·관용명·CI명·한글 옛 표기) 차이로 못 찾은 행.
    #   원문 CAS·부속서 번호로 대조한 것만 넣고, 한도·조건은 원문 그대로 둠
    *[(j, 'prohibited', '1549', nm, '4-T-BUTYLBENZOIC ACID', '원문 CAS 98-73-7')
      for j, nm in (('EU', '4-tert-Butylbenzoic acid'), ('ASEAN', '4-tert-Butylbenzoic acid'), ('UK', '4-tert -Butylbenzoic acid'))],
    *[(j, 'prohibited', '1460', nm, 'NICKEL GLUCONATE', '원문 CAS 71957-07-8 = 니켈 비스(D-글루코네이트)')
      for j, nm in (('EU', 'Bis(d.-gluconato-O1,O2)nickel'), ('ASEAN', 'Bis(d.-gluconato-O1,O2)nickel'), ('UK', 'Bis(d.-gluconato-O1,O2)nickel [18]'))],
    *[(j, 'prohibited', '1490', 'Trisodium nitrilotriacetate', 'TRISODIUM NTA', '원문 CAS 5064-31-3') for j in ('EU', 'UK', 'ASEAN')],
    *[(j, 'prohibited', '1562', nm, 'ETHYL PYRROLIDONE', '원문 CAS 2687-91-4')
      for j, nm in (('EU', 'N-Ethyl-2-pyrrolidone; 1-ethylpyrrolidin-2-one'), ('ASEAN', 'N-Ethyl-2-pyrrolidone; 1-ethylpyrrolidin-2-one'),
                    ('UK', 'N -Ethyl-2-pyrrolidone; 1-ethylpyrrolidin-2-one'))],
    ('KR', 'prohibited', '', '1-메톡시-2,5-디아미노벤젠 설페이트', '2-METHOXY-P-PHENYLENEDIAMINE SULFATE', '원문 CAS 66671-82-7'),
    ('KR', 'prohibited', '', '우스닉산 소듐', 'SODIUM USNATE', '원문 CAS 34769-44-3'),
    #   사전에는 이성질체 구분 없는 XYLENE 하나뿐이고 원문 원료명도 '자일렌'(잔류용매 예외 조건은 conditions에 그대로)
    *[('KR', 'prohibited', '', nm, 'XYLENE', 'KR 원문 원료명 자일렌') for nm in ('M-자일렌', 'O-자일렌')],
    ('MX', 'prohibited', '104', 'Colofonia', 'ROSIN', 'Colofonia = 로진(향료로 쓸 때만 금지 조건 유지)'),
    ('MX', 'prohibited', '44', 'Eter etílico', 'ETHYL ETHER', 'Éter etílico = 에틸에터'),
    # 2026-12-23 (#48)
    ('MX', 'prohibited', '61', 'Monometil éter de hidroquinona', 'P-HYDROXYANISOLE', 'Hydroquinone methylether = p-하이드록시아니솔(KR·EU·UK·ASEAN 연결과 같은 물질)'),
    *[('KR', 'restricted', '', nm, 'CYSTEINE', 'KR 원문 원료명 시스테인') for nm in ('DL-시스테인', 'L-시스테인')],
    #   원문 CAS는 나트륨염 7775-27-1 · 암모늄염 7727-54-0 · 칼륨염 7727-21-1(식약처 고시 PDF 113쪽). 성분 사전에 CAS가 없어 이름으로 대조
    *[('KR', 'restricted', '', nm, inci, '과황산염 이름 대조')
      for nm, inci in (('과황산나트륨', 'SODIUM PERSULFATE'), ('과황산암모늄', 'AMMONIUM PERSULFATE'), ('과황산칼륨', 'POTASSIUM PERSULFATE'))],
    *[('KR', 'preservative', '', nm, inci, '한글 표기 차이(MEA·TEA·p-하이드록시벤조에이트)')
      for nm, inci in (('MEA-운데실레네이트', 'MEA-UNDECYLENATE'), ('MEAo-페닐페네이트', 'MEA O-PHENYLPHENATE'), ('TEA-솔베이트', 'TEA-SORBATE'),
                       ('TEA-운데실레네이트', 'TEA-UNDECYLENATE'), ('헥사미딘디p-하이드록시벤조에이트', 'HEXAMIDINE DIPARABEN'),
                       ('헥사미딘p-하이드록시벤조에이트', 'HEXAMIDINE PARABEN'))],
    ('EU', 'restricted', '360', 'Lavandula Angustifolia Flower/Leaf/ Stem Extract', 'LAVANDULA ANGUSTIFOLIA (LAVENDER) FLOWER/LEAF/STEM EXTRACT', '원문 INCI 칸(띄어쓰기 차이)'),
    #   염모제 한도 행: 색소 목록(부속서 IV)에는 연결됐는데 부속서 III 행만 화학명이라 빠져 있었음. 적색201호는 이나트륨염만(칼슘 레이크는 다른 성분)
    *[(j, 'restricted', ref, nm, inci, why) for inci, why, eu_ref, asean_ref_, nms in (
        ('ORANGE II', '원문 CAS 633-96-5 = Acid Orange 7', '318', '333',
         {'EU': 'Sodium 4-[(2-hydroxy-1-naphthyl) azo]benzene sulfonate', 'UK': 'Sodium 4-[(2-hydroxy-1-naphthyl)azo]benzene sulfonate',
          'ASEAN': 'Sodium 4-[(2-hydroxy-1-naphthyl)azo]benzene sulfonate Acid Orange 7'}),
        ('LITHOL RUBINE B', '원문 CAS 5858-81-1 = Pigment Red 57 이나트륨염', '296', '311',
         {'EU': 'Disodium 3-hydroxy-4-[(E)-(4-methyl-2-sulfonatophenyl)diazenyl]-2-naphthoate',
          'UK': 'Disodium 3-hydroxy-4-[(E)-(4-methyl-2-sulfonatophenyl)diazenyl]-2-naphthoate',
          'ASEAN': 'Disodium 3-hydroxy-4-[(E)-(4-methyl-2-sulfonatophenyl)diazenyl]-2-naphthoate Pigment Red 57'}),
        ('NAPHTHOL BLUE BLACK', '원문 CAS 1064-48-8 = Acid Black 1', '295', '310',
         {'EU': '4-Amino-5-hydroxy-3-(4-nitrophenylazo)-6-(phenylazo)-2,7-naphthalenedisulfonic acid, disodium salt',
          'UK': '4-Amino-5-hydroxy-3-(4-nitrophenylazo)-6-(phenylazo)-2,7-naphthalenedisulfonic acid, disodium salt',
          'ASEAN': '4-Amino-5-hydroxy-3-(4-nitrophenylazo)-6-(phenylazo)-2,7-naphthalenedisulfonic acid, disodium salt Acid Black 1'}))
      for j, nm in nms.items() for ref in [asean_ref_ if j == 'ASEAN' else eu_ref]],
    *[(j, 'colorant', ref, nm, 'CROCETIN', "CI 75100(8,8'-diapo-ψ,ψ-carotenedioic acid) = 크로세틴")
      for j, ref, nm in (('EU', '108', "8,8'-diapo-.psi.,.psi.-Carotenedioic acid"), ('UK', '108', "8,8'-diapo-.psi.,.psi.-Carotenedioic acid"),
                         ('ASEAN', '75100', 'CI 75100'))],
    # 2026-12-22 (13ab3c8 처음부터 독립 검토 → 사용자 결정): ASEAN 색소는 이름 칸이 'CI 번호'뿐이라 같은 CI의 성분이 둘 이상이면 연결 못 함
    #   → 같은 CI의 EU·UK 부속서 IV 행(또는 MX 동의어)이 고른 성분과 같게. 모든 후보에 나눠 잇기는 UNIQUE·EU/UK 변경이 커서 하지 않음
    *[('ASEAN', 'colorant', ci, f'CI {ci}', inci, why) for ci, inci, why in (
        ('40800', 'BETA-CAROTENE', 'EU·UK 색소 55와 같음'),
        ('42090', 'BRILLIANT BLUE FCF', 'MX 색소 85 이나트륨염과 같음(청색1호)'),
        ('45350', 'URANINE', 'EU·UK 색소 74와 같음'),
        ('45380', 'EOSINE YS', 'EU·UK 색소 76과 같음'),
        ('45410', 'TETRACHLOROTETRABROMOFLUORESCEIN', 'EU·UK 색소 79와 같음'))],
    # 2026-12-23 (#48)
    ('MX', 'prohibited', '17', 'Acido 4-aminobenzoico PABA', 'PABA', "원문 이름에 'PABA'가 같이 적힘"),
    # 2026-12-23 (미연결 6,778행 원인 점검): 원문 CAS나 다른 관할의 같은 항목과 대조해 같은 물질로 확인한 것. 한도·조건은 원문 그대로
    *[('KR', lt, '', nm, inci, why) for lt, nm, inci, why in (
        ('restricted', '과산화수소수', 'HYDROGEN PEROXIDE', '원문 CAS 7722-84-1 = 같은 표의 과산화수소'),
        ('restricted', '과탄산나트륨', 'SODIUM CARBONATE PEROXIDE', '원문 CAS 15630-89-4 = 같은 표의 소듐카보네이트퍼옥사이드'),
        ('prohibited', 'ο-페닐렌디아민', 'O-PHENYLENEDIAMINE', '원문 CAS 95-54-5 · EU·UK·ASEAN II 363과 같게'),
        ('prohibited', '과산화물가가 10mmol/L을 초과하는투르펜틴 오일 및 정제오일', 'TURPENTINE', '원문 CAS 8006-64-2 = 같은 표의 투르펜틴'),
        ('prohibited', '과산화물가가 10mmol/L을 초과하는투르펜틴검(피누스(Pinus)속)', 'TURPENTINE', '원문 CAS 9005-90-7 · EU·UK III 124와 같게'),
        ('preservative', '소듐디설파이트', 'SODIUM METABISULFITE', '원문 CAS 7757-74-6(디설파이트 = 메타바이설파이트)'),
        ('preservative', '소듐테트라보레이트', 'SODIUM BORATE', '원문 CAS 1330-43-4 · EU·UK II 1396과 같게'),
        ('preservative', '세틸피리디늄클로라이드모노하이드레이트', 'CETYLPYRIDINIUM CHLORIDE', 'KR 원문 원료명 세틸피리디늄클로라이드(일수화물)'),
        ('restricted', 'Liquidambarstyraciflua,ext.', 'LIQUIDAMBAR STYRACIFLUA OIL', 'KR 원문 원료명 풍나무 발삼오일 및 추출물 · EU·UK III 181과 같게'),
        ('restricted', 'Styraxbalsam', 'LIQUIDAMBAR STYRACIFLUA OIL', 'KR 원문 원료명 풍나무 발삼오일 및 추출물 · EU·UK III 181과 같게'),
        #   원문 원료명이 '… 및 그 염류'라 본체·염을 함께 가리키고, EU·UK·ASEAN도 한 항목으로 묶은 것
        ('prohibited', '히드록시프로필비스(N-히드록시에칠-p-페닐렌디아민)', 'HYDROXYPROPYL BIS(N-HYDROXYETHYL-P-PHENYLENEDIAMINE) HCL', 'KR 원문 원료명에 염류 포함'),
        ('restricted', '히드록시프로필비스(N-히드록시에칠-p-페닐렌디아민)', 'HYDROXYPROPYL BIS(N-HYDROXYETHYL-P-PHENYLENEDIAMINE) HCL', 'KR 원문 원료명에 염류 포함'),
        ('prohibited', '1-(베타-하이드록시)아미노-2-니트로-4-N-에칠-N-(베타-하이드록시에칠)아미노벤젠', 'HC BLUE NO. 12', '원문 CAS 104516-93-0(원료명에 염류 포함)'),
        ('prohibited', '2,4-디아미노-5-메칠페녹시에탄올하이드로클로라이드', '2,4-DIAMINO-5-METHYLPHENOXYETHANOL', 'EU·UK·ASEAN II 1314와 같게'),
        ('prohibited', '3-[[4-[(2-하이드록시에칠)메칠아미노]-2-니트로페닐]아미노]-1,2-프로판디올하이드로클로라이드', 'HC BLUE NO. 10', '원문 CAS 173994-75-7(원료명에 염류 포함)'),
        ('prohibited', '6-메톡시-N2-메칠-2,3-피리딘디아민디하이드로클로라이드', '6-METHOXY-2-METHYLAMINO-3-AMINOPYRIDINE HCL', '원문 원료명에 두 염이 함께 적힘'),
        ('restricted', '6-메톡시-N2-메칠-2,3-피리딘디아민디하이드로클로라이드', '6-METHOXY-2-METHYLAMINO-3-AMINOPYRIDINE HCL', '원문 원료명에 두 염이 함께 적힘'),
        ('prohibited', '하이드록시에칠아미노메칠-p-아미노페놀하이드로클로라이드', 'HYDROXYETHYLAMINOMETHYL-P-AMINOPHENOL', 'EU·UK·ASEAN II 1316과 같게'),
        ('prohibited', '옥시퀴놀린(히드록시-8-퀴놀린 또는퀴놀린-8-올)', 'OXYQUINOLINE SULFATE', '원문 원료명에 황산염 포함 · EU·UK II 395와 같게'),
        ('prohibited', '2-아미노-6-클로로-4-니트로페놀하이드로클로라이드', '2-AMINO-6-CHLORO-4-NITROPHENOL HCL', '원문 이름 그대로'),
        ('prohibited', 'N-(2-메톡시에칠)-p-페닐렌디아민', 'N-METHOXYETHYL-P-PHENYLENEDIAMINE HCL', '원문 원료명에 염산염 포함 · EU·UK·ASEAN II 1226과 같게'))],
    *[(j, 'prohibited', '1327', None, 'HC BLUE NO. 9', '원문 화학명·CAS 114087-41-1/-42-2 = HC Blue No. 9(염류 포함)') for j in ('EU', 'UK')],
    ('EU', 'prohibited', '1597', None, 'AMMONIUM SILVER ZINC ALUMINUM SILICATE', 'UK II 1597과 같게(예외 문구는 conditions에 그대로)'),
    ('UK', 'prohibited', '1722', None, 'AZADIRACHTA INDICA SEED EXTRACT', '원문 CAS 84696-25-3 · EU II 1716과 같게'),
    ('ASEAN', 'restricted', '345', None, 'AZADIRACHTA INDICA SEED EXTRACT', '원문 CAS 84696-25-3 · EU II 1716과 같은 추출물'),
    ('ASEAN', 'colorant', '77013', 'CI 77013', 'ULTRAMARINES', 'Ultramarine Green · MX 색소 178과 같게'),
    ('MX', 'colorant', '187', 'Negro alimentos 3', 'VEGETABLE CARBON', '원문 CI 77268:1 = 식물성 숯 색소'),
    ('MX', 'colorant', '144', 'Rojo natural 1', 'CROCETIN', '원문 CI 75100 · EU·UK 색소 108과 같게'),
    ('MX', 'colorant', '233', 'Betanina', 'BEETROOT RED', '베타닌 = 비트루트레드의 색소(CAS 7659-95-2가 성분에 있음)')]
LATE_USED = collections.Counter()
for k, (j, lt, ref, nm, inci, why) in enumerate(LATE_LINK):
    for r in rows:
        if (r['jurisdiction_code'], r['list_type']) == (j, lt) and nm in (None, r['raw_name']) and (not ref or r['ref_no'] == ref) and r['source_id'] != SRC['MFDS'] \
                and not (nm is None and r['ingredient_id']):   # 이름 None = 그 번호의 미연결 원문 행(이름이 길어 번호로 지정)
            iid = ING_BY_INCI0.get(inci) or by_ko.get(inci)   # INCI가 없는 성분은 한글명 칸의 이름
            require(iid, ('LATE_LINK 성분 없음', inci))
            if r['ingredient_id'] != iid: late_link(r, iid, f'수동({why})')
            LATE_USED[k] += 1
require(set(LATE_USED) == set(range(len(LATE_LINK))), ('LATE_LINK 중 원문에서 안 찾아진 항목', set(range(len(LATE_LINK))) - set(LATE_USED)))
require(all(LATE_USED[k] == 1 for k, x in enumerate(LATE_LINK) if x[3] is None), ('번호로만 지정한 LATE_LINK가 여러 행에 걸림', LATE_USED))
for r in rows:
    if r['ingredient_id'] or r['source_id'] == SRC['MFDS']: continue
    cis = set(CI_RX.findall(r['raw_name']))
    if len(cis) == 1:
        ids = CI_IDX.get(next(iter(cis)), set())
        if len(ids) == 1 and not cas_conflict(next(iter(ids)), [r['raw_name']], r['_cas']):
            late_link(r, next(iter(ids)), 'CI 번호(성분 하나)'); continue
    # ASEAN 부속서 III·VI·VII만(화학명 뒤에 INCI를 이어 쓰는 형식). 금지(II) 이름은 이 형식이 아니라 끝 낱말이 엉뚱한 성분과 맞음
    #   ('Furfuryl alcohol' → ALCOHOL, '… with exception of sodium nitrite' → SODIUM NITRITE) → 하지 않음
    if r['jurisdiction_code'] == 'ASEAN' and r['list_type'] != 'prohibited':
        nm = re.sub(r'\s*CAS\s*No\.?\s*[\d\-/ +]+$', '', r['raw_name'])
        if nm != r['raw_name']: r['raw_name'] = nm.strip(); late['ASEAN 이름 끝 CAS 뗌'] += 1
        # 'Chlorhexidine digluconate, Chlorhexidine dihydrochloride'처럼 쉼표 조각마다 INCI가 하나씩 맞으면 아래 ④에서 구성원별 행으로 나눔
        if ', ' in nm and all(_uniq(by_inci_exact, nkey(p)) for p in nm.split(', ')): r['_comma_split'] = True; continue
        hit = inci_tail(nm)
        if hit:
            iid, k, toks = hit
            head = inci_tail(' '.join(toks[:k]))
            if head and head[0] != iid:   # 'Chlorates of alkali metals Sodium Chlorate Potassium Chlorate' → 두 INCI = 묶음 구성원
                r['_split_tail'] = [(' '.join(head[2][head[1]:]), head[0]), (' '.join(toks[k:]), iid)]; continue
            late_link(r, iid, 'INCI(원문 이름 끝 INCI)')
# 2026-12-21 (047cb02 재검토 2차): KR 원문 옛 표기('디'·'이'·'메칠'·'에칠')와 식약처 원료성분 표준명('다이'·'아이'·'메틸'·'에틸')만 다른 미연결 행
#   (클로헥시딘디아세테이트, 디메틸옥살레이트 등) → 두 쪽을 같은 표기로 바꿔 표준명·한글 별칭이 한 성분만 맞으면 연결 · '니트로'↔'나이트로'도
def _ko_old(x):
    x = re.sub(r'\s', '', x)
    for a, b in (('다이', '디'), ('아이', '이'), ('메틸', '메칠'), ('에틸', '에칠'), ('나이트로', '니트로')): x = x.replace(a, b)
    return x
FORM_TAIL = re.compile(r'\s*\((?:[A-Za-z]*hydrate|anhydrous|cis-form|trans-form)\)$', re.I)
KO_OLD = collections.defaultdict(set)
for _i, _g in ING_NAME.items():
    for _n in [_g['name_ko']] + [a for a in pg_arr(_g['aliases']) if not a.isascii()]:
        if len(_n) >= 4: KO_OLD[_ko_old(_n)].add(_i)
for r in rows:
    if r['jurisdiction_code'] == 'KR' and not r['ingredient_id'] and r['source_id'] != SRC['MFDS']:
        ids = KO_OLD.get(_ko_old(r['raw_name']), set())
        # 2026-12-21 (047cb02 재검토 3차): 이름 끝 괄호가 형태 표시뿐이면(수화물·무수물·cis형) 떼고 비교
        #   (KR 제한 '수용성 징크 염류'의 징크설페이트(Monohydrate)·징크아세테이트(hydrate) 등, 보존제 쿼터늄-15(cis-form))
        if not ids and FORM_TAIL.search(r['raw_name']): ids = KO_OLD.get(_ko_old(FORM_TAIL.sub('', r['raw_name'])), set())
        if len(ids) == 1: late_link(r, next(iter(ids)), 'KR 옛 표기(디·이·메칠·에칠)·형태 표시 괄호 ↔ 표준명')
# ④ 구성원별 행으로 나눔
MX_TWO_HIT = set()
def _split(r, pieces, memo):
    out = []
    for p, iid in pieces:
        out.append(dict(r, raw_name=p, ingredient_id=iid, _how='원문 혼합물·묶음 조각', _names=[p] + r['_names'], _match=None,
                        _bundle=r.get('_bundle') or r['raw_name'], conditions=join_memo(memo, r['conditions'])))
    return out
# 2026-12-21 (80d7209 4차 재검토): MX 보존제 4 동의어 칸에 이름으로 적힌 파라벤만(사전에 있는 것). 아이소부틸은 에스터만 적혀 있어
#   SODIUM ISOBUTYLPARABEN은 넣지 않음(EU II 1375 금지 성분 — 근거 없이 '허용'으로 보이면 안 됨)
PARABEN_MEMBERS = sorted([
    'BUTYLPARABEN', 'ETHYLPARABEN', 'ISOBUTYLPARABEN', 'ISOPROPYLPARABEN', 'METHYLPARABEN', 'PROPYLPARABEN',          # Butil·Etil·Isobutil·Isopropil·Metil·Propil parabeno
    'CALCIUM PARABEN', 'POTASSIUM PARABEN', 'SODIUM PARABEN',                                                       # Parabeno cálcico·potásico·sódico
    'POTASSIUM BUTYLPARABEN', 'POTASSIUM ETHYLPARABEN', 'POTASSIUM METHYLPARABEN', 'POTASSIUM PROPYLPARABEN',          # …parabeno de potasio
    'SODIUM BUTYLPARABEN', 'SODIUM ETHYLPARABEN', 'SODIUM ISOPROPYLPARABEN', 'SODIUM METHYLPARABEN', 'SODIUM PROPYLPARABEN'])   # …de sodio
require(all(x in ING_BY_INCI0 for x in PARABEN_MEMBERS), ('파라벤 구성원이 사전에 없음', [x for x in PARABEN_MEMBERS if x not in ING_BY_INCI0]))
MX_SALTS = [   # (키, 메모, 본체 INCI, 염 INCI)
    (('MX', 'restricted', '3'), "원문 'y su sal de sodio'", 'BENZOIC ACID', ['SODIUM BENZOATE']),
    # 2026-12-21 (80d7209 4차 재검토 → '원문에 적힌 형태'로 통일): 동의어 칸에 이름이 적힌 염·에스터만(EU 같은 항목 구성원이라는 이유만으로는 넣지 않음)
    (('MX', 'preservative', '1'), "원문 'y sus sales y sus ésteres' · 동의어 칸 benzoato de amonio·butilo·calcio·fenilo·magnesio·potasio·propilo·sodio", 'BENZOIC ACID',
     ['SODIUM BENZOATE', 'AMMONIUM BENZOATE', 'BUTYL BENZOATE', 'CALCIUM BENZOATE', 'MAGNESIUM BENZOATE', 'PHENYL BENZOATE', 'POTASSIUM BENZOATE', 'PROPYL BENZOATE']),
    (('MX', 'preservative', '2'), "원문 'y sus sales' · 동의어 'Dehidroacetato de sodio'", 'DEHYDROACETIC ACID', ['SODIUM DEHYDROACETATE']),
    (('MX', 'preservative', '3'), "원문 'y su sal de sodio'", 'FORMIC ACID', ['SODIUM FORMATE']),
    (('MX', 'restricted', '5'), "원문 'y su sal de sodio'", 'FORMIC ACID', ['SODIUM FORMATE']),
    *[(k, "원문 'y sus sales' · 동의어 propionato de amonio·calcio·magnesio·potasio·sodio (EU V 2와 같음)", 'PROPIONIC ACID',
       ['AMMONIUM PROPIONATE', 'CALCIUM PROPIONATE', 'MAGNESIUM PROPIONATE', 'POTASSIUM PROPIONATE', 'SODIUM PROPIONATE'])
      for k in (('MX', 'preservative', '5'), ('MX', 'restricted', '8'))],
    (('MX', 'preservative', '6'), "원문 'y sus sales' · 동의어 칸 salicilato de calcio·magnesio·monoetanolamina·potasio·sodio·zinc", 'SALICYLIC ACID',
     ['CALCIUM SALICYLATE', 'MAGNESIUM SALICYLATE', 'MEA-SALICYLATE', 'POTASSIUM SALICYLATE', 'SODIUM SALICYLATE', 'ZINC SALICYLATE']),
    *[(('MX', 'restricted', n), "원문 'y sus sales de sodio, calcio, potasio y magnesio' · 동의어 칸 'Disalicilato de zinc'·'MEA salicilato' — 원문 이름은 나트륨·칼슘·칼륨·마그네슘 염으로 한정, 아연·MEA염은 동의어 칸 근거", 'SALICYLIC ACID',
       ['SODIUM SALICYLATE', 'CALCIUM SALICYLATE', 'POTASSIUM SALICYLATE', 'MAGNESIUM SALICYLATE', 'ZINC SALICYLATE', 'MEA-SALICYLATE']) for n in ('9', '9-2', '9-3')],
    *[(k, "원문 'y sus sales' · 동의어 sorbato de calcio·potasio·sodio (EU V 4와 같음)", 'SORBIC ACID', ['CALCIUM SORBATE', 'POTASSIUM SORBATE', 'SODIUM SORBATE'])
      for k in (('MX', 'preservative', '7'), ('MX', 'restricted', '10'))],
    *[(k, "원문 'y sus sales' · 동의어 o-fenilfenato de sodio·potasio·MEA", 'O-PHENYLPHENOL', ['SODIUM O-PHENYLPHENATE', 'POTASSIUM O-PHENYLPHENATE', 'MEA O-PHENYLPHENATE'])
      for k in (('MX', 'preservative', '36'), ('MX', 'restricted', '38'))],
    (('MX', 'restricted', '36'), "원문 이름 'y sus sales de calcio y sodio'(나트륨염 — 트라이소듐 포함) · 동의어 EDTA cálcico-disódico·disódico·tetrasódico", 'EDTA',
     ['CALCIUM DISODIUM EDTA', 'DISODIUM EDTA', 'TRISODIUM EDTA', 'TETRASODIUM EDTA']),
    (('MX', 'uv_filter', '2'), "원문 'y sus sales de sodio, potasio y de trietanolamina'", 'PHENYLBENZIMIDAZOLE SULFONIC ACID',
     ['SODIUM PHENYLBENZIMIDAZOLE SULFONATE', 'POTASSIUM PHENYLBENZIMIDAZOLE SULFONATE', 'TEA-PHENYLBENZIMIDAZOLE SULFONATE']),
]
LIST_KO = {'colorant': '색소', 'preservative': '보존제', 'uv_filter': '자외선 차단제', 'restricted': '제한', 'prohibited': '금지'}
MX_TWO = {   # (관할, 목록, 번호): (메모, [(구성원 이름 — None이면 원문 이름 그대로, INCI)])
    ('MX', 'colorant', '176'): ('공통명은 카올린, 동의어 칸은 벤토나이트 정의(EU·UK·ASEAN CI 77004 = BENTONITE) → 두 성분 모두 연결',
                                [(None, 'KAOLIN'), ('Bentonita', 'BENTONITE')]),
    ('MX', 'colorant', '197'): ('원문 이름에 Ferrocianuro férrico·Ferrocianuro amonio férrico(CI 77510) 둘 다 → 두 성분 모두 연결',
                                [('Ferrocianuro férrico', 'FERRIC FERROCYANIDE'), ('Ferrocianuro amonio férrico', 'FERRIC AMMONIUM FERROCYANIDE')]),
    ('MX', 'colorant', '244'): ('본체는 사전에 없고 원문에 적힌 염산염·황산염 두 성분(EU·UK III 242와 같게) · 한도는 원문 기준',
                                [('2,4-Diaminofenoxietanol clorhidrato', '2,4-DIAMINOPHENOXYETHANOL HCL'), ('2,4-Diaminofenoxietanol sulfato', '2,4-DIAMINOPHENOXYETHANOL SULFATE')]),
    # 2026-12-21 (2ff02b7 재검토): ASEAN III 염모제 행 — 원문 이름에 본체와 염 INCI가 나열됐는데 하나에만 연결됨(EU·UK III와 같게 구성원 행으로)
    ('ASEAN', 'restricted', '8a'): ('원문 이름에 본체·HCl·Sulphate 나열',
                                    [('p-Phenylenediamine', 'P-PHENYLENEDIAMINE'), ('p-Phenylenediamine HCl', 'P-PHENYLENEDIAMINE HCL'), ('p-Phenylenediamine Sulphate', 'P-PHENYLENEDIAMINE SULFATE')]),
    ('ASEAN', 'restricted', '217'): ('원문 이름에 본체·HCl·sulphate 나열',
                                     [('m-Aminophenol', 'M-AMINOPHENOL'), ('m-Aminophenol HCl', 'M-AMINOPHENOL HCL'), ('m-Aminophenol sulphate', 'M-AMINOPHENOL SULFATE')]),
    ('ASEAN', 'restricted', '223'): ('원문 이름에 본체·sulphate 나열',
                                     [('p-Methylaminophenol', 'P-METHYLAMINOPHENOL'), ('p-Methylaminophenol sulphate', 'P-METHYLAMINOPHENOL SULFATE')]),
    ('ASEAN', 'restricted', '9a'): ('원문 이름에 본체·sulphate 나열(EU·UK 9a와 같게)',
                                    [('Toluene-2,5-Diamine', 'TOLUENE-2,5-DIAMINE'), ('Toluene-2,5-diamine sulphate', 'TOLUENE-2,5-DIAMINE SULFATE')]),
    # 2026-12-21 (v28 재검토): 원문 이름·INCI 칸에 적힌 염도 구성원으로(사용자 결정 '원문에 적힌 형태를 따름')
    **{(j, 'restricted', '223'): ("원문 'p-Methylaminophenol and its sulphate'",
                                  [('p-Methylaminophenol', 'P-METHYLAMINOPHENOL'), ('p-Methylaminophenol sulphate', 'P-METHYLAMINOPHENOL SULFATE')]) for j in ('EU', 'UK')},
    **{(j, 'prohibited', '1332'): ("원문 '…Fluorescein and its disodium salt (Acid Yellow 73 sodium salt; CI 45350)' — 산과 이나트륨염",
                                   [('Fluorescein', 'FLUORESCEIN'), ('Fluorescein disodium salt', 'URANINE')]) for j in ('EU', 'UK', 'ASEAN')},
    **{(j, 'prohibited', '1334'): ("원문 '…tetrabromo- (Solvent Red 43) … and its disodium salt (CI 45380)' — 산과 이나트륨염",
                                   [('Tetrabromofluorescein', 'TETRABROMOFLUORESCEIN'), ('Tetrabromofluorescein disodium salt', 'EOSINE YS')]) for j in ('EU', 'UK', 'ASEAN')},
    **{(j, 'restricted', '190'): ("원문 '…disodium salt and its ammonium and aluminium salts (CI 42090)' · INCI 칸 'Acid Blue 9 Ammonium Salt' — 이나트륨염과 암모늄염",
                                  [('Acid Blue 9', 'BRILLIANT BLUE FCF'), ('Acid Blue 9 Ammonium Salt', 'ALPHAZURINE FG')]) for j in ('EU', 'UK', 'ASEAN')},
    ('MX', 'colorant', '85'): ("'Azul ácido 9 y sus sales'(CI 42090) — 본체 산은 사전에 없고 EU·UK·ASEAN III 190과 같게 이나트륨염·암모늄염",
                               [('Azul ácido 9 (sal disódica)', 'BRILLIANT BLUE FCF'), ('Azul ácido 9 (sal amónica)', 'ALPHAZURINE FG')]),
    # MX 파라벤: 'Acido p-hidroxibenzoico y sus sales y sus ésteres' — 동의어 칸에 메틸·에틸·프로필·부틸·아이소프로필·아이소부틸 파라벤 등.
    #   구성원 = 보존제 4 동의어 칸에 이름이 적힌 파라벤(PARABEN_MEMBERS 18개). 제한 6·6-2는 같은 물질 묶음('Acido p-hidroxibenzoico y sus sales
    #   y sus ésteres', 같은 고시)의 제한 쪽 항목이라 동의어 칸이 짧아도 보존제 4와 같은 구성원으로 봄 — 메모에 근거 표시
    #   이어지는 줄 6-3~6-5(동의어만 이어 적은 줄)도 같은 구성원 — 2026-12-22 (6fb5a39 6차 재검토 → 사용자 결정 '추천대로', 아황산염·붕산염 이어지는 줄과 같은 기준)
    **{k: ("원문 'y sus sales y sus ésteres' · 구성원은 MX 보존제 4 동의어 칸에 이름이 적힌 파라벤(제한 6~6-5는 같은 물질 묶음과 그 이어지는 줄이라 같은 구성원)",
           [('Acido p-hidroxibenzoico y sus sales y sus ésteres', '4-HYDROXYBENZOIC ACID')] + [(x.lower(), x) for x in PARABEN_MEMBERS])
       for k in (('MX', 'preservative', '4'), *[('MX', 'restricted', n) for n in ('6', '6-2', '6-3', '6-4', '6-5')])},
    # 2026-12-21 (v31 재검토): 원문에 적힌 염·본체 중 빠진 것(같은 방식)
    **{(j, 'prohibited', '1374'): ("원문 'Isopropylparaben … Sodium salt or Salts of Isopropylparaben'",
                                   [(None, 'ISOPROPYLPARABEN'), ('Sodium isopropylparaben', 'SODIUM ISOPROPYLPARABEN')]) for j in ('EU', 'UK', 'ASEAN')},
    **{(j, 'prohibited', '1375'): ("원문 'Isobutylparaben … Sodium salt or Salts of Isobutylparaben'",
                                   [(None, 'ISOBUTYLPARABEN'), ('Sodium isobutylparaben', 'SODIUM ISOBUTYLPARABEN')]) for j in ('EU', 'ASEAN')},   # UK는 염 문구가 따로 행(LATE_LINK)
    **{(j, 'prohibited', '1384'): ("원문 '(2-Chloro-p-Phenylenediamine), its sulfate and dihydrochloride salts' — 본체·황산염(이염산염은 사전에 없음)",
                                   [(None, '2-CHLORO-P-PHENYLENEDIAMINE SULFATE'), ('2-Chloro-p-Phenylenediamine', '2-CHLORO-P-PHENYLENEDIAMINE')]) for j in ('EU', 'UK', 'ASEAN')},
    **{(j, 'prohibited', '1338'): ("원문 '(2,4-Diaminophenol) and its dihydrochloride salts (2,4-Diaminophenol HCl)' — ASEAN 1338과 같게",
                                   [(None, '2,4-DIAMINOPHENOL HCL'), ('2,4-Diaminophenol', '2,4-DIAMINOPHENOL')]) for j in ('EU', 'UK')},
    ('MX', 'colorant', '301'): ("원문 'p-Metilaminofenol y su sulfato'", [(None, 'P-METHYLAMINOPHENOL'), ('p-Metilaminofenol sulfato', 'P-METHYLAMINOPHENOL SULFATE')]),
    # MX 'y su(s) sal(es)': 원문 이름이나 동의어 칸에 이름이 적힌 염·에스터만(2026-12-21 4차 재검토로 'EU 같은 항목 구성원' 기준은 없앰)
    **{k: (memo, [(None, acid)] + [(x.lower(), x) for x in salts]) for k, memo, acid, salts in MX_SALTS},
    # 2026-12-21 (v33 재검토): 원문이 이름으로 콕 집은 염·에스터 중 빠진 것
    **{(j, 'uv_filter', '6'): ("원문 'and its potassium, sodium and triethanolamine salts'",
                               [(None, 'PHENYLBENZIMIDAZOLE SULFONIC ACID'), ('Potassium phenylbenzimidazole sulfonate', 'POTASSIUM PHENYLBENZIMIDAZOLE SULFONATE'),
                                ('Sodium phenylbenzimidazole sulfonate', 'SODIUM PHENYLBENZIMIDAZOLE SULFONATE'), ('TEA-phenylbenzimidazole sulfonate', 'TEA-PHENYLBENZIMIDAZOLE SULFONATE')]) for j in ('EU', 'UK')},
    ('ASEAN', 'preservative', '1'): ("원문 'and its sodium salt (CAS No. 532-32-1)'", [(None, 'BENZOIC ACID'), ('Sodium benzoate', 'SODIUM BENZOATE')]),
    ('ASEAN', 'preservative', '14'): ("원문 'and its sodium salt (CAS No. 141-53-7)'", [(None, 'FORMIC ACID'), ('Sodium formate', 'SODIUM FORMATE')]),
    ('MX', 'restricted', '2'): ("원문 'y sus sales' · 동의어 Ascorbato cálcico·magnésico·sódico",
                                [(None, 'ASCORBIC ACID'), ('calcium ascorbate', 'CALCIUM ASCORBATE'), ('magnesium ascorbate', 'MAGNESIUM ASCORBATE'), ('sodium ascorbate', 'SODIUM ASCORBATE')]),
    # 에스터는 원문 조건에 'para los ésteres'가 적힌 11-3·11-4(펌·스트레이트)에만 — 11(씻어내는 헤어)·11-2('Sales sólo en depilatorios')는 산·염 용도
    **{('MX', 'restricted', n): ("원문 'sus sales y ésteres' · 동의어 칸 에스터(butilo·glicerilo·isopropilo) · 이 줄 조건에 에스터 용도가 적힘",
                                 [(None, 'THIOGLYCOLIC ACID'), ('butyl thioglycolate', 'BUTYL THIOGLYCOLATE'), ('glyceryl thioglycolate', 'GLYCERYL THIOGLYCOLATE'),
                                  ('isopropyl thioglycolate', 'ISOPROPYL THIOGLYCOLATE')]) for n in ('11-3', '11-4')},
    # MX 제한 4: 4-2~4-4는 같은 항목의 이어지는 줄(동의어가 줄마다 흩어짐) — 4·4-2·4-3·4-4 모두 붕산염 둘 다
    #   2026-12-22 (6fb5a39 6차 재검토 → 사용자 결정 '추천대로'): 4-4(한도·조건 없음)도 아황산염 76 세 줄처럼 같은 구성원(전에는 미연결이라 기준이 어긋났음)
    **{('MX', 'restricted', n): ("원문 'Acido bórico boratos' · 동의어 Borato de sodio·Bórax·Borato de potasio(본체 붕산은 사전에 없음)",
                                 [(None, 'SODIUM BORATE'), ('Borato de potasio', 'POTASSIUM BORATE')]) for n in ('4', '4-2', '4-3', '4-4')},
    ('MX', 'colorant', '97'): ("동의어 'Uranina' · 'Sal disódica y dipotásica'(CI 45350)", [(None, 'URANINE'), ('Uranina K', 'URANINE K')]),
    # 2026-12-21 (80d7209 4차 재검토): 원문이 이름으로 적은 것
    ('MX', 'preservative', '37'): ("원문 'Fenilmercurio y sus sales' · 동의어 Benzoato·Borato·Bromuro·Cloruro de fenilmercurio(본체는 사전에 없음, EU V 17과 같음)",
                                   [(None, 'PHENYL MERCURIC BENZOATE'), ('Borato de fenilmercurio', 'PHENYL MERCURIC BORATE'),
                                    ('Bromuro de fenilmercurio', 'PHENYL MERCURIC BROMIDE'), ('Cloruro fenilmercúrico', 'PHENYL MERCURIC CHLORIDE')]),
    **{(j, 'restricted', '12'): ("원문 'including carbamide peroxide and zinc peroxide'",
                                 [(None, 'HYDROGEN PEROXIDE'), ('Carbamide peroxide', 'UREA PEROXIDE'), ('Zinc peroxide', 'ZINC PEROXIDE')]) for j in ('EU', 'UK', 'ASEAN')},
    # 옥살산 III 3: ASEAN은 식약처가 같은 고시명에 대응시킨 10성분 — 같은 원문인 EU·UK도 같게(관할 간 처리 통일)
    **{(j, 'restricted', '3'): ("원문 'Oxalic acid, its esters and alkaline salts' — ASEAN III 3과 같은 구성원(식약처가 같은 고시명에 대응시킨 성분 10개)",
                                [(None, 'OXALIC ACID')] + [(x.lower(), x) for x in ('DIBUTYL OXALATE', 'DIETHYL OXALATE', 'DIISOBUTYL OXALATE', 'DIISOPROPYL OXALATE',
                                 'DILITHIUM OXALATE', 'DIMETHYL OXALATE', 'DIPOTASSIUM OXALATE', 'DIPROPYL OXALATE', 'SODIUM OXALATE')]) for j in ('EU', 'UK')},
    ('MX', 'restricted', '10-3'): ("원문 'Cloratos de metales alcalinos Clorato de sodio Clorato de potasio'",
                                   [(None, 'SODIUM CHLORATE'), ('Clorato de potasio', 'POTASSIUM CHLORATE')]),
    ('MX', 'preservative', '32'): ("원문 'Digluconato, diclorhidrato y diacetato de Clorhexidina'",
                                   [(None, 'CHLORHEXIDINE DIGLUCONATE'), ('Diclorhidrato de Clorhexidina', 'CHLORHEXIDINE DIHYDROCHLORIDE'), ('Diacetato de Clorhexidina', 'CHLORHEXIDINE DIACETATE')]),
    ('MX', 'restricted', '44'): ("원문 'Gluconato, diclorhidrato y diacetato de Clorhexidina'",
                                 [(None, 'CHLORHEXIDINE DIGLUCONATE'), ('Diclorhidrato de Clorhexidina', 'CHLORHEXIDINE DIHYDROCHLORIDE'), ('Diacetato de Clorhexidina', 'CHLORHEXIDINE DIACETATE')]),
    ('MX', 'restricted', '10-4'): ("원문 'Clorexidina Digluconato … Diacetato … Dihidrocloruro de Clorhexidina'",
                                   [(None, 'CHLORHEXIDINE'), ('Digluconato de Clorhexidina', 'CHLORHEXIDINE DIGLUCONATE'), ('Diacetato de Clorhexidina', 'CHLORHEXIDINE DIACETATE'),
                                    ('Dihidrocloruro de Clorhexidina', 'CHLORHEXIDINE DIHYDROCHLORIDE')]),
    **{k: ("원문 'y sus sales incluido el isetionato y el p-hidroxibenzoato' · 동의어 Diparabenhexamidina·Parabenhexamidina",
           [(None, 'HEXAMIDINE'), ('Isetionato de hexamidina', 'HEXAMIDINE DIISETHIONATE'), ('Diparabenhexamidina', 'HEXAMIDINE DIPARABEN'), ('Parabenhexamidina', 'HEXAMIDINE PARABEN')])
       for k in (('MX', 'preservative', '42'), ('MX', 'restricted', '45'))},
    ('MX', 'restricted', '67'): ("원문 'Persulfatos de amonio y de sodio'", [('Persulfato de amonio', 'AMMONIUM PERSULFATE'), ('Persulfato de sodio', 'SODIUM PERSULFATE')]),
    # ASEAN III 24 수용성 징크 염류: 원문 이름 끝에 구성원 4개 나열(EU·UK 24와 같게)
    ('ASEAN', 'restricted', '24'): ('원문 이름 끝에 나열된 구성원(Zinc acetate, zinc chloride, zinc gluconate, zinc glutamate) · 한도는 아연 기준',
                                    [('Zinc acetate', 'ZINC ACETATE'), ('zinc chloride', 'ZINC CHLORIDE'), ('zinc gluconate', 'ZINC GLUCONATE'), ('zinc glutamate', 'ZINC GLUTAMATE')]),
    # 2026-12-22 (4360e76 5차 재검토 → 같은 원인 전수): MX 연결은 원문 일반명만 보고 동의어 칸은 안 봄(동의어 속 낱말이 다른 성분과 틀리게 맞는 일이 있어서).
    #   그래서 공통명이 묶음 이름('Sulfitos y bisulfitos inorgánicos'·'Tetraboratos'·'Cloruro, Bromuro y Sacarinato de benzalconio')이면 동의어 칸에
    #   사전 성분 이름이 적혀 있어도 '일치 없음'이 됨 → MX 모든 행의 동의어 조각을 철자 변환해 같은 항목에 아직 없는 성분을 전수로 뽑고(15항목),
    #   원문과 대조해 구성원으로 맞는 것만 아래에 적음. 빼는 것: 색소 104·105 'Floxina B'(두 CI에 같이 적힌 이름 — 각 행은 CI대로 이미 연결. 104에만 적힌 'Floxina BK'는 6차 재검토로 아래에 넣음),
    #   204 'Cinc'·10 'Zinc'(낱말), 32·44 'Clorhexidina'(원문은 염 셋만 규제), 239 'Azuleno'(다른 물질 동의어가 섞인 행)
    # 아황산염 56·76: 2010판은 6,7 염모제 → 0,67 스트레이트, 2014 개정은 0,67 염모제 → 6,7 스트레이트로 한도·용도 순서가 바뀌었는데 동의어 칸
    #   (암모늄 → 나트륨 → 칼륨·그 밖 양이온) 순서는 그대로 → 동의어는 한도 줄과 짝이 아니라 한 목록이 줄을 넘어 이어진 것.
    #   EU·UK·ASEAN III 99(같은 용도·한도 4개)도 아황산염 전체에 적용 → 76·76-2·76-3 모두 같은 구성원(5개, 아황산수소암모늄은 2026-12-23 사전에 추가)
    **{k: ("원문 'Sulfitos y bisulfitos inorgánicos' · 동의어 칸 Sulfito·Bisulfito de amonio·sodio·Sulfito de potasio(줄마다 흩어진 한 목록 — 2010판과 2014 개정에서 "
           "한도 순서만 바뀌고 동의어 순서는 같음, EU III 99와 같게 모든 줄에 같은 구성원)",
           [('Bisulfito de amonio', 'AMMONIUM BISULFITE'), ('Sulfito de amonio', 'AMMONIUM SULFITE'), ('Sulfito de sodio', 'SODIUM SULFITE'), ('Bisulfito de sodio', 'SODIUM BISULFITE'), ('Sulfito de potasio', 'POTASSIUM SULFITE')])
       for k in (('MX', 'preservative', '56'), ('MX', 'restricted', '76'), ('MX', 'restricted', '76-2'), ('MX', 'restricted', '76-3'))},
    # 사붕산염 80·80-2: 동의어 Tetraborato de sodio·sódico(붕사 = SODIUM BORATE, EU 1396 [11]과 같음)·Tetraborato de potasio·potásico(POTASSIUM BORATE — 칼륨 붕산염 INCI)
    **{('MX', 'restricted', n): ("원문 'Tetraboratos' · 동의어 Tetraborato de sodio(붕사)·Tetraborato de potasio — 80-2 줄 'Tetraborato potásico'도 같은 목록이 이어진 것",
                                 [('Tetraborato de sodio', 'SODIUM BORATE'), ('Tetraborato de potasio', 'POTASSIUM BORATE')]) for n in ('80', '80-2')},
    **{k: ("원문 'Cloruro, Bromuro y Sacarinato de benzalconio'(EU·UK·ASEAN V 54·III 65와 같은 세 성분)",
           [('Cloruro de benzalconio', 'BENZALKONIUM CHLORIDE'), ('Bromuro de benzalconio', 'BENZALKONIUM BROMIDE'), ('Sacarinato de benzalconio', 'BENZALKONIUM SACCHARINATE')])
       for k in (('MX', 'preservative', '18'), ('MX', 'restricted', '31'))},
    ('MX', 'colorant', '175'): ("원문 'Pigmento blanco 24'(CI 77002) · 동의어 칸 Alúmina·Hidróxido de aluminio", [(None, 'CI 77002'), ('Alúmina', 'ALUMINA'), ('Hidróxido de aluminio', 'ALUMINUM HYDROXIDE')]),
    # (6차 재검토) 같은 원인인데 철자 변환이 'cetrimonio'·'compuestos'를 못 다뤄 위 전수에서 빠졌던 것
    ('MX', 'preservative', '16'): ("원문 'Bromuro o cloruro de: Behentrimonio, cetrimonio, laurtrimonio, mirtrimonio, esteartrimonio'(사전에 있는 8개 — EU V 44는 미르트리모늄을 뺀 7개)",
                                   [('Cloruro de behentrimonio', 'BEHENTRIMONIUM CHLORIDE'), ('Bromuro de cetrimonio', 'CETRIMONIUM BROMIDE'), ('Cloruro de cetrimonio', 'CETRIMONIUM CHLORIDE'),
                                    ('Bromuro de laurtrimonio', 'LAURTRIMONIUM BROMIDE'), ('Cloruro de laurtrimonio', 'LAURTRIMONIUM CHLORIDE'), ('Bromuro de mirtrimonio', 'MYRTRIMONIUM BROMIDE'),
                                    ('Bromuro de esteartrimonio', 'STEARTRIMONIUM BROMIDE'), ('Cloruro de esteartrimonio', 'STEARTRIMONIUM CHLORIDE')]),
    ('MX', 'restricted', '23'): ("원문 'Bromuro o cloruro de cetrimonio'", [('Bromuro de cetrimonio', 'CETRIMONIUM BROMIDE'), ('Cloruro de cetrimonio', 'CETRIMONIUM CHLORIDE')]),
    ('MX', 'restricted', '24'): ("원문 'Bromuro o cloruro de esteartrimonio'", [('Bromuro de esteartrimonio', 'STEARTRIMONIUM BROMIDE'), ('Cloruro de esteartrimonio', 'STEARTRIMONIUM CHLORIDE')]),
    ('MX', 'restricted', '25'): ("원문 'Bromuro o cloruro de behentrimonio'(브롬화물은 사전에 없음)", [('Cloruro de behentrimonio', 'BEHENTRIMONIUM CHLORIDE')]),
    ('MX', 'restricted', '26'): ("원문 'Bromuro o cloruro de: laurtrimonio, mirtrimonio'(미르트리모늄 염화물은 사전에 없음)",
                                [('Bromuro de laurtrimonio', 'LAURTRIMONIUM BROMIDE'), ('Cloruro de laurtrimonio', 'LAURTRIMONIUM CHLORIDE'), ('Bromuro de mirtrimonio', 'MYRTRIMONIUM BROMIDE')]),
    ('MX', 'restricted', '10-29'): ("원문 '…incluyendo peróxido de carbamida y peróxido de zinc'(EU·UK·ASEAN III 12와 같은 문구)",
                                    [('Peróxido de hidrógeno', 'HYDROGEN PEROXIDE'), ('Peróxido de carbamida', 'UREA PEROXIDE'), ('Peróxido de zinc', 'ZINC PEROXIDE')]),
    ('MX', 'colorant', '104'): ("원문 'Rojo ácido 92 y sus lacas'(CI 45410) · 동의어 칸 'Floxina BK'(사전 PHLOXINE BK, 같은 CI 45410)",
                                [(None, 'ACID RED 92'), ('Floxina BK', 'PHLOXINE BK')]),
    ('MX', 'colorant', '206'): ("원문 'Pigmento negro 17'(CI 77975) · 동의어 칸 Sulfuro de cinc·de zinc", [(None, 'ZINC SULFIDE')]),
    # 2026-12-23 (누락·매핑 점검): 물질군 이름뿐이라 '일치 없음'이던 AHA. 구성원은 이름 자체가 알파하이드록시애씨드인 각질 제거 성분 셋만 넣음
    #   말릭·타타릭·시트릭애씨드(pH 조절제로도 씀)와 글루코노락톤(PHA)은 적용 여부를 원문만으로 정하지 못해 넣지 않음(확인 필요)
    ('MX', 'restricted', '17'): ("원문 'Alfa hidroxiácidos'(AHAs) — 글라이콜릭·락틱·만델릭애씨드",
                                 [('Ácido glicólico', 'GLYCOLIC ACID'), ('Ácido láctico', 'LACTIC ACID'), ('Ácido mandélico', 'MANDELIC ACID')]),
    ('ASEAN', 'restricted', '244'): ('원문 이름에 HCl·sulphate 나열(본체는 사전에 없음)',
                                     [('2,4-Diaminophenoxyethanol HCl', '2,4-DIAMINOPHENOXYETHANOL HCL'), ('2,4-Diaminophenoxyethanol sulphate', '2,4-DIAMINOPHENOXYETHANOL SULFATE')]),
}
# 2026-12-23 (#42): 원문이 한 행에 여러 성분을 이름(또는 범위)으로 적은 행 → 성분별 행. 번호가 없거나 겹치는 표가 있어 이름으로 지정
NAME_SPLIT = {   # (관할, 목록, 번호, 원문 이름): [(구성원 이름, INCI — INCI가 없는 성분은 한글명)]
    ('ASEAN', 'restricted', 'A4', 'Persulphates of ammonium, potassium or sodium'):
        [('Ammonium persulphate', 'AMMONIUM PERSULFATE'), ('Potassium persulphate', 'POTASSIUM PERSULFATE'), ('Sodium persulphate', 'SODIUM PERSULFATE')],
    # 2026-12-23 (#67): 원문 'Glycolic and lactic acid, their common salts and simple esters' — 산에만 이어져 염이 빠져 있었음
    #   원문은 염·에스터 이름을 적지 않음. 단순한 금속·암모늄 염은 그대로 잇고, 에스터·유기 아민염·겹염은
    #   범위에 드는지 원문만으로 정하지 못하므로 한도 숫자를 비우고 '확인 필요'로 이음(#71 — 행이 없으면 '규제 없음'으로 읽힐 수 있음). 이름 목록은 _limits.py
    ('ASEAN', 'restricted', 'A6', 'Glycolic acid'):
        [(_limits.aha_raw_name(x), x) for x in _limits.AHA_LIMIT if 'GLYCOL' in x]
        + [(_limits.aha_raw_name(x), x) for x in _limits.AHA_CHECK if 'GLYCOLATE' in x],
    ('ASEAN', 'restricted', 'A6', 'Lactic acid'):
        [(_limits.aha_raw_name(x), x) for x in _limits.AHA_LIMIT if 'LACT' in x]
        + [(_limits.aha_raw_name(x), x) for x in _limits.AHA_CHECK if 'LACTATE' in x],
    # 2026-12-23: 한 행에 두 원료 — 둘 다 사전에 있어 원료별로 나눔
    ('ASEAN', 'restricted', '204', '2,3-Dihydro-1H-indole-5,6-diol and its hydrobromide salt Dihydroxyindoline Dihydroxyindoline HBr'):
        [('Dihydroxyindoline', 'DIHYDROXYINDOLINE'), ('Dihydroxyindoline HBr', 'DIHYDROXYINDOLINE HBR')],
    ('ASEAN', 'restricted', '327', 'Tagetes erecta flower extract Tagetes erecta flower oil'):
        [('Tagetes erecta flower extract', 'TAGETES ERECTA FLOWER EXTRACT'), ('Tagetes erecta flower oil', 'TAGETES ERECTA FLOWER OIL')],
    ('EU', 'prohibited', '1383', 'Tagetes erecta flower extract; Tagetes erecta flower oil'):
        [('Tagetes erecta flower extract', 'TAGETES ERECTA FLOWER EXTRACT'), ('Tagetes erecta flower oil', 'TAGETES ERECTA FLOWER OIL')],
    ('KR', 'prohibited', '', '천수국꽃 추출물 또는 오일'):
        [('천수국꽃 추출물', 'TAGETES ERECTA FLOWER EXTRACT'), ('천수국꽃 오일', 'TAGETES ERECTA FLOWER OIL')],
    # 2026-12-23 (#48): 셀렌 화합물 금지 — KR은 셀레늄아스파테이트만, JP는 아무것도 빼지 않음 → 셀레늄설파이드 해당(JP는 셀레늄아스파테이트도)
    #   EU·UK·ASEAN 297과 MX 80은 이황화셀레늄을 빼므로 셀레늄설파이드에 연결하지 않음. 물질군 이름이 별칭(11)이 되지 않게 구성원 행으로 바꿈
    ('KR', 'prohibited', '', '셀렌 및 그 화합물(셀레늄아스파테이트는 제외)'): [('셀레늄설파이드', 'SELENIUM SULFIDE')],
    ('JP', 'prohibited', '부속서1-16', 'Selenium compounds'): [('Selenium sulfide', 'SELENIUM SULFIDE'), ('Selenium aspartate', 'SELENIUM ASPARTATE')],
    # 2026-12-23 (#48): ASEAN 167과 같은 문구·같은 두 성분. 펜틸다이메틸파바·에틸헥실다이메틸파바는 유리 아미노기가 없어 넣지 않음
    **{k: [('PABA', 'PABA'), ('GLYCERYL PABA', 'GLYCERYL PABA')] for k in (
        ('KR', 'prohibited', '', '4-아미노벤조익애씨드 및 아미노기(-NH )를 가진 그 에스텔2'),
        ('EU', 'prohibited', '167', '4-Aminobenzoic acid and its esters, with the free amino group'),
        ('UK', 'prohibited', '167', '4-Aminobenzoic acid and its esters, with the free amino group'))},
    ('MX', 'preservative', '40', 'Formaldehído y p-formaldehido'):
        [('Formaldehído', 'FORMALDEHYDE'), ('p-formaldehido', 'PARAFORMALDEHYDE')],
    # 2026-12-23: 식약처가 이 고시명에 대응시킨 세 원료(잔가지잎추출물을 사전에 추가하면서 셋 다 연결)
    ('KR', 'prohibited', '', '과산화물가가 10mmol/L을 초과하는Pinusnigra잎과 잔가지의 오일 및 추출물'):
        [('Pinus nigra 싹/잎추출물', 'PINUS NIGRA BUD/NEEDLE EXTRACT'), ('Pinus nigra 잔가지잎추출물', 'PINUS NIGRA TWIG LEAF EXTRACT'), ('Pinus nigra 잔가지/잎오일', 'PINUS NIGRA TWIG/LEAF OIL')],
    # KR 같은 규제(라우레스-8, 9 및 10 · 2 %)와 같은 세 성분
    ('JP', 'restricted', '부속서2 2-1', 'Polyoxyethylene laurylether (8-10E.O.)'):
        [(f'Polyoxyethylene laurylether ({n}E.O.)', f'LAURETH-{n}') for n in (8, 9, 10)],
    ('KR', 'restricted', '', 'Arachishypogaeafruitextract /Arachishypogaeaoil /Arachishypogaeaflour /Arachishypogaeaseedcoatextract'):
        [('Arachis hypogaea fruit extract', 'ARACHIS HYPOGAEA (PEANUT) FRUIT EXTRACT'), ('Arachis hypogaea oil', 'ARACHIS HYPOGAEA (PEANUT) OIL'),
         ('Arachis hypogaea flour', 'ARACHIS HYPOGAEA (PEANUT) FLOUR'), ('Arachis hypogaea seedcoat extract', 'ARACHIS HYPOGAEA (PEANUT) SEEDCOAT EXTRACT')],
    # 2026-12-23 (#48): EU·UK 원문 CAS 칸이 '5160-02-1/2092-56-0' 두 개 = 적색204호·적색203호 → 둘 다 금지
    #   ASEAN 401은 원문 CAS가 2092-56-0(적색203호)뿐이라 나누지 않음
    **{(j, 'prohibited', '401', 'Colouring agent CI 15585'): [('Lake Red C', '적색203호'), ('Lake Red CBA', '적색204호')] for j in ('EU', 'UK')},
}
def _split_id(x): return ING_BY_INCI0.get(x) or by_ko[x]   # INCI, 없으면 한글명(색소)
# 2026-12-23 (#58): 원문이 물질군·식물 속·'… and its salts'로 적어 성분에 안 걸리던 행 → 사전에 있는 해당 성분을 구성원으로
#   원문이 구성원 이름을 적지 않으므로 행 이름은 사전 이름을 씀(KR은 한글명). 이미 이어져 있던 성분도 함께 적음
#   넣지 않음: EU·UK 221·MX 54 수은(보존제 예외), EU·UK·ASEAN 218 로벨리아(L. inflata 한 종), 모노플루오로인산염의 KR 행(불화수소산의 염이 아님)
_HG = ['THIMEROSAL', 'PHENYL MERCURIC BENZOATE', 'PHENYL MERCURIC BORATE', 'PHENYL MERCURIC BROMIDE', 'PHENYL MERCURIC CHLORIDE']
_SR = ['STRONTIUM ACETATE', 'STRONTIUM CHLORIDE', 'STRONTIUM HYDROXIDE']
_F = ['SODIUM FLUORIDE', 'POTASSIUM FLUORIDE', 'AMMONIUM FLUORIDE', 'CALCIUM FLUORIDE', 'ALUMINUM FLUORIDE', 'STANNOUS FLUORIDE', 'MAGNESIUM FLUORIDE',
      'SODIUM FLUOROSILICATE', 'POTASSIUM FLUOROSILICATE', 'AMMONIUM FLUOROSILICATE', 'MAGNESIUM FLUOROSILICATE']
_MFP = [f'{x} MONOFLUOROPHOSPHATE' for x in ('SODIUM', 'POTASSIUM', 'AMMONIUM', 'CALCIUM')]
_ALZR = [f'ALUMINUM ZIRCONIUM {x}' for x in ('OCTACHLOROHYDRATE', 'OCTACHLOROHYDREX GLY', 'TETRACHLOROHYDRATE', 'TETRACHLOROHYDREX GLY', 'TETRACHLOROHYDREX PEG',
         'TETRACHLOROHYDREX PG', 'TRICHLOROHYDREX GLY', 'TRICHLOROHYDRATE', 'PENTACHLOROHYDRATE', 'PENTACHLOROHYDREX GLY')]   # 같은 문구인 UK III 50과 같은 10개
_SE297 = 'Selenium and its compounds with the exception of selenium disulphide under the conditions set out under reference No 49 in Annex III'
_ZR391 = ('Zirconium and its compounds, with the exception of the substances listed under reference number 50 in Annex III, '
          'and the zirconium lakes, pigments or salts of the colouring agents when listed in Annex IV')
_HF191 = 'Hydrofluoric acid, its normal salts, its complexes and hydrofluorides with the exception of those given in Annex III'
_POV = '과산화물가가 10mmol/L을 초과하는'
GROUP_MEMBERS = {   # (관할, 목록, 번호, 원문 이름): [구성원 INCI — INCI가 없는 성분은 한글명]
    **{(j, 'prohibited', '377', '1-Methoxy-2,5-diaminobenzene (2,5-diaminoanisole) and its salts'): ['2-METHOXY-P-PHENYLENEDIAMINE SULFATE'] for j in ('EU', 'UK')},
    ('ASEAN', 'prohibited', '377', '1–Methoxy-2,5-diaminobenzene (2,5-Diaminoanisole) and their salts'): ['2-METHOXY-P-PHENYLENEDIAMINE SULFATE'],
    ('KR', 'prohibited', '', '수은 및 그 화합물'): _HG,
    ('JP', 'prohibited', '부속서1-13', 'Mercury and its compounds'): _HG,
    ('ASEAN', 'prohibited', '221', 'Mercury and its compounds'): _HG,
    ('KR', 'prohibited', '', '스트론튬화합물'): _SR,   # 퍼옥사이드·티오글라이콜레이트는 KR 별표 2에 한도가 따로 있음
    ('JP', 'prohibited', '부속서1-14', 'Strontium compounds'): _SR + ['STRONTIUM PEROXIDE', 'STRONTIUM THIOGLYCOLATE'],
    ('JP', 'prohibited', '부속서1-24', 'Inorganic fluorine compounds'): _F + _MFP,
    ('KR', 'prohibited', '', '히드로플루오릭애씨드, 그 노르말 염,그 착화합물 및 히드로플루오라이드'):
        _F + ['CETYLAMINE HYDROFLUORIDE', 'NICOMETHANOL HYDROFLUORIDE', 'OCTADECENYL-AMMONIUM FLUORIDE', 'PEG-2 OLEAMINE HYDROFLUORIDE'],   # 옥타데세닐암모늄플루오라이드 = 9-Octadecen-1-amine hydrofluoride(EU III 39)
    # 191번은 부속서 III에 있는 불화물을 뺌. III의 아민 불화수소염은 36·37·38·39·47번뿐이고 PEG-2 올레아민은 없어 금지에 이음(III에 있는 것은 잇지 않음)
    **{(j, 'prohibited', '191', _HF191 + t): ['PEG-2 OLEAMINE HYDROFLUORIDE'] for j, t in (('EU', ''), ('UK', ''), ('ASEAN', ', part 1'))},
    **{(j, 'prohibited', '297', _SE297 + t): ['SELENIUM ASPARTATE'] for j, t in (('EU', ''), ('UK', ''), ('ASEAN', ', Part 1'))},
    ('MX', 'prohibited', '80', 'Selenio y sus compuestos, excepto disulfuro de selenio'): ['SELENIUM ASPARTATE'],
    ('UK', 'prohibited', '46', 'Barium salts, with the exception of barium sulphide under the conditions laid down in Annex III, and of barium sulfate, lakes, '
     'salts and pigments prepared from colouring agents when listed in Annex IV'): ['BARIUM CHLORIDE', 'BARIUM GLUCONATE'],
    **{(j, 'prohibited', '333', f'Veratrum {s} and their preparations'): ['VERATRUM VERSICOLOR LEAF/STEM EXTRACT'] for j, s in (('EU', 'spp.'), ('UK', 'spp.'), ('ASEAN', 'Spp.'))},
    ('KR', 'prohibited', '', '베라트룸(Veratrum)속 및 그 제제'): ['VERATRUM VERSICOLOR LEAF/STEM EXTRACT'],
    ('KR', 'prohibited', '', '로벨리아(Lobelia)속 및 그 생약제제'): ['LOBELIA CHINENSIS EXTRACT'],
    # 식약처가 옥세드린(94-07-5 = 시네프린)을 이 고시명에 대응시킴. UK 21은 식약처 자료에 없어 잇지 않음(확인 필요)
    ('KR', 'prohibited', '', '중추신경계에 작용하는 교감신경흥분성아민'): ['SYNEPHRINE'],
    ('ASEAN', 'prohibited', '21', 'Sympathicomimetic amines acting on the central nervous system as defined in ASEAN member States (AMS) local law(s) or regulation(s)'): ['SYNEPHRINE'],
    **{(j, 'prohibited', '391', _ZR391): ['ZIRCONIUM OXIDE ACETATE TRIMESICATE'] for j in ('EU', 'UK')},
    ('ASEAN', 'prohibited', '391', 'Zirconium and its compounds, with the exception of the substances listed under reference number 50 in Annex III, Part 1, '
     'and the zirconium lakes, pigments and salts of the colouring agents listed in Annex IV, Part 1'): ['ZIRCONIUM OXIDE ACETATE TRIMESICATE'],
    ('EU', 'prohibited', '1728', 'Gold (nano), Colloidal Gold (nano)'): ['COLLOIDAL GOLD'],         # 일반 금·백금은 잇지 않음
    ('EU', 'prohibited', '1729', 'Platinum (nano), Colloidal Platinum (nano)'): ['COLLOIDAL PLATINUM'],
    # 조건부 금지(과산화물가 초과·향료 용도): 조건 문구는 아래 단계가 원문에서 그대로 붙임
    ('KR', 'prohibited', '', _POV + 'Abiesalba열매의 오일 및 추출물'): ['ABIES ALBA EXTRACT', 'ABIES ALBA CONE OIL', 'ABIES ALBA CONE EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Abiesalba잎의 오일 및 추출물'): ['ABIES ALBA EXTRACT', 'ABIES ALBA LEAF OIL', 'ABIES ALBA NEEDLE EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Abiespectinata잎의 오일 및 추출물'): ['ABIES PECTINATA NEEDLE OIL', 'ABIES PECTINATA LEAF EXTRACT', 'ABIES PECTINATA NEEDLE EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Abiessibirica잎의 오일 및 추출물'): ['ABIES SIBIRICA NEEDLE OIL', 'ABIES SIBIRICA NEEDLE EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Pinus mugo잎과 잔가지의 오일 및추출물'): ['PINUS MUGO TWIG OIL', 'PINUS MUGO LEAF OIL', 'PINUS MUGO TWIG LEAF EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Pinuspinaste 잎과 잔가지의 오일 및추출물'): ['PINUS PINASTER LEAF/TWIG OIL', 'PINUS PINASTER LEAF EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Pinus sylvestris잎과 잔가지의 오일및 추출물'):
        ['PINUS SYLVESTRIS LEAF EXTRACT', 'PINUS SYLVESTRIS LEAF OIL', 'PINUS SYLVESTRIS TWIG LEAF OIL', 'PINUS SYLVESTRIS TWIG LEAF EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Thuja Occidentalis잎의 오일 및 추출물'): ['THUJA OCCIDENTALIS LEAF OIL', 'THUJA OCCIDENTALIS LEAF EXTRACT', 'THUJA OCCIDENTALIS LEAF/STEM EXTRACT'],
    ('KR', 'prohibited', '', _POV + 'Pinus species잎과 잔가지의 오일 및추출물'):   # 이름이 따로 적힌 종(무고·니그라·대왕·프랑스해안·구주)은 자기 행이 있어 뺌
        ['PINUS STROBUS TWIG OIL', 'PINUS DENSIFLORA LEAF EXTRACT', 'PINUS KORAIENSIS NEEDLE EXTRACT', 'PINUS THUNBERGII LEAF EXTRACT', 'PINUS THUNBERGII BRANCH/LEAF EXTRACT',
         'PINUS PONDEROSA BRANCH/LEAF OIL', 'PINUS BANKSIANA LEAF OIL', 'PINUS BUNGEANA LEAF EXTRACT', 'PINUS SIBIRICA NEEDLE EXTRACT', 'PINUS PUMILIO BRANCH/LEAF OIL',
         'PINUS PUMILIO LEAF EXTRACT', 'PINUS LAURICIO LEAF OIL'],
    # EU·UK III 115는 '잔가지·잎(Twig Leaf)' 원료를 추출물·오일로 나눠 적음 → 이름에 가지와 잎이 모두 있는 것만 이음
    #   잎만 쓴 성분(KR 묶음의 나머지)은 부위가 달라 잇지 않음(확인 필요). 푸밀리오 가지/잎오일은 따로 적힌 108번(Pinus mugo pumilio)과 같은 종일 수 있어 잇지 않음
    **{(j, 'restricted', '115', f'Pinus Species Twig Leaf {k}'): [x] for j in ('EU', 'UK')
       for k, x in (('Extract', 'PINUS THUNBERGII BRANCH/LEAF EXTRACT'), ('Oil', 'PINUS PONDEROSA BRANCH/LEAF OIL'))},
    ('MX', 'prohibited', '94', 'Aceite de melisa (Melissa officinalis)'):
        ['MELISSA OFFICINALIS LEAF OIL', 'MELISSA OFFICINALIS LEAF/STEM OIL', 'MELISSA OFFICINALIS FLOWER/LEAF/STEM OIL'],   # 씨 오일은 범위 밖
}
GROUP_MEMO = {'1728': '이 성분의 입자 크기는 미확인(나노 입자일 때만 금지)', '1729': '이 성분의 입자 크기는 미확인(나노 입자일 때만 금지)'}
_n50 = [r for r in rows if (r['jurisdiction_code'], r['list_type'], r['ref_no']) == ('EU', 'restricted', '50') and r['source_id'] != SRC['MFDS']]
require(len(_n50) == 1 and _n50[0]['raw_name'].startswith('Aluminium zirconium chloride hydroxide complexes'), ('EU III 50 행이 예상과 다름', [r['raw_name'] for r in _n50]))
GROUP_MEMBERS[('EU', 'restricted', '50', _n50[0]['raw_name'])] = _ALZR   # 원문 이름이 PDF 아래첨자로 깨져 있어 번호로 찾음
def _member_name(jur, x):
    g = ING_NAME[_split_id(x)]
    return g['name_ko'] if jur == 'KR' or not g['inci_name'] else g['inci_name']
require(not set(GROUP_MEMBERS) & set(NAME_SPLIT), ('NAME_SPLIT과 겹치는 행', set(GROUP_MEMBERS) & set(NAME_SPLIT)))
NAME_SPLIT.update({k: [(_member_name(k[0], x), x) for x in v] for k, v in GROUP_MEMBERS.items()})
NAME_SPLIT_HIT = collections.Counter()
HC_RX = re.compile(r'\b(HC (?:Red|Blue|Yellow|Violet|Orange|Brown|Green) No\.? ?\d+) \+ (HC (?:Red|Blue|Yellow|Violet|Orange|Brown|Green) No\.? ?\d+)\b', re.I)
new_rows = []
for r in rows:
    if r.get('_split_tail'):
        new_rows += _split(r, r.pop('_split_tail'), f"원문묶음: ASEAN 표 {r['ref_no']}번 '{r['raw_name'][:120]}'의 구성원(원문 이름 끝 INCI)")
        late['ASEAN 이름 끝 INCI 2개 → 구성원별 행'] += 1; continue
    # 2026-12-21 (047cb02 재검토 → 사용자 결정 '둘 다 연결'): MX·ASEAN 한 행에 서로 다른 성분 둘 이상이 이름으로 적힌 경우 → 두 성분 구성원 행으로
    #   176 'Pigmento Blanco No. 19 Caolín'(CI 77004): 공통명은 카올린, 동의어 칸은 벤토나이트 정의(EU·UK·ASEAN CI 77004 = BENTONITE)
    #   197 (CI 77510): 원문 이름에 Ferrocianuro férrico(Pigment Blue 27)와 Ferrocianuro amonio férrico(Pigment Green 15) 둘 다
    #   244: '2,4-Diaminofenoxietanol y sus clorhidrato y sulfato' — 본체는 사전에 없고 적힌 두 염(EU·UK III 242도 두 성분에 각각 연결)
    _mk = (r['jurisdiction_code'], r['list_type'], r['ref_no'])
    if _mk in MX_TWO:
        _memo, _pcs = MX_TWO[_mk]
        require(not r['ingredient_id'] or r['ingredient_id'] in {ING_BY_INCI0[x] for _, x in _pcs}, ('MX 두 성분 행 연결이 예상과 다름', _mk, r['ingredient_id']))
        if '원문명: ' not in r['conditions'] and '원문 표기: ' not in r['conditions']: add_memo(r, f"원문 표기: {r['raw_name']}", front=False)   # 나누면 원문 이름이 안 남으므로
        new_rows += _split(r, [(nm or r['raw_name'], ING_BY_INCI0[x]) for nm, x in _pcs], f"원문묶음: {_mk[0]} {LIST_KO.get(_mk[1], _mk[1])} {_mk[2]}번 '{r['raw_name'] if len(r['raw_name']) <= 200 else r['raw_name'][:200] + '…'}'의 구성원 · {_memo}")
        late['MX 한 행 두 성분 → 구성원별 행'] += 1; MX_TWO_HIT.add(_mk); continue
    _nk4 = (*_mk, r['raw_name'])
    if _nk4 in NAME_SPLIT and r['source_id'] != SRC['MFDS']:
        require(not r['ingredient_id'] or r['ingredient_id'] in {_split_id(x) for _, x in NAME_SPLIT[_nk4]}, ('NAME_SPLIT 행이 이미 연결됨', _nk4, r['ingredient_id']))
        new_rows += _split(r, [(nm, _split_id(x)) for nm, x in NAME_SPLIT[_nk4]],
                           f"원문묶음: {_mk[0]} 표 {_mk[2] or '(번호 없음)'}번 '{r['raw_name']}'의 구성원")
        late['이름 지정 여러 성분 → 구성원별 행'] += 1; NAME_SPLIT_HIT[_nk4] += 1; continue
    if not r['ingredient_id'] and r['source_id'] != SRC['MFDS']:
        mh = HC_RX.search(r['raw_name'] + ' | ' + r['conditions'])
        if mh:
            pcs = [(p, _uniq(by_tight, tkey(p))) for p in mh.groups()]
            if all(i for _, i in pcs) and len({i for _, i in pcs}) == 2:
                new_rows += _split(r, pcs, f"원문묶음: {r['jurisdiction_code']} 표 {r['ref_no']}번 '{r['raw_name'][:120]}'(혼합물 {mh.group(0)})의 구성원 · 한도는 혼합물 기준")
                late['혼합물 구성원별 행'] += 1; continue
        if (r['conditions'].startswith('원문묶음') or r.pop('_comma_split', False)) and ', ' in r['raw_name'] and 'nano' not in r['raw_name']:   # 나노 금지(EU 1728·1729)는 일반 금·백금과 다른 범위
            pcs = [(p, _uniq(by_inci_exact, nkey(p))) for p in r['raw_name'].split(', ')]
            if len(pcs) >= 2 and all(i for _, i in pcs) and len({i for _, i in pcs}) == len(pcs):
                new_rows += _split(r, pcs, ''); late['쉼표 조각 구성원별 행'] += 1; continue
    new_rows.append(r)
rows = new_rows
require(MX_TWO_HIT == set(MX_TWO), ('MX 두 성분 행 중 못 찾은 것', set(MX_TWO) - MX_TWO_HIT))   # 같은 번호가 여러 줄(범위별)일 수 있어 번호로 셈
require(NAME_SPLIT_HIT == {k: 1 for k in NAME_SPLIT}, ('NAME_SPLIT 원문 행이 하나씩이 아님', NAME_SPLIT_HIT))
for r in rows:
    if r['jurisdiction_code'] == 'EU' and r['list_type'] == 'prohibited' and r['ref_no'] in GROUP_MEMO and r['raw_name'] in ('COLLOIDAL GOLD', 'COLLOIDAL PLATINUM'):
        add_memo(r, GROUP_MEMO[r['ref_no']])
# 2026-12-23 (누락·매핑 점검): UK·ASEAN III 24는 '수용성 징크 염류' 전체 규정인데 원문이 예로 든 4종에만 연결돼, 같은 문구인 EU·KR과 결과가 달랐음
#   → 우리 제품 유형에 쓰이는 두 성분을 같은 번호 징크글루코네이트 행의 한도·조건으로 더함
#   근거: 식약처가 ASEAN·EU 같은 고시명에 두 성분을 대응시킴(mfds_restricted_ingredients.csv). UK는 식약처 자료에 없어 같은 문구의 EU를 따름
ZINC24_ADD = [('Zinc PCA', 'ZINC PCA'), ('Zinc sulfate', 'ZINC SULFATE')]
ZINC24_WHY = {'ASEAN': '식약처가 ASEAN 같은 고시명에 대응시킨 성분', 'UK': '같은 문구인 EU III 24와 같게'}
new_rows = []; zinc24_hit = collections.Counter()
for r in rows:
    new_rows.append(r)
    if (r['list_type'], r['ref_no']) == ('restricted', '24') and r['jurisdiction_code'] in ZINC24_WHY and r['ingredient_id'] == ING_BY_INCI0['ZINC GLUCONATE']:
        zinc24_hit[r['jurisdiction_code']] += 1
        for nm, inci in ZINC24_ADD:
            q = dict(r, raw_name=nm, ingredient_id=ING_BY_INCI0[inci], _how="수동('수용성 징크 염류' 전체 규정)", _names=[nm] + r['_names'], _match=None)
            add_memo(q, f"원문 예시 이름에는 없지만 '수용성 징크 염류' 규정에 드는 성분({ZINC24_WHY[r['jurisdiction_code']]})", front=False)
            new_rows.append(q)
require(zinc24_hit == {j: 1 for j in ZINC24_WHY}, ('UK·ASEAN 24번 징크글루코네이트 행이 관할마다 하나가 아님', zinc24_hit))
rows = new_rows
# 구성원 행을 복사해 더한 성분에는 '식약처가 대응시킨 성분'이라는 설명이 맞지 않아 뺌
_MFDS_MEMBER = re.compile(r'\(구성원은 식약처가 같은 고시명에 대응시킨 성분 \d+개\)')
# 2026-12-23 (#58): KR 대왕소나무 '잎과 잔가지의 오일 및 추출물' — 식약처 대응표에는 오일·잎추출물 2개뿐이라 잔가지/잎 원료 2개가 빠졌음
_pal = [r for r in rows if r['jurisdiction_code'] == 'KR' and 'Pinuspalustris잎과 잔가지' in r['conditions'] and r['ingredient_id'] == ING_BY_INCI0['PINUS PALUSTRIS LEAF EXTRACT']]
require(len(_pal) == 1, ('KR 대왕소나무 잎추출물 행이 하나가 아님', len(_pal)))
for inci in ('PINUS PALUSTRIS TWIG/LEAF OIL', 'PINUS PALUSTRIS TWIG/LEAF EXTRACT'):
    nm = ING_NAME[ING_BY_INCI0[inci]]['name_ko']
    q = dict(_pal[0], raw_name=nm, ingredient_id=ING_BY_INCI0[inci], _how='수동(원문 부위에 드는 성분)', _names=[nm] + _pal[0]['_names'], _match=None)
    q['conditions'] = _MFDS_MEMBER.sub('', q['conditions'])
    add_memo(q, "식약처 대응표에는 없지만 원문 '잎과 잔가지의 오일 및 추출물'에 드는 성분", front=False)
    rows.append(q)
# 2026-12-23 (#58): 'X 오일 및 추출물' 과산화물가 조건 — 원문 이름의 범위에 들지만 INCI 칸·식약처 대응표에 이름이 따로 없어 빠진 성분
#   같은 원문 묶음의 구성원 행 하나를 복사해 한도·조건을 그대로 둠. 원문 부위 밖(씨·목부·껍질만 쓴 것)은 넣지 않음
OIL_EXTRACT_ADD = [   # (EU·UK III 번호, KR 원문 이름의 일부(없으면 None), 복사할 구성원, 더할 성분)
    ('103', None, 'ABIES ALBA CONE EXTRACT', 'ABIES ALBA EXTRACT'),   # KR은 열매·잎 두 행에 이미 이음
    ('118', 'Piceamariana잎의', 'PICEA MARIANA LEAF OIL', 'PICEA MARIANA BRANCH/LEAF OIL'),
    ('119', None, 'THUJA OCCIDENTALIS LEAF EXTRACT', 'THUJA OCCIDENTALIS LEAF/STEM EXTRACT'),   # KR은 GROUP_MEMBERS에서 이음
    ('122', 'Cedrusatlantica의', 'CEDRUS ATLANTICA WOOD OIL', 'CEDRUS ATLANTICA OIL/EXTRACT'),
    ('123', 'Cupressus sempervirens 잎의', 'CUPRESSUS SEMPERVIRENS LEAF OIL', 'CUPRESSUS SEMPERVIRENS BRANCH/LEAF OIL')]
for no, kr, sib, inci in OIL_EXTRACT_ADD:
    for jur in ('EU', 'UK') + (('KR',) if kr else ()):
        src = [r for r in rows if r['jurisdiction_code'] == jur and r['source_id'] != SRC['MFDS'] and r['ingredient_id'] == ING_BY_INCI0[sib]
               and (_POV + kr in r['conditions'] if jur == 'KR' else (r['list_type'], r['ref_no']) == ('restricted', no))]
        require(len(src) == 1, ('오일·추출물 묶음의 복사할 구성원 행이 하나가 아님', jur, no, sib, len(src)))
        require(not any(r['jurisdiction_code'] == jur and r['ingredient_id'] == ING_BY_INCI0[inci] for r in rows), ('이미 연결된 성분', jur, inci))
        nm = _member_name(jur, inci)
        q = dict(src[0], raw_name=nm, ingredient_id=ING_BY_INCI0[inci], _how='수동(원문 이름의 범위에 드는 성분)', _names=[nm] + src[0]['_names'], _match=None)
        q['conditions'] = _MFDS_MEMBER.sub('', q['conditions'])
        add_memo(q, '원문 구성원 이름에는 따로 없지만 묶음 이름의 오일·추출물 범위에 드는 성분', front=False)
        rows.append(q)
require(late['쉼표 조각 구성원별 행'] >= 1, '쉼표 조각 구성원별 행이 한 번도 안 나옴(ASEAN VI 42 클로르헥시딘) — 순서·조건 확인')
# ⑤ MCI/MI 혼합물
MI_ID, MCI_ID = ING_BY_INCI0['METHYLISOTHIAZOLINONE'], ING_BY_INCI0['METHYLCHLOROISOTHIAZOLINONE']
MIX_RX = re.compile(r'isotiazolinona \+|chloro-?\s?2?-?\s?methyl-?\s?(?:-?isothiazol|isothiazol)|Methylchloroisothiazolinone \(and\)|메칠클로로이소치아졸리논.{0,6}메칠이소치아졸리논|메틸클로로아이소싸이아졸리논', re.I)
MEMO_MIX = 'MCI/MI 3:1 혼합물 기준(MI 단독 규제는 같은 표의 별도 행)'
new_rows = []
for r in rows:
    if r['source_id'] != SRC['MFDS'] and r['jurisdiction_code'] != 'JP' and MIX_RX.search((r.get('_bundle') or '') + ' ' + r['raw_name']):
        if r['ingredient_id'] == MI_ID and r.get('_bundle'): late['MCI/MI 혼합물의 MI 구성원 행 뺌'] += 1; continue
        if r['ingredient_id'] == MI_ID: r['ingredient_id'] = MCI_ID; r['_how'] = '수동(MCI/MI 혼합물 → MCI)'; late['MCI/MI 혼합물 MI → MCI'] += 1
        if r['ingredient_id'] == MCI_ID and MEMO_MIX not in r['conditions']: add_memo(r, MEMO_MIX, front=False)
    new_rows.append(r)
rows = new_rows
# ⑥ EU II 1397
EU1397 = {'Sodium perborate': '1397', 'Sodium peroxometaborate; sodium peroxoborate': '1397',
          'Perboric acid (H3BO2(O2)), monosodium salt trihydrate': '1398', 'Perboric acid, sodium salt, tetrahydrate': '1398',
          'Perboric acid (HBO(O2)), sodium salt, tetrahydrate': '1398', 'Sodium peroxoborate, hexahydrate': '1398',
          'Perboric acid, sodium salt': '1399', 'Perboric acid, sodium salt, monohydrate': '1399', 'Perboric acid (HBO(O2)), sodium salt, monohydrate': '1399',
          'Trimethyl borate': None}
EU1397_MEMO = '번호 정정: 팀표 1397번 한 행에 1397·1398·1399가 합쳐져 있어 영국 원문(uk_annex_II) 번호로 나눔'
new_rows, eu1397_seen = [], set()
for r in rows:
    if (r['jurisdiction_code'], r['list_type'], r['ref_no']) == ('EU', 'prohibited', '1397') and r['source_id'] != SRC['MFDS']:
        require(r['raw_name'] in EU1397, ('EU 1397 구성원 예상 밖', r['raw_name'])); eu1397_seen.add(r['raw_name'])
        if EU1397[r['raw_name']] is None:
            skip('eu_annex_II_prohibited.csv', '1397', r['raw_name'], '팀표 1397번 행에 섞인 Trimethyl borate [10] — 같은 물질이 EU II 1764로 따로 있음(중복)'); continue
        r['ref_no'] = EU1397[r['raw_name']]; add_memo(r, EU1397_MEMO, front=False)
        if r['raw_name'] == 'Sodium peroxoborate, hexahydrate':   # 영국 1398 [3] 한 물질의 다른 이름 → 앞 조각에 합침
            skip('eu_annex_II_prohibited.csv', '1398', r['raw_name'], "영국 1398 [3]과 같은 물질의 다른 이름 → 'Perboric acid (HBO(O2)), sodium salt, tetrahydrate' 행에 합침"); continue
        if r['raw_name'] == 'Perboric acid (HBO(O2)), sodium salt, tetrahydrate':
            r['raw_name'] = 'Perboric acid (HBO(O2)), sodium salt, tetrahydrate; sodium peroxoborate, hexahydrate'
            r['ingredient_id'] = r['ingredient_id'] or ING_BY_INCI0.get('SODIUM PERBORATE', ''); r['_how'] = '수동(영국 1398 [3] 같은 물질)'
    new_rows.append(r)
require(eu1397_seen == set(EU1397), ('EU 1397 구성원 중 안 나온 이름', set(EU1397) - eu1397_seen))
rows = new_rows
# ⑦ 영국 이름 조각·표제 줄
_uk_ref_n = collections.Counter((r['list_type'], r['ref_no']) for r in rows if r['jurisdiction_code'] == 'UK')
new_rows = []
for r in rows:
    if r['jurisdiction_code'] == 'UK' and r['source_id'] != SRC['MFDS'] and not r['ingredient_id'] and re.search(r'[;:]\s*$', r['raw_name']) \
            and _uk_ref_n[(r['list_type'], r['ref_no'])] >= 2:
        skip(r['_file'], r['ref_no'], r['raw_name'], '이름 조각·표제 줄(같은 번호 구성원 행이 따로 있음)'); late['영국 이름 조각·표제 줄 뺌'] += 1; continue
    new_rows.append(r)
rows = new_rows
print('원문 행 연결·구조 보강(1d0a6ea 검토):', dict(late))
covered =collections.defaultdict(set); raw_keys = collections.defaultdict(set); raw_cas = collections.defaultdict(set)
covered_lt = collections.defaultdict(set)   # (관할, 성분 ID) → 원문 행 목록 종류 (아래 4번 이름 연결 뒤 중복 판정용)
for r in rows:
    if r['ingredient_id']: covered[r['jurisdiction_code']].add(r['ingredient_id']); covered_lt[(r['jurisdiction_code'], r['ingredient_id'])].add(r['list_type'])
    # 2026-12-21: EU II 1383·307 이름을 바로잡으면 식약처 고시원문명과 같아져 묶음 구성원 보충 행 31개
    #   (설폰아마이드류 30·마리골드 1)가 중복으로 빠짐 → 보충 중복 판정에는 고치기 전 원문 이름을 그대로 씀(구성원 행은 원문묶음 메모를 달고 유지)
    names = r.get('_dedup_names') or r['_names']
    for n in names:
        raw_keys[r['jurisdiction_code']].add(skey(n))
        for part in re.split(r'\s*;\s*', clean(n)): raw_keys[r['jurisdiction_code']].add(skey(part))
    # 2026-12-21: 보정한 25376-45-8이 식약처 보충 '메틸페닐렌다이아민'(ASEAN 제한 9번 묶음 구성원)을 중복으로 빼므로
    #   보충 중복 판정에는 원본 CAS 칸을 그대로 씀
    raw_cas[r['jurisdiction_code']].update(cas_list(r.get('_dedup_cas') or r['_cas']))
raw_keys = {j: {k for k in v if k} for j, v in raw_keys.items()}
raw_sorted = {j: sorted(v) for j, v in raw_keys.items()}
import bisect
def in_raw(j, k):
    """원문 표에 같은 이름이 있거나, 한쪽이 다른 쪽의 앞부분(8자 이상)인지"""
    ks = raw_keys.get(j, set())
    if not k: return False
    if k in ks or any(k[:n] in ks for n in range(8, len(k))): return True
    L = raw_sorted.get(j, []); i = bisect.bisect_left(L, k)
    return len(k) >= 8 and i < len(L) and L[i].startswith(k)

# 2026-12-21: 적용 범위 칸이 따로 없는 원문 표(멕시코 condiciones_de_uso, ASEAN VI·VII limitations, EU·UK V·VI 기타 조건)는
#   '씻어내는 제품에만'·'Sólo en decolorantes para el cabello' 같은 범위가 conditions에만 있어 product_scope가 빈칸이었음
#   → 범위가 비고 금지가 아닌 원문 행에서, 그 칸이 '…에만/only/sólo/únicamente'로 범위를 한정하거나(멕시코는) 제품 유형으로 시작하면
#   그 원문 문장을 그대로 product_scope에 복사(번역·요약 안 함, conditions도 그대로).
#   '에어로졸에는 사용금지'·'Not to be used in sprays' 같은 제외 조건은 범위가 아니라 conditions에만 둠(규칙 쪽이 conditions를 읽어야 함)
# 2026-12-22 (6fb5a39 6차 재검토): MX 색소는 범위('Sólo en tintes para el cabello' 등)가 비고(observaciones) 칸에 있음 — EU·ASEAN 색소 범위와 같게 옮김
SCOPE_FIELD = re.compile(r'(?:^|\| )(?:condiciones|limitations|기타조건|other|observaciones): ([^|]+)')
SCOPE_POS = [re.compile(p, re.I) for p in (
    r'\bonly (?:for|in) [^.;]*[^.;\s]', r'\b[\w-]+(?: [\w-]+){0,3} products only\b',
    r'\b(?:s[óo]lo|[úu]nicamente)(?: se podr[áa] (?:utilizar|usar))? (?:en|para) [^.;]*[^.;\s]',
    r'\bs[óo]lo como (?:ingrediente|principio) activo en [^.;]*[^.;\s]')]
# 2026-12-22 (5차 재검토): 'En tintes …'·'En talcos'·'En removedores de cutícula'·'En shampoos'·'Para productos que se enjuagan'도 범위 문장(전에는 빠져 빈칸)
SCOPE_MX_HEAD = re.compile(r'^(?:Productos|Preparados|Sistemas|Alaciadores|Colorante de oxidaci[óo]n|En (?:lociones|productos|tintes|talcos|removedores|shampoos|fragancias)|Para productos que|Perfumes|Aguas de tocador'
                           r'|Como (?:principio|ingrediente) activo (?:en|para))'
                           r'(?: [^.;]*?[^.;\s])?(?=\s+(?:No usar|Contenido|Debe)\b|[.;]|$)')
SCOPE_NOT = re.compile(r'^s[óo]lo (?:en|para) productos (?:con|cuyo) pH\b'
                       # 2026-12-21 (독립 검토): 'Only in free acid form, when used in lip products'(EU·UK 색소 77)은 형태 조건 — 제품 유형 칸은 빈칸(모든 제품)
                       r'|^only in (?:the )?[\w-]+(?: [\w-]+)? form\b'
                       r'|^(?:s[óo]lo )?como (?:principio|ingrediente) activo (?:en|para) todo tipo de producto', re.I)   # pH 조건만, '모든 제품'은 제품 범위가 아님(범위 칸 빈칸)
# 2026-12-21 (독립 검토): 멕시코 조건 칸에 범위 문장이 둘 이상('Productos para el cabello que se enjuagan. Productos … que no se enjuagan.')이거나
#   한도 값이 둘 이상('2,5 1,0')이면 범위별 한도라 첫 문장만 옮기면 범위가 좁게 들어감 → product_scope를 비우고 원문은 conditions에
def mx_multi(r, f):
    # 2026-12-22 (5차 재검토): 2010 보존제·자외선 표는 이어지는 줄을 ' || '로 붙여 둠 — f(첫 조각)만 보면 '3,0 || 0,1'·'… enjuagan. || Para todo …'(18)의
    #   둘째 범위·값을 못 봐 첫 범위만 옮겨졌음 → conditions의 condiciones·concentracion_maxima 전체(' || ' 포함)로 셈
    full = re.search(r'condiciones: ((?:[^|]|\|\|)+)', r['conditions'])
    f = full.group(1).replace('||', ' ') if full else f
    sents = [x for x in re.split(r'(?<=\.)\s+', f) if x.strip()]
    # 'En productos para el cabello. Como regulador de pH en todo tipo de productos'(47·48)처럼 둘째 용도가 '…로서/…에'로 시작하는 문장도 셈
    n_scope = sum(1 for x in sents if any(rx.search(x) for rx in SCOPE_POS) or SCOPE_MX_HEAD.match(x) or re.match(r'(?:Como|En|Para) ', x))
    conc = re.search(r'concentracion_maxima: ((?:[^|]|\|\|)+)', r['conditions'])
    n_val = len({v.replace(',', '.') for v in re.findall(r'(?<![A-Za-z\d])\d+(?:[.,]\d+)?(?![A-Za-z\d])', re.sub(r'\([^)]*\)', ' ', conc.group(1).replace('||', ' ')))}) if conc else 0   # 'SO2'의 2 등은 셈에서 뺌
    return n_scope >= 2 or n_val >= 2
# 비고 맨 앞(한도 표기 뒤)에서 시작하는 범위만 — 'No se podrá emplear en …'·'Excepto en …'(제외 조건)·'Sin restricción … . Para tintes …'(모든 제품 + 염모제 한도)·
#   '… cuando se use en …'(용도별 한도)는 범위가 아니라 빈칸으로 둠(원문은 conditions에)
MX_COLOR_SCOPE = re.compile(r'^(?:(?:M[áa]ximo\s*|Al |Concentraci[óo]n m[áa]xima )[\d.,]+\s*%(?:\s*\(?W/[WV]\)?)?\s*)?'
                            r'(?:s[óo]lo,\s*para [^.;]*[^.;\s]|(?:para|en) (?:el teñido|tintes)\b[^.;]*[^.;\s]|s[óo]lo uso externo\b)', re.I)
MX_COLOR_EXCL = re.compile(r'(?:No se podr[áa] emplear|No se permite|[Ee]xcepto) en (?:los )?productos [^.;]*[^.;\s]')
MX_COLOR_SENT = re.compile(r'^(?:Sin restricci[óo]n |S[óo]lo,? )?(?:para|en) [^,.;:]*?(?=,|\s+(?:la\s+)?concen|\s+\d|\s*:|\.|$)', re.I)
def mx_color_scopes(f):
    if re.search(r'(?i)sin restricci[óo]n para todo tipo', f): return ''
    out = []
    for x in re.split(r'(?<=\.)\s+', f):
        mm = MX_COLOR_SENT.match(x.strip())
        if mm and not x.strip()[mm.end():].lstrip().startswith(':') and mm.group(0).strip() not in out: out.append(mm.group(0).strip())
    return ' / '.join(out) if len(out) >= 2 else ''
MX_ALL_EXCEPT = re.compile(r'(?:Sin restricci[óo]n )?para todo tipo de productos?,? (?:a excepci[óo]n de|excepto)\b[^.;]*[^.;\s]', re.I)
n_scope_joined = 0
n_scope_multi = 0
n_scope_moved = collections.Counter()
for r in rows:
    if r['source_id'] == SRC['MFDS'] or r['product_scope'] or r['status'] == 'prohibited' or r['jurisdiction_code'] not in ('MX', 'ASEAN', 'EU', 'UK'):
        continue
    for f in SCOPE_FIELD.findall(r['conditions']):
        f = clean(f)
        # 2026-12-22 (1ecd16e 9차 재검토): MX '모든 제품, 단 …은 제외'(색소 3 'Sin restricción para todo tipo de productos, excepto en productos que se apliquen
        #   cerca del área de los ojos …'·제한 84 'Para todo tipo de productos a excepción de los que no se enjuagan')는 빈칸이면 제외 조건이 사라짐
        #   → 그 문장을 원문 그대로(EU·UK 'All cosmetic products, with the exception of …'와 같은 표시). 뒤 문장의 염모제 한도 등은 conditions 원문에
        if r['jurisdiction_code'] == 'MX' and (mx_exc := MX_ALL_EXCEPT.search(f)):
            r['product_scope'] = mx_exc.group(0); n_scope_moved['MX'] += 1; break
        m = next((mm for rx in SCOPE_POS for mm in [rx.search(f)] if mm), None) or (SCOPE_MX_HEAD.match(f) if r['jurisdiction_code'] == 'MX' else None)
        # 2026-12-22 (v52 재검토): MX 색소 비고는 'Sólo, para …'(쉼표)·'Para tintes …'·한도가 앞인 'Máximo 2% en tintes …'·'sólo uso externo'도 범위 문장
        if not m and r['jurisdiction_code'] == 'MX' and r['list_type'] == 'colorant':
            mc = MX_COLOR_SCOPE.match(f)
            if mc: m = re.search(re.escape(mc.group(0)[re.search(r'(?i)s[óo]lo|para|en ', mc.group(0)).start():]), f)   # 한도 표기는 범위에서 뺌
            # 2026-12-22 (사용자 결정 '범위 칸에 넣어 줘'): 제외 조건 하나뿐인 비고('No se podrá emplear en productos que entren en contacto con las mucosas'·
            #   'Excepto en productos que se aplican cerca del área de los ojos')도 범위 칸에 원문 그대로 — EU 'Not to be used in products applied on
            #   mucous membranes'·ASEAN '점막에 닿지 않는 제품만'처럼. 다른 용도('Para tintes …'·'Sólo …')가 함께 적힌 비고는 빈칸 그대로
            elif not re.search(r'(?i)\bpara tintes|\bs[óo]lo\b', f):
                m = MX_COLOR_EXCL.search(f)
            # 'Sin restricción en productos que entran en contacto breve con la piel. Para tintes capilares …'(94·130)도 여러 범위 — 아래와 같게 이어 붙임
            if not m and (sc := mx_color_scopes(f)):
                r['product_scope'] = sc; n_scope_moved[r['jurisdiction_code']] += 1; n_scope_joined += 1; break
        if m and not SCOPE_NOT.match(m.group(0)) and r['jurisdiction_code'] == 'MX' and mx_multi(r, f):
            # 2026-12-22 (eb76f2b 7차 재검토 → 사용자 결정 '넣어 줘'): MX 색소 비고에 범위 문장이 여럿('Sólo para tintes capilares oxidantes, … 1,0%.
            #   Para tintes capilares no oxidantes …')이면 범위마다 한도가 달라 하나만 옮기면 좁아지고, 빈칸이면 '모든 제품'으로 읽힘
            #   → 문장마다 범위 부분만 원문 그대로 ' / '로 이어 넣음(ASEAN이 같은 물질에 두 범위를 함께 적는 것과 같게). 한도는 conditions 원문에.
            #   'Sin restricción para todo tipo de productos'(모든 제품)가 있으면 빈칸 그대로
            sc = mx_color_scopes(f) if r['list_type'] == 'colorant' else ''
            if sc:
                r['product_scope'] = sc; n_scope_moved[r['jurisdiction_code']] += 1; n_scope_joined += 1; break
            n_scope_multi += 1; break
        if m and not SCOPE_NOT.match(m.group(0)):
            # 범위 끝의 환산 기준 괄호('(expresado como ácido bórico)')는 제품 범위가 아님(conditions에 그대로)
            sc = re.sub(r'\s*\((?:expresad[oa]|calculad[oa]|como|base seca)\b[^)]*\)\s*$', '', m.group(0))
            # 2026-12-22 (6fb5a39 6차 재검토): 범위 뒤에 붙은 다른 조건은 범위가 아님(원문은 conditions에 그대로)
            #   '…que se enjuagan y que no contengan sustancias que propicien … nitrosaminas'(보존제 14) · 색소 비고 '…oxidantes, después de mezclarse …'·'… al 0,3 o al 0,15% si …'·'…, la concentración máxima …'·'… máximo 1%'
            if r['jurisdiction_code'] == 'MX':
                sc = re.sub(r'(?:\s+y que no contengan\b|,\s*después de\b|\s+al \d|,?\s+la concentraci[óo]n\b|\s+m[áa]ximo\b|\s+Uso normal\b|,\s*uso general\b).*$', '', sc)
            r['product_scope'] = sc; n_scope_moved[r['jurisdiction_code']] += 1; break
print('원문 조건 칸의 적용 범위 → product_scope', dict(n_scope_moved), '(MX 색소 여러 범위 이어 붙임', n_scope_joined, ') · 멕시코 범위·한도 여러 개라 안 옮김', n_scope_multi)

# ── 4. 식약처 API 보충: 원문 표에 같은 관할·같은 성분(또는 같은 고시명)이 없을 때만 ──
# 2026-12-20: 식약처 국가별 규제(한국) 원본에서 규제코드 4743~4874 구간은
#   '화장품의 색소 종류와 기준' 고시 목록(녹색204호 ~ 피그먼트 녹색 7호)이고 규제유형은 '한도'. 이 구간 고시명을 색소(허용 목록)로 분류
#   구간 안 4860(2-아미노-6-클로로-4-니트로페놀)·4861(1-하이드록시-3-니트로-4-…벤젠)은 염모제 원료(고시원료명 형식)라 제외.
#   녹색3호(4763)·적색221호(4794)는 규제유형이 '한도/금지'지만 색소 고시 목록이라 포함
KR_COLOR = {nkey(r['NOTICE_INGR_NAME']) for r in MA if clean(r['COUNTRY_NAME']) == '한국' and r['REGL_CODE'].strip().isdigit()
            and 4743 <= int(r['REGL_CODE']) <= 4874 and int(r['REGL_CODE']) not in (4860, 4861)}
sup = collections.OrderedDict(); dup_skip = 0
# 2026-12-23 (#48): 원문은 물질군 전체를 금지하는데 식약처는 그 성분만 따로 한도를 적은 것 — 어느 쪽이 현재 기준인지 확인 못 함
#   → 중복으로 빼지 않고 두 행을 모두 남기고 메모 (관할, 식약처 표준명, 고시원문명)
MFDS_CONFLICT = {('JP', '비스머트서브갈레이트', 'Bismuth Subgallate')}
CONFLICT_MEMO = '확인 필요: 일본 원문은 옥시염화비스머스 외 비스머스 화합물을 금지하나 식약처 자료는 이 성분에 100g당 1.0g 한도를 적어 서로 다름'
# 2026-12-21 (1d0a6ea 독립 검토): ASEAN 부속서 IV 원문 색소 행은 이름 중복 판정을 끈 행(NO_NAME_DEDUP)이고 대부분 미연결이라
#   같은 CI 번호의 식약처 보충 색소 79행이 원문과 겹쳐 들어갔음 → 원문 색소 행(이름·번호)의 CI 번호와 같은 보충 색소는 보충하지 않음
#   (원문 색소 행이 미연결이고 보충 행이 표준명으로 성분을 찾았으면 그 성분을 원문 행에 이어 줌)
raw_ci = collections.defaultdict(lambda: collections.defaultdict(list))   # 관할 → CI 번호 → 원문 색소 행
for r in rows:
    if r['source_id'] != SRC['MFDS'] and r['list_type'] == 'colorant':
        cond_ci = ' '.join(re.findall(r'(?:\bCI|colour_index)\s*:\s*([\d:/ ,]+)', r['conditions']))   # EU·UK·MX 색소 행은 CI가 조건 칸에
        for c in set(re.findall(r'(?<![\d:])(\d{5}(?::\d+)?)(?![\d:])', r['raw_name'] + ' ' + r['ref_no'] + ' ' + cond_ci)): raw_ci[r['jurisdiction_code']][c].append(r)
n_sup_ci_dup, n_ci_give, n_ci_name, n_sup_prefix = 0, 0, 0, 0
raw_long = collections.defaultdict(set)
for r in rows:
    if r['source_id'] != SRC['MFDS']:
        for x in (r['raw_name'], r.get('_bundle') or ''):
            if len(nkey(x)) >= 30: raw_long[r['jurisdiction_code']].add(nkey(x))
for m in mfds:
    j = m['jur']
    parts = {skey(m['notice'])} | {skey(x) for x in re.split(r'\s*;\s*', m['notice'])}
    m_ci = set(CI_RX.findall(' '.join((m['notice'], m['std'], m['eng'])))) if LT_WORDS[m['type']] != 'prohibited' else set()
    ci_hit = [q for c in m_ci for q in raw_ci[j].get(c, [])]
    if ci_hit:
        # 표준명으로 못 찾은 보충 행은 아래 4번과 같은 이름 연결(match)로 찾아 봄 — 'CI 51319'(표준명 없음) → 피그먼트자색23호
        if not m['iid'] and all(not q['ingredient_id'] for q in ci_hit):
            _iid, _how = match(j, [x for x in (m['std'], m['eng'], m['notice']) if x], m['cas'])
            # 그 성분이 다른 CI 번호를 별칭으로 가지면 다른 색소(CI 77015 '산화철 입힌 규산알루미늄' ↔ 적색산화철 CI 77491 — CAS가 같게 적힘) → 안 씀
            _other_ci = {c for c, ids in CI_IDX.items() if _iid in ids} - m_ci
            if _iid and not _other_ci: m = dict(m, iid=_iid); n_ci_name += 1
        # CI 번호 하나가 성분 여럿에 걸리면(CI 45410: 산성적색92호·적색104호의(2)) 어느 쪽인지 정할 수 없어 넘기지 않음(재검토 v14)
        if m['iid'] and all(len(CI_IDX.get(c, ())) <= 1 for c in m_ci) and not any(q['ingredient_id'] and q['ingredient_id'] != m['iid'] for q in ci_hit):   # 같은 CI 원문 행('77266'·'77266 (nano)')이 모두 미연결이거나 같은 성분일 때
            for q in ci_hit:
                if not q['ingredient_id']: q['ingredient_id'] = m['iid']; q['_how'] = '식약처 보충 행(같은 CI 번호)의 표준명'; n_ci_give += 1
            covered[j].add(m['iid']); covered_lt[(j, m['iid'])].add('colorant')
        n_sup_ci_dup += 1; dup_skip += 1; continue
    if (j, m['std'], m['notice']) not in MFDS_CONFLICT and (
            (m['iid'] and m['iid'] in covered[j]) or any(in_raw(j, k) for k in parts) or (set(cas_list(m['cas'])) & raw_cas[j])):
        dup_skip += 1; continue
    raw = m['std'] or m['notice']
    lt = LT_WORDS[m['type']]
    # 2026-12-21: 'Oxidising colouring agents for hair dyeing'(염모제 용도 한정)은 색소 목록이 아니라 제한 — EU '다이아미노페놀'이 색소로 들어가던 것
    if lt == 'restricted' and (re.match(r'CI\s?\d{5}', m['notice']) or re.search(r'colou?ring agents?\b(?! for hair)|색소', m['limit'], re.I)): lt = 'colorant'
    if lt == 'restricted' and j == 'KR' and nkey(m['notice']) in KR_COLOR: lt = 'colorant'
    key = (j, lt, raw)
    if key in sup:
        sup[key]['_notices'].add(m['notice']); continue
    sup[key] = {'jurisdiction_code': j, 'raw_name': raw, 'list_type': lt, 'status': 'allowed_list' if lt == 'colorant' else lt, 'ref_no': '', 'max_conc_pct': '',
                'product_scope': '', 'source_id': SRC['MFDS'], 'ingredient_id': m['iid'] or '', '_notices': {m['notice']},
                '_type': m['type'], '_limit': m['limit'], '_provis': m['provis'], '_eng': m['eng'], '_cas': m['cas'], '_file': 'mfds_restricted_ingredients.csv' if m['std'] else 'mfds_restricted_by_country.csv'}
# 2026-12-18: 식약처가 원문 표의 '묶음 항목'(예: EU II 21 교감신경 아민류)을 개별 물질로 나눈 보충 행
#   → 행은 유지(구성원 성분 연결용)하고 conditions '원문묶음'에 그 원문 행(관할·목록·번호·이름)을 적음. 통계에서 이중 계산하지 않도록 이 표시로 거름
#   판정: 고시원문명과 같은 관할 원문 행 이름을 영숫자만 남겨 비교 — 유사도 0.97 이상, 또는 40자 이상 긴 이름(묶음 설명)이면 0.85 이상
#   (짧은 단일 물질명끼리는 '2-Methylphenyl …' vs '2-Ethylhexyl …'처럼 0.9여도 다른 물질이라 제외)
import difflib
def _nk(x, ko=False): return re.sub(r'[^0-9a-z가-힣]' if ko else r'[^0-9a-z]', '', clean(x).lower())
# 2026-12-20: 한국 보충 행은 고시원문명이 한글 → 한글을 남겨 비교(전에는 한글을 지워 비교 자체가 안 됨)
#   이름에 CAS·별칭이 섞여 유사도로 못 찾는 보충 행은 원문 행을 직접 지정 (관할, 보충 행 이름) → (원문 목록 종류, 번호)
SUP_PARENT_FIX = {('ASEAN', '만수국꽃 추출물 또는 오일'): ('restricted', '325'), ('ASEAN', '만수국아재비꽃 추출물 또는 오일'): ('restricted', '324'),
                  ('ASEAN', '무기설파이트 및 하이드로젠설파이트'): ('restricted', '99'), ('ASEAN', '옥타데세닐-암모늄 플루오라이드'): ('restricted', '39'),
                  ('ASEAN', '황산p-페닐렌디아민'): ('restricted', '8a'),
                  # 2026-12-21 (047cb02 재검토): 묶음 구성원 보충 행인데 고시원문명이 원문 묶음 이름과 표기가 달라(괄호·CAS 덧붙임) 유사도로 못 찾던 11행
                  **{('ASEAN', n): ('restricted', '53') for n in ('다이소듐에티드로네이트', '테트라소듐에티드로네이트', '테트라포타슘에티드로네이트')},
                  **{('ASEAN', n): ('preservative', '44') for n in ('미르트라이모늄브로마이드', '세테아트라이모늄클로라이드', '소이트라이모늄클로라이드', '코코트라이모늄클로라이드',
                                                                   '탈로우트라이모늄클로라이드', '하이드로제네이티드탈로우트라이모늄클로라이드', '하이드로제네이티드팜트라이모늄클로라이드')},
                  ('ASEAN', '소듐벤조에이트'): ('preservative', '1'),
                  ('US', '테트라클로로살리실아닐리드'): ('prohibited', '21 CFR 700.15'),
                  ('US', '할로겐화살리실아닐리드(다이-,트리-,메타브롬잘란 및 테트라클로로살리실아닐리드)'): ('prohibited', '21 CFR 700.15')}
# 2026-12-21 (047cb02 재검토): 원문 행과 같은 항목인데 원문 행이 구성원별로 나뉘었거나(VI 1a 벤조산 염·에스터 12행) 고시원문명 표기가 달라
#   이름·CAS 자동 판정으로 못 거른 미연결 보충 행 → 보충하지 않음 (관할, 보충 행 이름): 근거
SUP_SAME_AS_RAW = {('ASEAN', 'V/1에 나열된 것 이외의 벤조익애씨드 및 그 염류 및 에스터류'): "원문 VI 1a 'Salts of benzoic acid other than … and esters of benzoic acid'(구성원 12행)"}   # 2026-12-23: 페닐렌비스-다이페닐트라이아진은 성분 사전에 추가돼 원문 VII 30과 자동으로 같은 항목이 됨 → 뺌
SUP_SAME_USED = set()
raw_by_j = collections.defaultdict(list)
for r in rows:
    if r['source_id'] != SRC['MFDS']: raw_by_j[r['jurisdiction_code']].append(r)
def parent_of(j, notices, sup_name=''):
    if (j, sup_name) in SUP_PARENT_FIX:
        lt, ref = SUP_PARENT_FIX[(j, sup_name)]
        hit = [r for r in raw_by_j[j] if r['list_type'] == lt and r['ref_no'] == ref]
        # 2026-12-21: 원문 행을 구성원별 행으로 나눈 번호는 여러 행 — 모두 같은 원문 묶음일 때만
        #   (047cb02 재검토) 원문에서 이미 구성원별 행이던 묶음(ASEAN VI 44)은 conditions '원문묶음' 이름으로 같은 묶음인지 봄
        def _bn(q):
            mb = re.search(r"원문묶음: \S+ 표 \S+번 '(.*)'의 구성원", q.get('conditions', ''))
            return q.get('_bundle') or (mb.group(1) if mb else q['raw_name'])
        require(len(hit) >= 1 and len({_bn(q) for q in hit}) == 1, (j, sup_name, len(hit)))
        return hit[0], _bn(hit[0])
    best = None
    for n in notices:
        nk = _nk(n, j == 'KR')
        if len(nk) < (4 if j == 'KR' else 8): continue
        for r in raw_by_j[j]:
            # 2026-12-20: 구성원별 행으로 나눈 묶음은 원래 묶음 이름(_bundle)으로도 비교
            for nm in [r['raw_name']] + ([r['_bundle']] if r.get('_bundle') else []):
                rk = _nk(nm, j == 'KR')
                sm = difflib.SequenceMatcher(None, nk, rk, autojunk=False)
                need = 0.85 if len(nk) >= 40 else 0.97
                if sm.real_quick_ratio() < need or sm.quick_ratio() < need: continue
                q = sm.ratio()
                if q >= need and (best is None or q > best[0]): best = (q, r, nm)
    return (best[1], best[2]) if best else (None, None)
LT_KO = {'prohibited': '금지', 'restricted': '제한', 'colorant': '색소', 'preservative': '보존제', 'uv_filter': '자외선차단'}
n_parent = 0
MFDS_TO_PROHIBITED = {('EU', 'prohibited', '1383'): "목록 정정: 식약처 규제유형 '한도/금지'이나 EU 원문은 금지 1383번(Tagetes erecta 꽃 추출물·오일)에 넣음 → 금지 목록으로",
                      ('EU', 'prohibited', '307'): "목록 정정: 식약처 규제유형 '한도/금지'이나 EU 원문은 금지 307번(Sulphonamides와 그 염류)에 넣음 → 금지 목록으로"}
n_sup_color_dup = 0
for k in list(sup):
    s = sup[k]
    par, par_name = parent_of(s['jurisdiction_code'], s['_notices'], s['raw_name'])
    # 2026-12-21 (1d0a6ea 독립 검토): 보충 색소의 원문 짝이 같은 관할 원문 '색소' 행이면(ASEAN IV 브로모크레졸그린·스테아르산염 등) 같은 허용 목록 중복
    if par and s['list_type'] == 'colorant' and par['list_type'] == 'colorant':
        if s['ingredient_id'] and not par['ingredient_id'] and not par.get('_bundle'):
            par['ingredient_id'] = s['ingredient_id']; par['_how'] = '식약처 보충 행(같은 색소)의 표준명'; n_ci_give += 1
        del sup[k]; n_sup_color_dup += 1; dup_skip += 1; continue
    s['_parent'] = (f"{s['jurisdiction_code']} {LT_KO.get(par['list_type'], par['list_type'])} {par['ref_no'] or '번호없음'}번 '{par_name}'에 이미 들어 있음(묶음 항목의 구성원 또는 같은 물질 · 통계 이중 계산 주의)"
                    if par else '')
    n_parent += bool(par)
    s['_par_key'] = (s['jurisdiction_code'], par['list_type'], par['ref_no']) if par else None
SUP_HEAD = lambda x: nkey(re.split(r', when used', x)[0])   # 고시원문명은 용도 문구 앞에 CAS를 끼워 적음
n_dup_late = 0; sup_seen = {}; n_sup_same = 0
for s in sup.values():
    if not s['ingredient_id']:
        iid, how = match(s['jurisdiction_code'], [s['raw_name'], s['_eng']] + list(s['_notices']), s['_cas'])
        s['ingredient_id'] = iid or ''; s['_how'] = how
        # 2026-12-21: 위 중복 판정(4번 처음)은 식약처 표준명으로 바로 찾은 ID만 봐서, 여기서 이름으로 연결된 보충 행은
        #   원문 행과 같은 성분이어도 남았음(ASEAN 벤조익애씨드·파라벤 '제한' 행과 부속서 VI 보존제 행이 함께 남는 등)
        #   → 최종 연결 ID가 같은 관할 원문 행에 이미 있고 그 행이 같은 내용을 다루면 보충하지 않음
        #   같은 내용: 보충이 색소면 원문 색소 행, 보충이 제한이면 원문 제한·보존제·자외선·색소 행(허용 목록의 조건이 곧 제한)
        #   원문이 금지 행뿐이면(예: ASEAN II 1360 '염모제에 쓸 때' 금지 ↔ 식약처 색소 CI 51319) 색소 정보가 사라지므로 남김
        same = {'colorant': {'colorant'}, 'restricted': {'restricted', 'preservative', 'uv_filter', 'colorant'}}.get(s['list_type'], set())
        if s['ingredient_id'] and covered_lt[(s['jurisdiction_code'], s['ingredient_id'])] & same:
            n_dup_late += 1; dup_skip += 1; continue
    else: s['_how'] = '표준명'
    # 2026-12-23: 보충 행의 성분이 원문 행과 같고 고시원문명도 그 원문 행 이름으로 시작하면 같은 항목 → 보충하지 않음(ASEAN II 450 버베나 오일)
    if s['ingredient_id'] and any(q['ingredient_id'] == s['ingredient_id'] and len(nkey(q['raw_name'])) >= 30 and nkey(n).startswith(SUP_HEAD(q['raw_name']))
                                  for q in raw_by_j[s['jurisdiction_code']] for n in s['_notices']):
        n_sup_prefix += 1; dup_skip += 1; continue
    # 2026-12-21 (재검토 v13): 성분을 못 찾은 보충 행인데 고시원문명이 같은 관할 원문 행 이름(30자 이상)으로 시작하면 같은 항목
    #   (뒤에 INCI·CAS만 더 붙은 것 — ASEAN VI 39 'Mixture of 5-Chloro-2-methyl-isothiazol…'·VII 22 벤조페논-4·5 묶음) → 보충하지 않음
    #   성분이 연결된 보충 행은 원문 묶음에 없는 구성원 정보일 수 있어 그대로(위 '이미 들어 있음' 메모)
    #   (047cb02 재검토) 사람이 원문과 대조해 같은 항목으로 확인한 미연결 보충 행(SUP_SAME_AS_RAW)도 보충하지 않음
    if not s['ingredient_id'] and (any(nkey(n).startswith(x) for n in s['_notices'] for x in raw_long[s['jurisdiction_code']])
                                   or (s['jurisdiction_code'], s['raw_name']) in SUP_SAME_AS_RAW):
        if (s['jurisdiction_code'], s['raw_name']) in SUP_SAME_AS_RAW: SUP_SAME_USED.add((s['jurisdiction_code'], s['raw_name']))
        n_sup_prefix += 1; dup_skip += 1; continue
    s['conditions'] = cond(규제유형=s['_type'], 고시원문명=' ; '.join(sorted(s['_notices'])) if s['_notices'] != {s['raw_name']} else '',
                           단서=s['_provis'], 제한조건=s['_limit'], 원문묶음=s['_parent'],
                           비고='식약처 국가별 규제 정보(원문 표에 없는 성분 보충)')
    # 2026-12-21: 식약처 규제유형 '한도/금지'라 제한 목록으로 들어갔지만
    #   EU 원문은 금지 목록 묶음(1383 Tagetes erecta 꽃 추출물·오일, 307 Sulphonamides)에 넣음 → 원문 기준(2026-12-18 결정)대로 금지 목록으로
    if s['list_type'] == 'restricted' and s['_par_key'] in MFDS_TO_PROHIBITED:
        s['list_type'] = s['status'] = 'prohibited'
        add_memo(s, MFDS_TO_PROHIBITED[s['_par_key']])
    s['_names'] = [s['raw_name']]
    # 2026-12-21 (1d0a6ea 독립 검토): 같은 관할·목록에서 같은 성분·같은 규제유형·제한조건인 보충 행(ASEAN 펜테틱애씨드: 표준명 행과 고시명 행)은 하나로
    kk = (s['jurisdiction_code'], s['list_type'], s['ingredient_id'], s['_type'], s['_limit'], s['_provis'])
    if s['ingredient_id'] and kk in sup_seen:
        add_memo(sup_seen[kk], f"같은 성분 다른 보충 이름: {s['raw_name']}", front=False); n_sup_same += 1; dup_skip += 1; continue
    sup_seen[kk] = s
    rows.append(s)

for _j, _std, _ in MFDS_CONFLICT:
    _cf = [r for r in rows if r['jurisdiction_code'] == _j and r['ingredient_id'] == by_ko[_std]]
    require(sorted(r['status'] for r in _cf) == ['prohibited', 'restricted'], ('식약처와 원문이 다른 성분의 행이 예상과 다름', _std, [r['status'] for r in _cf]))
    for r in _cf: add_memo(r, CONFLICT_MEMO)
require(SUP_SAME_USED == set(SUP_SAME_AS_RAW), ('SUP_SAME_AS_RAW 중 보충 행에서 안 찾아진 이름', set(SUP_SAME_AS_RAW) - SUP_SAME_USED))
# 2026-12-21 (047cb02 재검토): EU·UK·ASEAN 원문 행이 미연결인데 같은 목록·같은 번호·같은 이름(영문자만 비교)의 다른 관할(EU·UK·ASEAN) 행이 성분 하나에 연결돼 있으면 따름
#   (세 관할은 EU 부속서 번호를 같이 씀 — EU·UK 보존제 35 Piroctone Olamine ← ASEAN, ASEAN III 12 ← EU·UK, ASEAN II 1398 [3] ← EU)
#   (영국 IV 107 Polychloro copper phthalocyanine·85 — EU 행은 위 식약처 보충 색소의 CI로 연결됨, 영국 원문에는 CAS 칸이 없음) · 보충 CI 이전 뒤에 해야 함
# 2026-12-23 (#42): 식약처 보충 행은 위 LATE_LINK(원문 행만) 대상이 아니라 여기서 — 옥세드린(CAS 94-07-5) = 시네프린
#   JP '비사보롤'은 이성질체 구분이 없어 사전의 알파-비사보롤((-)-형)에도 같은 한도를 둠
_ox = [r for r in rows if (r['jurisdiction_code'], r['raw_name'], r['source_id']) == ('EU', '옥세드린', SRC['MFDS'])]
_bi = [r for r in rows if (r['jurisdiction_code'], r['raw_name'], r['source_id']) == ('JP', '비사보롤', SRC['MFDS'])]
require(len(_ox) == 1 and not _ox[0]['ingredient_id'], ('EU 옥세드린 보충 행이 예상과 다름', len(_ox)))
require(len(_bi) == 1 and _bi[0]['ingredient_id'] == ING_BY_INCI0['BISABOLOL'], ('JP 비사보롤 보충 행이 예상과 다름', len(_bi)))
late_link(_ox[0], ING_BY_INCI0['SYNEPHRINE'], '수동(옥세드린 = 시네프린, CAS 94-07-5)')
_q = dict(_bi[0], raw_name='알파-비사보롤', _names=['알파-비사보롤'] + _bi[0]['_names'], _match=None)
add_memo(_q, "원문 이름은 '비사보롤'(이성질체 구분 없음) — 알파-비사보롤에도 같은 한도", front=False)
late_link(_q, ING_BY_INCI0['(-)-ALPHA-BISABOLOL'], "수동(원문 '비사보롤'에 드는 이성질체)")
rows.insert(next(i for i, r in enumerate(rows) if r is _bi[0]) + 1, _q)
TWIN_J = ('EU', 'UK', 'ASEAN')
EU_TWIN = collections.defaultdict(lambda: collections.defaultdict(set))
for r in rows:
    if r['jurisdiction_code'] in TWIN_J and r['ingredient_id'] and r['source_id'] != SRC['MFDS'] and r['ref_no']:
        EU_TWIN[(r['list_type'], re.sub(r'\.$', '', r['ref_no']), _letters(r['raw_name']))][r['jurisdiction_code']].add(r['ingredient_id'])
for r in rows:
    if r['jurisdiction_code'] in TWIN_J and not r['ingredient_id'] and r['ref_no'] and r['source_id'] != SRC['MFDS']:
        by_j = EU_TWIN.get((r['list_type'], re.sub(r'\.$', '', r['ref_no']), _letters(r['raw_name'])), {})
        ids = {i for jj, v in by_j.items() if jj != r['jurisdiction_code'] for i in v}
        if len(ids) == 1: late_link(r, next(iter(ids)), f"{'·'.join(sorted(j for j in by_j if j != r['jurisdiction_code']))} 같은 번호·같은 이름 행과 같게")
# 2026-12-21 (1d0a6ea 독립 검토): 원문 표기 정리 — 번호 끝 마침표(UK II '345.'), 이름 끝 ','·';'(EU III 326·II 1718),
#   PDF 줄바꿈 하이픈이 남은 접미사('cetrimonium chlor-ide'), ASEAN 이름에 붙은 각주 번호(')15 Climbazole'·'glutamate(20)'·'(INCI) (6)')
tidy = collections.Counter()
for r in rows:
    if r['source_id'] == SRC['MFDS']: continue
    if re.fullmatch(r'\d+[a-z]?\.', r['ref_no']): r['ref_no'] = r['ref_no'][:-1]; tidy['번호 끝 마침표'] += 1
    nm = r['raw_name']
    nm2 = re.sub(r'(?<=[a-z])- ?(?=(?:ide|ate)\b)', '', nm)
    if r['jurisdiction_code'] == 'ASEAN':
        nm2 = re.sub(r'\)\d{1,2}(?= [A-Z])', ')', nm2)
        nm2 = re.sub(r'(?<=[A-Za-z])\(\d{1,2}\)(?=[\s,]|$)|(?<=\))\s\(\d{1,2}\)(?=\s)', '', nm2)   # 'glutamate(20)'·'(INCI) (6)' — 'Mixture of (1), (2)'는 그대로
    nm2 = re.sub(r'\s+', ' ', nm2).strip().rstrip(',;').strip()
    if nm2 != nm:
        tidy['이름 정리'] += 1; r['raw_name'] = nm2
        if '원문명: ' not in r['conditions']: add_memo(r, f'원문 표기: {nm}', front=False)
print('원문 표기 정리', dict(tidy))
# 2026-12-21 (047cb02 재검토): 늦은 연결 기록은 표기 정리 뒤 최종 이름·번호로 쓰고, 같은 줄(같은 키로 나중에 합쳐지는 행)은 한 번만
_ll = []
# 2026-12-21 (80d7209 4차 재검토): 원문 자체 모순 표시 — MX 보존제 1 동의어 'Benzoato de fenilo'(허용)와 MX 금지 115 'Fenilbenzoato'(향료로 쓸 때만 금지)
_n_pb = 0
for q in rows:
    if q['jurisdiction_code'] == 'MX' and q['ingredient_id'] == ING_BY_INCI0['PHENYL BENZOATE'] and q['list_type'] in ('preservative', 'prohibited'):
        add_memo(q, '원문 모순: 같은 성분이 MX 보존제 1(동의어 Benzoato de fenilo)과 금지 115(Fenilbenzoato)에 함께 있음 — 출시 전 확인 필요', front=False); _n_pb += 1
require(_n_pb == 2, ('MX 페닐벤조에이트 행 수가 예상과 다름', _n_pb))
_n13 = 0
for q in rows:   # README 예외 근거를 행에도
    if q['jurisdiction_code'] == 'MX' and q['list_type'] == 'prohibited' and q['ref_no'] == '13 bis 2' and q['ingredient_id']:
        add_memo(q, "연결 근거: 원문은 'y sus sales'(및 그 염류)뿐 — 본체가 사전에 없어, EU·UK·ASEAN 1230 원문이 이름으로 적은 같은 물질의 HCl 염에 연결", front=False); _n13 += 1
require(_n13 == 1, ('MX 금지 13 bis 2 연결 행 수가 예상과 다름', _n13))
# 2026-12-21 (v43 재검토): 환산·혼합물 기준이 붙은 한도는 숫자 칸을 비움(README 규칙, 다른 관할과 같게) — 원문 한도 글자는 conditions에 그대로
#   ① EU·UK·ASEAN III 15d 수산화칼륨 '1,5 % (4)': 각주 (4)가 환산 기준(수산화나트륨 무게로 환산, 혼합물은 합계)이라 각주 뜻을 메모로
#   ② 한도·조건 글자에 '(calculado|expresado) como'·'calculated as'·'en mezcla'·'(de mercurio)'가 있는 행('como principio activo' 같은 용도 문구는 아님)
BASIS_RX = re.compile(r'calculad[oa]\s+como|expresad[oa]\s+(?:como|en)|calculated as|expressed as|en mezcla|\(de mercurio\)|base seca|as anhydrous', re.I)   # 'base seca'(무수물 기준, MX 28)
_n_basis = collections.Counter()
for q in rows:
    if not q['max_conc_pct']: continue
    if q['jurisdiction_code'] in ('EU', 'UK', 'ASEAN') and q['list_type'] == 'restricted' and q['ref_no'] == '15d':
        q['max_conc_pct'] = ''; add_memo(q, '원문 각주(한도 1.5 %): 수산화나트륨 무게로 환산한 값이며, 혼합물이면 합계가 한도를 넘지 않아야 함 — 환산 기준이 붙어 숫자 칸은 비움', front=False)
        _n_basis['15d'] += 1
    elif BASIS_RX.search(q['conditions']):
        q['max_conc_pct'] = ''; add_memo(q, '환산·혼합물 기준이 붙은 한도라 숫자 칸은 비움(원문 한도는 위 글자)', front=False); _n_basis[q['jurisdiction_code']] += 1
require(_n_basis['15d'] == 3, ('15d 수산화칼륨 행 수가 예상과 다름', _n_basis))
print('환산 기준 한도 비움', dict(_n_basis))
_live = {id(q) for q in rows}
for e in late_log:
    q = e['_row']
    if id(q) not in _live: continue   # 2026-12-21 (v31 재검토): 나중에 구성원 행으로 바뀐 행(기록은 아래에서 구성원별로)
    x = {'관할': q['jurisdiction_code'], 'list_type': q['list_type'], 'ref_no': q['ref_no'], '원문 성분명': q['raw_name'][:200], '연결 성분': e['연결 성분'], '방법': e['방법']}
    if x not in _ll: _ll.append(x)
# 2026-12-21 (2ff02b7 재검토): late_link를 거치지 않은 사람 지정·보충 연결도 같은 기록에(MX_INCI_FIX 행별, 식약처 보충 CI로 이어 준 EU 107·85, 혼합물·묶음 조각 HC Red 등)
_logged = {id(e['_row']) for e in late_log}
for q in rows:
    if id(q) in _logged or not q['ingredient_id'] or q['source_id'] == SRC['MFDS']: continue
    how = q.get('_how') or ''
    if how.startswith('수동(') or how.startswith('식약처 보충 행(') or how == '원문 혼합물·묶음 조각':
        iid = q['ingredient_id']
        x = {'관할': q['jurisdiction_code'], 'list_type': q['list_type'], 'ref_no': q['ref_no'], '원문 성분명': q['raw_name'][:200],
             '연결 성분': f"{iid} {ING_NAME[iid]['inci_name'] or ING_NAME[iid]['name_ko']}", '방법': how}
        if x not in _ll: _ll.append(x)
_write(os.path.join(LOG, 'regulations_검수_늦은연결.csv'), _ll, ['관할', 'list_type', 'ref_no', '원문 성분명', '연결 성분', '방법'], True)

# ── 5. 중복(관할+목록 종류+참조 번호+원문 성분명) 합치기 ──
# 2026-12-18: DB UNIQUE(관할, list_type, ref_no, raw_name) 때문에 한 행으로 합치되,
#   범위별 하위 항목((a)(b)(c)·씻어내는/씻어내지 않는 제품 등)의 적용 범위·한도를 버리지 않음
#   → product_scope는 범위를 ' || '로 모두 나열, conditions는 범위마다 '[범위: …]'를 앞에 붙여 이어 씀,
#     max_conc_pct는 모든 범위의 값이 같을 때만 남김(다르면 비움 = 여러 값, 원문은 conditions)
# 2026-12-20: 영국 원문은 묶음 항목의 구성원마다 이어지는 줄(같은 원문명, glossary 칸만 다름)이 있음
#   → 같은 키 안에서 glossary 이름이 다르고 연결 성분이 2개 이상이면 합치지 않고 glossary 이름을 raw_name으로 (구성원별 행)
_grp = collections.defaultdict(list)
for r in rows: _grp[(r['jurisdiction_code'], r['list_type'], r['ref_no'], r['raw_name'])].append(r)
n_uk_member = 0
for k, ps in _grp.items():
    if len(ps) < 2 or k[0] != 'UK': continue
    gls = [clean(p['_names'][1]) if len(p['_names']) > 1 else '' for p in ps]
    if len({p['ingredient_id'] for p in ps if p['ingredient_id']}) < 2 or not all(gls): continue
    for p, gl in zip(ps, gls):
        add_memo(p, f"원문묶음: UK 표 {k[2]}번 '{k[3]}'의 구성원")
        p['raw_name'] = re.sub(r'\s+[a-z]$', '', gl.strip(' ,')).strip(' ,'); n_uk_member += 1   # 끝 각주 글자 ' o'·' p'
print(f'영국 이어지는 줄 묶음 → 구성원별 행 {n_uk_member}')
final = collections.OrderedDict(); parts = collections.defaultdict(list); merged = 0
for r in rows:
    k = (r['jurisdiction_code'], r['list_type'], r['ref_no'], r['raw_name'])
    if k in final:
        merged += 1; f = final[k]
        if not f['ingredient_id']: f['ingredient_id'] = r['ingredient_id']
    else: final[k] = r
    parts[k].append(r)
for k, f in final.items():
    ps = parts[k]
    if len(ps) == 1: continue
    scopes = list(dict.fromkeys(clean(p['product_scope']) for p in ps if clean(p['product_scope'])))
    many = len(scopes) > 1
    conds = []
    for p in ps:
        c = (f"[범위: {clean(p['product_scope'])}] " if many and clean(p['product_scope']) else '') + \
            ('' if not many or not p['max_conc_pct'] or not clean(p['product_scope']) else f"한도: {p['max_conc_pct']}% | ") + p['conditions']
        if c.strip() and c not in conds: conds.append(c)
    f['conditions'] = ' || '.join(conds)
    f['product_scope'] = ' || '.join(scopes)
    vals = {p['max_conc_pct'] for p in ps}
    f['max_conc_pct'] = vals.pop() if len(vals) == 1 else ''
rows = list(final.values())

# ── 5-2. 제품 종류별 한도 (2026-12-22, 강사님 피드백 · 함량 비교용) ──
#   우리 제품은 남기는 제품(토너·세럼·크림)과 씻어내는 제품(클렌저) 두 종류 → 한도를 두 칸으로 나눔.
#   max_conc_pct(원문 숫자 하나)는 그대로 두고 아래 칸을 더함. 빈칸은 '한도 없음'이 아니라 '원문 확인'(limit_note에 사유).
#   leave_on_max_pct · rinse_off_max_pct : % (완제품 중 w/w) · conc_basis : 한도가 가리키는 기준 물질(빈칸 = 성분 자체)
#   limit_scope : 한도가 얼굴 제품 등 일부에만 적용될 때 그 범위(_limits.scope). 두 한도 칸에 숫자가 있는 행에만 적음
#   채우는 순서: ① 일본 씻어내는·씻어내지 않는 열 ② 원문 숫자 하나 + 제품 구분 없음 ③ 씻어내는 제품 전용 ④ 수동 표(우리 제품 범위 성분)
#   ⑤ EU·UK 향료 성분 표시 기준(0.001 %·0.01 %)은 최대 한도가 아니라 표시 의무 기준이라 숫자를 넣지 않음
def pct_s(v): return '' if v is None else f'{v:.4f}'.rstrip('0').rstrip('.')
def cond_d(text):
    d = {}
    for p in text.split(' | '):
        if ': ' in p:
            k, v = p.split(': ', 1); d.setdefault(k.strip(), v.strip())
    return d
LIMIT_GENERAL = re.compile(r'^(모든 화장품|(?:Para|En) todo tipo de productos\.?)?$', re.I)
LIMIT_RINSE_ONLY = re.compile(r'^(?:Only for )?rinse-off products(?: only)?\.?$|^Para productos que se enjuagan\.?$', re.I)
# 원문 숫자 하나라도 이 조건이 붙으면 우리 제품에 쓰는 한도가 아님(염모제·두발·손톱·제모·구강 전용 등) → 자동으로 채우지 않음
LIMIT_OFF_SCOPE = re.compile(r'염모|기타 ?제품에는 ?사용 ?금지|두발|퍼머|cabello|capilar|uñas|depilat|hair dye|oxidative|nail|cuticle|callosity|oral care products only', re.I)
LABEL_RULE = re.compile(r'(?:must|shall) be indicated in the list of ingredients.*?when (?:its|the) concentration.*?exceeds', re.I | re.S)
JP_COL = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*%?\s*$')
JP_OLD = re.compile(r'^\(\s*(\d+(?:\.\d+)?)\s*\)')   # '(0.80) g' = 구 기준에 있던 분량
JP_MFDS = re.compile(r'【100g당 최대 배합량 \(점막에 사용하지 않고 (씻어내는|씻어내지 않는) 화장품[^】]*】\s*:\s*([^*|]*)')   # '|' 뒤는 우리가 붙인 메모(#87: 황의 남기는 제품 1.62 %가 빠지던 원인)
# 수동 표: (관할, list_type, ref_no, ingredient_id) → (남기는, 씻어내는, 기준 물질, 메모). 우리 제품 유형에 실제로 쓰이는 성분 중
#   원문 한도가 숫자 하나가 아닌 행을 원문·적용 범위(product_scope)와 한 행씩 대조해 정함(2026-12-22). 값은 원문 그대로, 환산하지 않음.
PARA1 = (0.4, 0.4, 'acid', '단일 에스터 0.4 % · 에스터 혼합 합계 0.8 %')
PARA_PROPYL = (0.14, 0.14, 'acid', '프로필·부틸파라벤 합계 0.14 % · 에스터 혼합 합계 0.8 %')
BENZOIC = (0.5, 2.5, 'acid', '구강용 1.7 %')
# 2026-12-24 (#87): 일본 별표3의 0.10 g은 MCI 1.0~1.3 %가 든 수용액의 양. 환산 계수 칸은 1 이하만 받으므로 비우고 메모로 알림
MCI_SOLUTION = 'MCI/MI 수용액'
LIMIT_MANUAL = {('JP', 'preservative', '부속서3 3-2', 'ING05115'): (
    None, 0.1, MCI_SOLUTION, '0.10 %는 수용액의 양 · 성분(MCI)으로는 약 0.001~0.0013 % · 성분 함량과 바로 비교하면 안 됨(환산 계수 비움) · 씻어내지 않는 제품 사용 금지')}
def lm(keys, val):
    for k in keys: LIMIT_MANUAL[k] = val
for j in ('ASEAN', 'EU', 'UK'):
    lm([(j, 'preservative', '12', 'ING05354'), (j, 'preservative', '12', 'ING12309')], PARA1)
    lm([(j, 'preservative', '12a', 'ING18574')], PARA_PROPYL)
    lm([(j, 'preservative', '54', 'ING06400')], (0.1, 0.1, 'benzalkonium chloride', ''))
    lm([(j, 'uv_filter', '22', 'ING06423')], (5, 5, 'acid', ''))
    lm([(j, 'preservative', '9', 'ING08447')], (0.2, 0.2, 'free SO2', ''))
    lm([(j, 'preservative', '4', 'ING08996'), (j, 'preservative', '4', 'ING17537')], (0.6, 0.6, 'acid', ''))
    lm([(j, 'uv_filter', '6', 'ING17160')], (8, 8, 'acid', ''))
    lm([(j, 'restricted', '62', 'ING16451')], (2.5, None, '', '(a) 남기는 제품 2.5 % · (b) 씻어내는 제품은 숫자 한도 없음(조건만)'))
for j in ('ASEAN', 'UK'):
    lm([(j, 'preservative', '3', 'ING07566')], (0.5, 0.5, 'acid', ''))
    lm([(j, 'restricted', '24', i) for i in ('ING14338', 'ING14359', 'ING14393')], (1, 1, 'zinc', ''))
for j in ('EU', 'UK'):
    lm([(j, 'preservative', '1', 'ING06405'), (j, 'preservative', '1', 'ING08497')], BENZOIC)
    lm([(j, 'restricted', '65', 'ING06400')], (None, None, '', '씻어내는 두발 제품 전용(3 %) — 우리 제품 해당 없음'))
lm([('ASEAN', 'preservative', '13', 'ING03162'), ('ASEAN', 'preservative', '13', 'ING08346')], (0.6, 0.6, 'acid', ''))
lm([('ASEAN', 'restricted', '65', 'ING06400')], (0.1, 0.1, 'benzalkonium chloride', '(b) 그 밖 제품 0.1 % · (a) 씻어내는 두발 제품 3 %는 해당 없음'))
lm([('ASEAN', 'preservative', '56', 'ING10925')], (0.01, 0.02, '', '데오드란트·땀 억제제 0.0075 %'))
lm([('ASEAN', 'uv_filter', '10', 'ING12793')], (10, 10, '', 'a) 분사형 9 %'))
lm([('ASEAN', 'restricted', '342', 'ING07176')], (1, 1, '', 'c) 그 밖 남기는·씻어내는 제품 1 % · 구강용 별도'))
AHA_HYDRATE = ('CALCIUM LACTATE', 'MAGNESIUM LACTATE', 'ZINC LACTATE')   # 물이 붙은 형태가 여럿인 염
AHA_A6 = '일반용 피부 제품 10 % · 글라이콜릭·락틱애씨드와 염·에스터 합계 · pH 3.5 이상 · 10 % 초과는 전문가용'   # 2026-12-23: 원문 PDF 153쪽 다시 확인
lm([('ASEAN', 'restricted', 'A6', ING_BY_INCI0[x]) for x in _limits.AHA_LIMIT if x not in AHA_HYDRATE], (10, 10, 'acid', AHA_A6))
lm([('ASEAN', 'restricted', 'A6', ING_BY_INCI0[x]) for x in AHA_HYDRATE],
   (10, 10, 'acid', AHA_A6 + ' · 물이 붙은 형태에 따라 환산값이 달라 환산 계수 비움'))
lm([('ASEAN', 'restricted', 'A6', ING_BY_INCI0[x]) for x in _limits.AHA_CHECK],
   (None, None, '', f'{_limits.NEED_CHECK}: 원문의 흔한 염·단순 에스터에 드는지 이름이 없어 정하지 못함 · 든다면 글라이콜릭·락틱애씨드와 합쳐 산으로 10 %(일반용 피부 제품), pH 3.5 이상'))
lm([('ASEAN', 'restricted', 'A10', 'ING16280')], (3, 3, '', '적용 범위: 피부 제품(Skin products)'))
lm([('EU', 'restricted', '377', 'ING11403')], (2, None, '', '(a) 얼굴 크림 2 % · (b) 바디로션 0.5 % · 그 밖 제품은 원문에 없음'))
lm([('EU', 'restricted', '24', 'ING14338'), ('EU', 'restricted', '24', 'ING14359')], (1, 1, 'zinc', '(d) 그 밖 제품 1 % · 치약·구강청결제 별도'))
lm([('EU', 'restricted', '', 'ING14393')], (1, 1, 'zinc', ''))
lm([('EU', 'restricted', '376', 'ING04403'), ('EU', 'restricted', '376', 'ING04410')],
   (0.3, 0.3, 'retinol equivalent', '(b) 그 밖 남기는·씻어내는 제품 0.3 % RE · (a) 바디로션 0.05 % RE'))
lm([('EU', 'restricted', '325', 'ING07176')], (0.8, 0.8, '', 'c) 그 밖 남기는·씻어내는 제품 0.8 % · 구강용 별도'))
lm([('UK', 'restricted', '322', 'ING07176')], (0.8, 0.8, '', '(d) 그 밖 남기는·씻어내는 제품 0.8 % · 구강용 별도'))
lm([('EU', 'restricted', '75', 'ING06443')], (0.5, 0.5, '', '(d) 남기는 피부·두발 제품 0.5 % · (b) 씻어내는 피부·두발 제품 0.5 % · 그 밖 제품 유형별 별도'))
lm([('EU', 'restricted', '70', 'ING09789')], (0.15, 1.2, '', '(e) 남기는 피부 제품 0.15 % · (h) 씻어내는 피부·두발 제품 1.2 % · 그 밖 제품 유형별 별도'))
lm([('EU', 'restricted', '72', 'ING20456'), ('UK', 'restricted', '72', 'ING20456')], (1, 1, '', '(b) 구강용 외 제품 1.0 %'))
lm([('EU', 'uv_filter', '10', 'ING12793')], (10, 10, '', 'a) 분사형 9 %'))
lm([('UK', 'uv_filter', '10', 'ING12793')], (10, 10, 'acid', ''))
# 2026-12-23: 같은 원문이 다른 관할에는 들어 있는데 빠져 있던 15행(원문 한도·범위를 행마다 대조)
lm([('ASEAN', 'preservative', '1', 'ING06405'), ('ASEAN', 'preservative', '1', 'ING08497')], BENZOIC)
for j in ('EU', 'UK'):
    lm([(j, 'preservative', '13', 'ING03162'), (j, 'preservative', '13', 'ING08346')], (0.6, 0.6, 'acid', '에어로졸(스프레이) 제품 사용 금지'))
    lm([(j, 'preservative', '56', 'ING10925')], (0.01, 0.02, '', '데오드란트·땀 억제제 0.0075 % · 구강·입술 제품, 바디로션·바디크림 사용 금지'))
lm([('EU', 'preservative', '3', 'ING07566')], (0.5, 0.5, 'acid', ''))
for j, ref_edg in (('ASEAN', '312'), ('EU', '297'), ('UK', '297')):
    lm([(j, 'restricted', ref_edg, 'ING12195')], (2.6, 10, '', '(d) 그 밖 분사형 아닌 제품 2.6 % · (c) 염모제 외 씻어내는 제품 10 % · 눈가·구강 제품 사용 금지'))
    lm([(j, 'restricted', '98', 'ING07566')], (2, 2, '', '(b) 그 밖 제품 2 % · (c) 바디로션 등 0.5 % · (a) 씻어내는 두발 제품 3 % · 보존 목적 외 사용'))
# KR(번호 없음): 성분 ID로 같은 성분의 여러 표기 행(벤잘코늄클로라이드 C10·C12 등)에 같은 값
lm([('KR', 'preservative', '', 'ING03162'), ('KR', 'preservative', '', 'ING08346')], (0.6, 0.6, 'acid', '에어로졸(스프레이) 제품 사용 금지'))
lm([('KR', 'preservative', '', i) for i in ('ING05354', 'ING12309', 'ING18574')], PARA1)
lm([('KR', 'preservative', '', 'ING06400')], (0.05, 0.1, 'benzalkonium chloride', '분사형 제품 사용 금지'))
lm([('KR', 'preservative', '', 'ING06405'), ('KR', 'preservative', '', 'ING08497')], (0.5, 2.5, 'acid', ''))
lm([('KR', 'preservative', '', 'ING07566')], (0.5, 0.5, 'acid', '영유아·만 13세 이하 표시 제품 사용 금지(샴푸 제외)'))
lm([('KR', 'restricted', '', 'ING07566')], (None, 2, 'acid', '기능성 유효성분으로만 · 인체 세정용 2 % · 씻어내는 두발용 3 % · 그 밖 제품 사용 금지'))
lm([('KR', 'preservative', '', 'ING08082')], (0.1, 0.1, '', '두발용 제품 제외'))
lm([('KR', 'preservative', '', 'ING08447')], (0.2, 0.2, 'free SO2', ''))
lm([('KR', 'preservative', '', 'ING08996'), ('KR', 'preservative', '', 'ING17537')], (0.6, 0.6, 'acid', ''))
lm([('KR', 'restricted', '', i) for i in ('ING14338', 'ING14359', 'ING14393')], (1, 1, 'zinc', ''))
lm([('KR', 'preservative', '', 'ING05114')], (None, 0.0015, '', '씻어내는 제품만 · 그 밖 제품 사용 금지 · MCI/MIT 혼합물과 같이 쓰지 않음'))
lm([('KR', 'preservative', '', 'ING06448')], (1, 1, '', '두발 염색용 용제로 쓸 때 10 %'))
lm([('KR', 'preservative', '', 'ING10925')], (0.01, 0.02, '', '데오드란트 0.0075 % · 입술·에어로졸·바디로션·바디크림 사용 금지'))
lm([('KR', 'restricted', '', 'ING16451')], (2.5, None, '', '씻어내지 않는 제품 2.5 % · 씻어내는 제품은 원문에 숫자 없음'))
lm([('MX', 'restricted', '71', 'ING04403')], (0.15, 0.15, 'retinol', ''))
lm([('MX', 'restricted', '17', i) for i in ('ING01229', 'ING04262', 'ING04893')], (10, 10, 'glycolic acid', 'AHA 단독·혼합 합계 한도 · pH 3.5 이상 제품에만'))
for i in ('ING05354', 'ING12309', 'ING18574'):
    lm([('MX', 'preservative', '4', i), ('MX', 'restricted', '6', i)], PARA1)
    lm([('MX', 'restricted', '6-2', i)], (None, None, '', '0.8 %는 에스터 혼합 합계 한도라 숫자 칸에 넣지 않음 — 단일 에스터 0.4 %는 같은 성분의 6번 행'))
# 2026-12-23 독립 검토에서 나온 누락: 한 행에 제품 종류별 줄이 여러 개 합쳐져 있던 것
lm([('KR', 'restricted', '', 'ING04393')], (0.1, 0.1, '', '기타 제품 0.1 % · 산화염모제 2.0 % 별도'))
lm([('JP', 'restricted', '부속서2 2-2', ING_BY_INCI0['THIRAM'])], (0.3, 0.5, '', ''))
lm([('JP', 'restricted', '부속서2 2-2', i) for i in ('ING08399', 'ING13298')],
   (None, None, '', '씻어내지 않는 제품(토너·세럼·크림) 배합 금지 · 씻어내는 제품은 이 행에 숫자 한도 없음'))
lm([('JP', 'restricted', '부속서2 2-2', 'ING08501')], (None, None, '', _limits.BORATE_NOTE[3]))
lm([('MX', 'preservative', '1', 'ING06405'), ('MX', 'preservative', '1', 'ING08497')], (0.5, 0.5, 'acid', ''))
lm([('MX', 'restricted', '3', 'ING06405'), ('MX', 'restricted', '3', 'ING08497')], (0.5, 2.5, '', '씻어내는 제품 2.5 % · 모든 제품 0.5 %'))
lm([('MX', 'uv_filter', '8', 'ING06423')], (5, 5, 'acid', ''))
lm([('MX', 'preservative', '6', 'ING07566')], (0.5, 0.5, 'acid', '만 3세 미만용 제품 사용 금지'))
lm([('MX', 'restricted', '9-3', 'ING07566')], (2, 2, 'acid', ''))
lm([('MX', 'preservative', '7', i) for i in ('ING08996', 'ING17537')] + [('MX', 'restricted', '10', i) for i in ('ING08996', 'ING17537')], (1, 1, 'acid', ''))
lm([('MX', 'uv_filter', '2', 'ING17160')], (8, 8, 'acid', ''))
n_lim = collections.Counter(); manual_hit = set(); scope_hit = set()
# 환산 계수(2026-12-22): basis_factor = 성분 1 %가 기준 물질 몇 %인지 = 기준 물질 분자량 × 개수 ÷ 성분 분자량.
#   판정: 성분 함량 × basis_factor ≤ 한도 (= 성분 기준 한도는 한도 ÷ basis_factor). 원문 한도 숫자는 그대로 둠.
#   분자량: PubChem(공개, 조회 2026-12-22, 괄호는 CID). 성분 자체가 기준 물질이면 1.
MW = {'4-hydroxybenzoic acid': 138.12,   # 135
      'methylparaben': 152.15, 'ethylparaben': 166.17, 'propylparaben': 180.20,   # 7456 · 8434 · 7175
      'benzoic acid': 122.12, 'sodium benzoate': 144.10,   # 243 · 517055
      'dehydroacetic acid': 168.15, 'sodium dehydroacetate': 190.13,   # 122903 · 23721629
      'sorbic acid': 112.13, 'potassium sorbate': 150.22,   # 643460 · 23676745
      'sulfur dioxide': 64.07, 'sodium metabisulfite': 190.11,   # 1119 · 656671
      'zinc': 65.4, 'zinc gluconate': 455.7, 'zinc sulfate': 161.4, 'zinc sulfate monohydrate': 179.5,   # 23994 · 443445 · 24424 · 62639
      'zinc sulfate heptahydrate': 287.6, 'zinc pca': 321.6,   # 62640 · 11602214
      'retinol': 286.5, 'retinyl palmitate': 524.9,   # 445354 · 5280531
      'glycolic acid': 76.05, 'lactic acid': 90.08, 'mandelic acid': 152.15,   # 757 · 612 · 1292 (조회 2026-12-23)
      'sodium glycolate': 98.03, 'ammonium glycolate': 93.08,   # 무수물 화학식으로 계산(C2H3NaO3 · C2H7NO3), 아래도 같음
      'sodium lactate': 112.06, 'potassium lactate': 128.17, 'ammonium lactate': 107.11, 'aluminum lactate': 294.19}   # C3H5NaO3 · C3H5KO3 · C3H9NO3 · C9H15AlO9
def mw_ratio(basis, ingr, n=1): return round(MW[basis] * n / MW[ingr], 4)
BASIS_FACTOR = {   # ingredient_id → 계수 (기준 물질 = conc_basis)
    'ING05354': mw_ratio('4-hydroxybenzoic acid', 'methylparaben'), 'ING12309': mw_ratio('4-hydroxybenzoic acid', 'ethylparaben'),
    'ING18574': mw_ratio('4-hydroxybenzoic acid', 'propylparaben'), 'ING08497': mw_ratio('benzoic acid', 'sodium benzoate'),
    'ING08346': mw_ratio('dehydroacetic acid', 'sodium dehydroacetate'), 'ING17537': mw_ratio('sorbic acid', 'potassium sorbate'),
    'ING08447': mw_ratio('sulfur dioxide', 'sodium metabisulfite', 2),   # Na2S2O5 1분자 = SO2 2분자
    'ING14338': mw_ratio('zinc', 'zinc gluconate'), 'ING14393': mw_ratio('zinc', 'zinc pca'),
    'ING04410': mw_ratio('retinol', 'retinyl palmitate'),
    **{i: 1.0 for i in ('ING06405', 'ING03162', 'ING08996', 'ING07566', 'ING06423', 'ING17160', 'ING01229', 'ING04262', 'ING04403', 'ING06400')},
    # 2026-12-23: 한도의 기준 물질이 성분 자신인 산(파라하이드록시벤조익·벤질리덴캠퍼설포닉·운데실레닉·테레프탈릴리덴디캠퍼설포닉·포믹·프로피오닉)
    **{i: 1.0 for i in ('ING00162', 'ING06439', 'ING13295', 'ING16034', 'ING17443', 'ING18507')},
    'ING15794': 1.0, 'ING21200': 1.0,   # 클로헥시딘 · 헥사미딘
}
# 같은 성분이라도 기준 물질이 다른 행(MX AHA는 '글리콜산으로서', ASEAN은 '산으로서') → (기준 물질, 성분)이 있으면 이 값을 먼저 씀
BASIS_FACTOR_BY = {('glycolic acid', 'ING01229'): 1.0, ('glycolic acid', 'ING04262'): mw_ratio('glycolic acid', 'lactic acid'),
                   ('glycolic acid', 'ING04893'): mw_ratio('glycolic acid', 'mandelic acid'),
                   # 2026-12-23 (#67): ASEAN III A6의 염. 칼슘·마그네슘·징크 염은 수화물 형태가 여럿이라 비움
                   **{('acid', ING_BY_INCI0[x.upper()]): mw_ratio(a, x) for a, x in (
                       ('glycolic acid', 'sodium glycolate'), ('glycolic acid', 'ammonium glycolate'), ('lactic acid', 'sodium lactate'),
                       ('lactic acid', 'potassium lactate'), ('lactic acid', 'ammonium lactate'))},
                   ('acid', ING_BY_INCI0['ALUMINUM LACTATE']): mw_ratio('lactic acid', 'aluminum lactate', 3),
                   # 2026-12-23: 성분 자신이 기준 물질(암모니아·에티드로닉애씨드·실버클로라이드·o-페닐페놀·쿠민 오일)
                   ('NH3', 'ING11498'): 1.0, ('acid', 'ING12206'): 1.0, ('silver chloride', 'ING09916'): 1.0, ('phenol', 'ING00498'): 1.0,
                   ('cumin oil', 'ING15512'): 1.0, ('cumin oil', ING_BY_INCI0['CUMINUM CYMINUM FRUIT OIL']): 1.0}
# 징크설페이트는 물 분자 수에 따라 분자량이 달라 원문 표기로 정함. 형태가 안 적힌 행은 비움
ZNSO4_FORM = {'징크설페이트(anhydrous)': 'zinc sulfate', '징크설페이트(Monohydrate)': 'zinc sulfate monohydrate', '징크설페이트(heptahydrate)': 'zinc sulfate heptahydrate'}
for r in rows:
    r['leave_on_max_pct'] = r['rinse_off_max_pct'] = r['conc_basis'] = r['limit_note'] = r['basis_factor'] = r['limit_scope'] = ''
    if r['list_type'] == 'prohibited': continue
    d = cond_d(r['conditions'])
    key = (r['jurisdiction_code'], r['list_type'], r['ref_no'], r['ingredient_id'])
    leave = rinse = None; basis = note = ''; how = ''
    if key in LIMIT_MANUAL:
        leave, rinse, basis, note = LIMIT_MANUAL[key]; how = '수동 확인'; manual_hit.add(key)
    elif r['jurisdiction_code'] == 'JP' and ('씻어내는제품' in d or JP_MFDS.search(r['conditions'])):
        vals = {}
        for k, kind in (('씻어내는제품', 'rinse'), ('씻어내지않는제품', 'leave')):
            if k in d: vals[kind] = d[k]
        for kind, v in JP_MFDS.findall(r['conditions']):
            vals.setdefault('rinse' if kind == '씻어내는' else 'leave', v.strip())
        notes = []
        for kind, v in vals.items():
            m = JP_COL.match(re.sub(r'\s*g\s*$', '', v)) if not v.startswith('(') else None
            label = '씻어내는' if kind == 'rinse' else '씻어내지 않는'
            if m:
                if kind == 'rinse': rinse = float(m.group(1))
                else: leave = float(m.group(1))
            elif re.search(r'상한 없음|한도 제한 없음|no upper limit', v): notes.append(f'{label} 제품 상한 없음')
            elif (old := JP_OLD.match(v)):   # 통지 0524001: 구 기준 별표의 성분은 그 분량까지만 쓸 수 있음 → 지금도 상한(#87)
                if kind == 'rinse': rinse = float(old.group(1))
                else: leave = float(old.group(1))
                notes.append(f'{label} 제품 {old.group(1)} %는 구 기준 분량(원문 괄호값) — 통지 0524001에 따라 상한으로 봄 · 담당자 확인 필요')
            elif v.startswith('금지'): notes.append(f'{label} 제품 사용 금지')
        how = '일본 씻어내는·씻어내지 않는 열'; note = ' · '.join(notes)
    elif r['max_conc_pct'] and LIMIT_GENERAL.match(r['product_scope'].strip()) and not LIMIT_OFF_SCOPE.search(r['conditions']):
        leave = rinse = float(r['max_conc_pct']); how = '원문 한도 하나 · 제품 구분 없음'
    elif r['max_conc_pct'] and LIMIT_RINSE_ONLY.match(r['product_scope'].strip()) and not LIMIT_OFF_SCOPE.search(r['conditions']):
        rinse = float(r['max_conc_pct']); how = '원문 범위가 씻어내는 제품뿐'; note = '남기는 제품은 사용 범위 밖'
    elif (found := _limits.lookup(r)) is not None:   # 2026-12-23: 원문 번호별 한도표(_limits.py). 숫자가 원문에 없으면 멈춤
        leave, rinse, basis, note = found; how = '원문 번호별 확인'
        if LABEL_RULE.search(r['conditions']): note = (note + ' · ' if note else '') + '성분 표시 의무 기준은 별도'
    elif LABEL_RULE.search(r['conditions']) and not r['max_conc_pct']:
        how = '향료 성분 표시 기준'; note = '0.001 %(남기는)·0.01 %(씻어내는) 넘으면 성분 표시 의무 — 최대 한도 아님'
    if not how: continue
    for v in (leave, rinse): require(v is None or 0 <= v <= 100, (key, v))
    r['leave_on_max_pct'], r['rinse_off_max_pct'], r['conc_basis'] = pct_s(leave), pct_s(rinse), basis
    if leave is not None or rinse is not None:
        r['limit_scope'] = _limits.scope(r)
        if r['limit_scope']: scope_hit.add(key[:3])
    if basis:
        iid = r['ingredient_id']
        if iid == 'ING14359':
            form = ZNSO4_FORM.get(r['raw_name'])
            if form: r['basis_factor'] = f'{mw_ratio("zinc", form):.4f}'.rstrip('0').rstrip('.')
            else: note = (note + ' · ' if note else '') + '징크설페이트 형태(무수물·수화물)가 원문에 없어 환산 계수 비움'
        elif (basis, iid) in BASIS_FACTOR_BY: r['basis_factor'] = f'{BASIS_FACTOR_BY[basis, iid]:.4f}'.rstrip('0').rstrip('.')
        elif iid in BASIS_FACTOR: r['basis_factor'] = f'{BASIS_FACTOR[iid]:.4f}'.rstrip('0').rstrip('.')
        elif how == '원문 번호별 확인': note = (note + ' · ' if note else '') + f'한도는 {basis} 환산량 — 환산 계수가 없어 성분 함량과 바로 비교할 수 없음'
        elif '환산 계수 비움' in note: pass   # 표에 이유를 이미 적음
        else: note = (note + ' · ' if note else '') + f'기준 물질({basis})과 성분의 관계가 원문에서 분명하지 않아 환산 계수 비움'
    if '한도는 묶음 성분 합계' in r['conditions'] and (leave is not None or rinse is not None): note = '한도는 같은 묶음 성분 합계' + (f' · {note}' if note else '')
    r['limit_note'] = note if note.startswith(_limits.NEED_CHECK) else how + (f' · {note}' if note else '')   # '확인 필요'는 맨 앞에 둠(TL-04가 앞부분으로 읽음)
    n_lim[how] += 1
require(set(_limits.SCOPE_BY_REF) <= scope_hit, ('적용 범위 표 키가 행과 안 맞음', sorted(set(_limits.SCOPE_BY_REF) - scope_hit)))
print('얼굴 제품 등 적용 범위가 있는 한도', sum(1 for r in rows if r['limit_scope']))
# 2026-12-24: 한 행에 두 형태의 한도가 섞인 경우 더 낮은 쪽을 쓰고 설명에 둘 다 적음(사용자 승인)
#   식약처 보충 '판테놀' 행에 DL형 8.0 g과 D형 3.0 g이 함께 있음. 위 규칙은 먼저 나온 8을 넣어 D형 원료에 느슨함
#   (관할, 목록, 원문 이름): (남기는 제품 %, 설명)
MIXED_FORM_LIMITS = {('JP', 'restricted', '판테놀'): (3, 'D-판테놀 기준 3 % · DL-판테놀은 8 %(따로 있는 행) · 원료가 어느 쪽인지 확인 · 씻어내는 제품 상한 없음')}
mixed_hit = collections.Counter()
for r in rows:
    key = (r['jurisdiction_code'], r['list_type'], r['raw_name'])
    if key not in MIXED_FORM_LIMITS: continue
    leave, note = MIXED_FORM_LIMITS[key]
    require(f'{leave:.1f} g' in r['conditions'], ('원문에 없는 한도', key))
    r['leave_on_max_pct'], r['limit_note'] = pct_s(leave), note
    mixed_hit[key] += 1
require(mixed_hit == collections.Counter(MIXED_FORM_LIMITS.keys()), ('두 형태가 섞인 행이 하나씩이 아님', mixed_hit))
unused = set(LIMIT_MANUAL) - manual_hit
require(not unused, ('수동 표 키가 행과 안 맞음', sorted(unused)))   # 05가 바뀌어 번호·연결이 달라지면 멈춤
require(all(r['basis_factor'] == '' or 0 < float(r['basis_factor']) <= 1 for r in rows))
print('환산 계수', sum(1 for r in rows if r['basis_factor']), '/ 기준 물질 행', sum(1 for r in rows if r['conc_basis']))
print('제품 종류별 한도', dict(n_lim), '· 두 칸 중 하나라도 숫자',
      sum(1 for r in rows if r['leave_on_max_pct'] or r['rinse_off_max_pct']))

# ── 6. 검사·검수 목록 ──
long_rows = []
for r in rows:
    require(r['jurisdiction_code'] in JURS and r['raw_name'] and r['status'] in ('prohibited', 'restricted', 'allowed_list'))
    require(r['list_type'] in ('prohibited', 'restricted', 'preservative', 'uv_filter', 'colorant'))
    if r['max_conc_pct']: require(0 <= float(r['max_conc_pct']) <= 100)
    for c, n, ln in long_cols('regulations', {k: v for k, v in r.items() if not k.startswith('_')}):
        long_rows.append({'관할': r['jurisdiction_code'], 'ref_no': r['ref_no'][:40], '열': c, '설계 길이': n, '실제 길이': ln, '값': r[c], '처리': '원본 그대로 유지(자르지 않음) · DB 설계(data/pipelines/db_design/schema_spec.py) 길이 초과 — 설계 확인 필요'})
    if not r['ingredient_id']:
        review.append({'관할': r['jurisdiction_code'], 'list_type': r['list_type'], 'ref_no': r['ref_no'], '원문 성분명': r['raw_name'][:300],
                       '사유': r['_how'], '파일': r['_file']})

def write(path, data, cols, bom=False): _write(path, data, cols, bom, extrasaction='ignore')   # 05는 내부용 _열 무시
COLS = table_cols('regulations')
# 2026-12-20: 금지 목록에 있지만 원문이 조건을 붙인 항목
#   ① 조건을 넘을 때만 금지('과산화물가가 10mmol/L을 초과하는 …', '…, if it contains > 0,005 % benzo[a]pyrene')
#      → status를 restricted(조건부)로, conditions 앞에 '조건부 금지: …'. list_type은 원문 목록대로 prohibited
#      (같은 침엽수 오일을 EU·UK는 부속서 III 제한으로 둠. 흔한 성분이 조건 없이 '금지'로 판정되던 문제)
#   ② '… except if the full refining history is known …'(정제 이력 입증 못 하면 금지) → 기본이 금지라 prohibited 유지, conditions에 예외만 적음
COND_BAN = [(re.compile(r'과산화물가가?\s*(\d+)\s*mmol/L\s*을?\s*초과하는'), lambda m: f'과산화물가가 {m.group(1)}mmol/L을 초과할 때만 금지'),
            (re.compile(r',?\s*\b(?:if|when) (?:it|they) contains?\b\s*(.+)$', re.I), lambda m: f'원문 조건({clean(m.group(1))[:120]})에 해당할 때만 금지'),
            # 2026-12-20: KR 별표1 '디메칠설폭사이드(DMSO)로 추출한성분을 3% 초과하여 함유하고 있는석유 유래물질'
            #   = EU·UK·ASEAN 764(heavy hydrocracked, > 3 % DMSO extract)와 같은 조건부 금지. C15-19알케인 CAS 보충 뒤 CAS로 연결돼 단순 금지로 판정되던 것
            (re.compile(r'\(DMSO\)로 추출한\s*성분을\s*(\d+(?:\.\d+)?)%\s*초과하여\s*함유'), lambda m: f'DMSO로 추출한 성분을 {m.group(1)}% 초과하여 함유할 때만 금지'),
            # 2026-12-20: KR 별표1에서 이름 맨 앞이 '불순물·함량이 N%를 초과하는 …'인 행
            #   (2급 아민 0.5%·5%, 벤조[a]피렌 0.005%, 부타디엔 0.1%, 에스텔의 유리알릴알코올 0.1%). 이름 앞에 고정해 '다만 … 제외'(예외 있는 금지) 행은 안 건드림
            (re.compile(r'^(2급 아민함량|벤조\[a\]피렌|부타디엔|에스텔의 유리알릴알코올농도)[이가]?\s*(\d+(?:\.\d+)?)%를?\s*초과'),
             lambda m: f'{m.group(1)} {m.group(2)}% 초과일 때만 금지'),
            # 2026-12-20: PDF 아래첨자가 깨져 탄소 수가 if 뒤로 감('C catalytic reformer, if 6-8 they contain > 0,1 % …')
            (re.compile(r',?\s*\bif [\d\-]+ (?:it|they) contains?\b\s*(.+)$', re.I), lambda m: f'원문 조건({clean(m.group(1))[:120]})에 해당할 때만 금지'),
            # 2026-12-20: EU·UK·ASEAN 1605~1607 포름알데히드 방출 물질
            # 2026-12-21 (80d7209 최종 검토): KR 별표1 '대한민국약전 「탤크」항 중 석면기준에 적합하지 않은 탤크' — 석면 기준에 맞지 않는 탤크만 금지
            (re.compile(r'석면\s*기준에\s*적합하지\s*않은\s*탤크'), lambda m: '대한민국약전 탤크 항의 석면 기준에 맞지 않는 탤크만 금지'),
            (re.compile(r'\bif the maximum theoretical concentration of releasable formaldehyde\b.*?\bis\s*([≥>]\s*[\d.,]+\s*%(?:\s*w/w)?)', re.I),
             lambda m: f'방출 가능한 포름알데히드 최대 이론 농도(혼합물 기준)가 {clean(m.group(1))}일 때만 금지')]
COND_EXCEPT = re.compile(r'\b(?:except if|unless)\b', re.I)
# 2026-12-20: KR 별표1 금지 중 원문 괄호·단서가 '같은 물질이 조건을 채우면 금지 아님'인 행 → prohibited 유지, 예외 메모
#   이름(또는 묶음을 나눈 행은 conditions '원료명') 앞부분으로 지정. '바륨염(바륨설페이트 … 제외)'·'셀렌(셀레늄아스파테이트는 제외)'·무기 나이트라이트·
#   설폰아미드·베이직레드 118처럼 다른 물질을 금지 범위에서 빼는 문구는 예외 조건이 아니라 제외
KR_EXCEPT_HEADS = ('4-히드록시-3-메톡시신나밀알코올의벤조에이트', '「마약류 관리에 관한 법률」', '디에칠렌글라이콜', '메칠유게놀', '메탄올', '방사성물질',
                   '브루신', '사프롤', '석유 정제과정에서 얻어지는 부산물', '아크릴아마이드', '인체 세포', '카본블랙', '페루발삼', '형광증백제',
                   '푸로쿠마린류', '자일렌(다만')
MEMO_KR_EXCEPT = '예외 있는 금지: 원문 괄호·단서의 예외 조건(자연 함유·잔류 한도·특정 용도 등)에 해당하지 않으면 금지'
MEMO_KR_BARIUM = '예외 있는 금지: 색소레이크 희석제로 사용한 경우는 금지 아님(원문 단서) · 바륨설페이트는 이 금지 대상 아님'
# 2026-12-21: 원문 표 특정 행에만 다는 메모 사전 4개(US_USE_BAN·US_EXC·MEMO_KR_EXCLUDED·MEMO_SCOPE)를 하나로.
#   (관할, 목록, 번호, 이름(앞부분), 종류, 메모) — 식약처 보충 행에는 안 담. 종류별로 아래 메모 단계의 원래 자리에서 씀
#   use  = 그 용도로 쓸 때만 금지 → restricted·'조건부 금지'(2026-12-20: US 700.14 염화비닐 에어로졸, 700.23 CFC 추진제)
#   exc  = 예외 있는 금지 메모(2026-12-20: US 700.18 클로로포름, 700.27 소 유래 원료)
#   excluded = 묶음 금지에서 뺀 물질, 이름이 같을 때만(2026-12-20·"설폰아미드랑 베이직레드 118 행도 정리해 줘")
#   scope = 금지 범위, 이름 앞부분(2026-12-20: 나노·덩어리 은만 금지, 은콜로이드 연결은 원문 CAS 기준·입자 크기 미확인)
ROW_MEMO = [
    ('US', 'prohibited', '21 CFR 700.14', '', 'use', '에어로졸 화장품의 성분으로 쓸 때만 금지(21 CFR 700.14)'),
    ('US', 'prohibited', '21 CFR 700.23', '', 'use', '자가 가압 용기(에어로졸)의 추진제로 쓸 때만 금지(21 CFR 700.23·2.125)'),
    ('US', 'prohibited', '21 CFR 700.18', '', 'exc', '예외 있는 금지: 성분으로 넣는 것만 금지 · 제조 공정 용매·합성 부산물로 남은 잔류 클로로포름은 성분으로 보지 않음(21 CFR 700.18)'),
    ('US', 'prohibited', '21 CFR 700.27', '', 'exc', '예외·제외 있는 금지: 불용성 불순물 0.15% 이하 우지·우지 유도체·젤라틴·가죽 유래 제품·우유와 유제품, 지정 국가에서 검사 통과한 원료는 금지 대상 아님(21 CFR 700.27(a)(1))'),
    ('KR', 'prohibited', '', '무기 나이트라이트(소듐나이트라이트제외)', 'excluded', '금지 범위 밖: 소듐나이트라이트(ING08318)는 이 금지 대상 아님 · KR 별표2 제한(0.2%) 행에 따로 있음'),
    ('KR', 'prohibited', '', '셀렌 및 그 화합물(셀레늄아스파테이트는 제외)', 'excluded', '금지 범위 밖: 셀레늄아스파테이트(ING08185 셀레늄아스팔테이트)는 이 금지 대상 아님'),
    ('KR', 'prohibited', '', '설폰아미드 및 그 유도체(톨루엔설폰아미드/포름알데하이드수지, 톨루엔설폰아미드/에폭시수지는 제외)', 'excluded', '금지 범위 밖: 톨루엔설폰아마이드/포름알데하이드레진(ING16230)·톨루엔설폰아미드/에폭시수지(원료 목록에 없음)는 이 금지 대상 아님'),
    ('KR', 'prohibited', '', '(8-[(4-아미노-2-니트로페닐)아조]-7-하이드록시-2-나프틸)트리메칠암모늄및 그 염류(베이직브라운 17의 불순물로 있는 베이직레드 118 제외)', 'excluded', '예외 있는 금지: 베이직브라운 17(ING12508 염기성갈색17호, KR 색소 허용)의 불순물로 들어 있는 베이직레드 118은 금지 아님'),
    ('EU', 'prohibited', '1727', 'Silver (nano)', 'scope', '금지 범위: 나노 은(입자 지름 1~100nm)·덩어리 은(1mm 이상)만 금지 · 100nm~1mm 분말은 EU III 379·IV 142에서 허용(ING09901 실버) · 은콜로이드(ING13578) 연결은 원문 CAS 7440-22-4 기준이며 입자 크기는 미확인'),
]
for _m in ROW_MEMO: check_ids(_m[-1], 'ROW_MEMO')
# 2026-12-21: 영국 TPO는 원문에 금지(II 1745)와 제한(III 311, 인조손톱 전문가용 5%)이 함께 있음. 데이터는 원문대로 두고 이유를 메모로
#   근거 uk_annex_II.html 각주 F17: 1745는 2026-08-15 S.I. 2026/23으로 추가(경과 규정 reg. 3) · uk_annex_III.html F31: 311은 2019/831로 추가, 삭제 표시 없음
TPO_MEMO = ('같은 관할 금지·제한 공존: 영국 원문에 부속서 II 1745(금지, 2026-08-15 S.I. 2026/23 추가·경과 규정 reg. 3)와 '
            '부속서 III 311(인조손톱 전문가용 5% 제한, 2019 추가)이 함께 있음 · 나중에 추가된 금지와 경과 기간 적용 여부는 확인 필요')
_tpo = [r for r in rows if r['jurisdiction_code'] == 'UK' and r['source_id'] != SRC['MFDS'] and r['raw_name'].startswith('Diphenyl(2,4,6-trimethylbenzoyl)')
        and (r['list_type'], r['ref_no']) in (('prohibited', '1745'), ('restricted', '311'))]
require(len(_tpo) == 2, ('영국 TPO 금지·제한 행 수', len(_tpo)))
for r in _tpo: add_memo(r, TPO_MEMO)
def row_memo(r, kind):
    if r['source_id'] == SRC['MFDS']: return None
    return next((m for j, lt, ref, head, k, m in ROW_MEMO if k == kind and (r['jurisdiction_code'], r['list_type'], r['ref_no']) == (j, lt, ref)
                 and (head in (r['raw_name'], r.get('_bundle')) if kind == 'excluded' else r['raw_name'].startswith(head))), None)
USE_BAN = [(re.compile(r'when used as (?:a )?substance in hair dye products, including eyebrow dye products,? and eyelash dye products', re.I), '모발·눈썹·속눈썹 염색 제품에 쓸 때만 금지'),
           (re.compile(r'when used as (?:a )?substance in hair and eyelash dye products', re.I), '모발·속눈썹 염색 제품에 쓸 때만 금지'),
           # 2026-12-20: EU 1367처럼 PDF 아래첨자 숫자가 'when'과 'used' 사이에 낀 꼴도
           (re.compile(r'when(?:\s+\d+)? used as (?:a )?substance in hair dye products|cuando se emplee en tintes para el cabello|염모제로 사용될\s*때', re.I), '모발 염색 제품(염모제)에 쓸 때만 금지'),
           # 2026-12-20: KR 미세플라스틱은 원문이 나열한 씻어내는 제품 유형(세정·각질제거·샴푸·클렌징 등)에서만 금지
           (re.compile(r'^미세플라스틱\(세정, 각질제거 등의 제품'), '원문이 나열한 씻어내는 제품 유형(세정·각질제거·샴푸·클렌징 등)에 쓸 때만 금지'),
           (re.compile(r'when used as a fragrance ingredient|착향제로 사용될\s*때', re.I), '향료 성분으로 쓸 때만 금지'),
           # 2026-12-20: US 식약처 보충 지르코늄 행 — 고시원문명 'Zirconium-containing Complexes', 단서 '… in aerosol cosmetic products is prohibited'
           #   = 원문 21 CFR 700.16(에어로졸 제품만 금지). 단서 칸이 빈 행(지르코닐다이옥사이드)도 같은 고시원문명이라 고시원문명으로 봄
           (re.compile(r'^\s*Zirconium-containing Complexes\s*$|in aerosol cosmetic products is prohibited', re.I), '에어로졸 화장품에 쓸 때만 금지(21 CFR 700.16)')]
           # 2026-12-20: MX 'Además de las sustancias anteriores, se prohíbe el uso en fragancias' 목록(product_scope 향료 용도)
USE_BAN.append((re.compile(r'se proh[ií]be el uso en fragancias', re.I), '향료(fragancias)로 쓸 때만 금지'))
n_cond_ban = n_cond_exc = n_use_ban = 0
for r in rows:
    if r['status'] != 'prohibited': continue
    # 2026-12-20: KR 별표1 묶음을 물질별로 나눈 행은 조건이 conditions '원료명: …'에만 있음
    #   (Cupressus sempervirens 오일·추출물: '과산화물가가 10mmol/L을 초과하는 …') → 원료명도 같이 봄
    texts = [r['raw_name']] + (re.findall(r'원료명: ([^|]+)', r['conditions']) if r['jurisdiction_code'] == 'KR' else [])
    # 2026-12-21: 묶음을 구성원별 행으로 나눈 행은 원래 묶음 이름의 조건('2급 아민함량이 0.5%를 초과하는 …')도 봄 — 전에는 원문 행만 조건부 금지로 바뀌고 구성원 행은 그냥 금지
    if r.get('_bundle'): texts.append(r['_bundle'])
    # 2026-12-20: 'when used as a substance in hair dye products'·'when used as a fragrance ingredient'·
    #   MX 'cuando se emplee en tintes para el cabello'처럼 그 용도로 쓸 때만 금지인 행 → status restricted(조건부), conditions 앞 '조건부 금지: …에 쓸 때만 금지'
    #   식약처 보충 행은 한글 '(염모제로 사용될 때)'·'(착향제로 사용될 때)' 또는 고시원문명의 같은 영문 문구로 봄
    use_texts = texts + (re.findall(r'(?:고시원문명|단서): ([^|]+)', r['conditions']) if r['source_id'] == SRC['MFDS'] else [])
    # 2026-12-20: MX 향료 목록('se prohíbe el uso en fragancias')은 목록 제목이 conditions '목록:'에만 있음 → 같이 봄
    if r['jurisdiction_code'] == 'MX': use_texts = use_texts + re.findall(r'목록: ([^|]+)', r['conditions'])
    use = next((why for rx, why in USE_BAN for t in use_texts if rx.search(t)), None)
    # 같은 승인: US 21 CFR 원문 행 — 700.14 염화비닐은 에어로졸 화장품 성분으로, 700.23 CFC는 자가 가압 용기 추진제로 쓸 때만 금지(원본 원문)
    use = use or row_memo(r, 'use')
    if use:
        cond_ban(r, use); n_use_ban += 1; continue
    for rx, why in COND_BAN:
        m = next((mm for t in texts for mm in [rx.search(t)] if mm), None)
        if m:
            cond_ban(r, why(m)); n_cond_ban += 1; break
    else:
        if COND_EXCEPT.search(r['raw_name']):
            add_memo(r, '예외 있는 금지: 원문의 예외 조건(정제 이력 입증 등)을 입증하지 못하면 금지'); n_cond_exc += 1
        elif r['jurisdiction_code'] == 'KR' and r['source_id'] != SRC['MFDS'] and any(clean(t).startswith(KR_EXCEPT_HEADS) for t in texts):
            add_memo(r, MEMO_KR_EXCEPT); n_cond_exc += 1
        # 2026-12-20: KR 별표1 '바륨염(바륨설페이트 및 색소레이크희석제로 사용한 바륨염은 제외)'을 나눈 행
        #   (바륨클로라이드·바륨글루코네이트·바륨헥사페라이트). 바륨설페이트는 금지 범위 밖(구성원 행 없음, KR 색소 허용 행에 연결),
        #   '색소레이크 희석제로 사용한 바륨염'은 세 물질 모두에 걸리는 용도 예외 → prohibited 유지, 예외 메모
        elif r['jurisdiction_code'] == 'KR' and r['source_id'] != SRC['MFDS'] and any(clean(t).startswith('바륨염(바륨설페이트') for t in texts):
            add_memo(r, MEMO_KR_BARIUM); n_cond_exc += 1
        # 2026-12-20: 묶음 금지에서 다른 물질을 뺀 행 → prohibited 유지, 빠진 물질을 메모
        #   (예외 조건이 아니라 금지 범위 밖이라 n_cond_exc에 안 셈)
        elif row_memo(r, 'excluded'):
            add_memo(r, row_memo(r, 'excluded'))
        # 2026-12-20: KR 별표1 이름 끝 '1)' 표시 성분(염모제 성분) — 별표1 유의사항 2) '[별표 2] 염모제 성분에서
        #   정한 기준에 적합한 경우는 제외'(위 2번에서 단서 칸에 남김) → 일반 화장품에서는 금지라 prohibited 유지, 예외 메모
        elif r['jurisdiction_code'] == 'KR' and r['source_id'] != SRC['MFDS'] and '염모제 성분에서 정한 기준에 적합한 경우는 제외' in r['conditions']:
            add_memo(r, '예외 있는 금지: [별표 2] 염모제 성분 기준에 맞는 염모제로 쓰는 경우는 금지 아님'); n_cond_exc += 1
# 2026-12-20: KR 밖 금지 목록에서 원문이 예외·제외를 단 행(바로 위 용도 한정으로 restricted가 된 행 포함)
#   ① 같은 물질의 예외: 'except for normal content in (the) natural essences', '… as impurity in …' → 예외 있는 금지 메모
#   ② 다른 물질·다른 부속서 항목·용도를 뺌: 'with the exception of', 'except …'(except if 제외), 'other than', 'excluding', 'excepto', 'salvo' → 예외·제외 메모
#   식약처 보충 행은 고시원문명도 봄(EU 바륨염·사프롤 묶음에 들어간 구성원 행). status는 그대로, conditions 앞에 메모
EXC_SAME = re.compile(r'except (?:for )?normal content in (?:the )?natural essences|\bas (?:an )?impurity in\b', re.I)
# 2026-12-20: 'with exception of'(the 없음)와 식약처 보충 행의 한글 '…는 제외)'도
EXC_ANY = re.compile(r'\bwith (?:the )?exception of\b|\bexcept\b(?!\s+if\b)|\bother than\b|\bexcluding\b|\bexcepto\b|\bsalvo\b|[은는] 제외\)', re.I)
EXC_COUNTRY = re.compile(r'\bExcept (Thailand|Malaysia|Indonesia|Philippines|Singapore|Vietnam|Viet Nam|Brunei|Cambodia|Lao PDR|Laos?|Myanmar)\b', re.I)
EXC_COUNTRY_VI = re.compile(r'\bException for (Indonesia|Thailand|Malaysia|Philippines|Singapore|Vietnam|Viet Nam|Brunei|Cambodia|Laos?|Myanmar): include under Annex VI\b', re.I)
MEMO_EXC_SAME = '예외 있는 금지: 천연 에센스의 정상 함유량·다른 성분의 불순물 등 원문 예외에 해당하면 금지 아님(원문명 참고)'
MEMO_EXC_ANY = '예외·제외 있는 금지: 원문이 일부 물질·다른 부속서 항목·용도를 이 금지에서 뺌 — 해당하면 이 금지 대상 아님(원문명 참고)'
n_other_exc = 0
for r in rows:
    if r['list_type'] != 'prohibited' or r['jurisdiction_code'] == 'KR' or re.search(r'예외 있는 금지|금지 범위 밖', r['conditions']): continue
    ts = [r['raw_name']] + (re.findall(r'고시원문명: ([^|]+)', r['conditions']) if r['source_id'] == SRC['MFDS'] else [])
    # 2026-12-20: ASEAN 원문 행은 이름에서 뗀 국가 예외 문구가 conditions '원문명:'에만 남음 → 같이 봄
    if r['jurisdiction_code'] == 'ASEAN' and r['source_id'] != SRC['MFDS']: ts = ts + re.findall(r'원문명: ([^|]+)', r['conditions'])
    where = '식약처 고시원문명상' if r['source_id'] == SRC['MFDS'] else '원문상'
    # 식약처 고시원문명 끝 'Except Thailand' 꼴은 물질 제외가 아니라 그 나라는 이 금지를 적용하지 않는다는 뜻(ASEAN 펜테틱애씨드)
    ctry = next((m.group(1) for t in ts for m in [EXC_COUNTRY.search(t)] if m), None)
    ctry_vi = next((m.group(1) for t in ts for m in [EXC_COUNTRY_VI.search(t)] if m), None)
    memo = (f'국가 예외: {where} {ctry}는 이 금지를 적용하지 않음' if ctry else
            f'국가 예외: {where} {ctry_vi}는 이 금지 대신 부속서 VI(보존제)로 관리' if ctry_vi else
            row_memo(r, 'exc') or '' if r['jurisdiction_code'] == 'US' and r['source_id'] != SRC['MFDS'] else
            MEMO_EXC_SAME if any(EXC_SAME.search(t) for t in ts) else MEMO_EXC_ANY if any(EXC_ANY.search(t) for t in ts) else '')
    if memo:
        add_memo(r, memo, front=not r['conditions'].startswith('조건부 금지'))
        n_other_exc += 1
print(f'KR 밖 예외·제외 메모 {n_other_exc}')
for r in rows:
    memo = row_memo(r, 'scope')
    if memo: add_memo(r, memo)
# 2026-12-21: ASEAN 제한 목록(원문·식약처 보충)의 국가 예외 문구는 원문명·조건 칸에만 묻혀 있음 → conditions 앞 '국가 예외' 메모
#   위에서부터 처음 맞는 규칙 하나만. status는 그대로(이미 restricted)
ASEAN_CTRY = [(re.compile(r'Except Indonesia and Singapore\s*[–-]\s*under review', re.I), '국가 예외: 원문상 Indonesia·Singapore는 이 조건을 검토 중(under review)'),
              (re.compile(r'Singapore:\s*Not permitted for non-\s*preservative use', re.I), '국가 예외: 원문상 Singapore는 보존제 외 용도로 사용 불가'),
              (re.compile(r'Indonesia:\s*Under Review', re.I), '국가 예외: 원문상 Indonesia는 이 제한을 검토 중(under review)'),
              (re.compile(r'\bExcept Indonesia\b(?!\s+and)', re.I), '국가 예외: 원문상 Indonesia는 이 제한을 적용하지 않음'),
              # 2026-12-21: 'Except' 꼴이 아니라 '○○ only'·'(2% for the Philippines)'처럼 그 나라만 기준이 다른 행
              (re.compile(r'\(2% for the Philippines\)', re.I), '국가 예외: 원문상 Philippines는 (b) 항목 최대 2%(다른 나라 1.0%)'),
              (re.compile(r'Indonesia only:\s*"?Rinse the eyes', re.I), '국가 예외: 원문상 Indonesia만 눈 세척 경고 문구("Rinse the eyes immediately …")를 더 표시'),
              (re.compile(r'Indonesia only:\s*After mixing under oxidative conditions the maximum concentration applied to hair must not exceed\s*([\d.]+)\s*%', re.I),
               lambda m: f'국가 예외: 원문상 Indonesia는 산화 조건 혼합 후 모발 적용 최대 {m.group(1)}%(다른 나라보다 낮음)'),
              (re.compile(r'Indonesia only:\s*Not permitted', re.I), '국가 예외: 원문상 Indonesia는 사용 불가(금지)'),
              (re.compile(r'For Thailand only:\s*\(iii\)\s*>\s*20%\s*-\s*30%', re.I), '국가 예외: 원문상 Thailand는 (iii) 20% 초과 구간 상한 30%'),
              (re.compile(r'Allowed only in Lao PDR', re.I), '국가 예외: 원문상 Lao PDR에서만 허용 · 다른 ASEAN 나라는 이 항목으로 허용 안 됨(손톱 경화제 폼알데하이드는 ASEAN 금지 1577 참고)'),
              (re.compile(r'Thailand Only:\s*Tooth whitening products', re.I), '국가 예외: 원문상 Thailand는 과산화수소 6% 초과 치아 미백 제품을 의료기기로 관리'),
              (re.compile(r'Thailand only\s*0\.11% calculated as F', re.I), '국가 예외: 원문상 Thailand는 불소(F)로 최대 0.11%')]
n_asean_ctry = 0
for r in rows:
    if r['jurisdiction_code'] != 'ASEAN' or r['list_type'] == 'prohibited' or '국가 예외' in r['conditions']: continue
    t = r['raw_name'] + ' | ' + r['conditions']
    memo = next(((why(m) if callable(why) else why) for rx, why in ASEAN_CTRY for m in [rx.search(t)] if m), None)
    if memo:
        add_memo(r, memo); n_asean_ctry += 1
print(f'ASEAN 제한 목록 국가 예외 메모 {n_asean_ctry}')
print(f'용도 한정 금지 → restricted {n_use_ban} · 조건부 금지 → restricted {n_cond_ban} · 예외 있는 금지(prohibited 유지) {n_cond_exc}')
# 2026-12-20: 연결은 원본대로 두고 확인 메모만 conditions 끝에 붙임
SAME_CI = set()   # 2026-12-20: 03에서 ING14038을 ING07509로 합쳐 '같은 색소일 수 있음' 메모는 필요 없어짐
MEMO_SAME_CI = '확인 메모: 산성적색92호(ING07509)와 적색104호의(1)(ING14038)는 같은 색소(CI 45410)일 수 있음 · 식약처 원본은 두 성분을 따로 둬 ID를 합치지 않음(미확인)'
MEMO_KHSO3 = '확인 메모: 고시 원문 p.124의 CAS 23873-77-0은 같은 고시 p.94에서 포타슘설파이트 번호 · 하이드로젠설파이트 = 바이설파이트(p.94 포타슘바이설파이트 4429-42-9, EU·UK 7773-03-7) → 원본 CAS 표기 오류로 보고 이름으로 포타슘바이설파이트에 연결'
# 2026-12-20: EU·UK 금지 875는 CAS로 연결하지 않은 이유를 메모로 남김
#   근거(웹 확인 2026-12-20): 64742-46-7 = 'Distillates (petroleum), hydrotreated middle'(EC 265-148-2, ECHA·EU 원문) ·
#   CosIng 기반 자료가 C12-20 ISOALKANE(EC 265-148-2)과 C15-19 ALKANE(EC 934-956-3)에 같은 CAS를 적음 → 한 원료로 정할 수 없음
MEMO_875 = '확인 메모: CAS 64742-46-7(EC 265-148-2)은 석유 증류물 자체의 번호로, C12-20아이소알케인(ING00302)과 C15-19알케인(ING00336)이 함께 씀(CosIng 기반 자료) → 한 원료로 연결 안 함'
check_ids(MEMO_875, 'MEMO_875')
n_memo = 0
for r in rows:
    memo = MEMO_SAME_CI if r['ingredient_id'] in SAME_CI else MEMO_KHSO3 if (r['jurisdiction_code'], r['raw_name']) == ('KR', '포타슘하이드로젠설파이트') else \
           MEMO_875 if (r['jurisdiction_code'] in ('EU', 'UK') and r['list_type'] == 'prohibited' and r['ref_no'] == '875'
                        and r['raw_name'].startswith('Distillates (petroleum), hydrotreated middle')) else ''
    if memo: add_memo(r, memo, front=False); n_memo += 1
print(f'확인 메모 {n_memo}행')
rows.sort(key=lambda r: (r['jurisdiction_code'], r['list_type'], r['source_id'], r['ref_no'], r['raw_name']))
# 2026-12-23 (#58): 묶음 출처('각국 규제 원문'·eCFR)로만 이어져 기준일을 보여 줄 수 없던 행 → 실제 문서 출처로. 위 단계들은 묶음 출처로 원문 행을 가리므로 정렬까지 끝난 뒤에 바꿈
#   식약처 보충 행은 문서 시행일이 없어 그대로(확인일만 있음)
_doc = lambda name: source_id(file='원본데이터/규제원문/' + name)
DOC_SRC = {**{('UK', lt): _doc(f'uk_annex_{a}.html') for lt, a in (('prohibited', 'II'), ('restricted', 'III'), ('colorant', 'IV'), ('preservative', 'V'), ('uv_filter', 'VI'))},
           **{('KR', lt): _doc('mfds_cosmetic_safety_rule_2026-19_full.pdf') for lt in ('prohibited', 'restricted', 'preservative', 'uv_filter')},
           ('US', 'prohibited'): _doc('us_21cfr/us_21cfr_part700_2026-12-15.xml'), ('US', 'restricted'): _doc('us_21cfr/us_21cfr_part700_2026-12-15.xml'),
           ('US', 'uv_filter'): _doc('us_sunscreen_otc/M020_sunscreen_monograph_current_2026-08-10.pdf'),
           ('US', 'colorant'): source_id('US 21 CFR Part 73·74'), ('ASEAN', 'uv_filter'): source_id('ASEAN Annex VII')}
MX_DOC = {'2010': _doc('dof_acuerdo_sustancias_2010.html'), '2014': _doc('dof_acuerdo_sustancias_mod.html')}   # 보존제·자외선 표는 2010 고시(fuente 칸 없음)
for r in rows:
    if r['source_id'] == SRC['MFDS']: continue
    k = (r['jurisdiction_code'], r['list_type'])
    if k[0] == 'MX': r['source_id'] = MX_DOC['2014' if 'fuente: DOF 2014' in r['conditions'] else '2010']
    elif k in DOC_SRC: r['source_id'] = DOC_SRC[k]
    require(r['source_id'] not in (SRC['원문'], SRC['US']), ('문서 출처를 못 찾은 규제 행', k, r['ref_no'], r['raw_name']))
got = {(r['ref_no'], r['raw_name']): r['ingredient_id'] for r in rows if (r['jurisdiction_code'], r['list_type']) == ('US', 'colorant') and r['source_id'] != SRC['MFDS']}
want = {k: next(x['ingredient_id'] for x in I if v in (x['inci_name'], x['name_ko'])) if v else '' for k, v in US_COLOR_LINK.items()}
require(got == want, ('미국 색소가 표에 적은 성분과 다르게 연결됨', [(k, got.get(k), want[k]) for k in want if got.get(k) != want[k]]))
for r in rows: r['reg_id'] = reg_id(r)
require(len({r['reg_id'] for r in rows}) == len(rows), '규제 번호 중복')
write(os.path.join(OUT, 'regulations.csv'), rows, COLS)
write(os.path.join(LOG, 'regulations_검수_성분미연결.csv'), review, ['관할', 'list_type', 'ref_no', '원문 성분명', '사유', '파일'], bom=True)
write(os.path.join(LOG, 'regulations_제외목록.csv'), excluded, ['파일', 'ref_no', '원문 성분명', '사유'], bom=True)
if long_rows: write(os.path.join(LOG, 'regulations_검수_길이초과.csv'), long_rows, list(long_rows[0]), bom=True)

# 2026-12-22: countries.reg_data_status 앞에 관할별 실제 건수를 붙임(01에 하드코딩하던 숫자가 05를 고칠 때마다 어긋났음)
#   01이 05보다 먼저 돌아 01에서는 셀 수 없음 → 05가 regulations.csv를 쓴 뒤 countries.csv의 이 칸만 다시 씀(01 문구 앞의 '규제 …행 · '은 바꿔 붙임)
LT_KO = {'prohibited': '금지', 'restricted': '제한', 'colorant': '색소', 'preservative': '보존제', 'uv_filter': '자외선'}
def reg_count_text(jrows, mfds_src):
    """관할 한 곳의 규제 행 → '규제 2,612행(원문 2,228·식약처 보충 384: 금지 1,835·제한 449·…)'"""
    lt = collections.Counter(r['list_type'] for r in jrows)
    n_m = sum(r['source_id'] == mfds_src for r in jrows)
    kinds = '·'.join(f'{LT_KO[k]} {lt[k]:,}' for k in LT_KO if lt[k])
    return f'규제 {len(jrows):,}행(원문 {len(jrows) - n_m:,}·식약처 보충 {n_m:,} | {kinds})'
cpath = os.path.join(OUT, 'countries.csv'); C2 = rd(cpath, 'utf-8')
for c in C2:
    base = re.sub(r'^규제 [\d,]+행\([^)]*\) · ', '', c['reg_data_status'])
    c['reg_data_status'] = reg_count_text([r for r in rows if r['jurisdiction_code'] == c['jurisdiction_code']], SRC['MFDS']) + ' · ' + base
    check_len('countries', c)
write(cpath, C2, list(C2[0]))

# ── 7. 8장 기록 ──
by_j = collections.Counter(r['jurisdiction_code'] for r in rows)
lk = collections.Counter(r['jurisdiction_code'] for r in rows if r['ingredient_id'])
n_src_raw = n_src_rows + len(excluded)
update_record('regulations', {
    '테이블': 'regulations',
    '원본 파일': '원본데이터/규제표/ kr_annex1·2, uk_annex_II~VI, asean_annex_II·III·IV·VI·VII, mx_vigente_*(4), mx_2010_preservatives·uv_filters, japan_cosmetic_standards, us_21cfr700, us_otc_M020, 팀_기존표/eu_annex_II~VI, 가공데이터_수집단계초안/규제표/japan_standards_2024 + 성분효능/식약처_API/mfds_restricted_ingredients·mfds_restricted_by_country',
    '원본 행 수': f'원문 표 {n_src_raw} (항목 기준) · 식약처 API {len(MB)}+{len(MA)}',
    '결과 행 수': f"{len(rows)} (원문 {sum(r['source_id'] != SRC['MFDS'] for r in rows)} · 식약처 보충 {sum(r['source_id'] == SRC['MFDS'] for r in rows)}) · " + ' '.join(f'{j} {n}' for j, n in sorted(by_j.items())),
    '제외 행 수와 사유': f"원문 {len(excluded)} (" + '; '.join(f'{k} {v}' for k, v in collections.Counter(e['사유'].split('(')[0] for e in excluded).items()) + f") · 식약처: 범위 밖 국가 {sum(mfds_out.values())} · 원문 표와 같은 성분이라 보충 안 함 {dup_skip} · 중복 합침 {merged}",
    '매칭률': f"성분 ID 연결 {sum(lk.values())}/{len(rows)} ({sum(lk.values())/len(rows):.1%}) · " + ' '.join(f'{j} {lk[j]}/{n}' for j, n in sorted(by_j.items())),
    '결측(미확인) 수': f"성분 ID 없음 {len(review)} · max_conc_pct 없음(여러 값·조건, 원문은 conditions) {sum(not r['max_conc_pct'] and r['status'] != 'prohibited' for r in rows)}",
    '사람 검수 필요 수': f"성분 미연결 {len(review)} · 설계 길이 초과 {len(long_rows)}",
    '처리 일시': today,
})
print(f"식약처 보충 중 원문 묶음 항목 구성원 표시 {n_parent}")
print(f"식약처 보충 중 같은 성분·같은 조건이라 합침 {n_sup_same} · 고시원문명이 원문 행 이름으로 시작해 뺌 {n_sup_prefix}")
print(f"식약처 보충 색소 중 원문 색소와 CI 번호가 같아 뺌 {n_sup_ci_dup} · 원문 색소 행과 같은 색소라 뺌 {n_sup_color_dup} · 그 성분을 미연결 원문 색소 행에 이어 줌 {n_ci_give}(보충 행 이름·CAS로 찾은 것 {n_ci_name})")
print(f"식약처 고시원문명 바로잡음(베릴륨↔바륨) {n_mfds_fix}")
print(f"식약처 보충 중 이름 연결 뒤 원문 행과 같은 성분이라 뺌 {n_dup_late} (보충 안 함에 포함) · ASEAN VI 칸 정정 {n_asean_vi_fix}항목 · IV 45430 잘린 문구 채움 {n_iv_fix}")
print(f"regulations.csv {len(rows)}행 · 원문 {sum(r['source_id'] != SRC['MFDS'] for r in rows)} · 식약처 보충 {sum(r['source_id'] == SRC['MFDS'] for r in rows)} · 제외 {len(excluded)} · 합침 {merged} · 보충 안 함 {dup_skip} · by_country만 {a_only}")
print('관할별', dict(sorted(by_j.items())), '\n연결', {j: f'{lk[j]}/{n}' for j, n in sorted(by_j.items())})
print('CAS 불일치로 연결 안 함', n_cas_unlinked)
print('길이초과', collections.Counter(x['열'] for x in long_rows), '미연결 사유', collections.Counter(x['사유'].split(' ')[0] for x in review).most_common(6))
