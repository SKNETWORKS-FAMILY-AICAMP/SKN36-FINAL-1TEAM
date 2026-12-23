# 11. 성분 별칭 표 — 성분 하나의 여러 이름(표준 한글명·INCI·동의어·KCIA 표기·규제 원문 표기·일상 표기)을 한 표로 펼침
# 2026-12-22 사용자 승인("#22로 옮겨서 추가", "1번부터 시작"):
#   전에는 데이터 담당자 PC의 저장소 밖 스크립트(코드/전처리/12_name_links.py)가 이 파일을 만들었고, 백엔드 성분 찾기(TL-02·03)가 읽음.
#   그 스크립트 중 별칭 표 부분만 지금 01~10 결과에 맞춰 옮기고, 상담에서 쓰는 일상 표기(살리실산·히알루론산·디메치콘 등)를 더함.
#   12의 규제 행 재연결·규제 전용 성분(INR)·11의 농도 단위 변환은 DB 설계를 먼저 정한 뒤 따로 옮긴다(이번 범위 아님).
# 입력: 전처리데이터/ingredients.csv(03), regulations.csv(05)
# 출력: 전처리데이터/ingredient_aliases.csv   이름 → 성분 ID (DB 설계의 ingredient_aliases 표. 2026-12-22 표 추가 — 전에는 파일만 있었음)
#       _기록/ingredient_aliases_일상표기_제외.csv   규칙으로 만들었지만 다른 성분 이름과 겹치거나 두 성분에서 나와 버린 이름
# 원칙: 한 이름(비교 키)이 두 성분을 가리키면 규칙으로 만든 이름은 버림. 원천 자료의 이름(표준명·동의어 등)은 원천 그대로 둠
#       KCIA 표기(🟡)는 이름 매칭에만 쓰고 RAG·학습셋에는 넘기지 않음(sources 이용 범위) — kind 칸으로 구분
import collections, os, re
import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
from _common import OUT, LOG, today, rd, write, update_record, table_cols, check_len, require
from _matching import everyday_variants, name_key, pg_list

COLS = table_cols('ingredient_aliases')   # 표준 한글명·INCI는 ingredients에 있으므로 이 표에는 두지 않음
ING = rd(os.path.join(OUT, 'ingredients.csv'))
REG = rd(os.path.join(OUT, 'regulations.csv'))
INFO = {r['ingredient_id']: r for r in ING}
require(len(INFO) == len(ING), 'ingredients.csv 성분 ID 중복')

rows, seen = [], set()


def add(name, iid, kind, method=''):
    """별칭 한 행. 같은 성분·같은 비교 키는 한 번만(먼저 넣은 종류가 남음)"""
    name = (name or '').strip()
    key = name_key(name)
    if not key or (iid, key) in seen:
        return
    seen.add((iid, key))
    rows.append({'alias': name, 'alias_key': key, 'lang': 'ko' if re.search(r'[가-힣]', name) else 'en', 'ingredient_id': iid,
                 'kind': kind, 'method': method})


# ── 1. 원천 자료의 이름 ──
for r in ING:
    iid = r['ingredient_id']
    add(r['name_ko'], iid, '표준 한글명')
    add(r['inci_name'], iid, '표준 INCI')
    for a in pg_list(r['aliases']):
        add(a, iid, '별칭')
    for a in pg_list(r['kcia_names']):
        add(a, iid, '대한화장품협회 표기')
# 규제 원문 표기: 05가 성분에 연결한 행의 원문 이름. 같은 원문 이름이 여러 성분에 연결된 경우(염·구성원으로 나눈 행)는 넣지 않음
reg_ids = collections.defaultdict(set)
for r in REG:
    if r['ingredient_id'] in INFO and r['raw_name'].strip():
        reg_ids[r['raw_name'].strip()].add(r['ingredient_id'])
n_reg_multi = 0
for name in sorted(reg_ids):
    ids = reg_ids[name]
    if len(ids) == 1:
        add(name, next(iter(ids)), '규제 원문 표기', '05 연결')
    else:
        n_reg_multi += 1

# ── 2. 일상 표기: 표준 한글명에 표기 규칙 적용 ──
taken = collections.defaultdict(set)   # 비교 키 → 원천 이름이 가리키는 성분
for a in rows:
    taken[a['alias_key']].add(a['ingredient_id'])
made = collections.defaultdict(dict)   # 비교 키 → {성분 ID: (이름, 규칙)}
for r in ING:
    for v, how in everyday_variants(r['name_ko']):
        made[name_key(v)].setdefault(r['ingredient_id'], (v, how))
dropped, n_same = [], 0
for key in sorted(made):
    by = made[key]
    if key in taken:
        if set(by) == taken[key]:
            n_same += 1   # 이미 원천 자료에 같은 이름이 있음(예: 별칭 '히알루론산') → 더할 것 없음
            continue
        why = '다른 성분의 원천 이름과 같음 ' + ','.join(sorted(taken[key] - set(by)) or sorted(taken[key]))
    elif len(by) > 1:
        why = f'두 성분 이상에서 나옴 {len(by)}개'
    else:
        iid, (v, how) = next(iter(by.items()))
        add(v, iid, '일상 표기(규칙)', how)
        continue
    for iid, (v, how) in sorted(by.items()):
        dropped.append({'일상 표기': v, '성분 ID': iid, '표준 한글명': INFO[iid]['name_ko'], '규칙': how, '제외 사유': why})

# ── 2-2. 흔히 부르는 이름: 규칙으로 만들 수 없어 사람이 정한 이름 → 표준 INCI ──
# 2026-12-23 사용자 승인: 백엔드 catalog.COMMON_NAMES에만 있던 통칭과 자주 쓰는 제품 문구를 표에도 넣음(Neo4j 등 다른 곳에서도 같은 이름으로 찾게).
#   겹치는 이름은 백엔드와 같은 성분을 가리킴. 여러 성분을 묶어 부르는 이름(세라마이드·AHA·쑥·콜라겐 등)은 하나로 정할 수 없어 넣지 않음
COMMON_NAMES = {
    'CENTELLA ASIATICA EXTRACT': ('시카', '센텔라', '병풀', 'CICA'),
    'HOUTTUYNIA CORDATA EXTRACT': ('어성초',),
    'MELALEUCA ALTERNIFOLIA (TEA TREE) LEAF OIL': ('티트리', '티트리오일', 'Tea Tree Oil'),
    'ASCORBIC ACID': ('비타민C', 'Vitamin C'), 'RETINOL': ('비타민A', 'Vitamin A'), 'TOCOPHEROL': ('비타민E', 'Vitamin E'),
    'PANTHENOL': ('비타민B5', 'Vitamin B5'), 'NIACINAMIDE': ('비타민B3', 'Vitamin B3', '니코틴아마이드', 'Nicotinamide'),
    'LACTIC ACID': ('젖산',), 'TRANEXAMIC ACID': ('트라넥삼산',), 'SODIUM DNA': ('PDRN',), 'SH-OLIGOPEPTIDE-1': ('EGF',),
    'NICOTINAMIDE ADENINE DINUCLEOTIDE': ('NAD', 'NAD+'), 'CERAMIDE NP': ('세라마이드NP',), 'SNAIL SECRETION FILTRATE': ('달팽이점액', 'Snail Mucin'),
    'PROPOLIS EXTRACT': ('프로폴리스',), 'BUTYROSPERMUM PARKII (SHEA) BUTTER': ('Shea Butter',), 'BENZOYL PEROXIDE': ('BPO',),
}
by_inci = collections.defaultdict(list)
for r in ING:
    if r['inci_name']: by_inci[r['inci_name'].upper()].append(r['ingredient_id'])
key_ids = collections.defaultdict(set)
for a in rows: key_ids[a['alias_key']].add(a['ingredient_id'])
for inci, names in COMMON_NAMES.items():
    require(len(by_inci[inci]) == 1, ('흔한 이름의 INCI가 성분 하나가 아님', inci, by_inci[inci]))
    iid = by_inci[inci][0]
    for name in names:
        require(key_ids[name_key(name)] <= {iid}, ('흔한 이름이 다른 성분의 이름과 같음', name, sorted(key_ids[name_key(name)])))
        add(name, iid, '흔한 이름(지정)', '사람이 정한 통칭')
        key_ids[name_key(name)].add(iid)

# ── 3. 검사·쓰기 ──
by_kind = collections.Counter(a['kind'] for a in rows)
require(by_kind['표준 한글명'] == len(ING), ('표준 한글명이 모든 성분에 한 번씩이어야 함', by_kind['표준 한글명'], len(ING)))
everyday_ids = collections.defaultdict(set)
for a in rows:
    everyday_ids[a['alias_key']].add(a['ingredient_id'])
require(all(len(everyday_ids[a['alias_key']]) == 1 for a in rows if a['kind'] in ('일상 표기(규칙)', '흔한 이름(지정)')),
        '일상 표기·흔한 이름이 두 성분 이상을 가리킴')
rows.sort(key=lambda a: (a['ingredient_id'], ['표준 한글명', '표준 INCI', '별칭', '대한화장품협회 표기', '규제 원문 표기',
                                               '일상 표기(규칙)', '흔한 이름(지정)'].index(a['kind']), a['alias_key']))
for r in rows: check_len('ingredient_aliases', r)
write(os.path.join(OUT, 'ingredient_aliases.csv'), rows, COLS)
write(os.path.join(LOG, 'ingredient_aliases_일상표기_제외.csv'), dropped, ['일상 표기', '성분 ID', '표준 한글명', '규칙', '제외 사유'], bom=True)
update_record('ingredient_aliases', {
    '테이블': 'ingredient_aliases', '원본 파일': '전처리데이터/ingredients.csv · regulations.csv',
    '원본 행 수': f'성분 {len(ING)} · 규제 {len(REG)}',
    '결과 행 수': f'{len(rows)} (' + ' · '.join(f'{k} {n}' for k, n in by_kind.most_common()) + ')',
    '제외 행 수와 사유': f'일상 표기 {len(dropped)}개(다른 성분 이름과 겹침·두 성분에서 나옴) · 원천에 이미 있음 {n_same} · 여러 성분에 연결된 규제 원문 이름 {n_reg_multi}',
    '매칭률': '-', '결측(미확인) 수': '-', '사람 검수 필요 수': f'일상 표기 제외 목록 {len(dropped)}', '처리 일시': today})
print('별칭', len(rows), dict(by_kind.most_common()))
print('일상 표기 제외', len(dropped), '· 원천에 이미 있음', n_same, '· 여러 성분 규제 원문 이름', n_reg_multi)
