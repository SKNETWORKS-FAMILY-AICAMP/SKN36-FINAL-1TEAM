# 전처리 결과 검증 (이슈 #22) — 전처리를 모두 돌린 뒤 실행
#   순서(README '실행'과 같음): 01~12 → apply_* 3개 → 26·27·13·15·17·22·25·29
#   python -X utf8 verify_outputs.py --data-dir <데이터 폴더> [--out-dir <결과 폴더>] [--write-manifest [--force]]
#   새 논문을 붙인 폴더(add_approved_papers.py)는 --base-dir <붙이기 전 결과 폴더>를 더한다. manifest는 붙이기 전 폴더와 견준다
# 검사: 열 목록·순서(DB 설계와 같음), 빈 테이블, 필수 칸, VARCHAR 길이, 기본키 중복, 외래키(같은 결과 안),
#       이유 없는 빈칸(blank_reasons.csv), 단서가 있는 빈칸(blank_hints.csv), 수출 실적 중복(ux_market_export와 같은 기준), 수출 실적 = 관세청 14개국 원본, manifest(행 수·SHA-256) 대조
# 결과 파일은 저장소 밖에 있으므로, 같은 결과인지는 manifest.json(이 폴더, 커밋함)으로 확인한다.
import csv, hashlib, json, os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I에서도 _common을 찾게
import _limits
from _common import EVIDENCE_LABELS as LABELS, EVIDENCE_NUMBER_KINDS as NUMBER_KINDS, EVIDENCE_RANKS, EVIDENCE_RELATIONS as RELATIONS, PAPER_BASIS, PRODUCT_TYPES, OUT, RAW, SOURCE_VALUES, _TABLES, COL_LEN, reg_id, table_cols
from _matching import PAPER_ID
from _blank_hints import check_hints, read_hints
from _blank_reasons import check_blanks, read_reasons
from _regulation_scope import missing_scope_notes
from _added_rows import GROWN, changed_rows
from _common import _arg, rd
from _common import CUSTOMS_DIR, EXPORT_HS, TARGET_COUNTRIES, customs_file, newest   # 관세청 원본 파일 이름

csv.field_size_limit(10**9)
MANIFEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'manifest.json')
# 결과 파일 → DB 테이블 (market_export·market_indicators는 같은 테이블을 04·08이 나눠 만듦)
FILES = {
    'countries.csv': 'countries', 'sources.csv': 'sources', 'ingredients.csv': 'ingredients',
    'regulations.csv': 'regulations', 'rules.csv': 'rules', 'papers.csv': 'papers',
    'market_export.csv': 'market_indicators', 'market_indicators.csv': 'market_indicators',
    'manufacturers.csv': 'manufacturers', 'product_type_ingredients.csv': 'product_type_ingredients',
    'ingredient_co_use.csv': 'ingredient_co_use', 'ingredient_aliases.csv': 'ingredient_aliases', 'evidence.csv': 'evidence',
    'market_entry_checks.csv': 'market_entry_checks', 'ingredient_related.csv': 'ingredient_related',
    'price_bands.csv': 'price_bands',
    'market_extra.csv': 'market_indicators', 'ingredient_market.csv': 'ingredient_market',
    'review_topics.csv': 'review_topics',
}
ALIAS_FILE = 'ingredient_aliases.csv'
EXPORT_METRICS = ('export_value', 'export_weight')
CUSTOMS_FILE = newest(os.path.join(RAW, CUSTOMS_DIR, customs_file(EXPORT_HS, TARGET_COUNTRIES)))   # ML(T-07) 입력과 같은 파일

RANKS = tuple(str(n) for n in EVIDENCE_RANKS)

errors, notes = [], []


def read(path):
    """(머리글, 행 목록). 2026-12-21: 칸 수가 머리글과 다른 행은 전에는 모자라면 KeyError로 멈추고 남으면 조용히 잘렸음
    → 그 행 번호를 errors에 남기고 칸 수가 맞는 행만 돌려줌"""
    with open(path, encoding='utf-8-sig', newline='') as f:
        r = csv.reader(f)
        head = next(r, [])   # 0바이트 파일이면 빈 머리글 → 아래 '열이 DB 설계와 다름'으로 실패
        rows, bad = [], []
        for n, row in enumerate(r, 2):
            if len(row) == len(head): rows.append(dict(zip(head, row)))
            else: bad.append(n)
    if bad: errors.append(f'{os.path.basename(path)}: 칸 수가 머리글({len(head)}칸)과 다른 행 {len(bad)}개 (줄 {bad[:5]})')
    return head, rows


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


data = {}
for fn, table in FILES.items():
    path = os.path.join(OUT, fn)
    if not os.path.exists(path):
        errors.append(f'{fn}: 파일 없음'); continue
    head, rows = read(path)
    spec = _TABLES[table]
    # 1. 열 목록·순서: DB 설계와 같아야 함 (자동 번호 열은 전처리가 매기는 테이블만 있음)
    if head not in (table_cols(table), table_cols(table, with_id=True)):
        errors.append(f'{fn}: 열이 DB 설계와 다름 {head}'); continue   # 열이 없으면 아래 검사가 KeyError로 멈추므로 이 파일은 여기까지
    data[fn] = rows
    if not rows:
        errors.append(f'{fn}: 행 없음'); continue
    cols = [c for c in spec if c[0] in head]
    # 2. 필수 칸 (NOT NULL)
    for c in cols:
        if c[4]:
            n = sum(1 for r in rows if not r[c[0]].strip())
            if n: errors.append(f'{fn}: 필수 칸 {c[0]} 빈 값 {n}행')
    # 3. VARCHAR 길이
    for col, size in COL_LEN[table].items():
        if col in head:
            n = sum(1 for r in rows if len(r[col]) > size)
            if n: errors.append(f'{fn}: {col} 길이 {size} 초과 {n}행')
    # 4. 기본키 중복 (자동 번호 열은 DB가 매기므로 제외)
    pk = [c[0] for c in cols if c[2] and 'SERIAL' not in c[1]]
    if pk:
        keys = [tuple(r[k] for k in pk) for r in rows]
        if len(keys) != len(set(keys)): errors.append(f'{fn}: 기본키 {pk} 중복 {len(keys) - len(set(keys))}행')

# 출처의 이용 조건은 DB가 받는 값만 (따로 더한 출처는 02_sources.py의 검사를 거치지 않으므로 여기서 다시 봄)
for col, allowed in SOURCE_VALUES.items():
    bad = [r for r in data.get('sources.csv', []) if r[col] not in allowed]
    if bad: errors.append(f"sources.csv: {col}에 DB가 받지 않는 값 {len(bad)}행 (예: {bad[0]['source_id']}번 '{bad[0][col]}')")

# 5. 외래키: 결과 안에 있는 테이블끼리만 (sources·countries·ingredients·papers)
ids = {}
for fn, key in (('sources.csv', 'source_id'), ('countries.csv', 'country_code'), ('ingredients.csv', 'ingredient_id'),
                ('papers.csv', 'paper_id')):
    if fn in data: ids[f'{fn[:-4]}.{key}'] = {r[key] for r in data[fn]}
for fn, rows in data.items():
    for c in _TABLES[FILES[fn]]:
        ref = c[3]
        if ref in ids and rows and c[0] in rows[0]:   # 머리글만 있는 파일은 위에서 '행 없음'으로 실패
            bad = {r[c[0]] for r in rows if r[c[0]] and r[c[0]] not in ids[ref]}
            if bad: errors.append(f'{fn}: {c[0]} → {ref}에 없는 값 {len(bad)}개 (예: {sorted(bad)[:3]})')

# 6. 수출 실적·예측 중복: ux_market_export (국가, 지표, 월, 모델 버전, 기준월) — 04·08 두 파일을 합쳐서
mi = data.get('market_export.csv', []) + data.get('market_indicators.csv', [])
ex = [(r['country_code'], r['metric'], r['period'], r['model_version'] or 'actual', r['base_period'] or '-')
      for r in mi if r['metric'] in EXPORT_METRICS]
if len(ex) != len(set(ex)): errors.append(f'market_indicators: 수출 중복 {len(ex) - len(set(ex))}행 (ux_market_export 기준)')

# 7. 수출 실적 = 관세청 14개국 원본 (ML 입력과 같은 값인지)
# 2026-12-21: 원본이 없으면 전에는 알림 없이 건너뛰어 '통과'였음 → 실패
if 'market_export.csv' in data and not os.path.exists(CUSTOMS_FILE):
    errors.append(f'관세청 원본 없음: {CUSTOMS_FILE} — 수출 실적 대조(검사 7)를 못 함')
elif 'market_export.csv' in data:
    _, raw = read(CUSTOMS_FILE)
    # 2026-12-22 (13ab3c8 처음부터 독립 검토): 수출액만 보던 것을 수출 중량(export_weight, 톤)도 같은 방식으로 대조
    for metric, col, what in (('export_value', '수출금액_천달러', '수출액'), ('export_weight', '수출중량_톤', '수출 중량')):
        want = {(r['iso3'], r['기간']): float(r[col].replace(',', '')) for r in raw}
        got = {(r['country_code'], r['period']): float(r['value']) for r in data['market_export.csv']
               if r['metric'] == metric and not r['model_version']}
        if want != got: errors.append(f'market_export.csv: {what}이 관세청 원본과 다름 (원본 {len(want)}행, 결과 {len(got)}행)')
        else: notes.append(f'수출 실적 {what} {len(got)}행 = 관세청 14개국 원본(ML 입력)과 같음')

# 7-2. 별칭: 모든 성분에 표준 한글명 행이 있는지, 일상 표기가 성분 하나만 가리키는지 (열·필수 칸·기본키·외래키는 위 1~5에서 봄)
if ALIAS_FILE in data and 'ingredients.csv' in data:
    rows = data[ALIAS_FILE]
    named = {r['ingredient_id'] for r in rows if r['kind'] == '표준 한글명'}
    lack = {r['ingredient_id'] for r in data['ingredients.csv']} - named
    if lack: errors.append(f'{ALIAS_FILE}: 표준 한글명 행이 없는 성분 {len(lack)}개')
    key_ids = {}
    for r in rows: key_ids.setdefault(r['alias_key'], set()).add(r['ingredient_id'])
    amb = [r['alias'] for r in rows if r['kind'] in ('일상 표기(규칙)', '흔한 이름(지정)') and len(key_ids[r['alias_key']]) > 1]
    if amb: errors.append(f'{ALIAS_FILE}: 두 성분 이상을 가리키는 일상 표기 {len(amb)}개 (예: {amb[:3]})')

# 7-3. 13을 건너뛰고 03만 다시 돌리면 논문으로 채운 효능이 사라짐 → 실패
if 'ingredients.csv' in data and not any(PAPER_BASIS in r['effect_basis'] for r in data['ingredients.csv']):
    errors.append('ingredients.csv: 논문으로 채운 효능이 없음 — 12 다음에 27·13_paper_effects.py를 돌릴 것')
# 효능 등급(2026-12-24): 논문만으로 넣은 효능은 A·B·C이고, effect_codes와 effect_basis의 효능이 같아야 함
for r in data.get('ingredients.csv', []):
    basis = json.loads(r['effect_basis'] or '{}')
    codes = set(re.findall(r'"([^"]+)"', r['effect_codes']))
    if codes != {k for k in basis if not k.startswith('_')} or any(
            PAPER_BASIS in basis[k]['근거'] and basis[k].get('등급') not in ('A', 'B', 'C') for k in codes):
        errors.append(f"ingredients.csv: 효능과 근거 등급이 맞지 않음 ({r['name_ko']})")

# 7-4. 농도 근거: 규칙이 허용하는 범위 안의 값이고 효능 칸은 비어 있어야 함
for r in data.get('evidence.csv', []):
    if r['evidence_type'] == 'concentration' and (not r['conc_pct'] or not 0 < float(r['conc_pct']) <= 50 or r['effect_code']):
        errors.append(f"evidence.csv: 농도 행의 값이 잘못됨 ({r['paper_id']} {r['conc_pct']!r})")

# 7-4-2. 개선율·순도 문장은 배합 농도로 잘못 쓰이지 않게 conc_pct·effect_code가 비어 있어야 함
for r in data.get('evidence.csv', []):
    if r['evidence_type'] in ('result', 'purity', 'number') and (r['conc_pct'] or r['effect_code'] or r['ingredient_b']):
        errors.append(f"evidence.csv: 개선율·순도·참고 수치 행에 다른 칸이 채워짐 ({r['paper_id']})")
    if r['evidence_type'] != 'combo' and r['relation'] not in {'number': NUMBER_KINDS, 'efficacy': ('', *LABELS)}.get(r['evidence_type'], ('',)):
        errors.append(f"evidence.csv: 구분(relation)이 잘못됨 ({r['paper_id']} {r['evidence_type']} {r['relation']!r})")

# 7-6. 조합 근거: DB CHECK와 같은 조건(성분 두 개, ID 순서, 관계)을 적재 전에 확인 (이슈 #49)
for r in data.get('evidence.csv', []):
    if r['evidence_type'] == 'combo' and not (r['ingredient_id'] < r['ingredient_b'] and r['relation'] in RELATIONS):
        errors.append(f"evidence.csv: 조합 행의 값이 잘못됨 ({r['paper_id']} {r['ingredient_id']} {r['ingredient_b']!r} {r['relation']!r})")

# 7-4-2. 쓰는 순서: 효능 행은 모두 있고 다른 행은 비어 있어야 함(비면 27을 돌리지 않은 것)
for r in data.get('evidence.csv', []):
    if r['evidence_rank'] not in (RANKS if r['evidence_type'] == 'efficacy' else ('',)):
        errors.append(f"evidence.csv: 쓰는 순서(evidence_rank)가 잘못됨 ({r['paper_id']} {r['evidence_type']} {r['evidence_rank']!r})")

# 7-5. 논문 번호: PMCID, PMC에 없는 논문은 PMID+번호 (이슈 #49), PubMed에도 없으면 DOI+12자리. evidence는 외래키 검사(5번)로 이 번호와 이어짐
bad = [r['paper_id'] for r in data.get('papers.csv', []) if not PAPER_ID.fullmatch(r['paper_id'])]
if bad: errors.append(f'papers.csv: paper_id 형식이 PMC+숫자·PMID+숫자·DOI+12자리가 아님 {len(bad)}개 (예: {bad[:3]})')

# 7-7. 규제 기준일: 판정 화면에 보여 줄 날짜가 출처에 있어야 함 (이슈 #58). 날짜를 알 수 없는 두 출처(식약처 API, 일본 영문 임시 번역)만 예외
NO_DATE = ('식약처 공공데이터', '일본 후생노동성 「Standards')
no_date = {r['source_id']: r['name'] for r in data.get('sources.csv', []) if not r['effective_date'] and not r['name'].startswith(NO_DATE)}
bad = [r for r in data.get('regulations.csv', []) if r['source_id'] in no_date]
if bad: errors.append(f"regulations.csv: 기준일이 없는 출처에 이어진 행 {len(bad)}개 (예: {no_date[bad[0]['source_id']]})")

# 7-8. 규제 번호: 그 행의 내용으로 다시 만든 번호와 같은지 (Neo4j와 잇는 값이라 손으로 고치거나 옛 번호가 남으면 안 됨)
bad = [r['reg_id'] for r in data.get('regulations.csv', [])
       if r['jurisdiction_code'] and r['raw_name'].strip() and r['reg_id'] != reg_id(r)]   # 빈 칸은 위 2에서 실패로 셈
if bad: errors.append(f'regulations.csv: 규제 번호가 행 내용과 다름 {len(bad)}행 (예: {bad[:3]})')

# 7-9. ASEAN 글라이콜릭·락틱애씨드 한도(III A6): 행이 없거나 숫자만 빈 채로 나가면 '규제 없음'으로 읽힐 수 있음 (이슈 #71)
a6 = [r for r in data.get('regulations.csv', []) if (r['jurisdiction_code'], r['list_type'], r['ref_no']) == ('ASEAN', 'restricted', 'A6')]
if a6:
    have = {r['ingredient_id'] for r in a6}
    names = {r['ingredient_id']: r['inci_name'] for r in data.get('ingredients.csv', [])}
    lack = [n for i, n in names.items() if i not in have and n in _limits.AHA_LIMIT + _limits.AHA_CHECK]
    if lack: errors.append(f'regulations.csv: ASEAN A6에 이어지지 않은 성분 {lack}')
    new = [n for i, n in names.items() if i not in have and _limits.AHA_NAME.search(n) and n not in lack and n not in _limits.AHA_SKIP]
    if new: errors.append(f'regulations.csv: ASEAN A6에 넣을지 정하지 않은 락테이트·글라이콜레이트 {new} — _limits.py의 AHA 목록에 추가할 것')
    bad = [r['raw_name'] for r in a6 if not r['leave_on_max_pct'] and not r['limit_note'].startswith(_limits.NEED_CHECK)]
    if bad: errors.append(f"regulations.csv: ASEAN A6에 숫자도 '확인 필요'도 없는 행 {bad}")
# 7-10. '확인 필요'로 시작하는 행에 한도 숫자가 있으면 TL-04가 숫자로 판정할 수 있음
bad = [r['reg_id'] for r in data.get('regulations.csv', []) if r['limit_note'].startswith(_limits.NEED_CHECK)
       and (r['max_conc_pct'] or r['leave_on_max_pct'] or r['rinse_off_max_pct'])]
if bad: errors.append(f"regulations.csv: '확인 필요' 행에 한도 숫자가 있음 {bad[:3]}")
# 7-10-2. '기타 제품에는 사용금지'처럼 다른 제품에는 못 쓰는 행인데 설명이 비면 '확인 필요'로만 보임 (이슈 #128)
bad = missing_scope_notes(data.get('regulations.csv', []))
if bad: errors.append(f"regulations.csv: 다른 제품에는 금지인데 설명(limit_note)이 빈 행 {len(bad)}개 {bad[:3]} — _regulation_scope.py에 용도를 추가할 것")
# 7-11. 가격대: 시장 14개국 × 제품 유형 4개가 모두 있고, 가격이 빈 행은 '자료 부족'뿐이어야 함 (이슈 #62)
if 'price_bands.csv' in data and 'countries.csv' in data:
    want = {(c['country_code'], t) for c in data['countries.csv'] if c['is_market_target'] == 'true' for t in PRODUCT_TYPES}
    got = [(r['country_code'], r['product_type']) for r in data['price_bands.csv']]
    if len(got) != len(want) or set(got) != want: errors.append(f'price_bands.csv: 국가·제품 유형이 모자라거나 겹침 ({len(got)}행, 기대 {len(want)}행)')
    bad = [r for r in data['price_bands.csv'] if any((r[c] == '') != (r['status'] == '자료 부족') for c in ('price_low', 'price_mid', 'price_high'))]
    if bad: errors.append(f"price_bands.csv: 가격 빈칸과 상태가 맞지 않음 {len(bad)}행 (예: {bad[0]['country_code']} {bad[0]['product_type']})")
# 7-11-2. 리뷰 주제: 시장 14개국 × 제품 유형 4개 × 같은 주제 목록이 모두 있어야 함 (이슈 #165)
if 'review_topics.csv' in data and 'countries.csv' in data:
    topics = {r['topic'] for r in data['review_topics.csv']}
    want = {(c['country_code'], t, topic) for c in data['countries.csv'] if c['is_market_target'] == 'true' for t in PRODUCT_TYPES for topic in topics}
    got = [(r['country_code'], r['product_type'], r['topic']) for r in data['review_topics.csv']]
    if len(got) != len(want) or set(got) != want: errors.append(f'review_topics.csv: 국가·제품 유형·주제가 모자라거나 겹침 ({len(got)}행, 기대 {len(want)}행)')
# 7-12. 추가 지표: 클렌저 수출·판매 채널만 있어야 함. export_value가 섞이면 조회 API·수출 예측이 한 달에 두 값을 읽음 (이슈 #69)
EXTRA = {'cleanser_export_usd', 'cleanser_export_ton', 'channel_share', 'top_seller_share'}
bad = {r['metric'] for r in data.get('market_extra.csv', [])} ^ EXTRA
if 'market_extra.csv' in data and bad: errors.append(f'market_extra.csv: 지표 종류가 다름 {sorted(bad)}')
ex = [(r['country_code'], r['metric'], r['dimension'], r['period']) for r in data.get('market_extra.csv', [])]
if len(ex) != len(set(ex)): errors.append(f'market_extra.csv: 중복 {len(ex) - len(set(ex))}행 (ux_market_extra 기준)')

BASE_DIR = _arg('--base-dir')
# 새로 받은 관세청 자료로 바꾼 표(refresh_export_tables.py가 준다). 빈칸 수와 manifest는 바꾸기 전 폴더로 본다
CHANGED = tuple(filter(None, (_arg('--changed') or '').split(',')))
if CHANGED and not BASE_DIR: raise SystemExit('--changed는 --base-dir와 함께 씁니다')
grown = (GROWN if BASE_DIR else ()) + CHANGED
# 7-13. 빈칸: 표마다 세고, blank_reasons.csv에 이유가 없거나 적힌 수와 다르면 실패
blank_reasons = read_reasons()
blank_errors, blank_notes = check_blanks(data, blank_reasons, grown)
blank_errors += check_hints(data, read_hints(), blank_reasons, grown)   # 빈칸인데 단서가 있는 행 (값은 고치지 않음)
errors += blank_errors
notes += blank_notes

# 8. manifest: 행 수·SHA-256이 다르면 실패
# 2026-12-21: 전에는 SHA-256이 달라도 알림만 해서, 실행 순서를 틀리거나(03을 06보다 먼저 → group_ids 빈칸)
#   유지 파일 없이 돌린 결과(성분 ID·규칙 등급이 바뀜)도 '검증 통과'였음. 결과 CSV에는 실행 날짜·시각이 들어가지 않아
#   같은 입력이면 바이트가 같음 → 다르면 실패. 의도한 변경이면 검증 통과를 확인한 뒤 --write-manifest로 갱신
#   --write-manifest는 다른 검사에 실패가 없을 때만 저장(전에는 실패해도 덮어써 파일이 빠진 manifest가 생겼음)
now = {fn: {'rows': len(data[fn]), 'sha256': sha256(os.path.join(OUT, fn))} for fn in FILES if fn in data}
if BASE_DIR:
    # 새 논문은 매주 붙으므로 manifest에 적지 않는다. 붙이기 전 값이 그대로인지 확인하고, 그 폴더를 manifest와 견준다
    if '--write-manifest' in sys.argv: raise SystemExit('--base-dir와 --write-manifest는 함께 쓰지 않습니다')
    for fn in GROWN:
        base_rows = rd(os.path.join(BASE_DIR, fn))
        errors += changed_rows(fn, base_rows, data.get(fn, []))
        now[fn] = {'rows': len(base_rows), 'sha256': sha256(os.path.join(BASE_DIR, fn))}
        notes.append(f'{fn}: 붙이기 전 {len(base_rows)}행 → {len(data.get(fn, []))}행')
    for fn in CHANGED:
        base_file = os.path.join(BASE_DIR, fn)
        now[fn] = {'rows': len(rd(base_file)), 'sha256': sha256(base_file)}
        notes.append(f'{fn}: 바꾸기 전 {now[fn]["rows"]}행 → {len(data.get(fn, []))}행')
# 2026-12-21: manifest가 없거나 항목이 빠지면 그 파일은 대조 없이 '통과'였음 → 실패(새로 만들 때만 --write-manifest)
old = {}
if os.path.exists(MANIFEST):
    with open(MANIFEST, encoding='utf-8') as f:
        old = json.load(f)
if '--write-manifest' in sys.argv:
    # 2026-12-21: 전에는 옛 manifest와 비교 없이 저장해 행이 잘린 결과도 새 기준이 됐음
    #   → 달라진 파일을 모두 보여 주고, 행 수가 줄었거나 파일이 빠졌으면 --force 없이는 저장 안 함
    changed = [f'{fn}: 행 {old[fn]["rows"] if fn in old else "-"} → {now[fn]["rows"]}'
               + ('' if fn in old and old[fn]['sha256'] == now[fn]['sha256'] else ' (내용 바뀜)')
               for fn in FILES if fn in now and (fn not in old or old[fn] != now[fn])]
    shrunk = [fn for fn in FILES if fn in old and (fn not in now or now[fn]['rows'] < old[fn]['rows'])]
    for c in changed: notes.append('manifest 변경 ' + c)
    if errors: notes.append('검사 실패가 있어 manifest를 저장하지 않음')
    elif shrunk and '--force' not in sys.argv:
        errors.append(f'행 수가 줄었거나 빠진 파일 {shrunk} — 의도한 변경이면 --write-manifest --force로 저장')
    else:
        with open(MANIFEST, 'w', encoding='utf-8') as f:
            json.dump(now, f, ensure_ascii=False, indent=2); f.write('\n')
        notes.append(f'manifest 저장: {MANIFEST}' + ('' if changed else ' (바뀐 파일 없음)'))
else:
    if not old: errors.append(f'manifest 없음: {MANIFEST} — 처음 만들 때만 --write-manifest')
    for fn in FILES:
        if fn not in now: continue   # 파일 없음은 위에서 실패로 셈
        v = old.get(fn)
        if old and v is None: errors.append(f'{fn}: manifest에 항목 없음 — 의도한 추가면 --write-manifest')
        elif v is None: continue
        elif v['rows'] != now[fn]['rows']: errors.append(f'{fn}: 행 수 {now[fn]["rows"]} (manifest {v["rows"]})')
        elif v['sha256'] != now[fn]['sha256']:
            errors.append(f'{fn}: 행 수는 같지만 내용(SHA-256)이 manifest와 다름 — 실행 순서·유지 파일(_기록/)·원본 변경을 확인, 의도한 변경이면 --write-manifest')

for fn in now:
    print(f'{fn:32} {len(data[fn]):>7}행')
for n in notes:
    print('·', n)
if errors:
    print(f'\n실패 {len(errors)}건')
    for e in errors:
        print('✗', e)
    sys.exit(1)
print('\n검증 통과')
