# ingredients.csv 생성 · 기준: 산출물/SKN36기_1팀_데이터베이스_저장소 설계 문서.docx (2.4, 3.1 ingredients)
#                        + SKN36기_1팀_수집 데이터 보고서_v1.1.docx 5장 (중복: 표준 INCI명+CAS · 표준화: 식약처 표준명·INCI 대문자·별칭 분리·공백·전각 정리 · 사람 검수)
# 원천은 모두 원본데이터/ (가공데이터 사용 안 함)
#   기준: 성분효능/식약처_API/mfds_ingredient_info.csv · KCIA 표기(🟡): 규제표/kcia_ingredient_names_2026-10-28.csv
#   효능: 성분효능/기능성화장품_고시/kr_functional_ingredients_annex4.csv, cosing_core_functions.csv, cosing_keratolytic_candidates_2026.csv
import difflib, json, os, re, collections
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import RAW, OUT, LOG, today, rd, write, update_record, source_id, long_cols, table_cols, require


def read(rel): return rd(os.path.join(RAW, rel))   # 원본데이터 기준 상대 경로

# 이름 정리·동의어 나누기는 _matching.py(파일과 상관없는 순수 함수, tests/에서 테스트)
from _matching import clean, split_names

def kor_name(s):
    """한글 표준명 칸 안 줄바꿈은 줄넘김(단어 중간) → 공백 없이 이음 (2026-12-18)"""
    return re.sub(r'(?<=\S)[\r\n]+(?=\S)', '', (s or '').strip())

CAS_RE = re.compile(r'\d{2,7}-\d{2}-\d')
def cas_ok(c):
    d = c.replace('-', '')
    return sum(int(x) * (i + 1) for i, x in enumerate(reversed(d[:-1]))) % 10 == int(d[-1])
def parse_cas(raw):
    """(정상 CAS 목록, 문제 토큰 목록) · (generic) 꼬리표만 제거, (DL-)·(hydrate) 같은 설명은 남김"""
    good, bad = [], []; repaired.clear()
    for tok in re.split(r'[\r\n,;]+', raw or ''):
        t = clean(re.sub(r'\(\s*generic\s*\)', '', tok, flags=re.I))
        if not t: continue
        t0, t = t, cas_repair(t)
        m = re.fullmatch(r'(\d{2,7}-\d{2}-\d)\s*(\([^)]*\))?', t)
        if m and cas_ok(m.group(1)):
            good.append(m.group(1) + (' ' + m.group(2) if m.group(2) else ''))
            if t != t0: repaired.append(f'{t0} → {t}')
        else:
            bad.append(t)
    return list(dict.fromkeys(good)), bad

# 2026-12-18: 형식만 오염된 CAS 복원 — 체크디지트가 맞을 때만
#   앞 '^'·끝 '?' 제거, U+2010/2011 하이픈 → '-', 끝자리 앞 0('7773-01-05'), 엑셀 날짜 yyyy/mm/dd('4630/07/03' → 4630-07-3,
#   '1993/04/09'처럼 두 자리 연도가 19xx로 바뀐 것은 앞 두 자리를 뺀 값이 맞을 때). m/d/yy('12/5/85')는 세기 자리를 알 수 없어 그대로(검수 목록)
repaired = []
def cas_repair(t):
    t = re.sub(r'[\u2010\u2011\u2012\u2013]', '-', t).lstrip('^').rstrip('?').strip()
    m = re.fullmatch(r'(\d{2,7})-(\d{2})-0(\d)', t)
    if m and cas_ok(f'{m[1]}-{m[2]}-{m[3]}'): return f'{m[1]}-{m[2]}-{m[3]}'
    m = re.fullmatch(r'(\d{4})/(\d{1,2})/(\d{1,2})', t)
    if m:
        for y in (m[1], m[1][2:] if m[1][:2] in ('19', '20') else None):
            c = f'{int(y)}-{int(m[2]):02d}-{int(m[3])}' if y else None
            if c and int(m[3]) < 10 and cas_ok(c): return c
    return t

def cas_numbers(cas_list):
    return {c.split(' ')[0] for c in cas_list}

def match_key(s):
    """매칭 전용 키: 대문자, 괄호 안 일반명 제거, 공백 정리 (저장 값은 바꾸지 않음)"""
    return re.sub(r'\s+', ' ', re.sub(r'\([^)]*\)', ' ', (s or '').upper())).strip()

def uniq(xs, drop=()):
    seen, out = {x.upper() for x in drop if x}, []
    for x in xs:
        if x and x.upper() not in seen: seen.add(x.upper()); out.append(x)
    return out

def pg_array(xs):
    if not xs: return ''
    return '{' + ','.join('"' + x.replace('\\', '\\\\').replace('"', '\\"') + '"' for x in xs) + '}'

review = collections.defaultdict(list)   # 검수 목록 이름 → 행

# ── 1. 식약처 원료성분 (기준) ──
INCI_TYPO = {'적색230호의(2)': ('EOSINE Y나', 'EOSINE YSK'), '황색407호': ('FAST LIGHT YELLOW 3GCCCCC', 'FAST LIGHT YELLOW 3G')}
CAS_FILL = {'C15-19알케인': ('64741-76-0', '64742-46-7')}   # 원본 CAS 빈칸 보충(아래 주석 참고)
M = read('성분효능/식약처_API/mfds_ingredient_info.csv')
n_raw = len(M)
recs = []; renamed = {}
for r in M:
    name = clean(kor_name(r['INGR_KOR_NAME']))
    if name != clean(r['INGR_KOR_NAME']): renamed[clean(r['INGR_KOR_NAME'])] = name   # 성분 ID 유지용(번호표가 옛 이름 기준)
    if not name:
        review['필수값누락'].append({'원본 한글명': r['INGR_KOR_NAME'], '사유': '한글 표준명 없음 → 제외'}); continue
    # 2026-12-18: 영문명 칸의 '|'와 동의어 칸의 '^'도 이름 구분자, INCI 칸 '-'는 빈값,
    #   INCI 칸에 CAS 번호만 있으면 CAS로 옮기고 INCI는 비움
    eng = split_names((r['INGR_ENG_NAME'] or '').replace('|', '\n'))          # 'Titanium Dioxide,CI 77891' → 첫 이름이 INCI, 나머지는 별칭
    # 2026-12-20: 한글명 끝 번호(예: 갈로일테트라펩타이드-80)와 첫 영문명 끝 번호(-1)가 다르고
    #   다른 영문명 중 번호가 같은 것이 있으면 그것을 INCI로 (첫 이름은 별칭으로)
    _kn = re.search(r'-(\d+)$', name)
    if _kn and eng and not eng[0].endswith('-' + _kn.group(1)):
        _same = [e for e in eng[1:] if re.search(r'-' + _kn.group(1) + r'$', e)]
        if len(_same) == 1:
            review['INCI번호'].append({'name_ko': name, '원래 첫 영문명': eng[0], '고른 INCI': _same[0]})
            eng = _same + [e for e in eng if e != _same[0]]
    # 2026-12-21 (047cb02 재검토): 적색220호 Deep Maroon의 CI가 원본에 'CI 15800'(적색219호 Brilliant Lake Red R와 같은 번호)으로 적힘 —
    #   Deep Maroon(D&C Red No. 34)은 CI 15880:1(멕시코 원문 색소 46 'CI 15880:1 · Rojo No. 220 · Marrón profundo · D&C Rojo 34'와 같음)
    #   → 원본 오기로 보고 바로잡음(전에는 CI 15800이 두 성분에 걸려 EU·UK·ASEAN II 1331이 미연결, CI 15880 행 전부 미연결)
    if name == '적색220호' and 'CI 15800' in eng:
        eng = ['CI 15880:1' if e == 'CI 15800' else e for e in eng]
        review['INCI번호'].append({'name_ko': name, '원래 첫 영문명': 'CI 15800(별칭)', '고른 INCI': 'CI 15880:1 (원본 오기 수정 — Deep Maroon = D&C Red No. 34 = CI 15880:1)'})
    # 2026-12-20: 영문명 칸이 'CI 77480,Gold'처럼 색소 번호가 먼저면 이름(Gold)을 INCI로, CI 번호는 별칭으로
    if len(eng) > 1 and re.fullmatch(r'CI \d{5}', eng[0]) and not re.fullmatch(r'CI \d{5}', eng[1]):
        eng = [eng[1], eng[0]] + eng[2:]
    inci = eng[0].upper() if eng else ''
    # 2026-12-20: 식약처 원료성분 원본의 영문명 오타 2건 → 같은 식약처의 제한성분 자료(mfds_restricted_ingredients.csv) 영문명대로
    if name in INCI_TYPO and inci == INCI_TYPO[name][0]:
        review['INCI번호'].append({'name_ko': name, '원래 첫 영문명': inci, '고른 INCI': INCI_TYPO[name][1] + ' (식약처 제한성분 자료 영문명, 원본 오타 수정)'})
        inci = INCI_TYPO[name][1]
    cas, bad = parse_cas(r['CAS_NO'])
    if inci in ('-', '—', '.'): inci = ''
    # 2026-12-20: 영문명 칸이 숫자뿐('0.0')이면 빈값
    if re.fullmatch(r'[\d.]+', inci): inci = ''
    if re.fullmatch(r'\d{2,7}-\d\d-\d', inci):
        keep = list(repaired); c2, _ = parse_cas(inci); repaired[:] = keep
        if c2: cas = list(dict.fromkeys(list(cas) + list(c2))); review['CAS'].append({'name_ko': name, 'inci_name': '', '원본 CAS_NO': r['CAS_NO'], '문제 값': inci, '처리': '영문명 칸의 CAS 번호 → cas_no로 옮김, INCI 비움'}); inci = ''
    fixed = list(repaired)
    if fixed:
        review['CAS'].append({'name_ko': name, 'inci_name': inci, '원본 CAS_NO': r['CAS_NO'].replace('\r', ' ').replace('\n', ' '),
                              '문제 값': ' | '.join(fixed), '처리': '형식 오염 복원(^·?·특수 하이픈·엑셀 날짜, 체크디지트 확인) → cas_no에 넣음'})
    if bad:
        review['CAS'].append({'name_ko': name, 'inci_name': inci, '원본 CAS_NO': r['CAS_NO'].replace('\r', ' ').replace('\n', ' '),
                              '문제 값': ' | '.join(bad), '처리': '문제 값은 cas_no에서 제외(정상 값만 남김)'})
    # 2026-12-20: 원료성분 원본 CAS 칸이 빈 성분 → 같은 식약처 제한성분 자료
    #   (mfds_restricted_ingredients.csv 표준명 C15-19알케인) CAS 칸 '64741-76-0, 64742-46-7'대로. CosIng 기반 자료도 64742-46-7
    if name in CAS_FILL and not cas:
        cas = list(CAS_FILL[name])
        review['CAS'].append({'name_ko': name, 'inci_name': inci, '원본 CAS_NO': r['CAS_NO'], '문제 값': '',
                              '처리': '원본 CAS 빈칸 → 식약처 제한성분 자료 CAS로 채움: ' + ', '.join(cas)})
    recs.append({'name_ko': name, 'inci_name': inci, 'cas': cas, 'syn': eng[1:] + split_names((r['INGR_SYNONYM'] or '').replace('^', '\n'))})

# ── 1-2. 원료성분 목록에 없지만 해외 규제·논문과 이어야 하는 성분 ──
# 2026-12-23 사용자 승인: 아젤라익애씨드·벤조일퍼옥사이드는 한국 금지 성분이라 원료성분 목록에 없음 → 해외 규제·논문 문장이
#   이어지지 않았음. 같은 식약처 제한성분 자료의 표준명·영문명·CAS·동의어로 추가함. 사전에 있다는 것은 사용 가능하다는 뜻이 아님(한국 금지는 regulations가 판정)
RESTRICTED_ADD = ('아젤라익애씨드', '벤조일퍼옥사이드')
_rst = {clean(r['INGR_STD_NAME']): r for r in read('성분효능/식약처_API/mfds_restricted_ingredients.csv')}
for name in RESTRICTED_ADD:
    require(name in _rst, f'식약처 제한성분 자료에 {name} 없음')
    require(name not in {x['name_ko'] for x in recs}, f'{name}이 원료성분 목록에도 있음 — RESTRICTED_ADD에서 뺄 것')
    r = _rst[name]; cas, bad = parse_cas(r['CAS_NO'])
    require(len(cas) == 1 and not bad, (name, r['CAS_NO']))
    # 동의어 칸은 'Peroxide, Dibenzoyl'처럼 쉼표가 이름 안에 있어 'Peroxide'(과산화물 전체)로 쪼개짐 → 성분 하나를 가리키는 이름만 씀
    syn = [x for x in split_names(r['INGR_SYNONYM']) if ' ' in x and x.upper() != clean(r['INGR_ENG_NAME']).upper()]
    recs.append({'name_ko': name, 'inci_name': clean(r['INGR_ENG_NAME']).upper(), 'cas': cas, 'syn': syn})

# ── 2. 중복 제거: 표준 INCI명 + CAS (INCI 없는 행은 한글명이 모두 달라 합치지 않음) ──
groups = collections.OrderedDict()
for x in sorted(recs, key=lambda x: x['name_ko']):
    key = ('INCI', x['inci_name'], ','.join(sorted(x['cas']))) if x['inci_name'] else ('KO', x['name_ko'])
    groups.setdefault(key, []).append(x)
# 2026-12-18 2차 검토: CAS 빈칸은 "모름"이지 "다름"이 아님 → 같은 INCI에 CAS 있는 묶음이 정확히 1개면 빈칸 묶음을 그쪽으로 합침
by_inci_key = collections.defaultdict(list)
for key in groups:
    if key[0] == 'INCI': by_inci_key[key[1]].append(key)
n_blank_merged = 0
for inci, keys in by_inci_key.items():
    blank = [k for k in keys if not k[2]]; filled = [k for k in keys if k[2]]
    if blank and len(filled) == 1:
        for k in blank: groups[filled[0]].extend(groups.pop(k)); n_blank_merged += 1
# 2026-12-18: 같은 성분인데 원본 표기 차이로 ID가 둘인 7쌍 → 합침 (남길 이름 ← 합칠 이름, 근거)
#   식약처 원료 정의(ORIGIN_MAJOR_KOR_NAME)·INCI로 확인. 정의가 다른 쌍(양구슬냉이 올리고/폴리펩타이드, 에스에이치-면역글로불린지4,
#   전복/껍질추출물, 박하꽃/잎/줄기추출물)은 합치지 않음
MANUAL_MERGE = [
    ('트라이에틸렌글라이콜다이메타크릴레이트', '트리에칠렌글라이콜디메타크릴레이트', '옛 표기(INCI 띄어쓰기만 다름), CAS 109-16-0'),
    ('나일론6/12', '나일론-6/12', '정의 같음(카프롤락탐·도데실락탐 폴리아마이드), INCI 하이픈만 다름'),
    ('락토바실러스/가시대나무수액/수크로오스발효여과물', '락토바실러스/가시대나무즙/수크로오스발효여과물', '정의 같음, 식약처가 서로를 동의어로 둠, INCI 기호만 다름'),
    ('산성적색52호', '적색106호', '같은 색소 CI 45100(일본 적색106호 = Acid Red 52), 정의 같음'),
    ('인삼/녹용추출물', '홍삼/녹용추출물', 'INCI 같음(끝 마침표만 다름), 한쪽 CAS 빈칸 — 기존 규칙(같은 INCI·CAS 빈칸 합침)과 같음 · 식약처 원료 정의는 인삼/홍삼(찐 인삼)으로 다름(같은 종·부위라 같은 INCI로 합침)'),
    ('아로니아열매추출물', '블랙초크베리추출물', '둘 다 Aronia melanocarpa 열매 추출물, INCI 괄호 일반명만 다름'),
    ('당느릅나무뿌리추출물', '느릅나무뿌리추출물', '식약처가 동의어로 둠, 둘 다 Ulmus davidiana 뿌리(var. japonica), 한쪽 INCI 빈칸'),
    # 2026-12-20: 식약처 원본이 두 성분에 같은 CAS 18472-87-2·같은 CI 45410을 둠(용도만 염모제/색소로 다름)
    #   2026-12-21 정정: 적색104호의(1)의 CAS는 제한성분 자료에만 있고 원료성분 목록에는 빈칸 → 사유 문구를 그대로 적음
    #   (_기록/ingredients_ID합침.csv는 덧붙이기만 하는 고정 기록이라 이미 적힌 2건의 사유는 바뀌지 않음)
    #   적색104호의(2)(Phloxine BK, 칼륨염, CAS 75888-73-2)는 다른 염이라 합치지 않음
    ('산성적색92호', '적색104호의(1)', '같은 색소 CI 45410(일본 적색104호의(1) = Phloxine B = Acid Red 92), 식약처 제한성분 자료(mfds_restricted_ingredients.csv) CAS 18472-87-2 같음(원료성분 목록 mfds_ingredient_info.csv에는 적색104호의(1) CAS 빈칸)'),
]
merge_reason = {}
_where = {x['name_ko']: k for k, xs in groups.items() for x in xs}
for keep, drop, why in MANUAL_MERGE:
    kk, dk = _where[keep], _where[drop]
    require(kk != dk, (keep, drop))
    moved = groups.pop(dk)
    for x in moved:
        if x['inci_name'] and x['inci_name'] != groups[kk][0]['inci_name']: x['syn'] = x['syn'] + [x['inci_name']]   # 합친 쪽 INCI 표기는 별칭으로
        merge_reason[x['name_ko']] = why
    for x in groups[kk]:
        if x['name_ko'] == keep: x['forced_head'] = True
    groups[kk].extend(moved)
    for x in moved: _where[x['name_ko']] = kk
ings = []
for key, xs in groups.items():
    head = next((x for x in xs if x.get('forced_head')), None) or min(xs, key=lambda x: (len(x['name_ko']), x['name_ko']))   # 대표 이름: 가장 짧은(일반) 이름, 같으면 가나다순
    others = [x['name_ko'] for x in xs if x is not head]
    xs = [head] + [x for x in xs if x is not head]
    cas = head['cas'] or next((x['cas'] for x in xs if x['cas']), [])   # 대표가 CAS 빈칸이면 합친 행의 CAS 사용
    ing = {'name_ko': head['name_ko'], 'inci_name': head['inci_name'], 'cas': cas,
           'aliases': uniq([s for x in xs for s in x['syn']] + others, drop=[head['name_ko'], head['inci_name']]),
           'member_names': [x['name_ko'] for x in xs]}
    if len(xs) > 1:
        review['중복합침'].append({'대표 name_ko': head['name_ko'], '합친 한글명': ' | '.join(others), 'inci_name': head['inci_name'],
                                 'cas_no': ', '.join(cas), '처리': ('사람 확인 합침: ' + '; '.join(dict.fromkeys(merge_reason[o] for o in others if o in merge_reason))
                                 if any(o in merge_reason for o in others) else '표준 INCI명+CAS 같음' if len({','.join(sorted(x['cas'])) for x in xs}) == 1
                                 else '표준 INCI명 같음 · 한쪽 CAS 빈칸(2026-12-18 2차 검토)') + ' → 1개 ID, 나머지 한글명은 aliases'})
    ings.append(ing)

# ── 2-1. 식약처 원료 목록에 없는 성분 추가 (2026-12-23 사용자 승인) ──
#   식약처 원료성분 목록에는 배합 금지 물질·일부 색소 등이 없어(예: 하이드로퀴논·폼알데하이드) 규제표에 행이 있어도 성분으로 찾지 못했음
#   → ingredients_added.csv(출처: 각국 규제 원문 · 대한화장품협회 사전 · 제품 전성분)를 이어 붙임.
#   "사전에 있음"은 규제를 찾을 수 있다는 뜻이지 사용해도 된다는 뜻이 아님. 묶음 이름·혼합물처럼 한 성분으로 정할 수 없는 것은 넣지 않음
#   - 한글명을 모르면 영문명을 name_ko에 넣음(name_ko_status 칸, _기록/ingredients_검수_추가성분.csv에 표시)
#   - 다른 성분과 함께 쓰는 CAS는 비움(넣으면 기존 CAS 연결이 '후보 여럿'이 되어 끊김)
#   - 협회 사전 이름은 이용 조건 미확인(🟡)이라 저장소에는 코드만 두고 원본에서 읽음. 출처(source_id)도 협회로 둠
KCIA_FILE = '규제표/kcia_ingredient_names_2026-10-28.csv'   # 읽기·8장 기록 같이 씀
K = read(KCIA_FILE)
ADDED = rd(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ingredients_added.csv'))
ADDED_SOURCE = {'규제표': '각국 규제 원문', '협회 사전': '대한화장품협회 성분사전', '제품 전성분': 'Open Beauty Facts'}
_k_by_code = {clean(r['kcia_code']): r for r in K}
_used_name = {n for ing in ings for n in ing['member_names']}
_used_inci = {ing['inci_name'] for ing in ings if ing['inci_name']}
_used_cas = {c for ing in ings for c in cas_numbers(ing['cas'])}
for r in ADDED:
    ko, inci = r['name_ko'], r['inci_name']
    if r['kcia_code']:
        require(r['kcia_code'] in _k_by_code, ('ingredients_added.csv 협회 코드가 원본에 없음', r['kcia_code']))
        ko, inci = clean(_k_by_code[r['kcia_code']]['std_name_ko']), clean(_k_by_code[r['kcia_code']]['std_name_en']).upper()
    cas, bad = parse_cas(r['cas_no'])
    # 식약처 목록이 갱신돼 같은 성분이 들어오면 여기서 멈춤 → ingredients_added.csv에서 그 행을 뺌(ID는 번호표의 이름으로 이어짐)
    require(ko and ko not in _used_name, ('추가 성분 이름이 비었거나 이미 있음', ko))
    require(not inci or inci not in _used_inci, ('추가 성분 INCI가 이미 있음', ko, inci))
    require(not bad and not (cas_numbers(cas) & _used_cas), ('추가 성분 CAS가 틀렸거나 이미 있음', ko, r['cas_no']))
    _used_name.add(ko); _used_cas |= cas_numbers(cas)
    if inci: _used_inci.add(inci)
    ings.append({'name_ko': ko, 'inci_name': inci, 'cas': cas, 'member_names': [ko], 'source_id': source_id(ADDED_SOURCE[r['origin']]),
                 'aliases': uniq([a for a in r['aliases'].split('|') if a], drop=[ko, inci])})
    review['추가성분'].append({'name_ko': ko, 'inci_name': inci, 'cas_no': ', '.join(cas), '출처': r['origin'],
                             '한글명 상태': r['name_ko_status'], '메모': r['note']})

# ── 3. 성분 ID: 번호표가 있으면 재사용, 새 성분은 이어서 부여 (가나다순) ──
MAP = os.path.join(LOG, 'ingredient_id_map.csv')
idmap = {}
if os.path.exists(MAP):
    idmap = {r['name_ko']: r['ingredient_id'] for r in rd(MAP)}
for old, new in renamed.items():   # 이름만 고친 성분은 옛 이름의 ID를 그대로 씀
    if new not in idmap and old in idmap: idmap[new] = idmap[old]
nxt = max([int(v[3:]) for v in idmap.values()] or [0]) + 1
for ing in sorted(ings, key=lambda i: i['name_ko']):
    if ing['name_ko'] not in idmap:
        idmap[ing['name_ko']] = f'ING{nxt:05d}'; nxt += 1
    ing['ingredient_id'] = idmap[ing['name_ko']]
retired = []   # 합쳐져 없어진 ID → 남는 ID (번호표에서 같은 ID를 가리키게 바꿈)
for ing in ings:
    for n in ing['member_names'][1:]:
        if n in idmap and idmap[n] != ing['ingredient_id']:
            retired.append({'없어진 ID': idmap[n], 'name_ko': n, '합친 ID': ing['ingredient_id'], '대표 name_ko': ing['name_ko'],
                            '사유': ('사람 확인 합침(2026-12-18 전수검사): ' + merge_reason[n]) if n in merge_reason else '같은 INCI · 한쪽 CAS 빈칸 → 합침 (2026-12-18 2차 검토)'})
            idmap[n] = ing['ingredient_id']
by_name = {}
for ing in ings:
    for n in ing['member_names']: by_name[n] = ing
by_inci = collections.defaultdict(list)   # 매칭 키(괄호 일반명 제거) → 성분들. 영문 별칭도 키로
for ing in ings:
    for k in {match_key(ing['inci_name'])} | {match_key(a) for a in ing['aliases'] if a.isascii()}:
        if 'source_id' in ing and by_inci.get(k): continue   # 추가 성분은 괄호를 뗀 이름이 기존 성분과 같아도 기존 매칭을 흔들지 않음
        if k and ing not in by_inci[k]: by_inci[k].append(ing)
by_cas = collections.defaultdict(list)
for ing in ings:
    for c in cas_numbers(ing['cas']): by_cas[c].append(ing)

def find(inci, cas_text=''):
    """(후보 목록, 방법) · 이름 우선, 없으면 CAS가 정확히 1개 성분과 맞을 때만"""
    cands = by_inci.get(match_key(inci), []) if inci else []
    want = {c for c in re.findall(r'\d{2,7}-\d{2}-\d', cas_text or '')}
    if len(cands) > 1 and want:   # 후보 여럿이면 CAS 겹치는 것으로 좁힘
        narrowed = [i for i in cands if cas_numbers(i['cas']) & want]
        if narrowed: cands = narrowed
    if cands: return cands, '이름'
    hit = {id(i): i for c in want for i in by_cas.get(c, [])}
    return (list(hit.values()), 'CAS') if len(hit) == 1 else ([], '')

# ── 4. KCIA 표기 (🟡 · kcia_names에만) ──
kcia_by_code = {}
k_match = k_tight = k_manual = k_old = 0
# 2026-12-18: KCIA 옛 이름 칸은 '|'로 여러 이름을 구분 → 나눔
# 2026-12-21 (047cb02 재검토 2차): ① ' |'처럼 '|' 앞에 공백이 있으면 split_names가 칸 안 줄넘김으로 보고 다시 이어 붙였음
#   (556·18372 'Poria Cocos Extract |Poria Cocos Sclerotium Extract' → 한 이름) → '|' 앞뒤 공백째 구분자로
#   ② 쉼표 뒤가 'Decamphorised'처럼 처리 상태 한 단어(-ised/-ized/-ed)면 앞 이름의 일부(16608 'Cinnamomum Camphora Wood Oil, Decamphorised')
def kcia_split(s):
    out = []
    for p in split_names(re.sub(r'\s*\|\s*', '\n', s or '')):
        if out and re.fullmatch(r'[A-Z][a-z]+(?:ised|ized|ed)', p): out[-1] += ', ' + p
        else: out.append(p)
    return out
# 2026-12-18 사람 확인: 자동 매칭 실패했지만 같은 성분인 KCIA 원본 4건 → kcia_names에만 연결
#   10549·22010: KCIA 원본 이름 끝 잘림(앞부분 식약처 표준명과 같음) · 21923: '물' ↔ '정제수'만 다름
#   22663: '광엽발계' = '중국토복령'(둘 다 Smilax glabra, 식약처 목록에 두 이름 다 있음)
KCIA_MANUAL = {'10549': 'ING00003', '22010': 'ING12570', '21923': 'ING00487', '22663': 'ING05028',
               # 2026-12-18: 같은 '이름 끝 잘림' 유형 3건(앞부분 전체 일치)
               '6681': 'ING10312', '7214': 'ING06638', '21823': 'ING07847'}
# 2026-12-18: KCIA 원본 CSV 옮겨 적기 오류 — 앞 행 영문 꼬리가 붙음 → PDF(표준화명칭 쪽 1305·1347)대로
KCIA_FIX = {'22273': {'std_name_en': ''},   # 2026-12-21 (80d7209 최종 검토): 원문(PDF 1409쪽) 영문명이 붉가시나무열매추출물(22522) 것과 같음 — 원문 오류라 비움
            '18358': {'std_name_en': 'Polygonatum Officinale Rhizome/Root Extract', 'old_name_en': 'Polygonatum Officinale Rhizome/Root Extract'},
            '18950': {'std_name_en': 'Cupressus Lusitanica Branch/Leaf Oil'}}
by_id = {i['ingredient_id']: i for i in ings}
# 2026-12-21: KCIA_MANUAL의 성분 ID는 번호표(_기록/ingredient_id_map.csv)가 있을 때만 그 성분 — 번호표 없이 처음부터 돌리면
#   가나다순으로 ID가 새로 매겨져 엉뚱한 성분에 KCIA 표기가 붙었음 → 대표 한글명 앞부분이 다르면 멈춤
KCIA_MANUAL_KO = {'10549': '(국화꽃/잎가루)/(제비꽃꽃/잎가루)', '22010': '오갈피나무열매/쇠무릎잎', '21923': '[(영지버섯균사체/현미발효물)',
                  '22663': '맥아/(울금뿌리/비파나무잎', '6681': '아세토박터/아스퍼질러스', '7214': '복수초/으름덩굴', '21823': '석창포뿌리/구릿대뿌리'}
require(KCIA_MANUAL.keys() == KCIA_MANUAL_KO.keys(), 'KCIA_MANUAL과 KCIA_MANUAL_KO 코드가 다름')
for code, iid in KCIA_MANUAL.items():
    require(iid in by_id and by_id[iid]['name_ko'].startswith(KCIA_MANUAL_KO[code]),
            f"KCIA_MANUAL {code}→{iid} 이름이 '{KCIA_MANUAL_KO[code]}…'가 아님 — _기록/ingredient_id_map.csv(유지 파일)가 빠졌는지 확인")
# 2026-12-18: PDF 줄바꿈이 띄어쓰기로 남은 곳만 붙임(같은 원본 행의 옛 이름 칸은 붙어 있음)
KCIA_SPACE_FIX = {'22663': [('헛개나무열 매', '헛개나무열매'), ('수크로 오스', '수크로오스')]}
tight = lambda s: re.sub(r'[^0-9A-Z]', '', (s or '').upper())
by_tight = collections.defaultdict(list)
for ing in ings:
    if tight(ing['inci_name']): by_tight[tight(ing['inci_name'])].append(ing)
by_ko_tight = collections.defaultdict(list)
for ing in ings:
    for n in ing['member_names']: by_ko_tight[re.sub(r'\s', '', n)].append(ing)
by_ko_exact = collections.defaultdict(list)
for ing in ings:
    for n in ing['member_names']: by_ko_exact[n].append(ing)
for r in K:
    r = {**r, **KCIA_FIX.get(clean(r['kcia_code']), {})}
    ko, en = clean(r['std_name_ko']), clean(r['std_name_en']).upper()
    ing = by_name.get(ko)
    if not ing and en:
        c, _ = find(en); ing = c[0] if len(c) == 1 else None
    if not ing and en:   # 2026-12-18 2차 검토: 'A|B' 여러 이름, 원본 띄어쓰기 빠짐(FERMENTFILTRATE) → 공백·기호 무시 키로 1개만 맞을 때
        c = {i['ingredient_id']: i for e in en.split('|') for i in by_tight.get(tight(e), [])}
        if not c: c = {i['ingredient_id']: i for i in by_ko_tight.get(re.sub(r'\s', '', ko), [])}   # 한글명 안 띄어쓰기 차이(원본 줄바꿈)
        ing = next(iter(c.values())) if len(c) == 1 else None
        if ing: k_tight += 1
    if not ing:   # 2026-12-18: KCIA 옛 이름이 식약처 표준명과 정확히 같고 1개로만 맞을 때(명칭 변경 전 이름)
        c = {i['ingredient_id']: i for o in kcia_split(r['old_name_ko']) for i in by_ko_exact.get(o, [])}
        ing = next(iter(c.values())) if len(c) == 1 else None
        if ing: k_old += 1
    if not ing and clean(r['kcia_code']) in KCIA_MANUAL:   # 2026-12-18 사람 확인 4건
        ing = by_id[KCIA_MANUAL[clean(r['kcia_code'])]]; k_manual += 1
    kcia_by_code[clean(r['kcia_code'])] = ing
    if not ing:
        review['매칭실패'].append({'원천': 'KCIA 성분사전', '값': f'{ko} / {en}', '사유': '식약처 표준명·INCI와 일치 없음'}); continue
    k_match += 1
    for bad, good in KCIA_SPACE_FIX.get(clean(r['kcia_code']), []): ko = ko.replace(bad, good)
    names = [ko] + kcia_split(r['std_name_en']) + kcia_split(r['old_name_ko']) + kcia_split(r['old_name_en'])
    ing.setdefault('kcia', []).extend(names)
KCIA_CUT = []
# 2026-12-21 (047cb02 재검토): KCIA 같은 행의 표준명 ↔ 옛 이름 쌍(이름 변경)은 앞부분이 같아도 잘린 이름이 아님
#   예: 10507 '에스에이치-올리고펩타이드-83'(옛 이름) → '…-83에스피'(표준명), 24315 '하이드롤라이즈드곰피'(표준명) ← '…곰피잎/줄기'(옛 이름)
_sqk = lambda x: re.sub(r'\s', '', x or '').upper()
KCIA_RENAME = set()
for _r in K:
    for _a, _b in (('std_name_ko', 'old_name_ko'), ('std_name_en', 'old_name_en')):
        for _o in kcia_split(_r.get(_b)):
            if _r.get(_a) and _o: KCIA_RENAME |= {(_sqk(_r[_a]), _sqk(_o)), (_sqk(_o), _sqk(_r[_a]))}
for ing in ings:
    # 2026-12-18: KCIA 원본은 PDF 줄바꿈 자리 띄어쓰기가 빠져 단어가 붙음('ScutellariaBaicalensis')
    #   → 띄어쓰기·대소문자만 다르고 표준명·INCI·별칭과 같은 KCIA 표기는 넣지 않음(같은 이름의 깨진 표기). 다른 이름은 그대로
    known = {re.sub(r'\s', '', x).upper() for x in [ing['name_ko'], ing['inci_name']] + ing['aliases']}
    ing['kcia_names'] = [x for x in uniq(ing.get('kcia', []), drop=[ing['name_ko'], ing['inci_name']] + ing['aliases'])
                         if re.sub(r'\s', '', x).upper() not in known]
    # 2026-12-21 (1d0a6ea 독립 검토): KCIA 원본 PDF 칸 경계에서 끝이 잘린 이름('…밀가루추', '…/자주괴')이 들어감 →
    #   같은 성분의 더 긴 이름(표준명·INCI·별칭·다른 KCIA 이름)의 앞부분이면서 ① '/'로 이은 40자 넘는 여러 원료 이름이거나
    #   ② 한글 낱말 중간에서 끊긴 것('…올리고펩타이드-83' + '에스피')이면 뺌. 그런 성분은 같은 줄의 영문 앞부분 이름도 같이 뺌.
    #   'Sempervivum Tectorum'(+EXTRACT)·'Carica Papaya'처럼 짧은 영문 식물명·염 앞 이름은 KCIA 원래 표기일 수 있어 둠
    sq = lambda x: re.sub(r'\s', '', x).upper()
    alln = {sq(x) for x in [ing['name_ko'], ing['inci_name']] + ing['aliases'] + ing['kcia_names']}
    def _rest(x): return [y[len(sq(x)):] for y in alln if len(y) > len(sq(x)) + 1 and y.startswith(sq(x)) and (sq(x), y) not in KCIA_RENAME]
    cut = [x for x in ing['kcia_names'] if any(('/' in x and len(x) >= 40) or re.match(r'[가-힣]', r) for r in _rest(x))]
    if cut: cut += [x for x in ing['kcia_names'] if x not in cut and x.isascii() and _rest(x)]
    # 2026-12-21 (047cb02 재검토): 영문 '/' 여러 원료 이름이 철자 차이('Atractyloides'·'Schizandra')로 앞부분 판정에 안 걸린 것 —
    #   글자만 남겨 INCI 앞부분과 거의 같고(0.9 이상) INCI보다 4글자 넘게 짧으면(끝 'Extract' 빠짐 등) 끝이 잘린 것으로 봄
    _ak = lambda x: re.sub(r'[^A-Z0-9]', '', x.upper())
    ik = _ak(ing['inci_name'])
    cut += [x for x in ing['kcia_names'] if x not in cut and x.isascii() and '/' in x and len(x) >= 40 and len(ik) > len(_ak(x)) + 3
            and not ik.endswith(_ak(x)[-12:])   # 끝이 INCI 끝과 같으면 다 적힌 이름(ING04137 'Raspberry'↔'RUBUS COREANUS'처럼 중간 표기만 다름)
            and difflib.SequenceMatcher(None, _ak(x), ik[:len(_ak(x))], autojunk=False).ratio() >= 0.9]
    if cut: KCIA_CUT.append((ing.get('ingredient_id') or ing['name_ko'][:20], [x[-25:] for x in cut]))
    ing['kcia_names'] = [x for x in ing['kcia_names'] if x not in cut]
print('KCIA 잘린 이름 뺌', len(KCIA_CUT)); [print('  ', k) for k in KCIA_CUT]

# ── 5. 효능: CosIng 기능 → 효능 코드 · 식약처 기능성 고시 ──
FUNC2EFFECT = {
    'HUMECTANT': '보습', 'MOISTURISING': '보습', 'SKIN CONDITIONING - HUMECTANT': '보습',
    'SKIN PROTECTING': '장벽', 'SKIN CONDITIONING - OCCLUSIVE': '장벽', 'SKIN CONDITIONING - EMOLLIENT': '장벽', 'REFATTING': '장벽',
    'SOOTHING': '진정', 'ANTIOXIDANT': '항산화', 'KERATOLYTIC': '각질', 'BLEACHING': '미백', 'ANTI-SEBORRHEIC': '피지',
}
def add_effect(ing, code, basis):
    e = ing.setdefault('effects', collections.OrderedDict())
    e.setdefault(code, {'근거': [], '논문 수': None, '검수': '자동 매핑'})
    if basis not in e[code]['근거']: e[code]['근거'].append(basis)

core_ids = set()
KERATO_FILE = '성분효능/cosing_keratolytic_candidates_2026.csv'   # 읽기·8장 기록 같이 씀
for fn, col in (('성분효능/cosing_core_functions.csv', 'inci_cosing'), (KERATO_FILE, 'inci')):
    for r in read(fn):
        inci = clean(r[col]).upper()
        label = f"{r.get('core_id', r.get('cosing_id'))} {inci or '(INCI 없음)'}"
        targets, how = find(inci, r.get('cas', ''))
        if not targets:
            review['매칭실패'].append({'원천': os.path.basename(fn), '값': label,
                                    '사유': '식약처 원료성분에 INCI·CAS 일치 없음' + (f" · {r['note']}" if r.get('note') else '')}); continue
        if len(targets) > 1:
            review['매칭실패'].append({'원천': os.path.basename(fn), '값': label,
                                    '사유': f"후보 {len(targets)}개({', '.join(t['name_ko'] for t in targets)}) → 모두 반영, 확인 필요"})
        elif how == 'CAS':
            review['매칭실패'].append({'원천': os.path.basename(fn), '값': label, '사유': f"이름 불일치 · CAS로 매칭 → {targets[0]['name_ko']}, 확인 필요"})
        for ing in targets:
            for f in (clean(x).upper() for x in r['functions'].split(';')):
                if f in FUNC2EFFECT: add_effect(ing, FUNC2EFFECT[f], f'CosIng {f}')
            if r.get('core_id', '').startswith('C'):
                ing['is_core'] = True; core_ids.add(r['core_id'])

F = read('성분효능/기능성화장품_고시/kr_functional_ingredients_annex4.csv')
FUNC_TYPE2EFFECT = {'미백': '미백', '주름개선': '주름', '자외선차단': '자외선'}   # 선크림은 범위 밖이지만 성분 설명에는 씀(2026-12-23 사용자 결정, 추천 순서는 맨 뒤)
n_func = 0
for r in F:
    name = clean(r['name_ko'])
    if not name or '삭제' in name: continue
    n_func += 1
    ing = by_name.get(name) or kcia_by_code.get(clean(r['kcia_code']))
    if not ing:   # 2026-12-18 2차 검토: 괄호 설명·"및 그 염류" 떼고 다시 (예: 폴리실리콘-15(디메치코디에칠벤잘말로네이트))
        ing = by_name.get(clean(re.sub(r'\([^)]*\)', '', re.sub(r'\s*및\s*그\s*염류\s*$', '', name))))
    if not ing and clean(r['inci_en_kcia']):
        c, _ = find(clean(r['inci_en_kcia'])); ing = c[0] if len(c) == 1 else None
    if not ing:
        review['매칭실패'].append({'원천': '기능성 고시 별표4', '값': name, '사유': '식약처 표준명·KCIA 코드·INCI와 일치 없음'}); continue
    ftype = clean(r['functional_type']); limit = re.sub(r'\s*%', '%', clean(r['content_limit']))
    ing.setdefault('kr_func', []).append(f'{ftype} {limit}'.strip())
    if ftype in FUNC_TYPE2EFFECT: add_effect(ing, FUNC_TYPE2EFFECT[ftype], f'식약처 기능성 고시({ftype})')
    if clean(r.get('changed_in_2026_75(2027-11-11)', '')):
        ing.setdefault('kr_func_note', []).append(f"2027-11-11 개정 예정: {clean(r['changed_in_2026_75(2027-11-11)'])}")

# ── 6. 결과 행 ──
COLS = table_cols('ingredients')
SOURCE_ID = source_id('식약처 공공데이터 OpenAPI')   # 원료성분·사용제한·제조업·CGMP
# 성분 그룹: 전처리데이터/rules.csv의 그룹 정의(INCI 정규식, 06_rules.py가 만듦)로 매칭. 없으면 비워 둠
GROUP_RX = []
RULES = os.path.join(OUT, 'rules.csv')
# 2026-12-20: 03은 06이 만든 rules.csv의 그룹 정의를 읽음 → 06을 03보다 먼저(README 순서)
# 2026-12-21: 전에는 없으면 안내만 하고 group_ids를 비운 채 끝나 검증도 통과했음 → 멈춤
require(os.path.exists(RULES), f'{RULES} 없음 — 06_rules.py를 먼저 돌릴 것(README 실행 순서). 없으면 group_ids가 모두 빈칸이 됨')
# 2026-12-21 (처음부터 독립 검토): 이전 실행의 rules.csv가 남아 있으면 06을 건너뛰어도 멈추지 않았음
#   → 02가 쓴 sources.csv보다 먼저 쓰인 rules.csv면 이번 실행에서 06을 안 돌린 것으로 보고 멈춤(README 순서 01→02→06→03)
_src = os.path.join(OUT, 'sources.csv')
require(not os.path.exists(_src) or os.path.getmtime(RULES) >= os.path.getmtime(_src),
        f'{RULES}가 sources.csv보다 오래됨 — 02 다음에 06_rules.py를 다시 돌릴 것(README 실행 순서)')
if True:
    GROUP_RX = [(r['rule_id'][2:], re.compile(r['target_a'])) for r in rd(RULES, 'utf-8') if r['rule_type'] == 'group']
def group_ids(inci):
    return [g for g, rx in GROUP_RX if inci and rx.search(inci)]
rows = []
for ing in sorted(ings, key=lambda i: i['ingredient_id']):
    effects = ing.get('effects', {})
    basis = {k: v for k, v in effects.items()}
    if ing.get('kr_func_note'): basis['_note'] = ing['kr_func_note']
    kf = '; '.join(dict.fromkeys(ing.get('kr_func', [])))
    rows.append({
        'ingredient_id': ing['ingredient_id'], 'name_ko': ing['name_ko'], 'inci_name': ing['inci_name'],
        'cas_no': ', '.join(ing['cas']), 'aliases': pg_array(ing['aliases']), 'kcia_names': pg_array(ing['kcia_names']),
        'search_text': ' '.join(uniq([ing['name_ko'], ing['inci_name']] + ing['aliases'])),
        'effect_codes': pg_array(list(effects)), 'effect_basis': json.dumps(basis, ensure_ascii=False) if basis else '',
        'kr_functional': kf, 'group_ids': pg_array(group_ids(ing['inci_name'])), 'is_core': 'true' if ing.get('is_core') else 'false', 'source_id': ing.get('source_id', SOURCE_ID),
    })

# ── 7. 설계 제약 검사 ──
ids = [r['ingredient_id'] for r in rows]
require(len(ids) == len(set(ids)) and all(re.fullmatch(r'ING\d{5}', i) for i in ids))
# 설계 길이보다 긴 원본 값은 자르지 않고 그대로 두고 검수 목록에 기록 (설계 변경은 사용자 확인 사항)
for r in rows:
    require(r['name_ko'])
    for c, n, ln in long_cols('ingredients', r):
        review['길이초과'].append({'ingredient_id': r['ingredient_id'], '열': c, '설계 길이': n, '실제 길이': ln, '값': r[c], '처리': '원본 그대로 유지(자르지 않음) · DB 설계(data/pipelines/db_design/schema_spec.py) 길이 초과 — 설계 확인 필요'})
keys = collections.Counter((r['inci_name'], r['cas_no']) for r in rows if r['inci_name'])
require(max(keys.values()) == 1, '표준 INCI명+CAS 중복 남음')


write(os.path.join(OUT, 'ingredients.csv'), rows, COLS)
write(MAP, [{'ingredient_id': v, 'name_ko': k} for k, v in sorted(idmap.items(), key=lambda kv: kv[1])], ['ingredient_id', 'name_ko'], bom=True)
REVIEW_FILES = {'중복합침': 'ingredients_검수_중복합침.csv', 'CAS': 'ingredients_검수_CAS.csv',
                '매칭실패': 'ingredients_검수_매칭실패.csv', '필수값누락': 'ingredients_제외_필수값누락.csv', '길이초과': 'ingredients_검수_길이초과.csv',
                'INCI번호': 'ingredients_검수_INCI번호.csv', '추가성분': 'ingredients_검수_추가성분.csv'}
# 2026-12-18: 검수 파일에 사람이 덧붙인 'Claude 2차 의견' 열은 다시 돌려도 같은 행에 유지
KEEP_COL, KEEP_KEY = 'Claude 2차 의견', {'매칭실패': ('원천', '값'), '중복합침': ('대표 name_ko',)}
for k, fn in REVIEW_FILES.items():
    if not review[k]: continue
    cols = list(review[k][0]); path = os.path.join(LOG, fn)
    if k in KEEP_KEY and os.path.exists(path):
        old = rd(path)
        if old and KEEP_COL in old[0]:
            note = {tuple(o[c] for c in KEEP_KEY[k]): o[KEEP_COL] for o in old}
            for x in review[k]: x[KEEP_COL] = note.get(tuple(x[c] for c in KEEP_KEY[k]), '')
            cols.append(KEEP_COL)
    write(path, review[k], cols, bom=True)
# 2026-12-20: ID합침.csv는 고정 기록 파일 — 번호표(ingredient_id_map.csv)가 이미 합친 ID를 가리키면 다음 실행에서는
#   새로 합칠 것이 없으므로, 덮어쓰지 않고 기존 기록에 새 합침만 덧붙임(번호표 없이 처음부터 돌리면 합침 기록이 생기지 않으니 이 파일을 지우지 말 것)
RETIRED = os.path.join(LOG, 'ingredients_ID합침.csv')
if retired:
    old = rd(RETIRED) if os.path.exists(RETIRED) else []
    seen = {r['없어진 ID'] for r in old}
    write(RETIRED, old + [r for r in retired if r['없어진 ID'] not in seen], list(retired[0]), bom=True)

# ── 8. 8장 기록 ──
n_core = sum(r['is_core'] == 'true' for r in rows)
n_merged_rows = sum(len(i['member_names']) for i in ings if len(i['member_names']) > 1)
fail = collections.Counter(x['원천'] for x in review['매칭실패'] if '후보' not in x['사유'])
update_record('ingredients', {
    '테이블': 'ingredients',
    '원본 파일': f'원본데이터/성분효능/식약처_API/mfds_ingredient_info.csv · {KCIA_FILE} · 성분효능/기능성화장품_고시/kr_functional_ingredients_annex4.csv · 성분효능/cosing_core_functions.csv · {os.path.basename(KERATO_FILE)}',
    '원본 행 수': f'{n_raw} + 제한성분 자료에서 {len(RESTRICTED_ADD)} + 추가 {len(ADDED)}(ingredients_added.csv) (KCIA {len(K)} · 기능성 {len(F)} · CosIng 핵심 63 · 각질 21)',
    '결과 행 수': len(rows),
    '제외 행 수와 사유': f"필수값 누락 {len(review['필수값누락'])} · 중복 합침 {len(review['중복합침'])}묶음({n_merged_rows}행 → {len(review['중복합침'])}행, 표준 INCI명+CAS)",
    '매칭률': f"KCIA → 성분 {k_match}/{len(K)} ({k_match/len(K):.1%}) · 기능성 고시 {n_func - fail['기능성 고시 별표4']}/{n_func} · 핵심 성분 {len(core_ids)}/60",
    '결측(미확인) 수': f"INCI 없음 {sum(not r['inci_name'] for r in rows)} · CAS 없음 {sum(not r['cas_no'] for r in rows)} · 효능 없음 {sum(not r['effect_codes'] for r in rows)} · 그룹 없음 {sum(not r['group_ids'] for r in rows)}(그룹 정의 {len(GROUP_RX)}개로 매칭)",
    '사람 검수 필요 수': f"중복 합침 {len(review['중복합침'])} · CAS 문제 {len(review['CAS'])} · 매칭 실패·후보 여럿 {len(review['매칭실패'])} · 설계 길이 초과 {len(review['길이초과'])}(성분 {len({x['ingredient_id'] for x in review['길이초과']})}개)",
    '처리 일시': today,
})
print(f"ingredients.csv {len(rows)}행 (원본 {n_raw}) · 중복 합침 {len(review['중복합침'])}묶음 · 핵심 {n_core} · KCIA 매칭 {k_match}/{len(K)} · "
      f"효능 있음 {sum(bool(r['effect_codes']) for r in rows)} · 기능성 {sum(bool(r['kr_functional']) for r in rows)} · "
      f"검수: CAS {len(review['CAS'])} · 매칭실패 {len(review['매칭실패'])} · CAS빈칸 합침 {n_blank_merged} · ID 합침 {len(retired)} · KCIA 공백무시 매칭 {k_tight} · KCIA 사람확인 연결 {k_manual} · KCIA 옛이름 연결 {k_old}")
